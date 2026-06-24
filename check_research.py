import asyncio
from pickfeed.db import get_pool

async def check():
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow('SELECT * FROM research_reports WHERE ticker = $1', 'NVDA')
        if row:
            print('NVDA research loaded:')
            for k, v in dict(row).items():
                print(f'  {k}: {v}')
        else:
            print('No NVDA research found')

asyncio.run(check())
