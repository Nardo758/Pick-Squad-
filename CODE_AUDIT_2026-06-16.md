# PickFeed Code Audit Report

**Generated**: 2026-06-16
**Scope**: Full-stack audit of `pickfeed/` (FastAPI backend), HTML frontend, and data pipeline
**Methodology**: Static analysis of all `.py` and `.html` files. Runtime behavior inferred from call graphs.

---

## Executive Summary

| Severity | Count | Description |
|----------|-------|-------------|
| **P0 Critical** | 4 | Will crash, break core functionality, or produce completely wrong data |
| **P1 Data Integrity** | 15 | Logic errors, silent data corruption, or disconnected subsystems |
| **P2 Scalability / Quality** | 14 | Technical debt, performance limits, missing safeguards |

**Bottom line**: The WhatsApp bot command handler and the database research pipeline are **completely disconnected**. The `ticker.html` page is the most functional surface, but has three runtime bugs that will break the chart fallback. The `admin.html` has a CSV export bug that silently mislabels skipped picks.

---

## P0 Critical — Fix Immediately

### 1. `db.py` ~391 — Missing `get_member_role` function signature
**File**: `pickfeed/db.py`  
**Line**: ~391–404

**Problem**: The body of `get_member_role()` exists as orphaned code after the `return` statement inside `get_admin_stats()`, but the `async def` signature is completely missing. `commands.py` line 37 calls `await db.get_member_role(workspace_id, sender_id)` which will raise `AttributeError: module 'pickfeed.db' has no attribute 'get_member_role'`.

**Current code** (db.py:389–404):
```python
        return {
            "picks_this_week": picks_week or 0,
            "sent": sent or 0,
            "skipped": skipped or 0,
            "tweets_scanned": tweets or 0,
            "accounts": accounts or 0,
        }

    pool = await get_pool()          # ← dead code after return
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT role FROM members
               WHERE workspace_id = $1 AND whatsapp_id = $2""",
            workspace_id, whatsapp_id,
        )
        return row["role"] if row else None
```

**Fix**:
```python
async def get_member_role(workspace_id: int, whatsapp_id: str) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role FROM members WHERE workspace_id = $1 AND whatsapp_id = $2",
            workspace_id, whatsapp_id,
        )
        return row["role"] if row else None
```

---

### 2. `webhook.py` → `commands.py` — `handle_message` signature mismatch
**Files**: `pickfeed/webhook.py:109`, `pickfeed/commands.py:27`  

**Problem**: The webhook handler calls `handle_message` with 3 positional arguments:
```python
await handle_message(group_id, from_wa_id, text_body)
```

But `commands.py` expects 6:
```python
async def handle_message(workspace_id, group_id, sender_id, sender_name, text, wa):
```

**Impact**: Every incoming WhatsApp message will crash with `TypeError: handle_message() missing 3 required positional arguments`. The WhatsApp bot is completely non-functional.

**Fix**: In `webhook.py`, resolve the workspace, get/create the sender, instantiate `WhatsAppClient`, and pass all required args:
```python
from .commands import handle_message
from .whatsapp import WhatsAppClient

# In the webhook handler:
workspace = await db.get_or_create_workspace(group_id, name="Default")
wa = WhatsAppClient()
await handle_message(workspace["id"], group_id, from_wa_id, "User", text_body, wa)
```

Also, `commands.py` `handle_message` needs a `workspace_id` (int) as the first arg, but the webhook passes `group_id` (str) as the first positional arg. The call site is wrong in *both* argument count and argument order.

---

### 3. `ticker.html` ~318 — `generatePriceCurve` references undefined `research`
**File**: `ticker.html`  
**Line**: 318

**Problem**:
```javascript
function generatePriceCurve(current, months) {
    const startPrice = Math.max(current * 0.55, (research?.scenario_bear || 0) * 0.9);
```

`research` is not in scope. This function is called when `history.length === 0` (Yahoo Finance fails), but the fallback path throws `ReferenceError: research is not defined` in the browser console and the chart never renders.

