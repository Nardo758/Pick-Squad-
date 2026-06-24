# PickFeed

Stock pick tracker that watches X accounts, extracts structured picks with Claude, and pushes them to a WhatsApp group. Includes `@scout` — an in-chat AI assistant with read access to your picks database.

## What it does

1. Polls a curated set of X accounts every 5 minutes using a logged-in (burner) session via `twikit`
2. Sends each new tweet through Claude to decide whether it's a stock pick and extract `{ticker, direction, conviction, timeframe, rationale}`
3. Dedupes (same ticker, same account, within 24h) and filters by conviction threshold
4. Posts surviving picks to your WhatsApp group via Meta's Cloud API
5. Listens for slash commands and `@scout` questions in the same group and replies inline

## Architecture

```
                 ┌──────────────────┐
   schedule ───▶ │  poller.py       │ ──▶ extractor.py (Claude)
                 │  every 5 min     │       │
                 └──────────────────┘       ▼
                                       dedup + filter
                                            │
                                            ▼
                                       whatsapp.py ──▶ Cloud API ──▶ group
                                            ▲
   incoming ──▶ webhook.py ──▶ commands.py ─┤
                                            ▼
                                       scout.py (Claude + tools)
```

Files:

- `src/pickfeed/twitter.py` — `twikit` poller, persists cookies between runs
- `src/pickfeed/extractor.py` — Claude prompt that returns structured picks or null
- `src/pickfeed/scout.py` — Claude with tool access to the picks DB for natural-language Q&A
- `src/pickfeed/whatsapp.py` — Cloud API client (send text, interactive buttons, verify signatures)
- `src/pickfeed/commands.py` — parses messages, dispatches `/add`, `/list`, `/picks`, `$TICKER`, `@scout`
- `src/pickfeed/poller.py` — recurring poll → extract → distribute loop
- `src/pickfeed/webhook.py` — FastAPI app receiving WhatsApp webhooks
- `src/pickfeed/main.py` — runs poller + webhook in one process

Phase 1 implements the daily-use commands. Baskets, role grants, and scheduled basket posts are deferred to Phase 2.

## Setup

### 1. Prereqs
- Python 3.11+
- Postgres 14+ (docker-compose included)
- A burner X account (never use your real one)
- A Meta developer app with WhatsApp Cloud API enabled, a verified test number, and a webhook URL (use ngrok for local dev)

### 2. Install
```bash
git clone <your-repo> && cd pickfeed
python -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env  # fill in real values
```

### 3. Postgres
```bash
docker compose up -d postgres
# or use your own postgres and put the URL in DATABASE_URL
```
Schema is applied automatically on first run via `init_schema()`.

### 4. WhatsApp webhook
- In your Meta app dashboard, set the webhook URL to `https://your-host/webhook`
- Verify token must match `WHATSAPP_VERIFY_TOKEN` in `.env`
- Subscribe to the `messages` field

For local dev:
```bash
ngrok http 8000
# put the ngrok URL into the Meta app dashboard
```

### 5. Run
```bash
python -m pickfeed.main
```

The poller starts immediately and the webhook listens on port 8000.

## First-time use in the group

1. Add the WhatsApp business number to your friend group
2. Send `/help` to confirm the bot is online
3. Send `/add @gemfinder` to track your first account
4. Within 24h you should see picks arrive

The first member to message the bot becomes the owner (TODO: enforce — currently all new members default to `viewer`; promote yourself manually via the DB until Phase 2).

## Cost notes

- **twikit**: free, but uses your burner account's rate limits. Don't poll faster than every 5 min, and warm up new burners by browsing manually for a day or two before pointing the scraper at them.
- **Claude API**: each tweet evaluated costs ~$0.001–0.005 with Sonnet 4.6. At ~200 tweets/day across 20 accounts, expect a few cents/day. Configurable via `EXTRACTOR_MODEL`/`SCOUT_MODEL`.
- **WhatsApp Cloud API**: free for the first 1000 service conversations/month; per-message fees after.

## Known limitations of Phase 1

- No `/basket *` commands yet — Phase 2
- No `/grant @user editor` in chat — edit `members.role` in the DB to promote a friend
- `@scout` reads the picks DB but doesn't fetch live market data
- WhatsApp group support has some quirks — see comments in `webhook.py`
- No exponential backoff on failed sends; one failure means one missed pick
- twikit's API may drift; if extractions stop arriving, check the X poller logs first

## Roadmap

**Phase 2**: basket views (server-rendered table images via Playwright), `/basket auto <theme>` with Claude-driven composition, role grants via chat, scheduled basket posts, weekly digest.

**Phase 3**: web dashboard for prompt tuning and pick history, market data integration (Polygon or Tiingo), alert rules, optional Telegram bot, multi-workspace.

## Project layout

```
pickfeed/
├── README.md
├── pyproject.toml
├── schema.sql
├── .env.example
├── .gitignore
├── Dockerfile
├── docker-compose.yml
└── src/
    └── pickfeed/
        ├── __init__.py
        ├── config.py
        ├── db.py
        ├── twitter.py
        ├── extractor.py
        ├── whatsapp.py
        ├── commands.py
        ├── scout.py
        ├── poller.py
        ├── webhook.py
        └── main.py
```
