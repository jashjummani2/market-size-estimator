from pydantic import BaseModel
from typing import Optional


class EstimateRequest(BaseModel):
    url: str


class ProductEstimate(BaseModel):
    rank: int
    title: str
    asin: str
    price: float
    rating: float
    review_count: int
    estimated_monthly_sales: int
    estimated_monthly_revenue: float
    confidence: str                    # "high" | "medium" | "low"
    analyst_note: str
    product_url: str
    image_url: Optional[str] = None


class MarketSummary(BaseModel):
    total_monthly_revenue: float
    top10_monthly_revenue: float
    avg_price: float
    avg_rating: float
    total_products_analyzed: int
    market_insights: str
    data_quality: str                  # "good" | "partial" | "poor"
    category: str
    category_url: str
    scraped_at: str


class EstimateResponse(BaseModel):
    products: list[ProductEstimate]
    market_summary: MarketSummary
