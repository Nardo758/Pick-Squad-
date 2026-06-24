"""Research orchestrator — reads existing swarm research or triggers new research.

This module bridges the WhatsApp bot to the Swarm Stock Research pipeline.
It looks for pre-generated research files under `research/{ticker}/`, parses them,
and returns structured data the formatter can turn into WhatsApp messages.

Future: integrate with Kimi runtime to trigger fresh research on demand.
"""
import logging
import pathlib
from typing import Optional

logger = logging.getLogger(__name__)

# Research directory is relative to project root
RESEARCH_ROOT = pathlib.Path(__file__).resolve().parents[1] / "research"


class ResearchResult:
    """Structured container for a research report."""

    def __init__(self, ticker: str) -> None:
        self.ticker = ticker.upper()
        self.dir = RESEARCH_ROOT / self.ticker
        self.exists = self.dir.exists()

        # Lazy-loaded fields
        self._routing: Optional[dict] = None
        self._fundamentals: Optional[dict] = None
        self._valuation: Optional[dict] = None
        self._scenarios: Optional[dict] = None
        self._insights: Optional[dict] = None
        self._peers: Optional[dict] = None

    # ── file helpers ───────────────────────────────────────────────

    def _read(self, name: str) -> str:
        path = self.dir / name
        if path.exists():
            return path.read_text(encoding="utf-8")
        return ""

    def _chart_path(self, name: str) -> Optional[pathlib.Path]:
        path = self.dir / name
        return path if path.exists() else None

    # ── routing / meta ─────────────────────────────────────────────

    def routing(self) -> dict:
        if self._routing is None:
            text = self._read("00_routing.md")
            self._routing = _parse_routing(text)
        return self._routing

    # ── fundamentals ────────────────────────────────────────────────

    def fundamentals(self) -> dict:
        if self._fundamentals is None:
            text = self._read("01b_fundamentals.md")
            self._fundamentals = _parse_fundamentals(text)
        return self._fundamentals

    # ── valuation ──────────────────────────────────────────────────

    def valuation(self) -> dict:
        if self._valuation is None:
            text = self._read("02_valuation.md")
            self._valuation = _parse_valuation(text)
        return self._valuation

    # ── scenarios ──────────────────────────────────────────────────

    def scenarios(self) -> dict:
        if self._scenarios is None:
            text = self._read("03_dim11_scenarios.md")
            self._scenarios = _parse_scenarios(text)
        return self._scenarios

    # ── insights ───────────────────────────────────────────────────

    def insights(self) -> dict:
        if self._insights is None:
            text = self._read("07_insights.md")
            self._insights = _parse_insights(text)
        return self._insights

    # ── peers ──────────────────────────────────────────────────────

    def peers(self) -> dict:
        if self._peers is None:
            text = self._read("01d_peers.md")
            self._peers = _parse_peers(text)
        return self._peers

    # ── chart access ───────────────────────────────────────────────

    def chart_value_vs_price(self) -> Optional[pathlib.Path]:
        return self._chart_path("chart_01_value_vs_price.png")

    def chart_multiple_radar(self) -> Optional[pathlib.Path]:
        return self._chart_path("chart_02_multiple_radar.png")

    def chart_health_heatmap(self) -> Optional[pathlib.Path]:
        return self._chart_path("chart_03_health_heatmap.png")

    def chart_scenarios(self) -> Optional[pathlib.Path]:
        return self._chart_path("chart_04_scenarios.png")

    def chart_mos_gauge(self) -> Optional[pathlib.Path]:
        return self._chart_path("chart_05_mos_gauge.png")

    def all_charts(self) -> dict[str, Optional[pathlib.Path]]:
        return {
            "value_vs_price": self.chart_value_vs_price(),
            "multiple_radar": self.chart_multiple_radar(),
            "health_heatmap": self.chart_health_heatmap(),
            "scenarios": self.chart_scenarios(),
            "mos_gauge": self.chart_mos_gauge(),
        }

    # ── summary card ───────────────────────────────────────────────

    def summary_card(self) -> dict:
        """One-shot dict with everything the WhatsApp formatter needs."""
        v = self.valuation()
        f = self.fundamentals()
        s = self.scenarios()
        r = self.routing()

        return {
            "ticker": self.ticker,
            "exists": self.exists,
            "current_price": v.get("current_price"),
            "fair_value_low": v.get("consensus_low"),
            "fair_value_high": v.get("consensus_high"),
            "margin_of_safety": v.get("margin_of_safety"),
            "verdict": v.get("verdict"),
            "verdict_value": v.get("verdict_value"),
            "verdict_growth": v.get("verdict_growth"),
            "verdict_speculative": v.get("verdict_speculative"),
            "verdict_longterm": v.get("verdict_longterm"),
            "market_cap": r.get("market_cap"),
            "revenue_ttm": f.get("revenue_ttm"),
            "gross_margin": f.get("gross_margin"),
            "net_margin": f.get("net_margin"),
            "cash": f.get("cash"),
            "debt": f.get("debt"),
            "short_interest": f.get("short_interest"),
            "analyst_rating": f.get("analyst_rating"),
            "scenario_prob_weighted": s.get("prob_weighted"),
            "scenario_bear": s.get("bear_target"),
            "scenario_base": s.get("base_target"),
            "scenario_bull": s.get("bull_target"),
            "charts": self.all_charts(),
        }


