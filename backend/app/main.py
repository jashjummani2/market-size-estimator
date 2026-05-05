"""
FastAPI entry point.

GET  /health                — liveness probe
POST /api/estimate          — run agent, return JSON when done
GET  /api/estimate/stream   — run agent, stream SSE progress + final JSON
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .models import EstimateRequest, EstimateResponse, MarketSummary, ProductEstimate
from .agent import agent_graph

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-5.2")

app = FastAPI(
    title="Market Size Estimator",
    description="Amazon Best Sellers → AI market revenue estimates via LangGraph + Azure OpenAI.",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Shared helpers ────────────────────────────────────────────────────────────

def _validate_url(url: str):
    if "amazon.com" not in url:
        raise HTTPException(status_code=400, detail="URL must point to amazon.com.")
    if not any(kw in url.lower() for kw in ["bestsellers", "zgbs", "best-sellers", "best_sellers"]):
        raise HTTPException(
            status_code=400,
            detail="URL does not look like a Best Sellers page. "
                   "Example: https://www.amazon.com/Best-Sellers-Electronics/zgbs/electronics/",
        )


def _build_response(final_state: dict, url: str) -> EstimateResponse:
    if final_state.get("error"):
        raise HTTPException(status_code=503, detail=final_state["error"])

    analyzed = final_state.get("analyzed_products", [])
    summary_raw = final_state.get("market_summary", {})

    if not analyzed:
        raise HTTPException(
            status_code=422,
            detail="Agent produced no estimates. The page may have returned a CAPTCHA.",
        )

    products = sorted(
        [
            ProductEstimate(
                rank=p["rank"],
                title=p["title"],
                asin=p.get("asin", ""),
                price=p["price"],
                rating=p.get("rating", 0.0),
                review_count=p.get("review_count", 0),
                estimated_monthly_sales=p["estimated_monthly_sales"],
                estimated_monthly_revenue=p["estimated_monthly_revenue"],
                confidence=p.get("confidence", "medium"),
                analyst_note=p.get("analyst_note", ""),
                product_url=p.get("product_url", ""),
                image_url=p.get("image_url"),
            )
            for p in analyzed
        ],
        key=lambda x: x.rank,
    )

    summary = MarketSummary(
        total_monthly_revenue=summary_raw.get("total_monthly_revenue", 0),
        top10_monthly_revenue=summary_raw.get("top10_monthly_revenue", 0),
        avg_price=summary_raw.get("avg_price", 0),
        avg_rating=summary_raw.get("avg_rating", 0),
        total_products_analyzed=len(products),
        market_insights=summary_raw.get("market_insights", ""),
        data_quality=summary_raw.get("data_quality", "partial"),
        category=summary_raw.get("category", final_state.get("category", "unknown")),
        category_url=url,
        scraped_at=datetime.now(timezone.utc).isoformat(),
    )
    return EstimateResponse(products=products, market_summary=summary)


def _initial_state(url: str) -> dict:
    return {
        "url": url,
        "scraped_products": [],
        "category": "",
        "market_research": "",
        "messages": [],
        "analyzed_products": [],
        "market_summary": {},
        "ai_insights": "",
        "error": None,
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "version": "2.0.0"}


@app.post("/api/estimate", response_model=EstimateResponse)
async def estimate(request: EstimateRequest):
    url = request.url.strip()
    _validate_url(url)
    logger.info(f"[estimate] {url}")
    try:
        final_state = await agent_graph.ainvoke(_initial_state(url))
    except Exception as exc:
        logger.exception("Agent crashed")
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}")
    return _build_response(final_state, url)


@app.get("/api/estimate/stream")
async def estimate_stream(url: str = Query(...)):
    """
    Server-Sent Events stream.
    Each event is:  data: <json>\n\n
    Types:
      {"type": "log",    "msg": "..."}
      {"type": "result", "data": EstimateResponse-dict}
      {"type": "error",  "detail": "..."}
    """
    url = url.strip()
    _validate_url(url)

    async def generate():
        def sse(payload: dict) -> str:
            return f"data: {json.dumps(payload)}\n\n"

        accumulated: dict = {}
        tool_call_count = 0
        current_node = ""

        try:
            yield sse({"type": "log", "msg": "🚀  Agent pipeline started"})

            async for event in agent_graph.astream_events(
                _initial_state(url), version="v2"
            ):
                kind = event["event"]
                name = event.get("name", "")
                data = event.get("data", {})

                # ── Accumulate state patches from node outputs ──────────────
                if kind == "on_chain_end" and name in ("scrape", "research", "analyze"):
                    out = data.get("output", {})
                    if isinstance(out, dict):
                        accumulated.update(out)

                # ── Map events → friendly log lines ────────────────────────
                msg = None

                if kind == "on_chain_start":
                    if name == "scrape":
                        current_node = "scrape"
                        msg = "🕷️  [Scrape node] Launching Playwright browser..."
                    elif name == "research":
                        current_node = "research"
                        msg = "🔍  [Research node] ReAct agent starting..."
                    elif name == "analyze":
                        current_node = "analyze"
                        msg = f"🤖  [Analyze node] Calling Azure OpenAI ({DEPLOYMENT})..."

                elif kind == "on_chain_end":
                    if name == "scrape":
                        n = len(accumulated.get("scraped_products", []))
                        cat = accumulated.get("category", "?")
                        err = accumulated.get("error")
                        msg = (
                            f"❌  Scraping failed: {err}"
                            if err
                            else f"✅  Scraped {n} products  |  category detected: {cat}"
                        )
                    elif name == "research":
                        msg = f"✅  Research complete  ({tool_call_count} web searches)"
                        tool_call_count = 0
                    elif name == "analyze":
                        n = len(accumulated.get("analyzed_products", []))
                        msg = f"✅  Analysis complete  |  {n} products estimated"

                elif kind == "on_tool_start":
                    inp = data.get("input", {})
                    if name == "search_market_data":
                        tool_call_count += 1
                        q = str(inp.get("query", inp))[:100]
                        msg = f'   🔎  Search #{tool_call_count}: "{q}"'
                    elif name == "fetch_product_page":
                        pg = str(inp.get("url", inp))[:80]
                        msg = f"   📄  Fetching product page: {pg}"

                elif kind == "on_tool_end":
                    if name == "search_market_data":
                        msg = "   📥  Search results received"
                    elif name == "fetch_product_page":
                        msg = "   📥  Product page fetched"

                elif kind == "on_chat_model_start":
                    if current_node == "research":
                        msg = f"   💬  LLM reasoning (deciding next search)..."
                    elif current_node == "analyze":
                        msg = f"   💬  LLM generating structured estimates..."

                elif kind == "on_chat_model_end":
                    out = data.get("output")
                    if out and hasattr(out, "tool_calls") and out.tool_calls:
                        n_tools = len(out.tool_calls)
                        msg = f"   ↩️  LLM requested {n_tools} tool call(s)"

                if msg:
                    yield sse({"type": "log", "msg": msg})
                    await asyncio.sleep(0)  # flush to client

            # ── Build and send final result ─────────────────────────────────
            if accumulated.get("error"):
                yield sse({"type": "error", "detail": accumulated["error"]})
                return

            analyzed = accumulated.get("analyzed_products", [])
            summary_raw = accumulated.get("market_summary", {})

            if not analyzed:
                yield sse({"type": "error", "detail": "No products could be estimated."})
                return

            yield sse({"type": "log", "msg": "📊  Building report..."})

            products = sorted(
                [
                    {
                        "rank": p["rank"],
                        "title": p["title"],
                        "asin": p.get("asin", ""),
                        "price": p["price"],
                        "rating": p.get("rating", 0.0),
                        "review_count": p.get("review_count", 0),
                        "estimated_monthly_sales": p["estimated_monthly_sales"],
                        "estimated_monthly_revenue": p["estimated_monthly_revenue"],
                        "confidence": p.get("confidence", "medium"),
                        "analyst_note": p.get("analyst_note", ""),
                        "product_url": p.get("product_url", ""),
                        "image_url": p.get("image_url"),
                    }
                    for p in analyzed
                ],
                key=lambda x: x["rank"],
            )

            summary = {
                "total_monthly_revenue": summary_raw.get("total_monthly_revenue", 0),
                "top10_monthly_revenue": summary_raw.get("top10_monthly_revenue", 0),
                "avg_price": summary_raw.get("avg_price", 0),
                "avg_rating": summary_raw.get("avg_rating", 0),
                "total_products_analyzed": len(products),
                "market_insights": summary_raw.get("market_insights", ""),
                "data_quality": summary_raw.get("data_quality", "partial"),
                "category": summary_raw.get("category", accumulated.get("category", "unknown")),
                "category_url": url,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
            }

            yield sse({"type": "result", "data": {"products": products, "market_summary": summary}})

        except Exception as exc:
            logger.exception("SSE stream error")
            yield sse({"type": "error", "detail": str(exc)})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # disables Nginx buffering in prod
            "Connection": "keep-alive",
        },
    )