**Fix**: Pass `research` as a parameter:
```javascript
function generatePriceCurve(current, months, research) {
    const startPrice = Math.max(current * 0.55, (research?.scenario_bear || 0) * 0.9);
    ...
}
// Call site:
priceValues = generatePriceCurve(current, n, research);
```

---

### 4. `commands.py` → `generate_research.py` — Research pipeline is completely disconnected
**Files**: `pickfeed/commands.py:231-253`, `pickfeed/research.py`, `pickfeed/research_formatter.py`  

**Problem**: The WhatsApp bot's research flow (`/research`, `/value`, `/chart`, `$TICKER`) uses the `ResearchResult` class which reads markdown files from `research/{ticker}/` (e.g., `00_routing.md`, `01b_fundamentals.md`, etc.). But `generate_research.py` writes:
- `research/{ticker}/08_report.md` (completely different format)
- Charts to `charts/{ticker}/`
- Data to `research_reports` database table

**Impact**: WhatsApp research commands always return "No research found" even when the ticker has research in the DB and charts on disk. The two subsystems don't know about each other.

**Fix**: Rewrite `commands.py` to query the DB instead of the filesystem:
```python
async def _send_research_card(workspace_id, group_id, ticker, wa, full=True):
    research = await db.get_research_report(ticker)
    if not research:
        await wa.send_text(group_id, f"No research found for ${ticker}.")
        return
    card = {
        "ticker": ticker,
        "exists": True,
        "current_price": research["current_price"],
        ...
    }
    messages = build_research_messages(card)
    await wa.send_media_sequence(group_id, messages)
```

Also, `research.py` (`ResearchResult` class) is essentially **orphaned code** and should be removed or rewritten to read from the DB.

---

## P1 Data Integrity / Logic Issues

### 5. `admin.html` ~765 — CSV export mislabels skipped picks
**File**: `admin.html`  
**Line**: ~765

**Problem**: Export logic uses `p.skipped_at` which doesn't exist in the DB schema. The schema has `skipped` (boolean) and `skip_reason` (text), but no `skipped_at` timestamp.

```javascript
p.sent_at ? 'sent' : p.skipped_at ? 'skipped' : 'pending'
```

Since `p.skipped_at` is always `undefined`, skipped picks show as "pending" in the CSV.

**Fix**:
```javascript
p.sent_at ? 'sent' : p.skipped ? 'skipped' : 'pending'
```

---

### 6. `ticker.html` ~292 — Hardcoded month labels on time-series chart
**File**: `ticker.html`  
**Line**: 292

**Problem**: `monthLabels: ['Jan', 'Jul', 'Dec']` and `labelIndices: [0, 5, 11]` assume the data starts in January. But Yahoo Finance returns 1 year of data starting from the current date. If today is June, the chart labels claim Jan/Jul/Dec but the data starts at June.

**Fix**: Generate labels dynamically from the actual `history` dates:
```javascript
const monthLabels = history.length > 0 
    ? [0, Math.floor(n/2), n-1].map(i => {
        const d = new Date(history[i * step]?.date || Date.now());
        return d.toLocaleString('en', { month: 'short' });
      })
    : ['Jan', 'Jul', 'Dec'];
```

---

### 7. `generate_research.py` ~86 — `parse_pct` strips suffixes without converting
**File**: `generate_research.py`  
**Line**: 86–93

**Problem**:
```python
def parse_pct(s):
    s = str(s).replace("%", "").replace("B", "").replace("T", "").replace("M", "").strip()
    try:
        return float(s)
    except ValueError:
        return 0
```

`$1.5B` → `1.5`, but for the radar chart it should be `1500` (in millions context). The chart treats market cap and cash as raw numbers, so a `$1.5B` company shows as `1.5` on a 0-100 scale.

**Fix**: Parse and convert suffixes:
```python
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
```

---

### 8. `extractor.py` ~39 — Ticker regex misses numeric/alphanumeric symbols
**File**: `pickfeed/extractor.py`  
**Line**: 39–54

