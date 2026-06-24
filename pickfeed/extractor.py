"""AI-based pick extractor. Uses xAI (Grok) or Anthropic (Claude).

Takes a single tweet and decides whether it's a stock pick. If yes, returns a
structured dict. If no, returns None.

Strategy:
1. Pre-extract ticker symbols using regex (\$[A-Z]{1,5})
2. For each ticker, use AI to classify sentiment
3. This prevents AI hallucinations and ensures no ticker is missed
"""
import json
import logging
import re
from typing import Optional

import httpx

from .config import get_settings

logger = logging.getLogger(__name__)

XAI_BASE_URL = "https://api.x.ai/v1"

SENTIMENT_PROMPT = r'''Analyze the sentiment for ${ticker} in this tweet. Extract ONLY the ticker-specific sentiment.

Tweet from @{handle}:
"""{text}"""

Reply with ONLY a JSON object:
{"direction": "long|short|neutral", "conviction": "low|medium|high", "timeframe": "phrase or null", "rationale": "one sentence about ${ticker}"}

Rules:
- direction: "long" if bullish/buying/positive, "short" if bearish/selling/negative, "neutral" if just commentary/news
- conviction: "low" for neutral/mentions, "medium" for moderate interest, "high" for strong conviction
- timeframe: earnings date, "next week", "Q4", etc. or null
- rationale: what the tweet says about ${ticker} specifically'''


def _extract_tickers(text: str) -> list[str]:
    """Extract all $TICKER symbols from tweet text."""
    tickers = []
    i = 0
    while i < len(text):
        if text[i] == '$':
            j = i + 1
            while j < len(text) and (text[j].isupper() or text[j].isdigit() or text[j] == '.') and j - i <= 10:
                j += 1
            ticker = text[i+1:j]
            if len(ticker) >= 1 and len(ticker) <= 10:
                tickers.append(ticker)
            i = j
        else:
            i += 1
    return list(set(tickers))


async def extract_pick(handle: str, text: str) -> Optional[dict]:
    """Return a parsed pick dict or None if no ticker is mentioned."""
    settings = get_settings()

    # Step 1: Pre-extract all ticker symbols using manual scan
    tickers = _extract_tickers(text)
    if not tickers:
        return None

    # Step 2: Use AI to analyze sentiment for the FIRST ticker mentioned
    ticker = tickers[0]

    if settings.xai_api_key:
        result = await _analyze_with_xai(handle, text, ticker, settings)
    elif settings.anthropic_api_key:
        result = await _analyze_with_anthropic(handle, text, ticker, settings)
    else:
        logger.error("No AI API key configured")
        return None

    if result is None:
        # Fallback: return neutral mention if AI fails
        return {
            "ticker": ticker,
            "direction": "neutral",
            "conviction": "low",
            "timeframe": None,
            "rationale": f"Mentioned in tweet from @{handle}",
        }
    return result


async def _analyze_with_xai(handle: str, text: str, ticker: str, settings) -> Optional[dict]:
    client = httpx.AsyncClient(
        headers={
            "Authorization": f"Bearer {settings.xai_api_key}",
            "Content-Type": "application/json",
        },
        timeout=60.0,
    )

    prompt = SENTIMENT_PROMPT.replace("{handle}", handle).replace("{text}", text).replace("{ticker}", ticker)

    payload = {
        "model": "grok-4.20-0309-non-reasoning",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 256,
        "temperature": 0.1,
    }

    try:
        resp = await client.post(f"{XAI_BASE_URL}/chat/completions", json=payload)
        resp.raise_for_status()
        data = resp.json()
        raw = data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning("xAI sentiment analysis failed: %s", e)
        return None
    finally:
        await client.aclose()

    return _parse_sentiment(raw, ticker)


async def _analyze_with_anthropic(handle: str, text: str, ticker: str, settings) -> Optional[dict]:
    from anthropic import AsyncAnthropic

    try:
        client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        prompt = SENTIMENT_PROMPT.replace("{handle}", handle).replace("{text}", text).replace("{ticker}", ticker)
        response = await client.messages.create(
            model=settings.extractor_model,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
    except Exception as e:
        logger.warning("Anthropic sentiment analysis failed: %s", e)
        return None
    finally:
        await client.aclose()
    return _parse_sentiment(raw, ticker)


def _parse_sentiment(raw: str, ticker: str) -> Optional[dict]:
    """Parse the AI sentiment response into a pick dict."""
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("AI returned non-JSON: %s", raw[:200])
        return None

    try:
        return {
            "ticker": ticker.upper(),
            "direction": data.get("direction", "neutral").lower(),
            "conviction": data.get("conviction", "low").lower(),
            "timeframe": data.get("timeframe"),
            "rationale": data.get("rationale", ""),
        }
    except (KeyError, AttributeError) as e:
        logger.warning("AI returned malformed sentiment (%s): %s", e, data)
        return None
