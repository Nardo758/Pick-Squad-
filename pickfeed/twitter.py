"""Official X API v2 client. Uses Bearer Token auth.

Free tier: 500 tweets/month (write-only)
Basic tier ($100/month): 10,000 tweets/month (read + write)

Uses GET /2/users/:id/tweets to fetch timeline posts.
"""
import logging
from typing import Optional
from urllib.parse import quote

import httpx
from datetime import datetime

from .config import get_settings

logger = logging.getLogger(__name__)

X_API_BASE = "https://api.x.com/2"


class TwitterClient:
    def __init__(self) -> None:
        self._bearer_token: Optional[str] = None
        self._client: Optional[httpx.AsyncClient] = None

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            settings = get_settings()
            self._bearer_token = settings.x_bearer_token
            self._client = httpx.AsyncClient(
                headers={
                    "Authorization": f"Bearer {self._bearer_token}",
                    "User-Agent": "PickFeed/1.0",
                },
                timeout=30.0,
            )
        return self._client

    async def login(self) -> None:
        """No-op for API v2 — Bearer Token is stateless."""
        if not self._bearer_token:
            settings = get_settings()
            self._bearer_token = settings.x_bearer_token
        if not self._bearer_token:
            raise RuntimeError("No X_BEARER_TOKEN configured. Get one at developer.twitter.com")
        logger.info("Twitter API v2 client ready")

    async def _get_user_id(self, handle: str) -> Optional[str]:
        """Resolve a screen name to a user ID."""
        client = self._ensure_client()
        url = f"{X_API_BASE}/users/by/username/{quote(handle)}"
        try:
            resp = await client.get(url)
            if resp.status_code == 429:
                logger.warning("Rate limited on user lookup for @%s", handle)
                return None
            if resp.status_code == 401:
                logger.error("Invalid Bearer Token — check X_BEARER_TOKEN in .env")
                return None
            if resp.status_code == 403:
                logger.error("API access denied — upgrade to Basic tier at developer.twitter.com")
                return None
            resp.raise_for_status()
            data = resp.json()
            user_id = data.get("data", {}).get("id")
            if user_id:
                logger.info("Resolved @%s → user_id %s", handle, user_id)
            return user_id
        except Exception as e:
            logger.warning("Could not resolve @%s: %s", handle, e)
            return None

    async def get_new_tweets(
        self, handle: str, since_id: str | None = None
    ) -> list[dict]:
        """Return recent tweets from `handle`.

        Order: newest first. The poller reverses to oldest-first before processing.
        """
        user_id = await self._get_user_id(handle)
        if not user_id:
            return []

        client = self._ensure_client()
        url = f"{X_API_BASE}/users/{user_id}/tweets"
        params: dict = {
            "max_results": 20,
            "tweet.fields": "created_at,public_metrics,referenced_tweets",
            "exclude": "replies,retweets",
        }
        if since_id:
            params["since_id"] = since_id

        try:
            resp = await client.get(url, params=params)
            if resp.status_code == 429:
                logger.warning("Rate limited fetching tweets for @%s", handle)
                return []
            if resp.status_code == 403:
                logger.error("API access denied for @%s — upgrade to Basic tier", handle)
                return []
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.warning("Could not fetch tweets for @%s: %s", handle, e)
            return []

        tweets = data.get("data", [])
        results: list[dict] = []
        for t in tweets:
            tweet_id = t["id"]
            text = t.get("text", "")
            created_at = t.get("created_at")

            # Skip retweets (should already be excluded by 'exclude=retweets' param)
            referenced = t.get("referenced_tweets", [])
            if any(r.get("type") == "retweeted" for r in referenced):
                continue

            # Parse ISO datetime to Python datetime object
            posted_at = None
            if created_at:
                try:
                    posted_at = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%S.%fZ")
                except ValueError:
                    try:
                        posted_at = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ")
                    except ValueError:
                        posted_at = None

            results.append({
                "tweet_id": tweet_id,
                "text": text,
                "posted_at": posted_at,
                "url": f"https://x.com/{handle}/status/{tweet_id}",
                "x_user_id": user_id,
            })

        return results

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
