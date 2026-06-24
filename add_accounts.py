import asyncio
from pickfeed.db import get_pool

async def add():
    pool = await get_pool()
    async with pool.acquire() as conn:
        ws = await conn.fetchrow("SELECT id FROM workspaces LIMIT 1")
        for handle in ["theAIportfplios", "ItsMichaelluu", "stockmknewz"]:
            await conn.execute(
                "INSERT INTO tracked_accounts (workspace_id, handle, paused) VALUES ($1, $2, FALSE) ON CONFLICT (workspace_id, handle) DO NOTHING",
                ws["id"], handle
            )
            print(f"Added @{handle}")

asyncio.run(add())