# ── Simple parsers (line-based) ─────────────────────────────────────


def _parse_routing(text: str) -> dict:
    """Extract key snapshot fields from 00_routing.md."""
    lines = text.splitlines()
    data = {"market_cap": None, "sector": None, "industry": None}
    for line in lines:
        if line.startswith("**Market Cap**:"):
            data["market_cap"] = line.split(":", 1)[1].strip()
        elif line.startswith("**Sector**:"):
            data["sector"] = line.split(":", 1)[1].strip()
        elif line.startswith("**Industry**:"):
            data["industry"] = line.split(":", 1)[1].strip()
    return data


def _parse_fundamentals(text: str) -> dict:
    """Extract key metrics from 01b_fundamentals.md."""
    lines = text.splitlines()
    data = {
        "revenue_ttm": None,
        "gross_margin": None,
        "net_margin": None,
        "cash": None,
        "debt": None,
        "short_interest": None,
        "analyst_rating": None,
    }
    for line in lines:
        line = line.strip()
        if "Revenue (TTM)" in line and "$" in line:
            data["revenue_ttm"] = _extract_dollar(line)
        elif "Gross Margin" in line and "%" in line:
            data["gross_margin"] = _extract_pct(line)
        elif "Net Margin" in line and "%" in line:
            data["net_margin"] = _extract_pct(line)
        elif "Cash & Equivalents" in line and "|" in line:
            data["cash"] = _extract_table_value(line)
        elif "Total Debt" in line and "|" in line and "Debt/Equity" not in line:
            data["debt"] = _extract_table_value(line)
        elif "Short Interest" in line and "%" in line:
            data["short_interest"] = _extract_pct(line)
        elif "Analyst consensus" in line or "consensus rating" in line.lower():
            data["analyst_rating"] = line.split("—")[-1].strip() if "—" in line else line
    return data


