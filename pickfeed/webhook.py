"""FastAPI app receiving WhatsApp webhooks and routing to the command handler.

Two endpoints:
  GET  /webhook  — Meta's verification handshake
  POST /webhook  — incoming messages (signed by Meta)

WhatsApp Cloud API group support has some quirks: the `from` field in incoming
messages is the sender's wa_id. For 1:1 chats that's also the chat thread. For
group chats the structure varies; check your Meta app's webhook payload format
and adjust the routing below if needed.
"""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import db
from .commands import handle_message
from .config import get_settings
from .whatsapp import WhatsAppClient

logger = logging.getLogger(__name__)

# Simple in-memory cache for market data (Yahoo Finance)
_market_data_cache: dict[str, dict] = {}
_MAX_CACHE_SIZE = 200


def _cleanup_cache():
    if len(_market_data_cache) > _MAX_CACHE_SIZE:
        oldest = min(_market_data_cache, key=lambda k: _market_data_cache[k]["_cached_at"])
        del _market_data_cache[oldest]


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init_schema()
    logger.info("Schema initialized")
    yield
    await db.close_pool()


app = FastAPI(lifespan=lifespan, title="PickFeed")

from fastapi.staticfiles import StaticFiles
import pathlib

# Serve chart images so WhatsApp Cloud API can fetch them by URL if needed
CHARTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "charts"
if CHARTS_DIR.exists():
    app.mount("/charts", StaticFiles(directory=str(CHARTS_DIR)), name="charts")

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent


@app.get("/", include_in_schema=False)
async def dashboard_page():
    """Serve the research dashboard HTML."""
    path = ROOT_DIR / "dashboard.html"
    if path.exists():
        return HTMLResponse(
            content=path.read_text(encoding="utf-8"),
        )
    raise HTTPException(status_code=404, detail="Dashboard not found")


@app.get("/webhook")
async def verify_webhook(request: Request):
    """Meta's verification handshake."""
    settings = get_settings()
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")
    if mode == "subscribe" and token == settings.whatsapp_verify_token:
        return PlainTextResponse(challenge or "")
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/webhook")
async def receive_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
):
    settings = get_settings()
    body = await request.body()

    if not WhatsAppClient.verify_signature(
        body, x_hub_signature_256 or "", settings.whatsapp_app_secret
    ):
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = await request.json()
    entry = payload.get("entry", [{}])[0]
    changes = entry.get("changes", [])
    if not changes:
        return {"ok": True}

    value = changes[0].get("value", {})
    messages = value.get("messages", [])
    if not messages:
        return {"ok": True}

    msg = messages[0]
    text_body = msg.get("text", {}).get("body", "")
    from_wa_id = msg.get("from")
    group_id = value.get("metadata", {}).get("phone_number_id")

    if not from_wa_id or not text_body:
        return {"ok": True}

    try:
        workspace = await db.get_or_create_workspace(group_id, name="Default")
        wa = WhatsAppClient()
        # For 1:1 chats, reply to the sender (from_wa_id). For group chats, adjust payload parsing.
        await handle_message(workspace["id"], from_wa_id, from_wa_id, "User", text_body, wa)
    except Exception:
        logger.exception("Command handling failed")

    return {"ok": True}


@app.get("/api/research/{ticker}")
async def api_research(ticker: str):
    """Return research report for a ticker if available."""
    pool = await db.get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM research_reports WHERE ticker = $1", ticker.upper()
        )
    if not row:
        return {"has_research": False}
    data = dict(row)
    data["has_research"] = True
    data["charts"] = {
        "value_vs_price": f"/charts/{ticker.upper()}/{data.get('chart_value_vs_price', '')}" if data.get('chart_value_vs_price') else None,
        "multiple_radar": f"/charts/{ticker.upper()}/{data.get('chart_multiple_radar', '')}" if data.get('chart_multiple_radar') else None,
        "health_heatmap": f"/charts/{ticker.upper()}/{data.get('chart_health_heatmap', '')}" if data.get('chart_health_heatmap') else None,
        "scenarios": f"/charts/{ticker.upper()}/{data.get('chart_scenarios', '')}" if data.get('chart_scenarios') else None,
        "mos_gauge": f"/charts/{ticker.upper()}/{data.get('chart_mos_gauge', '')}" if data.get('chart_mos_gauge') else None,
    }
    return data


@app.get("/api/picks")
async def api_picks(ticker: str = None):
    """Return all picks with stats for the admin dashboard."""
    picks = await db.get_all_picks(limit=200, ticker=ticker)
    stats = await db.get_admin_stats() if not ticker else {}
    return {"picks": picks, "stats": stats}


@app.get("/admin", include_in_schema=False)
async def admin_page():
    """Serve the admin dashboard HTML."""
    admin_path = pathlib.Path(__file__).resolve().parent.parent / "admin.html"
    if admin_path.exists():
        return HTMLResponse(
            content=admin_path.read_text(encoding="utf-8"),
        )
    raise HTTPException(status_code=404, detail="Admin page not found")


