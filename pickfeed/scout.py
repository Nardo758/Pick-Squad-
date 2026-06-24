"""@scout — natural language assistant.

Claude with tool access to the picks DB. When a friend asks a question, Claude
decides which tools to call (often multiple in sequence), then synthesizes a
short answer. The tool-use loop runs until Claude returns end_turn, with a
small iteration cap to bound cost.
"""
import json
import logging
from datetime import datetime, date

from anthropic import AsyncAnthropic

from . import db
from .config import get_settings

logger = logging.getLogger(__name__)


SCOUT_SYSTEM = """You are Scout, the analytical assistant inside a small group chat where friends share stock picks from tracked X accounts.

You have read-only access to the picks database via the tools provided. When a friend asks a question, decide which tools to call (often more than one), then synthesize a concise answer.

Style:
- Short and conversational. No preamble like "Great question!".
- Use $TICKER and @handle formatting.
- If you don't have enough data to answer, say so plainly.
- Numbers matter — be precise about counts and dates.
- One paragraph max unless the question genuinely requires a list."""


SCOUT_TOOLS = [
    {
        "name": "get_picks_today",
        "description": "Get all picks made today in this workspace.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_recent_picks",
        "description": "Get the most recent picks across all tracked accounts.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "get_picks_for_ticker",
        "description": (
            "Get all picks for a specific ticker symbol in the last N hours. "
            "Default is 168 hours (one week)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Ticker symbol, no $"},
                "hours": {"type": "integer", "default": 168},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "list_tracked_accounts",
        "description": "List all tracked X accounts in this workspace.",
        "input_schema": {"type": "object", "properties": {}},
    },
]


async def _call_tool(workspace_id: int, name: str, args: dict):
    if name == "get_picks_today":
        return await db.get_picks_today(workspace_id)
    if name == "get_recent_picks":
        return await db.get_recent_picks(workspace_id, limit=args.get("limit", 20))
    if name == "get_picks_for_ticker":
        return await db.get_recent_picks_for_ticker(
            workspace_id, args["ticker"], since_hours=args.get("hours", 168)
        )
    if name == "list_tracked_accounts":
        return await db.list_tracked_accounts(workspace_id)
    return {"error": f"Unknown tool: {name}"}


def _serialize(obj):
    """Make asyncpg rows JSON-serializable for Claude."""
    if isinstance(obj, list):
        return [_serialize(o) for o in obj]
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    return obj


async def answer_scout_question(
    workspace_id: int, question: str, max_iters: int = 4
) -> str:
    settings = get_settings()
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    messages: list[dict] = [{"role": "user", "content": question}]

    for _ in range(max_iters):
        response = await client.messages.create(
            model=settings.scout_model,
            max_tokens=1024,
            system=SCOUT_SYSTEM,
            tools=SCOUT_TOOLS,
            messages=messages,
        )

        if response.stop_reason == "end_turn":
            for block in response.content:
                if block.type == "text":
                    return block.text.strip()
            return "(Scout returned no text.)"

        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    try:
                        result = await _call_tool(workspace_id, block.name, block.input)
                    except Exception as e:
                        logger.exception("Tool %s failed", block.name)
                        result = {"error": str(e)}
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(_serialize(result)),
                    })
            messages.append({"role": "user", "content": tool_results})
            continue

        break

    return "Couldn't put together an answer this time — try rephrasing?"
