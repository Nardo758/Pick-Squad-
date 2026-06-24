# Windows Installation Guide — PickFeed + Swarm Stock Research

## Prerequisites

1. **Python 3.11+** (with `uv` already installed — confirmed at v0.11.17)
2. **PostgreSQL 14+** (required by the app; no Docker available)
3. **Git** (for cloning, already available)
4. **ngrok** (for WhatsApp webhook tunneling during dev)

---

## Step 1: Install PostgreSQL

### Option A: Download Installer (Recommended)

1. Go to https://www.postgresql.org/download/windows/
2. Download the latest installer (EnterpriseDB)
3. Run it with defaults:
   - Password: `pickfeed` (or any password you remember)
   - Port: `5432`
   - Locale: default
4. After install, `psql` will be available. Add `C:\Program Files\PostgreSQL\16\bin` to your PATH if needed.

### Option B: Chocolatey (if you have it)

```powershell
choco install postgresql
```

### Verify Postgres

```bash
psql --version
```

### Create the database

```bash
psql -U postgres -c "CREATE DATABASE pickfeed;"
psql -U postgres -c "CREATE USER pickfeed WITH PASSWORD 'pickfeed';"
psql -U postgres -c "GRANT ALL PRIVILEGES ON DATABASE pickfeed TO pickfeed;"
```

---

## Step 2: Install Project Dependencies

```bash
cd "C:\Users\Leons' Computer 2\Documents\Pick Squad"

# Create a virtual environment
uv venv .venv

# Activate it (Git Bash on Windows)
source .venv/Scripts/activate

# Or PowerShell:
# .venv\Scripts\Activate.ps1

# Install dependencies
uv pip install -e .
```

This installs:
- FastAPI + Uvicorn (webhook server)
- asyncpg (Postgres)
- httpx (WhatsApp API + HTTP clients)
- anthropic (Claude for Scout + extractor)
- twikit (X/Twitter polling)
- aiofiles (image uploads)
- pydantic-settings (env config)

### Verify Installation

```bash
python -c "import fastapi; import asyncpg; import anthropic; print('All OK')"
```

---

## Step 3: Environment Setup

Copy the template and fill in your real credentials:

```bash
cp .env.example .env
```

Edit `.env`:

```env
# Postgres (use the password you set during install)
DATABASE_URL=postgresql://pickfeed:pickfeed@localhost:5432/pickfeed

# Anthropic — get from https://console.anthropic.com/
ANTHROPIC_API_KEY=sk-ant-...
EXTRACTOR_MODEL=claude-sonnet-4-6
SCOUT_MODEL=claude-sonnet-4-6

# X — create a BURNER account, never use your real one
X_USERNAME=your_burner
X_EMAIL=your_burner@email.com
X_PASSWORD=your_burner_password
X_COOKIES_PATH=./x_cookies.json

# WhatsApp Cloud API — get from Meta Developer Dashboard
# https://developers.facebook.com/docs/whatsapp/cloud-api/get-started
WHATSAPP_PHONE_NUMBER_ID=123456789012345
WHATSAPP_ACCESS_TOKEN=EAAXxxxx...
WHATSAPP_VERIFY_TOKEN=any_random_string_you_choose
WHATSAPP_APP_SECRET=your_app_secret_from_meta_dashboard

# Polling
POLL_INTERVAL_SECONDS=300

# Webhook server
WEBHOOK_HOST=0.0.0.0
WEBHOOK_PORT=8000
```

---

## Step 4: Start the Application

```bash
# Activate the environment (if not already active)
source .venv/Scripts/activate

# Run the app
python -m main
```

You should see:
```
INFO  · Schema initialized
INFO  · Started server process [pid]
INFO  · Waiting for application startup
INFO  · Application startup complete
INFO  · Uvicorn running on http://0.0.0.0:8000
```

---

## Step 5: WhatsApp Webhook Setup (for chat integration)

### Install ngrok

Download from https://ngrok.com/download and add to PATH.

### Start the tunnel

```bash
ngrok http 8000
```

Copy the HTTPS URL (e.g., `https://abc123.ngrok.io`).

### Configure Meta App

1. Go to https://developers.facebook.com/apps
2. Select your WhatsApp app → WhatsApp → Configuration
3. Set webhook URL: `https://abc123.ngrok.io/webhook`
4. Verify token: must match `WHATSAPP_VERIFY_TOKEN` in `.env`
5. Subscribe to `messages` field
6. Add your test phone number to the group

---

## Step 6: Test the Research Feature (No WhatsApp Needed)

If you just want to see the research output without WhatsApp:

```bash
# Open the HTML dashboard (created in the next step)
start "C:\Users\Leons' Computer 2\Documents\Pick Squad\dashboard.html"

# Or serve it with a local server for full interactivity
python -m http.server 8080 --directory "C:\Users\Leons' Computer 2\Documents\Pick Squad"
# Then open http://localhost:8080/dashboard.html
```

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `ModuleNotFoundError` | Run `uv pip install -e .` again |
| Postgres connection refused | Make sure PostgreSQL service is running (Services app → start `postgresql-x64-16`) |
| `asyncpg` fails on Windows | This is normal; it works fine on Windows with the correct Postgres install |
| WhatsApp messages not arriving | Check ngrok URL is correct and Meta webhook is verified |
| X polling fails | Log into the burner account manually in a browser first, then run the app |

---

## Optional: SQLite Mode (No Postgres Required)

If you want to test without installing Postgres, create a `db_sqlite.py` fallback that uses `aiosqlite`. The app will work with reduced concurrency but all features except the research cache table will function. This is useful for quick demos.

*(See `db_sqlite.py` if you need this — not included in default setup.)*

---

*Generated 2026-06-16 for PickFeed local installation.*
