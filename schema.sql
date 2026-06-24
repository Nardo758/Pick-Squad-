-- PickFeed schema. Applied automatically on app startup via db.init_schema().

CREATE TABLE IF NOT EXISTS workspaces (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    whatsapp_group_id TEXT UNIQUE NOT NULL,
    quiet_hours TEXT,                          -- e.g. "22-7"
    min_conviction TEXT NOT NULL DEFAULT 'low',-- 'low' | 'medium' | 'high'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS members (
    id SERIAL PRIMARY KEY,
    workspace_id INT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    whatsapp_id TEXT NOT NULL,
    display_name TEXT,
    role TEXT NOT NULL DEFAULT 'viewer',       -- 'owner' | 'editor' | 'viewer'
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, whatsapp_id)
);

CREATE TABLE IF NOT EXISTS tracked_accounts (
    id SERIAL PRIMARY KEY,
    workspace_id INT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    handle TEXT NOT NULL,                      -- lowercase, no @
    x_user_id TEXT,                            -- cached after first fetch
    last_tweet_id TEXT,                        -- cursor
    paused BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (workspace_id, handle)
);

CREATE TABLE IF NOT EXISTS raw_posts (
    id SERIAL PRIMARY KEY,
    account_id INT NOT NULL REFERENCES tracked_accounts(id) ON DELETE CASCADE,
    tweet_id TEXT UNIQUE NOT NULL,
    text TEXT NOT NULL,
    posted_at TIMESTAMPTZ NOT NULL,
    url TEXT,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS picks (
    id SERIAL PRIMARY KEY,
    post_id INT NOT NULL REFERENCES raw_posts(id) ON DELETE CASCADE,
    account_id INT NOT NULL REFERENCES tracked_accounts(id) ON DELETE CASCADE,
    workspace_id INT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    ticker TEXT NOT NULL,                      -- uppercase, no $
    direction TEXT NOT NULL,                   -- 'long' | 'short' | 'neutral'
    conviction TEXT,                           -- 'low' | 'medium' | 'high'
    timeframe TEXT,
    rationale TEXT,
    sent_at TIMESTAMPTZ,
    skipped BOOLEAN NOT NULL DEFAULT FALSE,
    skip_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_picks_workspace_ticker ON picks(workspace_id, ticker);
CREATE INDEX IF NOT EXISTS idx_picks_created ON picks(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_raw_posts_account ON raw_posts(account_id, posted_at DESC);

-- ────────────────────────────────────────────────────────────────────
-- Research reports (Swarm Stock Research integration)
-- ────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS research_reports (
    id SERIAL PRIMARY KEY,
    ticker TEXT NOT NULL,
    current_price NUMERIC(10,2),
    fair_value_low NUMERIC(10,2),
    fair_value_high NUMERIC(10,2),
    margin_of_safety NUMERIC(6,2),            -- percent, e.g. -56.0
    verdict TEXT,                             -- e.g. "AVOID" | "SPECULATIVE" | "ACCUMULATE"
    market_cap TEXT,
    revenue_ttm TEXT,
    gross_margin TEXT,
    net_margin TEXT,
    cash TEXT,
    debt TEXT,
    short_interest TEXT,
    analyst_rating TEXT,
    scenario_prob_weighted NUMERIC(10,2),
    scenario_bear NUMERIC(10,2),
    scenario_base NUMERIC(10,2),
    scenario_bull NUMERIC(10,2),
    chart_value_vs_price TEXT,                -- filename
    chart_multiple_radar TEXT,
    chart_health_heatmap TEXT,
    chart_scenarios TEXT,
    chart_mos_gauge TEXT,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (ticker)
);

CREATE INDEX IF NOT EXISTS idx_research_ticker ON research_reports(ticker);
CREATE INDEX IF NOT EXISTS idx_research_generated ON research_reports(generated_at DESC);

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
