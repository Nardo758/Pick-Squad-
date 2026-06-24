# PostgreSQL Windows Install — 10 Minutes

## Step 1: Download & Install

1. Go to https://www.postgresql.org/download/windows/
2. Click **"Download the installer"** (EnterpriseDB)
3. Run the installer:
   - **Version**: 16.x (latest stable)
   - **Components**: PostgreSQL Server + pgAdmin 4 + Command Line Tools (keep defaults)
   - **Password**: `pickfeed` (or whatever you want — write it down)
   - **Port**: `5432` (default)
   - **Locale**: default

The installer adds Postgres to your Windows services automatically.

---

## Step 2: Verify the Service is Running

```powershell
# PowerShell — check if the service is running
Get-Service -Name "postgresql*"
```

You should see `Running` status. If not:

```powershell
Start-Service -Name "postgresql-x64-16"
```

---

## Step 3: Create the Database & User

Open **pgAdmin 4** (installed with Postgres) or use **SQL Shell (psql)** from the Start menu.

### Option A: pgAdmin 4 (GUI — easiest)

1. Open pgAdmin 4 from Start Menu
2. Connect to `PostgreSQL 16` with the password you set
3. Right-click **Databases** → **Create** → **Database**
   - Name: `pickfeed`
   - Owner: `postgres`
4. Right-click **Login/Group Roles** → **Create** → **Login/Group Role**
   - Name: `pickfeed`
   - Password: `pickfeed`
   - Privileges: **Can login?** ✅ Yes, **Superuser** ✅ Yes (for simplicity)

### Option B: psql (Command Line — faster)

Open **SQL Shell (psql)** from the Start Menu, then run:

```sql
CREATE DATABASE pickfeed;
CREATE USER pickfeed WITH PASSWORD 'pickfeed';
GRANT ALL PRIVILEGES ON DATABASE pickfeed TO pickfeed;
ALTER DATABASE pickfeed OWNER TO pickfeed;
\q
```

---

## Step 4: Update Your `.env` File

Open `C:\Users\Leons' Computer 2\Documents\Pick Squad\.env` and make sure this line is correct:

```env
DATABASE_URL=postgresql://pickfeed:pickfeed@localhost:5432/pickfeed
```

If you used a different password during install, change it here.

---

## Step 5: Test the Connection

```bash
cd "C:\Users\Leons' Computer 2\Documents\Pick Squad"

# Activate your virtual environment
source .venv/Scripts/activate

# Run a quick test
python -c "import asyncpg; import asyncio; async def test(): conn = await asyncpg.connect('postgresql://pickfeed:pickfeed@localhost:5432/pickfeed'); print('✅ Connected to Postgres'); await conn.close(); asyncio.run(test())"
```

If you see `✅ Connected to Postgres`, you're done.

---

## Step 6: Start the Bot

```bash
source .venv/Scripts/activate
python -m main
```

The app will:
1. Auto-create all tables from `schema.sql` on first run
2. Start the webhook server on port 8000
3. Start the Twitter poller

You should see:
```
INFO  · Schema initialized
INFO  · Started server process [pid]
INFO  · Uvicorn running on http://0.0.0.0:8000
```

---

## Quick Troubleshooting

| Problem | Fix |
|---------|-----|
| "Connection refused" | Postgres service isn't running. Open Services app → start `postgresql-x64-16` |
| "password authentication failed" | Wrong password in `.env`. Check what you set during install |
| "database 'pickfeed' does not exist" | Run the CREATE DATABASE steps above |
| Port 5432 already in use | Another Postgres instance is running. Change port in `.env` to 5433 and update `postgresql.conf` |
| pgAdmin won't open | Use psql command line instead — it's faster anyway |

---

## Next: ngrok for WhatsApp Webhook (Optional)

If you want the bot to receive messages from WhatsApp (not just send):

1. Download ngrok from https://ngrok.com/download
2. Add to PATH
3. Run: `ngrok http 8000`
4. Copy the HTTPS URL (e.g., `https://abc123.ngrok.io`)
5. In Meta Developer Dashboard → WhatsApp → Configuration → Webhook URL: `https://abc123.ngrok.io/webhook`
6. Verify token: must match `WHATSAPP_VERIFY_TOKEN` in your `.env`

Without ngrok, the bot **can still send research cards** — you just can't receive replies or commands from the group.

---

*Ready in 10 minutes. If you hit any error, paste the exact message and I'll fix it.*
