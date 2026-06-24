"""Slash command handler.

Parses every incoming message in a workspace and dispatches:
  - "@scout <q>"    → scout.answer_scout_question
  - "/cmd args"     → _handle_slash
  - "$TICKER"       → research card + picks (short messages only)
  - anything else   → ignored
"""
import logging
import re

from . import db
from .research import ResearchResult
from .research_formatter import build_research_messages
from .scout import answer_scout_question
from .whatsapp import WhatsAppClient

logger = logging.getLogger(__name__)

TICKER_RE = re.compile(r"\$([A-Z][A-Z0-9.]{0,9})\b")
SCOUT_RE = re.compile(r"@scout\b\s*(.+)", re.IGNORECASE)
RESEARCH_CMD_RE = re.compile(r"/research\s+\$?([A-Z][A-Z0-9.]{0,9})\b", re.IGNORECASE)
VALUE_CMD_RE = re.compile(r"/value\s+\$?([A-Z][A-Z0-9.]{0,9})\b", re.IGNORECASE)
CHART_CMD_RE = re.compile(r"/chart\s+\$?([A-Z][A-Z0-9.]{0,9})\b", re.IGNORECASE)


async def handle_message(
    workspace_id: int,
    group_id: str,
    sender_id: str,
    sender_name: str,
    text: str,
    wa: WhatsAppClient,
) -> None:
    """Entry point for every incoming user message in a group."""
    await db.upsert_member(workspace_id, sender_id, sender_name)
    role = await db.get_member_role(workspace_id, sender_id) or "viewer"

    text = text.strip()

    # @scout natural language
    m = SCOUT_RE.search(text)
    if m:
        question = m.group(1).strip()
        try:
            answer = await answer_scout_question(workspace_id, question)
        except Exception:
            logger.exception("Scout failed")
            answer = "Scout hit an error — try rephrasing in a moment."
        await wa.send_text(group_id, answer)
        return

    # /research $TICKER — explicit research request
    m = RESEARCH_CMD_RE.search(text)
    if m:
        ticker = m.group(1).upper()
        await _send_research_card(workspace_id, group_id, ticker, wa, full=True)
        return

    # /value $TICKER — just the valuation + chart
    m = VALUE_CMD_RE.search(text)
    if m:
        ticker = m.group(1).upper()
        await _send_research_card(workspace_id, group_id, ticker, wa, full=False)
        return

    # /chart $TICKER — just the value-vs-price chart
    m = CHART_CMD_RE.search(text)
    if m:
        ticker = m.group(1).upper()
        await _send_chart_only(group_id, ticker, wa)
        return

    if text.startswith("/"):
        await _handle_slash(workspace_id, group_id, role, text, wa)
        return

    # $TICKER drill-in. Heuristic: short message → probably a ticker query,
    # not a tweet excerpt or longer comment that happened to mention a ticker.
    tickers = TICKER_RE.findall(text)
    if tickers and len(text) < 80:
        await _drill_into_ticker(workspace_id, group_id, tickers[0], wa)
        return

    # Interactive button replies (e.g., from research cards)
    # Meta sends these as messages with type "interactive" but our webhook
    # only forwards text messages. If we expand webhook.py to handle
    # interactive replies, we can route them here.


async def _handle_slash(
    workspace_id: int,
    group_id: str,
    role: str,
    text: str,
    wa: WhatsAppClient,
) -> None:
    parts = text.split()
    cmd = parts[0].lower()
    args = parts[1:]

    if cmd == "/help":
        await wa.send_text(group_id, _help_text())

    elif cmd == "/add":
        if role not in ("owner", "editor"):
            await wa.send_text(group_id, "Only editors and owners can add accounts.")
            return
        if not args:
            await wa.send_text(group_id, "Usage: /add @handle")
            return
        added = await db.add_tracked_account(workspace_id, args[0])
        if added:
            await wa.send_text(
                group_id,
                f"✓ Now tracking @{added['handle']}. First pick within 24h.",
            )
        else:
            handle = args[0].lstrip("@").lower()
            await wa.send_text(group_id, f"@{handle} is already tracked.")

    elif cmd == "/list":
        accounts = await db.list_tracked_accounts(workspace_id)
        if not accounts:
            await wa.send_text(
                group_id, "No accounts tracked yet. Try /add @someone."
            )
            return
        lines = [f"Tracking {len(accounts)} accounts:"]
        for a in accounts:
            tag = " (paused)" if a["paused"] else ""
            lines.append(f"· @{a['handle']}{tag}")
        await wa.send_text(group_id, "\n".join(lines))

    elif cmd in ("/pause", "/resume"):
        if role not in ("owner", "editor"):
            await wa.send_text(
                group_id, f"Only editors and owners can {cmd.lstrip('/')}."
            )
            return
        if not args:
            await wa.send_text(group_id, f"Usage: {cmd} @handle")
            return
        paused = cmd == "/pause"
        ok = await db.set_account_paused(workspace_id, args[0], paused)
        verb = "Paused" if paused else "Resumed"
        handle = args[0].lstrip("@").lower()
        await wa.send_text(
            group_id, f"{verb}: @{handle}" if ok else f"Not found: @{handle}"
        )

    elif cmd == "/picks":
        if args and args[0].lower() == "today":
            picks = await db.get_picks_today(workspace_id)
            await wa.send_text(group_id, _format_picks_summary(picks, "today"))
        elif args and args[0].startswith("$"):
            ticker = args[0].lstrip("$").upper()
            picks = await db.get_recent_picks_for_ticker(
                workspace_id, ticker, since_hours=24 * 30
            )
            await wa.send_text(
                group_id, _format_picks_summary(picks, f"${ticker}")
            )
        else:
            await wa.send_text(
                group_id, "Usage: /picks today  or  /picks $NVDA"
            )

    elif cmd == "/recent":
        picks = await db.get_recent_picks(workspace_id, limit=10)
        await wa.send_text(group_id, _format_picks_summary(picks, "last 10"))

    elif cmd == "/stats":
        today = await db.get_picks_today(workspace_id)
        accounts = await db.list_tracked_accounts(
            workspace_id, include_paused=False
        )
        await wa.send_text(
            group_id,
            f"Today · {len(today)} picks · {len(accounts)} accounts active",
        )

    elif cmd == "/research":
        if not args:
            await wa.send_text(group_id, "Usage: /research $TICKER")
            return
        ticker = args[0].lstrip("$").upper()
        await _send_research_card(workspace_id, group_id, ticker, wa, full=True)

    elif cmd == "/value":
        if not args:
            await wa.send_text(group_id, "Usage: /value $TICKER")
            return
        ticker = args[0].lstrip("$").upper()
        await _send_research_card(workspace_id, group_id, ticker, wa, full=False)

    elif cmd == "/chart":
        if not args:
            await wa.send_text(group_id, "Usage: /chart $TICKER")
            return
        ticker = args[0].lstrip("$").upper()
        await _send_chart_only(group_id, ticker, wa)

    else:
        await wa.send_text(
            group_id, f"Unknown command: {cmd}. Try /help."
        )


