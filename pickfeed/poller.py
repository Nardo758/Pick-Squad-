"""Polls tracked accounts, extracts picks, dedupes, and sends to WhatsApp.

Runs as a background asyncio task in main.py. One iteration walks every
workspace, every active tracked account, processes new tweets oldest-to-newest,
and advances the last_tweet_id cursor at the end.
"""
import asyncio
import logging

from . import db
from .config import get_settings
from .extractor import extract_pick
from .twitter import TwitterClient
from .whatsapp import WhatsAppClient

logger = logging.getLogger(__name__)


CONVICTION_ORDER = {"low": 0, "medium": 1, "high": 2}

_research_tasks = set()


async def _generate_research_bg(ticker: str) -> None:
    """Background task: generate research for a ticker."""
    try:
        from generate_research import generate_research
        await generate_research(ticker)
    except Exception:
        logger.exception("Background research generation failed for %s", ticker)


def _schedule_research(ticker: str) -> None:
    task = asyncio.create_task(_generate_research_bg(ticker))
    _research_tasks.add(task)
    task.add_done_callback(lambda t: _research_tasks.discard(t))


async def poll_once(twitter: TwitterClient, wa: WhatsAppClient) -> None:
    """One pass: every workspace, every account, every new tweet."""
    workspaces = await db.list_workspaces()
    for ws in workspaces:
        await _poll_workspace(ws, twitter, wa)


async def _poll_workspace(
    workspace: dict, twitter: TwitterClient, wa: WhatsAppClient
) -> None:
    workspace_id = workspace["id"]
    group_id = workspace["whatsapp_group_id"]
    min_conviction = workspace.get("min_conviction") or "low"

    accounts = await db.list_tracked_accounts(workspace_id, include_paused=False)
    logger.info(
        "Polling workspace %s · %d active accounts", workspace["name"], len(accounts)
    )

    for acc in accounts:
        try:
            new_tweets = await twitter.get_new_tweets(
                acc["handle"], acc.get("last_tweet_id")
            )
        except Exception:
            logger.exception("Poll failed for @%s", acc["handle"])
            continue

        if not new_tweets:
            continue

        # Process oldest → newest so the cursor ends at the newest
        new_tweets.reverse()

        for tw in new_tweets:
            post_id = await db.save_raw_post(
                acc["id"], tw["tweet_id"], tw["text"], tw["posted_at"], tw["url"]
            )
            if post_id is None:
                continue  # already saved on a previous run

            try:
                pick = await extract_pick(acc["handle"], tw["text"])
            except Exception:
                logger.exception(
                    "Extraction failed for tweet %s", tw["tweet_id"]
                )
                continue

            if pick is None:
                continue

            if (
                CONVICTION_ORDER[pick["conviction"]]
                < CONVICTION_ORDER[min_conviction]
            ):
                logger.info(
                    "Skipped low-conviction pick %s from @%s",
                    pick["ticker"], acc["handle"],
                )
                continue

            saved = await db.save_pick(
                post_id=post_id,
                account_id=acc["id"],
                workspace_id=workspace_id,
                ticker=pick["ticker"],
                direction=pick["direction"],
                conviction=pick["conviction"],
                timeframe=pick["timeframe"] or "",
                rationale=pick["rationale"],
            )

            # Trigger background research generation if not already in DB
            try:
                existing = await db.get_research_report(pick["ticker"])
                if not existing:
                    logger.info("Auto-generating research for new ticker: %s", pick["ticker"])
                    _schedule_research(pick["ticker"])
            except Exception:
                logger.exception("Auto-research trigger failed for %s", pick["ticker"])

            # Dedup: same ticker, same account, within 24h, already sent
            recent = await db.get_recent_picks_for_ticker(
                workspace_id, pick["ticker"], since_hours=24
            )
            recent_sent_from_same_account = [
                p for p in recent
                if p["account_id"] == acc["id"]
                and p["id"] != saved["id"]
                and p["sent_at"] is not None
            ]
            if recent_sent_from_same_account:
                await db.mark_pick_skipped(
                    saved["id"], "duplicate within 24h"
                )
                continue

            try:
                await wa.send_pick_card(group_id, pick, acc["handle"])
                await db.mark_pick_sent(saved["id"])
                logger.info(
                    "Sent pick: $%s %s · @%s",
                    pick["ticker"], pick["direction"], acc["handle"],
                )
            except Exception:
                logger.exception("Send failed for pick %s", saved["id"])
                continue

        # Advance the cursor to the newest tweet seen (last after reverse)
        await db.update_last_tweet_id(acc["id"], new_tweets[-1]["tweet_id"])


async def run_poller_loop() -> None:
    settings = get_settings()
    twitter = TwitterClient()
    await twitter.login()
    wa = WhatsAppClient()

    logger.info(
        "Poller starting (interval=%ds)", settings.poll_interval_seconds
    )
    while True:
        try:
            await poll_once(twitter, wa)
        except Exception:
            logger.exception("Poll cycle failed")
        await asyncio.sleep(settings.poll_interval_seconds)
