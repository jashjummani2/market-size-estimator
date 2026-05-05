# 📦 Amazon Market Size Estimator

> Paste any Amazon Best Sellers page URL and get AI-powered monthly revenue estimates for the entire category and its top 10 products — with live agent progress streaming in the UI.

---

## What it does

Drop in a URL like `https://www.amazon.com/Best-Sellers-Electronics/zgbs/electronics/` and within ~60 seconds you get:

- **Total estimated monthly revenue** for the whole Best Sellers category
- **Per-product breakdown** — price, estimated monthly sales, revenue, and a confidence score
- **AI analyst notes** explaining the reasoning behind each estimate
- **Market insights** — category dynamics, seasonality risks, and data quality flags

---

## How it works

The app runs a three-node **LangGraph agent pipeline**:

| Step | What happens |
|------|-------------|
| 🕷️ **Scrape** | Playwright launches a headless Chromium browser, loads the Best Sellers page, and extracts up to 30 products with rank, price, rating, and review count |
| 🔍 **Research** | A ReAct agent runs 3–5 targeted Tavily web searches (e.g. *"Amazon electronics BSR-to-sales benchmark 2025"*) to find real market-size data from industry reports |
| 🤖 **Analyze** | Azure OpenAI **gpt-5.2** reads the scraped data and research context, validates prices, adjusts BSR formula estimates, assigns confidence levels, and returns a fully structured JSON report |

Progress from every step — each Playwright launch, each web search query, each LLM call — streams live into a terminal-style log in the Streamlit UI before the charts appear.

---

## Tech stack

| Layer | Technology |
|-------|-----------|
| UI | Streamlit + Plotly |
| API | FastAPI (SSE streaming) |
| Agent | LangGraph |
| LLM | Azure OpenAI gpt-5.2 |
| Scraping | Playwright (headless Chromium) |
| Web search | Tavily (DuckDuckGo fallback) |
| Deployment | Docker Compose + GitHub Actions → GHCR |

---

## Quickstart

```bash
git clone https://github.com/<your-username>/market-size-estimator
cd market-size-estimator

cp .env.example .env
# Fill in AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY,
# AZURE_OPENAI_DEPLOYMENT, and TAVILY_API_KEY

./start.sh
```

| Service | URL |
|---------|-----|
| Streamlit UI | http://localhost:8501 |
| FastAPI | http://localhost:8000 |
| Swagger docs | http://localhost:8000/docs |

To stop: `./stop.sh`

---

## Docker

```bash
docker compose up --build
```

---

## Project structure

```
├── backend/
│   ├── app/
│   │   ├── agent/          # LangGraph nodes, tools, graph, state
│   │   ├── scraper.py      # Playwright + BeautifulSoup
│   │   ├── estimator.py    # BSR → sales power-law formula
│   │   └── main.py         # FastAPI routes + SSE stream
│   └── Dockerfile
├── frontend/
│   ├── app.py              # Streamlit UI with live log
│   └── Dockerfile
├── .github/workflows/      # CI/CD — lint → build → deploy
├── docker-compose.yml
├── start.sh / stop.sh
└── .env.example
```

---

## Accuracy note

Revenue estimates use a BSR power-law model calibrated with category multipliers, refined by real web-research context. Typical accuracy is **±30–40%** — comparable to Jungle Scout's free tier. Not affiliated with Amazon.
