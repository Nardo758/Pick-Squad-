"""Async Postgres pool and queries.

All queries used by the app live here. Modules call these functions rather than
talking to asyncpg directly so the SQL stays in one place.
"""
import pathlib
from typing import Optional

import asyncpg

from .config import get_settings


_pool: Optional[asyncpg.Pool] = None


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        settings = get_settings()
        _pool = await asyncpg.create_pool(
            settings.database_url, min_size=1, max_size=10
        )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def init_schema() -> None:
    """Create tables from schema.sql if they don't exist."""
    schema_path = pathlib.Path(__file__).resolve().parents[1] / "schema.sql"
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(schema_path.read_text())


# ---------- Workspaces ----------

async def get_or_create_workspace(group_id: str, name: str = "Default") -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM workspaces WHERE whatsapp_group_id = $1", group_id
        )
        if row is None:
            row = await conn.fetchrow(
                """INSERT INTO workspaces (name, whatsapp_group_id)
                   VALUES ($1, $2) RETURNING *""",
                name, group_id,
            )
        return dict(row)


async def list_workspaces() -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM workspaces")
        return [dict(r) for r in rows]


# ---------- Tracked accounts ----------

async def list_tracked_accounts_with_stats(
    workspace_id: int, include_paused: bool = True
) -> list[dict]:
    """Return tracked accounts with pick count and last tweet time."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT
                   a.id,
                   a.handle,
                   a.paused,
                   a.last_tweet_id,
                   a.created_at,
                   COUNT(p.id) AS pick_count,
                   MAX(p.created_at) AS last_pick_at
               FROM tracked_accounts a
               LEFT JOIN picks p ON p.account_id = a.id
               WHERE a.workspace_id = $1
                 AND (a.paused = FALSE OR $2)
               GROUP BY a.id
               ORDER BY a.handle""",
            workspace_id, include_paused,
        )
        return [dict(r) for r in rows]


async def add_tracked_account(workspace_id: int, handle: str) -> Optional[dict]:
    handle = handle.lstrip("@").lower()
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO tracked_accounts (workspace_id, handle)
               VALUES ($1, $2)
               ON CONFLICT (workspace_id, handle) DO NOTHING
               RETURNING *""",
            workspace_id, handle,
        )
        return dict(row) if row else None


async def list_tracked_accounts(
    workspace_id: int, include_paused: bool = True
) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        if include_paused:
            rows = await conn.fetch(
                """SELECT * FROM tracked_accounts
                   WHERE workspace_id = $1 ORDER BY handle""",
                workspace_id,
            )
        else:
            rows = await conn.fetch(
                """SELECT * FROM tracked_accounts
                   WHERE workspace_id = $1 AND NOT paused
                   ORDER BY handle""",
                workspace_id,
            )
        return [dict(r) for r in rows]


async def set_account_paused(
    workspace_id: int, handle: str, paused: bool
) -> bool:
    handle = handle.lstrip("@").lower()
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            """UPDATE tracked_accounts SET paused = $1
               WHERE workspace_id = $2 AND handle = $3""",
            paused, workspace_id, handle,
        )
        # asyncpg returns "UPDATE N"
        return result.endswith(" 1")


async def update_last_tweet_id(account_id: int, tweet_id: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE tracked_accounts SET last_tweet_id = $1 WHERE id = $2",
            tweet_id, account_id,
        )


# ---------- Posts & picks ----------

async def save_raw_post(
    account_id: int, tweet_id: str, text: str, posted_at, url: str
) -> Optional[int]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO raw_posts (account_id, tweet_id, text, posted_at, url)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (tweet_id) DO NOTHING
               RETURNING id""",
            account_id, tweet_id, text, posted_at, url,
        )
        return row["id"] if row else None


