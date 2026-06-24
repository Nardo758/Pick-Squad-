import asyncio
from pickfeed.extractor import extract_pick, _extract_tickers

# Test manual ticker extraction first
text = 'Loading up on $AAPL here. Strong earnings $NVDA beat next week.'
tickers = _extract_tickers(text)
print(f'Extracted tickers: {tickers}')

async def test():
    r1 = await extract_pick('test_account', 'Loading up on $AAPL here. Strong earnings beat next week.')
    print(f'1. Buy signal: {r1}')
    
    r2 = await extract_pick('test_account', 'Interesting chart on $NVDA today. Resistance at $120 looking strong.')
    print(f'2. Commentary: {r2}')
    
    r3 = await extract_pick('test_account', 'Tesla $TSLA deliveries came in light this quarter.')
    print(f'3. News mention: {r3}')
    
    r4 = await extract_pick('test_account', 'Beautiful weather today!')
    print(f'4. No ticker: {r4}')
    
    r5 = await extract_pick('test_account', 'Comparing $AAPL vs $MSFT - both looking good but Apple has better AI story.')
    print(f'5. Multiple tickers: {r5}')

asyncio.run(test())
