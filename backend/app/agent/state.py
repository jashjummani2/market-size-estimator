from typing import Annotated, TypedDict, Optional
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    # ── Input ────────────────────────────────────────────────────────────────
    url: str

    # ── Scrape node output ───────────────────────────────────────────────────
    scraped_products: list[dict]   # raw from Playwright
    category: str

    # ── Research node output ─────────────────────────────────────────────────
    market_research: str           # synthesis from web-search ReAct loop
    messages: Annotated[list, add_messages]   # research sub-agent turns

    # ── Analysis node output ─────────────────────────────────────────────────
    analyzed_products: list[dict]
    market_summary: dict
    ai_insights: str

    # ── Error path ───────────────────────────────────────────────────────────
    error: Optional[str]
