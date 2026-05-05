"""
Amazon Best Sellers scraper using Playwright for reliable JS-rendered page handling.
Falls back to httpx + BeautifulSoup for environments without Playwright browsers.
"""

import re
import asyncio
import logging
from dataclasses import dataclass
from typing import List, Optional

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "DNT": "1",
    "Upgrade-Insecure-Requests": "1",
}


@dataclass
class ScrapedProduct:
    rank: int
    title: str
    price: float
    rating: float
    review_count: int
    asin: str
    product_url: str
    image_url: Optional[str]


# ---------------------------------------------------------------------------
# Playwright scraper (primary)
# ---------------------------------------------------------------------------

async def scrape_with_playwright(url: str) -> List[ScrapedProduct]:
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=HEADERS["User-Agent"],
            locale="en-US",
            viewport={"width": 1440, "height": 900},
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = await context.new_page()

        # Force US locale so prices are in USD
        await context.add_cookies([
            {"name": "i18n-prefs", "value": "USD", "domain": ".amazon.com", "path": "/"},
        ])

        # Block images/fonts to speed up load
        await page.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,ico,woff,woff2,ttf}",
            lambda r: r.abort(),
        )

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            await page.wait_for_timeout(2_000)
        except Exception as exc:
            logger.warning(f"Page load issue: {exc}")

        if "captcha" in page.url.lower() or await page.query_selector("#captchacharacters"):
            raise RuntimeError(
                "Amazon served a CAPTCHA. Try again later or use a different IP."
            )

        html = await page.content()
        await browser.close()

    return _parse_html(html)


# ---------------------------------------------------------------------------
# httpx + BeautifulSoup scraper (fallback)
# ---------------------------------------------------------------------------

async def scrape_with_httpx(url: str) -> List[ScrapedProduct]:
    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=30) as client:
        resp = await client.get(url)
        resp.raise_for_status()

    if "captcha" in resp.url.path.lower() or "To discuss automated access" in resp.text:
        raise RuntimeError("Amazon blocked the request. Playwright mode required.")

    return _parse_html(resp.text)


# ---------------------------------------------------------------------------
# HTML parsing (shared)
# ---------------------------------------------------------------------------

def _parse_price(text: str) -> float:
    """Extract a USD price; returns 0 if no $ sign present or value is implausible."""
    text = (text or "").strip()
    # Require a dollar sign to avoid INR / EUR / etc. bleed-through
    if "$" not in text:
        return 0.0
    # Take the portion after the last $ to handle "$1,299.99" or "List price: $99"
    part = text.split("$")[-1]
    cleaned = re.sub(r"[^0-9.]", "", part)
    try:
        val = float(cleaned)
        # Sanity: Amazon consumer products are rarely > $5,000
        return val if 0.01 <= val <= 5_000 else 0.0
    except ValueError:
        return 0.0


def _parse_int(text: str) -> int:
    cleaned = re.sub(r"[^0-9]", "", text or "")
    return int(cleaned) if cleaned else 0


def _extract_asin(href: str) -> str:
    m = re.search(r"/dp/([A-Z0-9]{10})", href or "")
    return m.group(1) if m else ""


def _parse_html(html: str) -> List[ScrapedProduct]:
    soup = BeautifulSoup(html, "html.parser")
    products: List[ScrapedProduct] = []

    # Amazon uses different container structures; try each in order
    item_selectors = [
        ("li", {"class": re.compile(r"zg-item-immersion")}),
        ("div", {"class": re.compile(r"zg-item-immersion")}),
        ("div", {"class": re.compile(r"p13n-desktop-grid")}),  # outer grid
    ]

    items = []
    for tag, attrs in item_selectors:
        found = soup.find_all(tag, attrs)
        if found:
            # If we matched the outer grid, drill into children
            if "p13n-desktop-grid" in str(attrs):
                for grid in found:
                    items.extend(grid.find_all(["li", "div"], class_=re.compile(r"zg-item")))
            else:
                items = found
            break

    if not items:
        # Last resort: look for any element with data-asin
        items = soup.find_all(attrs={"data-asin": True})

    for item in items:
        product = _parse_item(item, len(products) + 1)
        if product and product.price > 0:
            products.append(product)

    return products


def _parse_item(item, fallback_rank: int) -> Optional[ScrapedProduct]:
    # --- Rank ---
    rank_el = item.find(class_=re.compile(r"zg-bdg-text|zg-item-rank"))
    if rank_el:
        rank = _parse_int(rank_el.get_text())
    else:
        rank = fallback_rank
    if rank == 0:
        rank = fallback_rank

    # --- Title ---
    title_el = item.find(class_=re.compile(
        r"p13n-sc-truncate|a-text-normal|a-size-base.*a-text-normal"
    ))
    title = title_el.get_text(strip=True) if title_el else ""
    if not title:
        img = item.find("img")
        title = img.get("alt", "") if img else ""

    # --- Price ---
    price_el = item.find(class_=re.compile(r"p13n-sc-price|a-price"))
    if price_el:
        offscreen = price_el.find(class_="a-offscreen")
        price_text = offscreen.get_text() if offscreen else price_el.get_text()
    else:
        price_text = ""
    price = _parse_price(price_text)

    # --- Rating ---
    rating_el = item.find("i", class_=re.compile(r"a-star"))
    if rating_el:
        alt_span = rating_el.find("span", class_="a-icon-alt")
        rating_text = alt_span.get_text() if alt_span else rating_el.get("class", [""])[0]
    else:
        rating_text = ""
    rating_match = re.search(r"(\d+\.?\d*)", rating_text)
    rating = float(rating_match.group(1)) if rating_match else 0.0

    # --- Review count ---
    review_el = item.find("a", href=re.compile(r"customerReviews"))
    review_count = _parse_int(review_el.get_text()) if review_el else 0

    # --- URL / ASIN ---
    link = item.find("a", class_="a-link-normal", href=re.compile(r"/dp/"))
    if not link:
        link = item.find("a", href=re.compile(r"/dp/"))
    href = link.get("href", "") if link else ""
    asin = _extract_asin(href) or item.get("data-asin", "")
    product_url = (
        f"https://www.amazon.com{href}" if href.startswith("/") else href
    )

    # --- Image ---
    img_el = item.find("img")
    image_url = img_el.get("src") if img_el else None

    if not title:
        return None

    return ScrapedProduct(
        rank=rank,
        title=title,
        price=price,
        rating=rating,
        review_count=review_count,
        asin=asin,
        product_url=product_url,
        image_url=image_url,
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def scrape_best_sellers(url: str, use_playwright: bool = True) -> List[ScrapedProduct]:
    if use_playwright:
        try:
            return await scrape_with_playwright(url)
        except ImportError:
            logger.warning("Playwright not available, falling back to httpx")
    return await scrape_with_httpx(url)