**Problem**: `text[j].isupper()` requires all characters after `$` to be uppercase letters. Won't match `$BRK.B`, `$META1`, `$7500.HK`, etc.

```python
while j < len(text) and text[j].isupper() and j - i <= 5:
    j += 1
```

**Fix**: Allow uppercase letters, numbers, and dots:
```python
while j < len(text) and (text[j].isupper() or text[j].isdigit() or text[j] == '.') and j - i <= 10:
    j += 1
```

Same issue exists in `commands.py` regexes: `TICKER_RE = re.compile(r"\$([A-Z]{1,5})\b")` won't match `$BRK.B`.

---

### 9. `generate_research.py` ~290 — `_fetch_stock_data` lacks User-Agent
**File**: `generate_research.py`  
**Line**: 290

**Problem**: The Yahoo Finance call in `_fetch_stock_data` doesn't send a `User-Agent` header. Yahoo blocks requests without one.

```python
resp = await client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}")
```

Compare to `webhook.py` which sends one. This causes research generation to fail on the first step.

**Fix**: Add the same headers as `webhook.py`:
```python
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}
resp = await client.get(url, headers=headers)
```

---

### 10. `research_formatter.py` ~169 — Hardcoded scenario probabilities in WhatsApp output
**File**: `pickfeed/research_formatter.py`  
**Line**: 169–171

**Problem**: `_scenario_card` hardcodes probabilities:
```python
f"🐻 Bear (40%):  ${bear}\n"
f"⚖️ Base (35%):  ${base}\n"
f"🐂 Bull (20%):  ${bull}\n"
```

But the DB stores `scenario_bear`, `scenario_base`, `scenario_bull` as prices, not probabilities. The probabilities should come from the research data or not be stated if unknown.

**Fix**: Either omit probabilities or include them in the DB schema and research object.

---

### 11. `extractor.py` ~121 — `_analyze_with_anthropic` lacks error handling
**File**: `pickfeed/extractor.py`  
**Line**: 121–132

**Problem**: No try/except around the Anthropic API call. If the API is down or the key is invalid, the exception propagates up and crashes the poller for that tweet.

**Fix**: Wrap in try/except, same pattern as `_analyze_with_xai`:
```python
async def _analyze_with_anthropic(...):
    try:
        ...
    except Exception as e:
        logger.warning("Anthropic sentiment analysis failed: %s", e)
        return None
    finally:
        await client.aclose()
```

---

### 12. `ticker.html` ~368 — `yMin` hardcoded to 60 breaks low-priced stocks
**File**: `ticker.html`  
**Line**: 368

**Problem**: `const yMin = 60;` means any stock priced below $60 will have its chart rendered incorrectly. The price curve and scenario lines will be clamped or inverted.

**Fix**: Compute dynamically:
```javascript
const yMin = Math.min(bear * 0.8, Math.min(...priceValues) * 0.8, current * 0.5);
```

---

### 13. `webhook.py` ~27 — Unbounded market data cache
**File**: `pickfeed/webhook.py`  
**Line**: 27

**Problem**: `_market_data_cache` is a plain dict with no eviction. Every unique ticker queried adds an entry that lives forever. For a long-running process, this is a memory leak.

**Fix**: Use a TTL cache or add a max size:
```python
_market_data_cache: dict = {}
_MAX_CACHE_SIZE = 200

# After adding to cache:
if len(_market_data_cache) > _MAX_CACHE_SIZE:
    oldest = min(_market_data_cache, key=lambda k: _market_data_cache[k]["_cached_at"])
    del _market_data_cache[oldest]
```

---

### 14. `poller.py` ~109 — Fire-and-forget background tasks swallow exceptions
**File**: `pickfeed/poller.py`  
**Line**: 109

**Problem**: `asyncio.create_task(_generate_research_bg(pick["ticker"]))` creates a task with no reference. If the task raises an exception, Python only logs it when the task is garbage collected — which may be never in a long-running loop.

