"""
BSR (Best Seller Rank) to monthly sales estimation.

Formula based on empirical power-law relationship observed across Amazon categories.
Reference: Jungle Scout & similar tools use similar logarithmic decay models.

General approximation:  sales = base * bsr^(-exponent)
Category multipliers adjust for market size differences.
"""

CATEGORY_MULTIPLIERS = {
    "electronics":         2.5,
    "books":               4.0,
    "toys":                1.8,
    "home":                1.5,
    "kitchen":             1.6,
    "clothing":            1.2,
    "sports":              1.3,
    "beauty":              1.7,
    "health":              1.6,
    "tools":               1.1,
    "automotive":          1.0,
    "office":              1.2,
    "garden":              1.1,
    "grocery":             2.0,
    "pet":                 1.5,
    "baby":                1.4,
    "default":             1.0,
}

# Base monthly sales for BSR = 1 in a "default" category
BASE_SALES_BSR1 = 3_500
EXPONENT = 0.80  # decay rate — higher = steeper drop-off


def detect_category(url: str) -> str:
    url_lower = url.lower()
    for cat in CATEGORY_MULTIPLIERS:
        if cat in url_lower:
            return cat
    return "default"


def bsr_to_monthly_sales(bsr: int, category: str = "default") -> int:
    if bsr <= 0:
        return 0
    multiplier = CATEGORY_MULTIPLIERS.get(category, 1.0)
    sales = BASE_SALES_BSR1 * multiplier * (bsr ** -EXPONENT)
    return max(1, int(round(sales)))