async def save_pick(
    post_id: int, account_id: int, workspace_id: int,
    ticker: str, direction: str, conviction: str,
    timeframe: str, rationale: str,
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO picks
                 (post_id, account_id, workspace_id, ticker, direction,
                  conviction, timeframe, rationale)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
               RETURNING *""",
            post_id, account_id, workspace_id, ticker, direction,
            conviction, timeframe, rationale,
        )
        return dict(row)


async def mark_pick_sent(pick_id: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE picks SET sent_at = NOW() WHERE id = $1", pick_id
        )


async def mark_pick_skipped(pick_id: int, reason: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE picks SET skipped = TRUE, skip_reason = $1 WHERE id = $2",
            reason, pick_id,
        )


# ────────────────────────────────────────────────────────────────────────────
# Research reports (Swarm Stock Research cache)
# ────────────────────────────────────────────────────────────────────────────

async def get_research_report(ticker: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM research_reports WHERE ticker = $1", ticker.upper()
        )
        return dict(row) if row else None


async def save_research_report(
    ticker: str,
    current_price: float,
    fair_value_low: float,
    fair_value_high: float,
    margin_of_safety: float,
    verdict: str,
    market_cap: str,
    revenue_ttm: str,
    gross_margin: str,
    net_margin: str,
    cash: str,
    debt: str,
    short_interest: str,
    analyst_rating: str,
    scenario_prob_weighted: float,
    scenario_bear: float,
    scenario_base: float,
    scenario_bull: float,
    chart_value_vs_price: str,
    chart_multiple_radar: str,
    chart_health_heatmap: str,
    chart_scenarios: str,
    chart_mos_gauge: str,
) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """INSERT INTO research_reports (
                ticker, current_price, fair_value_low, fair_value_high,
                margin_of_safety, verdict, market_cap, revenue_ttm,
                gross_margin, net_margin, cash, debt, short_interest,
                analyst_rating, scenario_prob_weighted, scenario_bear,
                scenario_base, scenario_bull, chart_value_vs_price,
                chart_multiple_radar, chart_health_heatmap, chart_scenarios,
                chart_mos_gauge
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12,
                      $13, $14, $15, $16, $17, $18, $19, $20, $21, $22)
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
            RETURNING *""",
            ticker.upper(), current_price, fair_value_low, fair_value_high,
            margin_of_safety, verdict, market_cap, revenue_ttm,
            gross_margin, net_margin, cash, debt, short_interest,
            analyst_rating, scenario_prob_weighted, scenario_bear,
            scenario_base, scenario_bull, chart_value_vs_price,
            chart_multiple_radar, chart_health_heatmap, chart_scenarios,
            chart_mos_gauge,
        )
        return dict(row)


async def get_recent_picks_for_ticker(
    workspace_id: int, ticker: str, since_hours: int = 24
) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT p.*, a.handle FROM picks p
               JOIN tracked_accounts a ON a.id = p.account_id
               WHERE p.workspace_id = $1
                 AND p.ticker = $2
                 AND p.created_at > NOW() - make_interval(hours => $3)
               ORDER BY p.created_at DESC""",
            workspace_id, ticker.upper(), since_hours,
        )
        return [dict(r) for r in rows]


async def get_picks_today(workspace_id: int) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT p.*, a.handle FROM picks p
               JOIN tracked_accounts a ON a.id = p.account_id
               WHERE p.workspace_id = $1
                 AND p.created_at::date = NOW()::date
               ORDER BY p.created_at DESC""",
            workspace_id,
        )
        return [dict(r) for r in rows]


async def get_recent_picks(workspace_id: int, limit: int = 10) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT p.*, a.handle FROM picks p
               JOIN tracked_accounts a ON a.id = p.account_id
               WHERE p.workspace_id = $1 AND p.sent_at IS NOT NULL
               ORDER BY p.created_at DESC
               LIMIT $2""",
            workspace_id, limit,
        )
        return [dict(r) for r in rows]


# ---------- Members ----------

async def get_all_picks(limit: int = 200, ticker: str = None) -> list[dict]:
    """Return all picks with account details for admin dashboard."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if ticker:
            rows = await conn.fetch(
                """SELECT
                    p.id,
                    p.ticker,
                    p.direction,
                    p.conviction,
                    p.timeframe,
                    p.rationale,
                    p.sent_at,
                    p.skipped,
                    p.skip_reason,
                    p.created_at,
                    a.handle AS account_handle
                   FROM picks p
                   JOIN tracked_accounts a ON a.id = p.account_id
                   WHERE p.ticker ILIKE $1
                   ORDER BY p.created_at DESC
                   LIMIT $2""",
                ticker, limit,
            )
        else:
            rows = await conn.fetch(
                """SELECT
                    p.id,
                    p.ticker,
                    p.direction,
                    p.conviction,
                    p.timeframe,
                    p.rationale,
                    p.sent_at,
                    p.skipped,
                    p.skip_reason,
                    p.created_at,
                    a.handle AS account_handle
                   FROM picks p
                   JOIN tracked_accounts a ON a.id = p.account_id
                   ORDER BY p.created_at DESC
                   LIMIT $1""",
                limit,
            )
        return [dict(r) for r in rows]


async def get_admin_stats() -> dict:
    """Dashboard stats for the admin page."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        picks_week = await conn.fetchval(
            """SELECT COUNT(*) FROM picks
               WHERE created_at > NOW() - INTERVAL '7 days'"""
        )
        sent = await conn.fetchval(
            """SELECT COUNT(*) FROM picks WHERE sent_at IS NOT NULL"""
        )
        skipped = await conn.fetchval(
            """SELECT COUNT(*) FROM picks WHERE skipped = TRUE"""
        )
        tweets = await conn.fetchval(
            """SELECT COUNT(*) FROM raw_posts
               WHERE fetched_at > NOW() - INTERVAL '7 days'"""
        )
        accounts = await conn.fetchval(
            """SELECT COUNT(*) FROM tracked_accounts WHERE paused = FALSE"""
        )
        return {
            "picks_this_week": picks_week or 0,
            "sent": sent or 0,
            "skipped": skipped or 0,
            "tweets_scanned": tweets or 0,
            "accounts": accounts or 0,
        }


async def get_member_role(workspace_id: int, whatsapp_id: str) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT role FROM members WHERE workspace_id = $1 AND whatsapp_id = $2",
            workspace_id,
            whatsapp_id,
        )
        return row["role"] if row else None


async def upsert_member(
    workspace_id: int, whatsapp_id: str,
    display_name: str, role: str = "viewer",
) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """INSERT INTO members (workspace_id, whatsapp_id, display_name, role)
               VALUES ($1, $2, $3, $4)
               ON CONFLICT (workspace_id, whatsapp_id) DO NOTHING""",
            workspace_id, whatsapp_id, display_name, role,
        )