**Fix**: Store tasks in a set and add done callbacks:
```python
_research_tasks = set()

task = asyncio.create_task(_generate_research_bg(pick["ticker"]))
_research_tasks.add(task)
task.add_done_callback(lambda t: _research_tasks.discard(t))
```

---

### 15. `dashboard.html` — Hardcoded demo data for GSIT only
**File**: `dashboard.html`  
**Line**: 247–300

**Problem**: The entire `RESEARCH_DATA` object is hardcoded to GSIT. This page is served at `/` and is essentially a static demo. It doesn't connect to any API.

**Impact**: Confusing if users navigate to the root URL. They see GSIT data regardless of what tickers are in the system.

**Fix**: Either redirect `/` to `/admin`, or make the dashboard dynamic by loading from `/api/research/{ticker}` and `/api/picks`.

---

### 16. `generate_research.py` ~316 — Prompt doesn't include current date
**File**: `generate_research.py`  
**Line**: 316

**Problem**: The xAI prompt has no date context. It says "Use realistic estimates based on public knowledge" but doesn't anchor the model to the current date. This can lead to stale estimates (e.g., using 2024 data in mid-2026).

**Fix**: Inject today's date:
```python
prompt = f"""You are a financial analyst. Today is {datetime.now().strftime('%Y-%m-%d')}.
Provide a concise research summary for {ticker}...
"""
```

---

### 17. `ticker.html` ~354 — Sampling logic breaks when history has < 12 points
**File**: `ticker.html`  
**Line**: 354

**Problem**: `const step = Math.floor(history.length / n);` If `history.length < 12`, `step` becomes `0`. Then `idx = Math.min(i * 0, history.length - 1) = 0` for all points. All 12 chart points are the same (the first price).

**Fix**: Handle small history:
```javascript
const step = Math.max(1, Math.floor(history.length / n));
```

---

### 18. `commands.py` ~20 — Regex patterns don't match numeric tickers
**File**: `pickfeed/commands.py`  
**Line**: 20–24

**Problem**: Same as issue #8. `r"\$([A-Z]{1,5})\b"` won't match `$META1` or `$BRK.B`.

**Fix**: `r"\$([A-Z][A-Z0-9.]{0,9})\b"`

---

### 19. `schema.sql` — No `scenario_history` table
**File**: `schema.sql`  

**Problem**: The `ticker.html` has a TODO comment: "When real scenario_history table exists, replace with...". But the table doesn't exist in the schema. The fair value curve is always generated from mock data.

**Fix**: Add to schema:
```sql
CREATE TABLE IF NOT EXISTS scenario_history (
    id SERIAL PRIMARY KEY,
    ticker TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    fair_value NUMERIC(10,2),
    scenario_bear NUMERIC(10,2),
    scenario_base NUMERIC(10,2),
    scenario_bull NUMERIC(10,2)
);
CREATE INDEX IF NOT EXISTS idx_scenario_history_ticker ON scenario_history(ticker, timestamp DESC);
```

---

### 20. `webhook.py` ~56 — HTML pages served as `PlainTextResponse`
**File**: `pickfeed/webhook.py`  
**Line**: 56, 151, 163

**Problem**: The dashboard, admin, and ticker pages are served with `PlainTextResponse` instead of `HTMLResponse`. This sets `Content-Type: text/plain` instead of `text/html`. Browsers may not render CSS/JS correctly in some contexts.

**Fix**: Import `HTMLResponse` from FastAPI and use it:
```python
from fastapi.responses import HTMLResponse

return HTMLResponse(content=path.read_text(encoding="utf-8"))
```

---

### 21. `admin.html` — No authentication on `/admin`
**File**: `admin.html` (served by `webhook.py`)  

**Problem**: The admin page is publicly accessible with no auth. Anyone who knows the URL can see all picks, accounts, and research.

**Fix**: Add a simple API key check or basic auth middleware on the `/admin` and `/api/*` routes.

---

## P2 Scalability / Quality Issues

### 22. No server-side pagination on `/api/picks`
**File**: `pickfeed/webhook.py:138`, `pickfeed/db.py:314`  