@app.get("/ticker/{ticker}", include_in_schema=False)
async def ticker_page(ticker: str):
    """Serve the ticker detail page HTML."""
    path = ROOT_DIR / "ticker.html"
    if path.exists():
        return HTMLResponse(
            content=path.read_text(encoding="utf-8"),
        )
    raise HTTPException(status_code=404, detail="Ticker page not found")


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/api/market-data/{ticker}")
async def api_market_data(ticker: str):
    """Fetch real-time market data from Yahoo Finance for a ticker."""
    import httpx

    ticker = ticker.upper()

    # Check cache first (cache for 5 minutes)
    cached = _market_data_cache.get(ticker)
    if cached:
        age = (datetime.now(timezone.utc) - cached["_cached_at"]).total_seconds()
        if age < 300:
            return cached["data"]

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    params = {"range": "1y", "interval": "1d"}

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                url,
                params=params,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                    "Accept": "application/json",
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        # Return cached data if available, even if stale
        if cached:
            cached["data"]["_stale"] = True
            return cached["data"]
        return {"ok": False, "error": str(e)}

    result = data.get("chart", {}).get("result", [{}])[0]
    meta = result.get("meta", {})
    timestamps = result.get("timestamp", [])
    adjclose = result.get("indicators", {}).get("adjclose", [{}])[0]
    closes = adjclose.get("adjclose", [])

    if not timestamps or not closes:
        if cached:
            cached["data"]["_stale"] = True
            return cached["data"]
        return {"ok": False, "error": "No data returned"}

    history = []
    for ts, close in zip(timestamps, closes):
        if close is not None:
            history.append({
                "date": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d"),
                "price": round(close, 2),
            })

    current_price = meta.get("regularMarketPrice", closes[-1] if closes else 0)
    high_52w = meta.get("fiftyTwoWeekHigh", max(closes) if closes else 0)
    low_52w = meta.get("fiftyTwoWeekLow", min(closes) if closes else 0)
    prev_close = meta.get("chartPreviousClose", closes[-2] if len(closes) > 1 else 0)

    # YTD: first close in current year
    now = datetime.now(timezone.utc)
    ytd_start = None
    for p, t in zip(closes, timestamps):
        dt = datetime.fromtimestamp(t, tz=timezone.utc)
        if dt.year == now.year:
            ytd_start = p
            break
    if ytd_start is None:
        ytd_start = closes[0] if closes else 0
    ytd_pct = ((current_price - ytd_start) / ytd_start) * 100 if ytd_start else 0

    result_data = {
        "ok": True,
        "ticker": ticker,
        "company_name": meta.get("shortName", meta.get("longName", ticker)),
        "exchange": meta.get("exchangeName", ""),
        "currency": meta.get("currency", "USD"),
        "current_price": round(current_price, 2),
        "previous_close": round(prev_close, 2),
        "fifty_two_week_high": round(high_52w, 2),
        "fifty_two_week_low": round(low_52w, 2),
        "ytd_pct": round(ytd_pct, 2),
        "history": history,
    }

    _market_data_cache[ticker] = {
        "data": result_data,
        "_cached_at": datetime.now(timezone.utc),
    }
    _cleanup_cache()
    return result_data


# ── Accounts API ─────────────────────────────────────────────────────

@app.get("/api/accounts")
async def api_accounts():
    """Return all tracked accounts with stats."""
    workspaces = await db.list_workspaces()
    if not workspaces:
        return {"accounts": []}
    ws = workspaces[0]
    accounts = await db.list_tracked_accounts_with_stats(ws["id"], include_paused=True)
    return {"accounts": accounts, "workspace": ws["name"]}


@app.post("/api/accounts")
async def api_add_account(request: Request):
    """Add a new tracked account."""
    body = await request.json()
    handle = body.get("handle", "").strip().lstrip("@").lower()
    if not handle:
        raise HTTPException(status_code=400, detail="handle is required")
    workspaces = await db.list_workspaces()
    if not workspaces:
        raise HTTPException(status_code=404, detail="no workspace found")
    added = await db.add_tracked_account(workspaces[0]["id"], handle)
    if not added:
        raise HTTPException(status_code=409, detail=f"@{handle} is already tracked")
    return {"ok": True, "account": added}


@app.put("/api/accounts/{handle}")
async def api_toggle_account(handle: str, request: Request):
    """Pause or resume a tracked account."""
    body = await request.json()
    paused = body.get("paused")
    if paused is None:
        raise HTTPException(status_code=400, detail="paused (bool) is required")
    workspaces = await db.list_workspaces()
    if not workspaces:
        raise HTTPException(status_code=404, detail="no workspace found")
    ok = await db.set_account_paused(workspaces[0]["id"], handle, paused)
    if not ok:
        raise HTTPException(status_code=404, detail=f"@{handle} not found")
    return {"ok": True, "paused": paused}