async def _drill_into_ticker(
    workspace_id: int, group_id: str, ticker: str, wa: WhatsAppClient
) -> None:
    picks = await db.get_recent_picks_for_ticker(
        workspace_id, ticker, since_hours=24 * 30
    )
    if not picks:
        await wa.send_text(
            group_id,
            f"No picks on ${ticker} from tracked accounts in the last 30d.",
        )
        return
    lines = [f"${ticker} — {len(picks)} pick(s) in the last 30d:"]
    for p in picks[:5]:
        arrow = "↑" if p["direction"] == "long" else "↓"
        lines.append(
            f"· {arrow} {p['direction']} · {p['conviction']} · @{p['handle']} — {p['rationale']}"
        )
    await wa.send_text(group_id, "\n".join(lines))


async def _send_research_card(
    workspace_id: int,
    group_id: str,
    ticker: str,
    wa: WhatsAppClient,
    full: bool = True,
) -> None:
    """Send a Swarm Stock Research card for the ticker."""
    logger.info("Sending research card for %s", ticker)
    result = ResearchResult(ticker)
    card = result.summary_card()

    if not card.get("exists"):
        await wa.send_text(
            group_id,
            f"No research found for ${ticker}.\n"
            f"Run the swarm research locally, then try again.\n"
            f"Files live at: research/{ticker}/",
        )
        return

    messages = build_research_messages(card)
    await wa.send_media_sequence(group_id, messages)

    # If full mode, also append recent picks after the research
    if full:
        picks = await db.get_recent_picks_for_ticker(
            workspace_id, ticker, since_hours=24 * 30
        )
        if picks:
            lines = [f"📡 Recent picks on ${ticker} ({len(picks)} in 30d):"]
            for p in picks[:3]:
                arrow = "↑" if p["direction"] == "long" else "↓"
                lines.append(
                    f"· {arrow} @{p['handle']} — {p['conviction']} — {p['rationale'][:60]}"
                )
            await wa.send_text(group_id, "\n".join(lines))


async def _send_chart_only(
    group_id: str, ticker: str, wa: WhatsAppClient
) -> None:
    """Send just the value-vs-price chart for a ticker."""
    result = ResearchResult(ticker)
    chart = result.chart_value_vs_price()
    if chart:
        await wa.send_image(
            group_id, str(chart), caption=f"📊 ${ticker} — Intrinsic Value vs Market Price"
        )
    else:
        await wa.send_text(group_id, f"No chart found for ${ticker}.")


def _format_picks_summary(picks: list[dict], label: str) -> str:
    if not picks:
        return f"No picks for {label}."
    lines = [f"Picks ({label}):"]
    for p in picks[:10]:
        arrow = "↑" if p["direction"] == "long" else "↓"
        handle = p.get("handle", "?")
        lines.append(
            f"· ${p['ticker']} {arrow} @{handle} — {p['rationale']}"
        )
    return "\n".join(lines)


def _help_text() -> str:
    return (
        "PickFeed commands:\n"
        "  $TICKER — research card + recent picks\n"
        "  /research $TICKER — full research report\n"
        "  /value $TICKER — valuation + price chart\n"
        "  /chart $TICKER — fundamental value vs price chart only\n"
        "  @scout <question> — ask anything\n"
        "  /add @handle — track an X account\n"
        "  /list — show tracked accounts\n"
        "  /pause @handle, /resume @handle\n"
        "  /picks today, /picks $NVDA\n"
        "  /recent — last 10 picks\n"
        "  /stats — daily summary\n"
        "  /help — this menu"
    )