**Problem**: The API always returns up to 200 picks. Client-side pagination in `admin.html` is fine for small datasets but the server still serializes and transfers all rows.

**Fix**: Add `offset` and `limit` to the API and DB query.

---

### 23. No rate limiting on `/api/market-data/{ticker}`
**File**: `pickfeed/webhook.py:175`  

**Problem**: No request throttling. A malicious or buggy client could hammer the endpoint, exhausting the Yahoo Finance cache and potentially hitting rate limits.

**Fix**: Add a simple in-memory rate limiter or use a FastAPI middleware.

---

### 24. No database migration system
**File**: `pickfeed/db.py:34`  

**Problem**: `init_schema()` runs the entire `schema.sql` on every startup. There's no versioning. Adding new columns requires manual `ALTER TABLE` scripts or recreating the database.

**Fix**: Use `asyncpg` migrations or at least add a `schema_version` table and incremental migration files.

---

### 25. Twitter API v2 requires Basic tier ($100/mo) for reading
**File**: `pickfeed/twitter.py:49`  

**Problem**: The free tier of Twitter API v2 is write-only. The code assumes read access (`GET /2/users/:id/tweets`). If the user is on the free tier, all polls will return 403.

**Fix**: Document this requirement in README. Consider a Playwright-based scraper fallback for free tier users.

---

### 26. `ticker.html` TradingView widget blocks rendering
**File**: `ticker.html`  
**Line**: 501–532

**Problem**: The TradingView script is loaded synchronously with `script.onload`. If the CDN is slow or blocked, the entire chart panel hangs.

**Fix**: Add a timeout and error state, or load TradingView in the background after the other charts have rendered.

---

### 27. Chart generation runs in thread pool without queue limits
**File**: `generate_research.py:273`  

**Problem**: `loop.run_in_executor(None, _generate_charts, ...)` runs matplotlib in a thread pool. If many tickers are queued simultaneously, all threads could be consumed.

**Fix**: Use a bounded semaphore or dedicated worker process for chart generation.

---

### 28. No `noscript` tag in `ticker.html`
**File**: `ticker.html`  

**Problem**: If JavaScript is disabled, the page shows a spinner forever. No fallback message.

**Fix**: Add `<noscript><div class="error-msg">JavaScript is required...</div></noscript>`.

---

### 29. No input validation on `/api/market-data/{ticker}` path param
**File**: `pickfeed/webhook.py:175`  

**Problem**: A path like `/api/market-data/../../../etc/passwd` could potentially be used for SSRF or path traversal. The `ticker` parameter is interpolated directly into the Yahoo URL.

**Fix**: Validate ticker against `^[A-Z0-9.-]{1,10}$` before making the request.

---

### 30. `whatsapp.py` `send_image` imports inside function body
**File**: `pickfeed/whatsapp.py`  
**Line**: 100–101

**Problem**: `import aiofiles` and `import httpx` are inside the function. This works but is poor practice and adds latency on every call.

**Fix**: Move imports to the top of the file.

---

### 31. `poller.py` no retry on Twitter 429 rate limits
**File**: `pickfeed/poller.py`  

**Problem**: When Twitter returns 429, the poller skips the account until the next poll cycle (5 minutes). With aggressive rate limiting, this means missing tweets.

**Fix**: Add exponential backoff with jitter, or respect the `x-rate-limit-reset` header.

---

### 32. `db.py` `get_admin_stats` has unreachable dead code
**File**: `pickfeed/db.py`  
**Line**: 397–404  

**Problem**: The body of `get_member_role` is unreachable code inside `get_admin_stats`. It doesn't execute but makes the module confusing to maintain.

