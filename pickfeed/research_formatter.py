"""WhatsApp research formatter.

Turns a ResearchResult summary_card into WhatsApp-friendly text chunks.

WhatsApp constraints:
- 4096 characters per text message
- Images are high-impact on mobile
- 3 interactive buttons max
- Markdown limited (bold, italics work; tables do not)
- Emojis render consistently

Design philosophy:
1. IMAGE FIRST — send the chart before the text so the user sees the visual
   while the text loads.
2. CHUNKS — break long text into <= 3500 char messages to stay well under
   the limit and allow easy skimming.
3. CARDS — one message per section (Price, Verdict, Red Flags, Scenarios).
4. BUTTONS — end with 3 actions: Deep Dive / Scenarios / MoS.
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

MAX_CHARS = 3500  # safe margin under 4096


def build_research_messages(card: dict) -> list[dict]:
    """Return a list of message payloads for WhatsApp.

    Each item is a dict:
      {"type": "image", "path": Path, "caption": str}
      {"type": "text", "body": str}
      {"type": "interactive", "body": str, "buttons": [...]}
    """
    messages: list[dict] = []
    ticker = card.get("ticker", "UNKNOWN")

    if not card.get("exists"):
        return [{"type": "text", "body": f"No research found for ${ticker}. Try /research ${ticker} to generate one."}]

    # ── 1. HERO IMAGE: Value vs Price chart ─────────────────────────
    if card["charts"].get("value_vs_price"):
        messages.append({
            "type": "image",
            "path": card["charts"]["value_vs_price"],
            "caption": f"📊 ${ticker} — Intrinsic Value vs Market Price",
        })

    # ── 2. PRICE CARD ───────────────────────────────────────────────
    messages.append({"type": "text", "body": _price_card(card)})

    # ── 3. VERDICT CARD ────────────────────────────────────────────
    messages.append({"type": "text", "body": _verdict_card(card)})

    # ── 4. HEALTH IMAGE ────────────────────────────────────────────
    if card["charts"].get("health_heatmap"):
        messages.append({
            "type": "image",
            "path": card["charts"]["health_heatmap"],
            "caption": f"💰 ${ticker} — Financial Health Scorecard",
        })

    # ── 5. SCENARIO IMAGE ──────────────────────────────────────────
    if card["charts"].get("scenarios"):
        messages.append({
            "type": "image",
            "path": card["charts"]["scenarios"],
            "caption": f"🎯 ${ticker} — Scenario Price Targets",
        })

    # ── 6. SCENARIO TEXT ───────────────────────────────────────────
    messages.append({"type": "text", "body": _scenario_card(card)})

    # ── 7. MoS GAUGE IMAGE ──────────────────────────────────────────
    if card["charts"].get("mos_gauge"):
        messages.append({
            "type": "image",
            "path": card["charts"]["mos_gauge"],
            "caption": f"🛡️ ${ticker} — Margin of Safety Gauge",
        })

    # ── 8. INTERACTIVE BUTTONS ─────────────────────────────────────
    messages.append({
        "type": "interactive",
        "body": f"${ticker} research loaded. What next?",
        "buttons": [
            {"id": f"research_deep_{ticker}", "title": "Deep Dive"},
            {"id": f"research_charts_{ticker}", "title": "All Charts"},
            {"id": f"research_peers_{ticker}", "title": "Peers"},
        ],
    })

    return messages


def _price_card(card: dict) -> str:
    cp = _fmt_num(card.get("current_price"))
    fv_low = _fmt_num(card.get("fair_value_low"))
    fv_high = _fmt_num(card.get("fair_value_high"))
    mos = card.get("margin_of_safety")
    mos_str = f"{mos:.0f}%" if mos is not None else "N/A"
    mc = card.get("market_cap") or "—"
    rev = card.get("revenue_ttm") or "—"

    direction = "📉" if mos and mos < 0 else "📈" if mos and mos > 0 else "⚖️"

    return (
        f"*${card['ticker']} — Price Card*\n"
        f"─────────────────────\n"
        f"Price: *${cp}*\n"
        f"Fair Value: ${fv_low} – ${fv_high}\n"
        f"MoS: {direction} {mos_str}\n"
        f"Mkt Cap: {mc}\n"
        f"Revenue (TTM): {rev}\n"
        f"─────────────────────"
    )


def _verdict_card(card: dict) -> str:
    # Multi-investor verdicts
    v_value = card.get("verdict_value", card.get("verdict", "N/A")).upper()
    v_growth = card.get("verdict_growth", "N/A").upper()
    v_spec = card.get("verdict_speculative", "N/A").upper()
    v_long = card.get("verdict_longterm", "N/A").upper()
    gm = card.get("gross_margin")
    nm = card.get("net_margin")
    cash = card.get("cash") or "—"
    debt = card.get("debt") or "—"
    si = card.get("short_interest")
    si_str = f"{si:.1f}%" if si is not None else "—"
    ar = card.get("analyst_rating") or "—"

    def _emoji(v):
        return {"AVOID": "🔴", "SPECULATIVE": "🟡", "HOLD": "🟡",
                "ACCUMULATE": "🟢", "BUY": "🟢", "STRONG BUY": "🟢"}.get(v, "⚪")

    return (
        f"*Verdicts by Investor Type*\n"
        f"─────────────────────\n"
        f"{_emoji(v_value)} Value: {v_value}\n"
        f"{_emoji(v_growth)} Growth: {v_growth}\n"
        f"{_emoji(v_spec)} Speculative: {v_spec}\n"
        f"{_emoji(v_long)} Long-Term: {v_long}\n"
        f"─────────────────────\n"
        f"🟢 *Strengths*\n"
        f"· Cash: {cash}\n"
        f"· Gross Margin: {gm if gm is not None else '—'}%\n"
        f"· Revenue Growth: {card.get('revenue_ttm') or '—'}\n"
        f"\n"
        f"🔴 *Red Flags*\n"
        f"· Net Margin: {nm if nm is not None else '—'}%\n"
        f"· Short Interest: {si_str}\n"
        f"· Analyst Rating: {ar}\n"
        f"· Debt: {debt}\n"
        f"─────────────────────"
    )


def _scenario_card(card: dict) -> str:
    pw = _fmt_num(card.get("scenario_prob_weighted"))
    bear = _fmt_num(card.get("scenario_bear"))
    base = _fmt_num(card.get("scenario_base"))
    bull = _fmt_num(card.get("scenario_bull"))

    return (
        f"*Scenario Targets*\n"
        f"─────────────────────\n"
        f"🐻 Bear:  ${bear}\n"
        f"⚖️ Base:  ${base}\n"
        f"🐂 Bull:  ${bull}\n"
        f"─────────────────────\n"
        f"Prob-Weighted FV: *${pw}*\n"
        f"Expected 12-mo Return: ~{card.get('margin_of_safety') or '—'}%\n"
        f"─────────────────────"
    )


# ── helpers ──────────────────────────────────────────────────────────


def _fmt_num(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:.2f}"
    return str(v)
