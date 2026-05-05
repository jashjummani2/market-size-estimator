import json
import os

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

st.set_page_config(
    page_title="Amazon Market Size Estimator",
    page_icon="📦",
    layout="wide",
)

st.markdown(
    """
    <style>
    /* ── metric cards ── */
    .metric-card {
        background: linear-gradient(135deg,#1a1a2e 0%,#16213e 100%);
        border:1px solid #0f3460; border-radius:12px;
        padding:20px; text-align:center; color:white;
    }
    .metric-value{font-size:2rem;font-weight:700;color:#e94560;}
    .metric-label{font-size:.85rem;color:#a0aec0;margin-top:4px;}

    /* ── live log terminal ── */
    .log-terminal {
        background:#0d1117; border:1px solid #30363d; border-radius:8px;
        padding:14px 16px; font-family:'JetBrains Mono',monospace;
        font-size:.82rem; line-height:1.65; color:#c9d1d9;
        max-height:340px; overflow-y:auto;
        white-space:pre-wrap; word-break:break-all;
    }
    .log-terminal .ts{color:#484f58;}

    /* ── insight box ── */
    .insight-box {
        background:#1a202c; border-left:4px solid #e94560;
        border-radius:8px; padding:16px 20px;
        color:#e2e8f0; font-size:.95rem; line-height:1.6;
    }
    .quality-good   {color:#48bb78;}
    .quality-partial{color:#ed8936;}
    .quality-poor   {color:#fc8181;}
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Header ────────────────────────────────────────────────────────────────────
st.title("📦 Amazon Market Size Estimator")
st.caption(
    "Powered by a **LangGraph agent** — Playwright scrapes Amazon, "
    "a ReAct agent searches the web for market context, "
    "then **Azure OpenAI gpt-5.2** synthesises accurate monthly revenue estimates."
)

# ── URL Input ─────────────────────────────────────────────────────────────────
with st.form("estimate_form"):
    url = st.text_input(
        "Amazon Best Sellers URL",
        placeholder="https://www.amazon.com/Best-Sellers-Electronics/zgbs/electronics/",
    )
    submitted = st.form_submit_button(
        "Estimate Market Size", type="primary", use_container_width=True
    )

with st.expander("Example URLs to try"):
    st.markdown(
        """
- Electronics: `https://www.amazon.com/Best-Sellers-Electronics/zgbs/electronics/`
- Kitchen:     `https://www.amazon.com/Best-Sellers-Kitchen-Dining/zgbs/kitchen/`
- Books:       `https://www.amazon.com/Best-Sellers-Books/zgbs/books/`
- Toys:        `https://www.amazon.com/Best-Sellers-Toys-Games/zgbs/toys-and-games/`
- Sports:      `https://www.amazon.com/Best-Sellers-Sports-Outdoors/zgbs/sporting-goods/`
        """
    )

# ── Streaming run ─────────────────────────────────────────────────────────────
if submitted and url:
    st.divider()
    st.subheader("⚙️ Agent Progress")

    # Terminal-style live log
    log_placeholder = st.empty()
    log_lines: list[str] = []

    def _render_log():
        body = "\n".join(log_lines[-60:])   # keep last 60 lines visible
        log_placeholder.markdown(
            f'<div class="log-terminal">{body}</div>',
            unsafe_allow_html=True,
        )

    _render_log()

    result_data: dict | None = None
    error_msg: str | None = None

    try:
        with requests.get(
            f"{BACKEND_URL}/api/estimate/stream",
            params={"url": url},
            stream=True,
            timeout=180,
        ) as resp:
            if resp.status_code != 200:
                try:
                    detail = resp.json().get("detail", resp.text)
                except Exception:
                    detail = resp.text
                st.error(f"Backend error {resp.status_code}: {detail}")
                st.stop()

            for raw in resp.iter_lines():
                if not raw:
                    continue
                line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                if not line.startswith("data: "):
                    continue

                try:
                    event = json.loads(line[6:])
                except json.JSONDecodeError:
                    continue

                etype = event.get("type")

                if etype == "log":
                    log_lines.append(event["msg"])
                    _render_log()

                elif etype == "result":
                    log_lines.append("✅  Done!")
                    _render_log()
                    result_data = event["data"]
                    break

                elif etype == "error":
                    error_msg = event.get("detail", "Unknown error")
                    break

    except requests.exceptions.ConnectionError:
        st.error("Cannot reach backend. Is the FastAPI server running on port 8000?")
        st.stop()
    except Exception as exc:
        st.error(f"Unexpected error: {exc}")
        st.stop()

    if error_msg:
        st.error(f"Agent error: {error_msg}")
        st.stop()

    if not result_data:
        st.error("No result received from the agent.")
        st.stop()

    # ── Results ───────────────────────────────────────────────────────────────
    summary  = result_data["market_summary"]
    products = result_data["products"]
    top10    = products[:10]

    st.divider()
    st.subheader("Market Summary")

    def metric_card(col, value, label):
        col.markdown(
            f'<div class="metric-card">'
            f'<div class="metric-value">{value}</div>'
            f'<div class="metric-label">{label}</div>'
            f"</div>",
            unsafe_allow_html=True,
        )

    c1, c2, c3, c4, c5 = st.columns(5)
    metric_card(c1, f"${summary['total_monthly_revenue']:,.0f}", "Total Monthly Revenue")
    metric_card(c2, f"${summary['top10_monthly_revenue']:,.0f}", "Top-10 Revenue")
    metric_card(c3, f"${summary['avg_price']:.2f}", "Avg Price")
    metric_card(c4, f"{summary['avg_rating']:.1f} ★", "Avg Rating")
    metric_card(c5, str(summary["total_products_analyzed"]), "Products Analyzed")

    quality = summary.get("data_quality", "partial")
    qcss    = {"good": "quality-good", "partial": "quality-partial", "poor": "quality-poor"}.get(quality, "quality-partial")
    cat     = summary.get("category", "unknown").title()
    st.markdown(
        f'Category: **{cat}** &nbsp;|&nbsp; Data quality: '
        f'<span class="{qcss}">**{quality.upper()}**</span>',
        unsafe_allow_html=True,
    )

    if summary.get("market_insights"):
        st.divider()
        st.subheader("AI Market Insights")
        st.markdown(
            f'<div class="insight-box">💡 {summary["market_insights"]}</div>',
            unsafe_allow_html=True,
        )

    # ── Charts ────────────────────────────────────────────────────────────────
    st.divider()
    df = pd.DataFrame(top10)
    df["short_title"] = df["title"].str[:48] + "…"

    col_l, col_r = st.columns(2)

    with col_l:
        st.subheader("Top-10 Estimated Monthly Revenue")
        fig_rev = px.bar(
            df, x="estimated_monthly_revenue", y="short_title", orientation="h",
            text=df["estimated_monthly_revenue"].apply(lambda v: f"${v:,.0f}"),
            color="estimated_monthly_revenue", color_continuous_scale="reds",
        )
        fig_rev.update_layout(
            yaxis=dict(autorange="reversed"), showlegend=False,
            coloraxis_showscale=False,
            xaxis_title="Est. Monthly Revenue ($)", yaxis_title="",
            margin=dict(l=0, r=10, t=10, b=10),
        )
        fig_rev.update_traces(textposition="outside")
        st.plotly_chart(fig_rev, use_container_width=True)

    with col_r:
        st.subheader("Price vs Revenue (bubble = reviews)")
        fig_s = px.scatter(
            df, x="price", y="estimated_monthly_revenue",
            size="review_count", color="rating",
            hover_name="title",
            hover_data={"estimated_monthly_sales": True, "rank": True, "confidence": True},
            color_continuous_scale="bluered",
            labels={"price": "Price ($)", "estimated_monthly_revenue": "Est. Monthly Revenue ($)", "rating": "Rating"},
        )
        fig_s.update_layout(margin=dict(l=0, r=10, t=10, b=10))
        st.plotly_chart(fig_s, use_container_width=True)

    conf_colors = {"high": "#48bb78", "medium": "#ed8936", "low": "#fc8181"}
    st.subheader("Estimated Monthly Sales by Rank")
    fig_sales = go.Figure(go.Bar(
        x=[str(p["rank"]) for p in top10],
        y=[p["estimated_monthly_sales"] for p in top10],
        marker_color=[conf_colors.get(p.get("confidence", "medium"), "#ed8936") for p in top10],
        text=[f"{p['estimated_monthly_sales']:,}" for p in top10],
        textposition="outside",
        customdata=[[p.get("confidence",""), p["title"][:40]] for p in top10],
        hovertemplate="<b>%{customdata[1]}</b><br>Sales: %{y:,}<br>Confidence: %{customdata[0]}<extra></extra>",
    ))
    fig_sales.update_layout(
        xaxis_title="BSR Rank", yaxis_title="Est. Monthly Sales (units)",
        margin=dict(l=0, r=10, t=10, b=10),
    )
    st.caption("Bar colour: 🟢 high confidence  🟠 medium  🔴 low")
    st.plotly_chart(fig_sales, use_container_width=True)

    # ── Table ─────────────────────────────────────────────────────────────────
    st.divider()
    st.subheader("Product Detail")

    icons = {"high": "🟢", "medium": "🟠", "low": "🔴"}
    rows = [
        {
            "Rank": p["rank"],
            "Title": p["title"],
            "Price ($)": f"${p['price']:.2f}",
            "Rating": f"{p['rating']:.1f} ★",
            "Reviews": f"{p['review_count']:,}",
            "Est. Sales/mo": f"{p['estimated_monthly_sales']:,}",
            "Est. Revenue/mo": f"${p['estimated_monthly_revenue']:,.0f}",
            "Confidence": f"{icons.get(p.get('confidence','medium'), '⚪')} {p.get('confidence','medium')}",
            "Analyst Note": p.get("analyst_note", ""),
        }
        for p in top10
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    csv = pd.DataFrame(top10).to_csv(index=False)
    st.download_button("⬇ Download CSV", csv, "market_estimate.csv", "text/csv")

    st.caption(
        f"Scraped {summary['scraped_at'][:10]}  •  "
        "LangGraph + Azure OpenAI gpt-5.2 + Playwright  •  Estimates ±30–40% accuracy."
    )

elif submitted and not url:
    st.warning("Please paste an Amazon Best Sellers URL.")