**Fix**: Extract it as a proper function (see P0 issue #1).

---

### 33. `ticker.html` — `formatTimeAgo` defined but unused
**File**: `ticker.html`  
**Line**: 305–312  

**Problem**: The function is defined but never called in chart rendering. Only the inline `formatTimeAgo` in the `load()` function is used for pick rows. Dead code.

**Fix**: Remove or use for the "News" section timestamps when implemented.

---

### 34. `generate_research.py` `RESEARCH_ROOT` and `CHARTS_ROOT` are fragile
**File**: `generate_research.py`  
**Line**: 18–19  

**Problem**: The paths are resolved relative to the module's `__file__`. If the file is moved, the paths change. Since `generate_research.py` is at root level, `parent / "charts"` works, but it's not robust.

**Fix**: Use an environment variable or config setting for the root directory.

---

### 35. `commands.py` `_drill_into_ticker` query vs display mismatch
**File**: `pickfeed/commands.py`  
**Line**: 210–228  

**Problem**: The function queries `get_recent_picks_for_ticker` with `since_hours=24*30`, but the displayed message says "last 30d". The query is correct, but the `get_recent_picks_for_ticker` function only looks for `sent_at` picks? No, it looks for all picks. But the display message doesn't filter by `sent_at`. Minor inconsistency.

---

## Architecture Observations

### Two Research Systems
The codebase has **two parallel research subsystems** that don't talk to each other:

1. **Filesystem-based** (`research.py`, `research_formatter.py`): Reads markdown files from `research/{ticker}/` with specific filenames. Used by WhatsApp commands.
2. **Database-based** (`generate_research.py`, `db.py`): Writes to `research_reports` table and `charts/{ticker}/`. Used by the ticker detail page and admin dashboard.

**Recommendation**: Consolidate on the DB-based system. The filesystem-based system was from the original "Swarm Stock Research" pipeline and is now orphaned. The `research.py` module should be rewritten to query the DB, or deleted.

### Two Dashboards
There are two HTML dashboards:
1. `dashboard.html` — Dark theme, hardcoded GSIT data, served at `/`. Orphaned.
2. `admin.html` — Light theme, dynamic picks table, served at `/admin`. The active surface.

**Recommendation**: Redirect `/` to `/admin` or replace `dashboard.html` with a dynamic version that fetches from the API.

### HTMLResponses vs PlainTextResponse
All three HTML-serving endpoints (`/`, `/admin`, `/ticker/{ticker}`) use `PlainTextResponse`. This is semantically wrong and may cause issues with some proxies or browsers.

---

## Remediation Priority Matrix

| Priority | Issue | File | Effort |
|----------|-------|------|--------|
| 1 | Fix `handle_message` signature mismatch | `webhook.py`, `commands.py` | Small |
| 2 | Fix missing `get_member_role` | `db.py` | Tiny |
| 3 | Fix `generatePriceCurve` undefined `research` | `ticker.html` | Tiny |
| 4 | Connect WhatsApp research to DB | `commands.py`, `research.py` | Medium |
| 5 | Fix CSV export `skipped_at` → `skipped` | `admin.html` | Tiny |
| 6 | Fix `parse_pct` suffix conversion | `generate_research.py` | Small |
| 7 | Fix `yMin` hardcoded to 60 | `ticker.html` | Tiny |
| 8 | Add User-Agent to `_fetch_stock_data` | `generate_research.py` | Tiny |
| 9 | Fix hardcoded month labels | `ticker.html` | Small |
| 10 | Fix ticker regex for alphanumeric | `extractor.py`, `commands.py` | Small |
| 11 | Add bounded cache cleanup | `webhook.py` | Small |
| 12 | Fix fire-and-forget tasks | `poller.py` | Small |
| 13 | Add `scenario_history` table | `schema.sql` | Small |
| 14 | Fix `HTMLResponse` | `webhook.py` | Tiny |
| 15 | Redirect `/` to `/admin` | `webhook.py` | Tiny |
| 16 | Add basic auth to `/admin` | `webhook.py` | Medium |
| 17 | Add server-side pagination | `db.py`, `webhook.py` | Medium |
| 18 | Add rate limiting | `webhook.py` | Medium |
| 19 | Add DB migration system | `db.py` | Medium |
| 20 | Remove or consolidate `dashboard.html` | `dashboard.html` | Small |

---

*End of audit report.*
