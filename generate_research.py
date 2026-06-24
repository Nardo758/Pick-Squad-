"""On-demand stock research generator for PickFeed.

Generates a research report with interactive PNG charts for any ticker,
then loads it into the database and saves files to research/{ticker}/.
Charts are saved to charts/{ticker}/ as PNG files.
"""
import asyncio
import json
import logging
import pathlib
from datetime import datetime

import httpx
from pickfeed.config import get_settings
from pickfeed.db import get_pool

logger = logging.getLogger(__name__)
RESEARCH_ROOT = pathlib.Path(__file__).resolve().parent / "research"
CHARTS_ROOT = pathlib.Path(__file__).resolve().parent / "charts"


def _setup_matplotlib():
    """Ensure matplotlib uses headless Agg backend."""
    import matplotlib
    matplotlib.use("Agg")


def _generate_charts(ticker: str, research: dict) -> dict:
    """Generate 5 PNG charts and return filename dict."""
    _setup_matplotlib()
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    import numpy as np

    chart_dir = CHARTS_ROOT / ticker.upper()
    chart_dir.mkdir(parents=True, exist_ok=True)

    filenames = {}

    # --- 1. Value vs Price (horizontal bar: scenarios + current price) ---
    fig, ax = plt.subplots(figsize=(6, 2.5))
    ax.set_facecolor("#0f0f0f")
    fig.patch.set_facecolor("#0f0f0f")

    bear = float(research.get("scenario_bear", 0) or 0)
    base = float(research.get("scenario_base", 0) or 0)
    bull = float(research.get("scenario_bull", 0) or 0)
    fv_low = float(research.get("fair_value_low", 0) or 0)
    fv_high = float(research.get("fair_value_high", 0) or 0)
    price = float(research.get("current_price", 0) or 0) or fv_low

    scenarios = ["Bear", "Base", "Bull", "FV Low", "FV High", "Current"]
    values = [bear, base, bull, fv_low, fv_high, price]
    colors = ["#ef4444", "#f59e0b", "#22c55e", "#3b82f6", "#3b82f6", "#ffffff"]

    y_pos = np.arange(len(scenarios))
    bars = ax.barh(y_pos, values, color=colors, height=0.6, edgecolor="none")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(scenarios, color="#e5e5e5", fontsize=9)
    ax.tick_params(axis="x", colors="#a3a3a3", labelsize=8)
    ax.set_xlabel("Price (USD)", color="#a3a3a3", fontsize=8)
    ax.set_title(f"{ticker} — Value vs Price", color="#e5e5e5", fontsize=11, pad=10)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_color("#333")
    ax.spines["left"].set_color("#333")
    ax.set_xlim(0, max(values) * 1.2 if max(values) > 0 else 10)

    # Add value labels
    for bar, val in zip(bars, values):
        ax.text(val + max(values)*0.02, bar.get_y() + bar.get_height()/2,
                f"${val:.1f}", va="center", color="#e5e5e5", fontsize=8)

    plt.tight_layout()
    fpath = chart_dir / "value_vs_price.png"
    fig.savefig(fpath, dpi=120, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    filenames["chart_value_vs_price"] = "value_vs_price.png"

    # --- 2. Multiple Radar (spider chart) ---
    fig, ax = plt.subplots(figsize=(4, 4), subplot_kw=dict(polar=True))
    fig.patch.set_facecolor("#0f0f0f")
    ax.set_facecolor("#0f0f0f")

    # Parse percentage values into normalized 0-100 scale
    def parse_pct(s):
        if not s:
            return 0
        s = str(s).strip()
        multiplier = 1
        if s.endswith('B'):
            multiplier = 1000
            s = s[:-1]
        elif s.endswith('T'):
            multiplier = 1000000
            s = s[:-1]
        elif s.endswith('M'):
            s = s[:-1]
        s = s.replace('%', '').replace(',', '').replace('$', '').strip()
        try:
            return float(s) * multiplier
        except ValueError:
            return 0

    # Normalized metrics (0-100 scale)
    gm = min(abs(parse_pct(research.get("gross_margin", "0"))), 100)
    nm = min(abs(parse_pct(research.get("net_margin", "0"))), 100)
    mos = max(-100, min(float(research.get("margin_of_safety", 0) or 0), 100))
    # Convert cash/debt to a leverage ratio (0-100)
    cash = parse_pct(research.get("cash", "0"))
    debt = parse_pct(research.get("debt", "0"))
    leverage = min(100, max(0, (debt / (cash + 1)) * 10)) if cash > 0 else 50

    categories = ["Gross\nMargin", "Net\nMargin", "MoS", "Leverage\nScore"]
    values_r = [gm, nm, mos, 100-leverage]  # 100-leverage = financial health

    N = len(categories)
    angles = [n / float(N) * 2 * np.pi for n in range(N)]
    values_r += values_r[:1]
    angles += angles[:1]

    ax.plot(angles, values_r, color="#3b82f6", linewidth=2, linestyle="solid")
    ax.fill(angles, values_r, color="#3b82f6", alpha=0.25)
    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(categories, color="#e5e5e5", fontsize=8)
    ax.set_ylim(0, 100)
    ax.set_yticks([25, 50, 75])
    ax.set_yticklabels(["25", "50", "75"], color="#a3a3a3", fontsize=7)
    ax.set_title(f"{ticker} — Metrics Radar", color="#e5e5e5", fontsize=10, pad=15)

    plt.tight_layout()
    fpath = chart_dir / "multiple_radar.png"
    fig.savefig(fpath, dpi=120, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    filenames["chart_multiple_radar"] = "multiple_radar.png"

    # --- 3. Health Heatmap (bar chart of key health indicators) ---
    fig, ax = plt.subplots(figsize=(5, 2.5))
    ax.set_facecolor("#0f0f0f")
    fig.patch.set_facecolor("#0f0f0f")

    health_labels = ["Gross Margin", "Net Margin", "MoS", "Analyst Score"]
    # Convert analyst rating to score
    rating_map = {"Strong Buy": 95, "Buy": 80, "Hold": 50, "Sell": 20, "Strong Sell": 5}
    analyst_score = rating_map.get(research.get("analyst_rating", ""), 50)

    health_values = [
        min(100, gm),
        min(100, nm),
        max(0, mos + 50) if mos < 0 else min(100, mos + 50),  # Normalize -50..50 to 0..100
        analyst_score,
    ]
    health_colors = []
    for v in health_values:
        if v >= 70:
            health_colors.append("#22c55e")
        elif v >= 40:
            health_colors.append("#f59e0b")
        else:
            health_colors.append("#ef4444")

    y_pos = np.arange(len(health_labels))
    bars = ax.barh(y_pos, health_values, color=health_colors, height=0.5, edgecolor="none")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(health_labels, color="#e5e5e5", fontsize=9)
    ax.tick_params(axis="x", colors="#a3a3a3", labelsize=8)
    ax.set_xlim(0, 100)
    ax.set_title(f"{ticker} — Health Score", color="#e5e5e5", fontsize=11, pad=10)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_color("#333")
    ax.spines["left"].set_color("#333")

    for bar, val in zip(bars, health_values):
        ax.text(val + 2, bar.get_y() + bar.get_height()/2,
                f"{val:.0f}", va="center", color="#e5e5e5", fontsize=8)

    plt.tight_layout()
    fpath = chart_dir / "health_heatmap.png"
    fig.savefig(fpath, dpi=120, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    filenames["chart_health_heatmap"] = "health_heatmap.png"

    # --- 4. Scenarios (vertical bar) ---
    fig, ax = plt.subplots(figsize=(4, 2.5))
    ax.set_facecolor("#0f0f0f")
    fig.patch.set_facecolor("#0f0f0f")

    scenarios = ["Bear", "Base", "Bull"]
    values = [bear, base, bull]
    colors = ["#ef4444", "#f59e0b", "#22c55e"]

    x_pos = np.arange(len(scenarios))
    bars = ax.bar(x_pos, values, color=colors, width=0.5, edgecolor="none")
    ax.set_xticks(x_pos)
    ax.set_xticklabels(scenarios, color="#e5e5e5", fontsize=9)
    ax.tick_params(axis="y", colors="#a3a3a3", labelsize=8)
    ax.set_ylabel("Price (USD)", color="#a3a3a3", fontsize=8)
    ax.set_title(f"{ticker} — Scenario Targets", color="#e5e5e5", fontsize=11, pad=10)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["bottom"].set_color("#333")
    ax.spines["left"].set_color("#333")
    ax.set_ylim(0, max(values) * 1.2 if max(values) > 0 else 10)

    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width()/2, val + max(values)*0.02,
                f"${val:.1f}", ha="center", color="#e5e5e5", fontsize=9)

    plt.tight_layout()
    fpath = chart_dir / "scenarios.png"
    fig.savefig(fpath, dpi=120, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    filenames["chart_scenarios"] = "scenarios.png"

    # --- 5. MoS Gauge (semi-circle gauge) ---
    fig, ax = plt.subplots(figsize=(4, 2.2))
    ax.set_facecolor("#0f0f0f")
    fig.patch.set_facecolor("#0f0f0f")

    mos = float(research.get("margin_of_safety", 0) or 0)

    # Gauge background
    theta = np.linspace(0, np.pi, 100)
    r = 1.0
    ax.fill_between(np.cos(theta), np.sin(theta), 0, color="#1a1a1a", alpha=1.0)

    # Color zones: red (0-30%), yellow (30-70%), green (70-100%)
    zones = [
        (0, np.pi * 0.3, "#ef4444"),
        (np.pi * 0.3, np.pi * 0.7, "#f59e0b"),
        (np.pi * 0.7, np.pi, "#22c55e"),
    ]
    for start, end, color in zones:
        t = np.linspace(start, end, 50)
        ax.fill_between(np.cos(t), np.sin(t), 0.15, color=color, alpha=0.3)

    # Needle position
    mos_norm = max(-50, min(50, mos))  # -50 to 50 maps to 0 to pi
    needle_angle = np.pi - ((mos_norm + 50) / 100) * np.pi

    ax.annotate("", xy=(0.85*np.cos(needle_angle), 0.85*np.sin(needle_angle)),
                xytext=(0, 0),
                arrowprops=dict(arrowstyle="->", color="#e5e5e5", lw=2.5))

    ax.text(0, -0.15, f"{mos:.1f}%", ha="center", va="center",
            color="#e5e5e5", fontsize=18, fontweight="bold")
    ax.text(0, -0.45, "Margin of Safety", ha="center", va="center",
            color="#a3a3a3", fontsize=9)

    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(-0.6, 1.2)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(f"{ticker} — MoS Gauge", color="#e5e5e5", fontsize=10, pad=5)

    plt.tight_layout()
    fpath = chart_dir / "mos_gauge.png"
    fig.savefig(fpath, dpi=120, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    filenames["chart_mos_gauge"] = "mos_gauge.png"

    return filenames


async def generate_research(ticker: str) -> bool:
    """Generate research for a ticker and load into DB. Returns True on success."""
    ticker = ticker.upper()
    settings = get_settings()

    # Step 1: Fetch basic stock data
    stock_data = await _fetch_stock_data(ticker)
    if not stock_data:
        logger.warning("Could not fetch data for %s", ticker)
        return False

    # Step 2: Generate research using xAI
    research = await _generate_with_xai(ticker, stock_data, settings)
    if not research:
        return False

    # Step 3: Generate charts (synchronous, run in thread pool)
    loop = asyncio.get_running_loop()
    chart_filenames = await loop.run_in_executor(None, _generate_charts, ticker, research)
    research.update(chart_filenames)

    # Step 4: Save markdown report
    _save_research_files(ticker, research)

    # Step 5: Load into database
    await _load_into_db(ticker, research)

    logger.info("Research + charts generated for %s", ticker)
    return True


async def _fetch_stock_data(ticker: str) -> dict:
    """Fetch basic stock data. Yahoo Finance may be rate-limited, so return minimal data."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            }
            resp = await client.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                headers=headers,
            )
            if resp.status_code == 200:
                data = resp.json()
                chart = data.get("chart", {}).get("result", [{}])[0]
                meta = chart.get("meta", {})
                return {
                    "price": meta.get("regularMarketPrice"),
                    "symbol": meta.get("symbol", ticker),
                }
    except Exception:
        pass

    return {"price": None, "symbol": ticker}


async def _generate_with_xai(ticker: str, stock_data: dict, settings) -> dict:
    """Use xAI to generate a research summary."""
    client = httpx.AsyncClient(
        headers={
            "Authorization": f"Bearer {settings.xai_api_key}",
            "Content-Type": "application/json",
        },
        timeout=60.0,
    )

    prompt = f"""You are a financial analyst. Today is {datetime.now().strftime('%Y-%m-%d')}.
Provide a concise research summary for {ticker}.

Current price: ${stock_data.get('price', 'N/A')}

Reply with ONLY a JSON object:
{{
  "verdict": "AVOID|HOLD|ACCUMULATE|SPECULATIVE",
  "current_price": 0.0,
  "fair_value_low": 0.0,
  "fair_value_high": 0.0,
  "margin_of_safety": 0.0,
  "market_cap": "",
  "revenue_ttm": "",
  "gross_margin": "",
  "net_margin": "",
  "cash": "",
  "debt": "",
  "short_interest": "",
  "analyst_rating": "",
  "scenario_bear": 0.0,
  "scenario_base": 0.0,
  "scenario_bull": 0.0,
  "scenario_prob_weighted": 0.0,
  "rationale": "one paragraph summary"
}}

Use realistic estimates based on public knowledge."""

    payload = {
        "model": "grok-4.20-0309-non-reasoning",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 512,
        "temperature": 0.1,
    }

    try:
        resp = await client.post("https://api.x.ai/v1/chat/completions", json=payload)
        resp.raise_for_status()
        data = resp.json()
        raw = data["choices"][0]["message"]["content"].strip()

        if raw.startswith("```"):
            raw = raw.strip("`").lstrip("json").strip()

        return json.loads(raw)
    except Exception as e:
        logger.warning("xAI research generation failed for %s: %s", ticker, e)
        return None
    finally:
        await client.aclose()


def _save_research_files(ticker: str, research: dict):
    """Save research markdown files to research/{ticker}/."""
    dir_path = RESEARCH_ROOT / ticker
    dir_path.mkdir(parents=True, exist_ok=True)

    report = f"""# {ticker} — Stock Research Report

**Generated**: {datetime.now().isoformat()}
**Verdict**: {research.get('verdict', 'N/A')}
**Fair Value**: ${research.get('fair_value_low', 'N/A')} – ${research.get('fair_value_high', 'N/A')}
**Margin of Safety**: {research.get('margin_of_safety', 'N/A')}%

## Rationale

{research.get('rationale', 'No rationale provided.')}

## Key Metrics

| Metric | Value |
|--------|-------|
| Market Cap | {research.get('market_cap', 'N/A')} |
| Revenue (TTM) | {research.get('revenue_ttm', 'N/A')} |
| Gross Margin | {research.get('gross_margin', 'N/A')} |
| Net Margin | {research.get('net_margin', 'N/A')} |
| Cash | {research.get('cash', 'N/A')} |
| Debt | {research.get('debt', 'N/A')} |
| Short Interest | {research.get('short_interest', 'N/A')} |
| Analyst Rating | {research.get('analyst_rating', 'N/A')} |

## Scenarios

| Scenario | Target |
|----------|--------|
| Bear | ${research.get('scenario_bear', 'N/A')} |
| Base | ${research.get('scenario_base', 'N/A')} |
| Bull | ${research.get('scenario_bull', 'N/A')} |
| Weighted FV | ${research.get('scenario_prob_weighted', 'N/A')} |
"""

    (dir_path / "08_report.md").write_text(report, encoding="utf-8")


async def _load_into_db(ticker: str, research: dict):
    """Load research into the database."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO research_reports (
                ticker, current_price, fair_value_low, fair_value_high, margin_of_safety,
                verdict, market_cap, revenue_ttm, gross_margin, net_margin,
                cash, debt, short_interest, analyst_rating,
                scenario_prob_weighted, scenario_bear, scenario_base, scenario_bull,
                chart_value_vs_price, chart_multiple_radar, chart_health_heatmap,
                chart_scenarios, chart_mos_gauge
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21, $22, $23)
            ON CONFLICT (ticker) DO UPDATE SET
                current_price = EXCLUDED.current_price,
                fair_value_low = EXCLUDED.fair_value_low,
                fair_value_high = EXCLUDED.fair_value_high,
                margin_of_safety = EXCLUDED.margin_of_safety,
                verdict = EXCLUDED.verdict,
                market_cap = EXCLUDED.market_cap,
                revenue_ttm = EXCLUDED.revenue_ttm,
                gross_margin = EXCLUDED.gross_margin,
                net_margin = EXCLUDED.net_margin,
                cash = EXCLUDED.cash,
                debt = EXCLUDED.debt,
                short_interest = EXCLUDED.short_interest,
                analyst_rating = EXCLUDED.analyst_rating,
                scenario_prob_weighted = EXCLUDED.scenario_prob_weighted,
                scenario_bear = EXCLUDED.scenario_bear,
                scenario_base = EXCLUDED.scenario_base,
                scenario_bull = EXCLUDED.scenario_bull,
                chart_value_vs_price = EXCLUDED.chart_value_vs_price,
                chart_multiple_radar = EXCLUDED.chart_multiple_radar,
                chart_health_heatmap = EXCLUDED.chart_health_heatmap,
                chart_scenarios = EXCLUDED.chart_scenarios,
                chart_mos_gauge = EXCLUDED.chart_mos_gauge,
                generated_at = NOW()
            """,
            ticker,
            research.get("current_price", 0),
            research.get("fair_value_low", 0),
            research.get("fair_value_high", 0),
            research.get("margin_of_safety", 0),
            research.get("verdict", ""),
            research.get("market_cap", ""),
            research.get("revenue_ttm", ""),
            research.get("gross_margin", ""),
            research.get("net_margin", ""),
            research.get("cash", ""),
            research.get("debt", ""),
            research.get("short_interest", ""),
            research.get("analyst_rating", ""),
            research.get("scenario_prob_weighted", 0),
            research.get("scenario_bear", 0),
            research.get("scenario_base", 0),
            research.get("scenario_bull", 0),
            research.get("chart_value_vs_price", ""),
            research.get("chart_multiple_radar", ""),
            research.get("chart_health_heatmap", ""),
            research.get("chart_scenarios", ""),
            research.get("chart_mos_gauge", ""),
        )


if __name__ == "__main__":
    import sys
    ticker = sys.argv[1] if len(sys.argv) > 1 else "NVDA"
    asyncio.run(generate_research(ticker))
