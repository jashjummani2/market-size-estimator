"""
LangChain tools available to the research agent.

Priority order:
  1. Tavily (TAVILY_API_KEY set)  → best structured results
  2. DuckDuckGo                   → free fallback
"""

import os
import logging
from langchain_core.tools import tool

logger = logging.getLogger(__name__)


def _make_search_tool():
    if os.getenv("TAVILY_API_KEY"):
        try:
            from langchain_tavily import TavilySearch
            return TavilySearch(max_results=6)
        except ImportError:
            try:
                from langchain_community.tools.tavily_search import TavilySearchResults
                return TavilySearchResults(max_results=6)
            except Exception as exc:
                logger.warning(f"Tavily init failed: {exc}")

    # DuckDuckGo fallback
    from langchain_community.tools import DuckDuckGoSearchResults
    return DuckDuckGoSearchResults(max_results=6)


_search_tool = _make_search_tool()


@tool
def search_market_data(query: str) -> str:
    """
    Search the web for Amazon market size data, industry reports, and BSR
    sales-velocity statistics. Use specific queries like:
    'Amazon electronics category monthly revenue 2024 market size'
    or 'Amazon BSR rank 1 monthly sales estimate category'.
    """
    try:
        results = _search_tool.invoke(query)
        if isinstance(results, list):
            return "\n\n".join(
                r.get("content", r.get("snippet", str(r))) for r in results
            )
        return str(results)
    except Exception as exc:
        return f"Search error: {exc}"


@tool
async def fetch_product_page(url: str) -> str:
    """
    Fetch an individual Amazon product page to verify the current price,
    BSR, and review count when the list-page data looks suspect.
    Returns key product fields as plain text.
    """
    if "amazon.com" not in url:
        return "Only amazon.com URLs are supported."
    try:
        from playwright.async_api import async_playwright
        from bs4 import BeautifulSoup

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
                ),
                locale="en-US",
            )
            await ctx.add_cookies(
                [{"name": "i18n-prefs", "value": "USD", "domain": ".amazon.com", "path": "/"}]
            )
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            html = await page.content()
            await browser.close()

        soup = BeautifulSoup(html, "lxml")
        title = (soup.find(id="productTitle") or soup.find("h1"))
        price_el = soup.find("span", class_="a-price-whole")
        bsr_el = soup.find("span", id=lambda x: x and "SalesRank" in x)
        rating_el = soup.find("span", class_="a-icon-alt")

        return (
            f"Title: {title.get_text(strip=True) if title else 'unknown'}\n"
            f"Price: ${price_el.get_text(strip=True) if price_el else 'unknown'}\n"
            f"BSR: {bsr_el.get_text(strip=True) if bsr_el else 'unknown'}\n"
            f"Rating: {rating_el.get_text(strip=True) if rating_el else 'unknown'}"
        )
    except Exception as exc:
        return f"Could not fetch product page: {exc}"
