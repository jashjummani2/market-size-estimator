"""
LangGraph node functions.

Execution order:  scrape_node → research_node → analyze_node
"""

import json
import logging
import os
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage, AIMessage
from langchain_openai import AzureChatOpenAI
from pydantic import BaseModel

from ..scraper import scrape_best_sellers
from ..estimator import bsr_to_monthly_sales, detect_category
from .state import AgentState
from .tools import search_market_data, fetch_product_page

logger = logging.getLogger(__name__)

# Azure OpenAI config — all values come from environment variables
AZURE_ENDPOINT   = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_API_KEY    = os.getenv("AZURE_OPENAI_API_KEY", "")
AZURE_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-5.2")
AZURE_API_VER    = os.getenv("AZURE_OPENAI_API_VERSION", "2025-04-01-preview")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _llm(temperature: float = 0) -> AzureChatOpenAI:
    return AzureChatOpenAI(
        azure_endpoint=AZURE_ENDPOINT,
        api_key=AZURE_API_KEY,
        azure_deployment=AZURE_DEPLOYMENT,
        api_version=AZURE_API_VER,
        temperature=temperature,
    )


# ── Node 1: Scrape Amazon ─────────────────────────────────────────────────────

async def scrape_node(state: AgentState) -> dict[str, Any]:
    """
    Playwright scrapes the Best Sellers page.
    Attaches formula-based BSR estimates as a baseline for the LLM.
    """
    url = state["url"]
    logger.info(f"[scrape_node] Scraping {url}")
    try:
        raw = await scrape_best_sellers(url, use_playwright=True)
    except Exception as exc:
        logger.exception("Scraping failed")
        return {"error": str(exc), "scraped_products": [], "category": "unknown"}

    if not raw:
        return {
            "error": "No products found on page. Check URL is a Best Sellers page.",
            "scraped_products": [],
            "category": "unknown",
        }

    category = detect_category(url)
    products = []
    for p in raw:
        formula_sales = bsr_to_monthly_sales(p.rank, category)
        products.append(
            {
                "rank": p.rank,
                "title": p.title,
                "price": p.price,
                "rating": p.rating,
                "review_count": p.review_count,
                "asin": p.asin,
                "product_url": p.product_url,
                "image_url": p.image_url,
                # baseline from formula — LLM will refine
                "_formula_monthly_sales": formula_sales,
                "_formula_monthly_revenue": round(formula_sales * p.price, 2),
            }
        )

    logger.info(f"[scrape_node] Got {len(products)} products, category={category}")
    return {"scraped_products": products, "category": category, "error": None}


# ── Node 2: Research Market via ReAct Agent ───────────────────────────────────

_RESEARCH_SYSTEM = """\
You are an expert Amazon market research analyst.
You have access to the `search_market_data` tool to find real-world information.
You also have `fetch_product_page` to verify a specific product's price or BSR when needed.

Research goals:
1. Find the approximate total monthly revenue for this Amazon category.
2. Find credible BSR-to-monthly-sales conversion benchmarks for this category.
3. Note any seasonal or trend factors relevant to the category.
4. If a product price looks implausible (e.g., earbuds at $1700), fetch its product page.

Make 2–4 targeted searches.  Finish with a structured summary under 400 words.
"""

