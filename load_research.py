import asyncio
from pickfeed.db import get_pool

async def load_research():
    pool = await get_pool()
    async with pool.acquire() as conn:
        existing = await conn.fetchval('SELECT id FROM research_reports WHERE ticker = $1', 'GSIT')
        if existing:
            print('GSIT research already in database')
            return
        
        await conn.execute('''
            INSERT INTO research_reports (
                ticker, current_price, fair_value_low, fair_value_high, margin_of_safety,
                verdict, market_cap, revenue_ttm, gross_margin, net_margin,
                cash, debt, short_interest, analyst_rating,
                scenario_prob_weighted, scenario_bear, scenario_base, scenario_bull,
                chart_value_vs_price, chart_multiple_radar, chart_health_heatmap,
                chart_scenarios, chart_mos_gauge
            ) VALUES (
                'GSIT', 7.76, 3.50, 5.00, -56.0,
                'AVOID', '$280M', '$25.1M', '54.5%', '-52.7%',
                '$67.21M', '$8.47M', '26.5%', 'Sell',
                4.98, 1.50, 4.00, 10.00,
                'chart_01_value_vs_price.png', 'chart_02_multiple_radar.png', 'chart_03_health_heatmap.png',
                'chart_04_scenarios.png', 'chart_05_mos_gauge.png'
            )
        ''')
        print('GSIT research loaded into database')

asyncio.run(load_research())