def _parse_valuation(text: str) -> dict:
    """Extract fair value and verdict from 02_valuation.md."""
    lines = text.splitlines()
    data = {
        "current_price": None,
        "consensus_low": None,
        "consensus_high": None,
        "margin_of_safety": None,
        "verdict": None,
        "verdict_value": None,
        "verdict_growth": None,
        "verdict_speculative": None,
        "verdict_longterm": None,
    }
    for line in lines:
        line = line.strip()
        if line.startswith("**Current Price**:"):
            data["current_price"] = _extract_number(line)
        elif "**Consensus Fair Value**" in line:
            parts = line.split("$", 1)[1].split("–")
            data["consensus_low"] = _extract_number(parts[0])
            data["consensus_high"] = _extract_number(parts[1]) if len(parts) > 1 else data["consensus_low"]
        elif "MoS at current price" in line or "Margin of Safety" in line and "%" in line:
            data["margin_of_safety"] = _extract_pct(line)
        elif line.startswith("**Primary Valuation Driver**"):
            data["verdict"] = line.split(":", 1)[1].strip() if ":" in line else None
        # Multi-verdict parsing
        elif "Value Investor" in line and "**" in line:
            data["verdict_value"] = _extract_verdict_from_line(line)
        elif "Growth Investor" in line and "**" in line:
            data["verdict_growth"] = _extract_verdict_from_line(line)
        elif "Speculative" in line and "**" in line and "Momentum" in line:
            data["verdict_speculative"] = _extract_verdict_from_line(line)
        elif "Long-Term" in line and "**" in line:
            data["verdict_longterm"] = _extract_verdict_from_line(line)
    return data


def _extract_verdict_from_line(text: str) -> Optional[str]:
    """Extract a verdict like AVOID, SPECULATIVE, ACCUMULATE from a line."""
    import re
    m = re.search(r"\*\*([A-Z][A-Z\s/]+)\*\*", text)
    if m:
        return m.group(1).strip().split("/")[0].strip()
    # fallback: look for all-caps word after emoji
    m = re.search(r"[🔴🟡🟢⚪]\s*\*?([A-Z][A-Z\s]+)\*?", text)
    return m.group(1).strip() if m else None


def _parse_scenarios(text: str) -> dict:
    """Extract scenario targets from 03_dim11_scenarios.md."""
    lines = text.splitlines()
    data = {
        "bear_target": None,
        "base_target": None,
        "bull_target": None,
        "prob_weighted": None,
    }
    for line in lines:
        line = line.strip()
        if "Bear Target" in line or "**Bear Target**" in line:
            data["bear_target"] = _extract_dollar(line)
        elif "Base Target" in line or "**Base Target**" in line:
            data["base_target"] = _extract_dollar(line)
        elif "Bull Target" in line or "**Bull Target**" in line:
            data["bull_target"] = _extract_dollar(line)
        elif "Probability-Weighted" in line and "$" in line:
            data["prob_weighted"] = _extract_dollar(line)
    return data


def _parse_insights(text: str) -> dict:
    """Extract key insights from 07_insights.md."""
    lines = text.splitlines()
    insights = []
    current = None
    for line in lines:
        line = line.strip()
        if line.startswith("## Insight"):
            current = {"title": line.lstrip("#").strip(), "body": ""}
        elif current is not None and line and not line.startswith("---"):
            current["body"] += line + " "
        elif current is not None and line.startswith("---"):
            insights.append(current)
            current = None
    if current:
        insights.append(current)
    return {"insights": insights[:3]}  # top 3 for WhatsApp


def _parse_peers(text: str) -> dict:
    """Extract peer comparison from 01d_peers.md."""
    return {"raw": text[:2000]}  # stub — peers are rarely shown in WhatsApp UI


# ── tiny helpers ─────────────────────────────────────────────────────


def _extract_number(text: str) -> Optional[float]:
    import re
    m = re.search(r"[-]?\d+\.\d+|\d+", text.replace(",", ""))
    return float(m.group()) if m else None


def _extract_dollar(text: str) -> Optional[float]:
    import re
    m = re.search(r"\$([0-9,]+\.?\d*)", text.replace(",", ""))
    return float(m.group(1)) if m else None


def _extract_pct(text: str) -> Optional[float]:
    import re
    m = re.search(r"([-]?\d+\.?\d*)%", text)
    return float(m.group(1)) if m else None


def _extract_table_value(text: str) -> Optional[str]:
    """Grab last cell from a markdown table row."""
    parts = text.split("|")
    return parts[-1].strip() if parts else None