async def research_node(state: AgentState) -> dict[str, Any]:
    """
    ReAct agent: calls search_market_data (and optionally fetch_product_page)
    in a loop until it has enough context, then writes a synthesis.
    """
    if state.get("error"):
        return {}

    category = state["category"]
    products = state["scraped_products"][:5]
    suspicious = [p for p in products if p["price"] == 0 or p["price"] > 800]

    # Seed message
    seed = (
        f"Category: {category}\n"
        f"Top 5 scraped products:\n{json.dumps(products, indent=2)}\n\n"
    )
    if suspicious:
        seed += (
            "The following products have suspicious prices "
            f"(0 or >$800), please verify:\n{json.dumps(suspicious, indent=2)}\n"
        )
    seed += (
        f"\nResearch the Amazon {category} market. "
        "Use search_market_data for market size data. "
        "Use fetch_product_page only if a price needs verification."
    )

    llm = _llm().bind_tools([search_market_data, fetch_product_page])
    messages = [HumanMessage(content=_RESEARCH_SYSTEM + "\n\n" + seed)]

    tool_map = {
        "search_market_data": search_market_data,
        "fetch_product_page": fetch_product_page,
    }

    # ReAct loop (max 6 tool calls to stay within latency budget)
    for _ in range(6):
        response: AIMessage = await llm.ainvoke(messages)
        messages.append(response)

        if not getattr(response, "tool_calls", None):
            break

        for tc in response.tool_calls:
            tool_name = tc["name"]
            tool_fn = tool_map.get(tool_name)
            if tool_fn is None:
                result = f"Unknown tool: {tool_name}"
            elif tool_name == "fetch_product_page":
                # async tool
                result = await fetch_product_page.ainvoke(tc["args"])
            else:
                result = search_market_data.invoke(tc["args"])

            messages.append(
                ToolMessage(content=str(result), tool_call_id=tc["id"])
            )

    synthesis = messages[-1].content if hasattr(messages[-1], "content") else ""
    logger.info(f"[research_node] Research complete ({len(messages)} turns)")
    return {"market_research": str(synthesis), "messages": messages}


# ── Node 3: AI Analysis with Structured Output ────────────────────────────────

class _ProductOut(BaseModel):
    rank: int
    title: str
    asin: str
    price: float
    rating: float
    review_count: int
    estimated_monthly_sales: int
    estimated_monthly_revenue: float
    confidence: str       # "high" | "medium" | "low"
    analyst_note: str
    product_url: str
    image_url: str | None = None


class _MarketOut(BaseModel):
    products: list[_ProductOut]
    total_monthly_revenue: float
    top10_monthly_revenue: float
    avg_price: float
    avg_rating: float
    market_insights: str    # 3–4 sentence narrative
    data_quality: str       # "good" | "partial" | "poor"
    category: str


_ANALYZE_SYSTEM = """\
You are a senior Amazon market analyst with 10 years of experience.
You will receive:
  • Scraped product data with formula-based BSR estimates (_formula_*)
  • Web-research context from a research agent

Your job is to produce the most accurate possible market size estimate.

Rules:
1. If price == 0 or > $800 for typical consumer electronics (earbuds, cables, etc.),
   treat it as a data error and set price = 0, estimated_monthly_revenue = 0.
2. Use the formula estimates as a baseline, adjust ±30% based on research context.
3. Set confidence = "high" when both BSR formula and research agree,
   "medium" when one source is missing, "low" when price is 0 or data is sparse.
4. market_insights: write 3–4 sentences about market size, growth, and top-seller dynamics.
5. Sum total_monthly_revenue over ALL products, top10_monthly_revenue over rank 1–10 only.
6. Be conservative — under-promising beats over-promising.
"""

async def analyze_node(state: AgentState) -> dict[str, Any]:
    """
    GPT-4.1 with structured output synthesizes scrape data + research
    into final market estimates.
    """
    if state.get("error"):
        return {}

    products = state["scraped_products"]
    research = state.get("market_research", "No research data available.")
    category = state["category"]

    prompt = (
        f"Category detected: {category}\n\n"
        f"Scraped products with formula estimates:\n{json.dumps(products, indent=2)}\n\n"
        f"Research agent findings:\n{research}\n\n"
        "Produce the structured market analysis."
    )

    llm = _llm(temperature=0.1).with_structured_output(_MarketOut)
    try:
        result: _MarketOut = await llm.ainvoke(
            [
                {"role": "system", "content": _ANALYZE_SYSTEM},
                {"role": "user", "content": prompt},
            ]
        )
    except Exception as exc:
        logger.exception("Analysis LLM call failed")
        return {"error": f"Analysis failed: {exc}"}

    analyzed = [p.model_dump() for p in result.products]
    summary = {
        "total_monthly_revenue": result.total_monthly_revenue,
        "top10_monthly_revenue": result.top10_monthly_revenue,
        "avg_price": result.avg_price,
        "avg_rating": result.avg_rating,
        "market_insights": result.market_insights,
        "data_quality": result.data_quality,
        "category": result.category,
    }
    logger.info(
        f"[analyze_node] Done. Total rev=${result.total_monthly_revenue:,.0f}, "
        f"quality={result.data_quality}"
    )
    return {"analyzed_products": analyzed, "market_summary": summary, "ai_insights": result.market_insights}
