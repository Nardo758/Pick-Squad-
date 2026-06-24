import re

text = 'Loading up on $AAPL here. Strong earnings $NVDA beat next week.'

print(f'Text: {text}')
print(f'Length: {len(text)}')
print(f'Contains $: {"$" in text}')

# Find all non-alphanumeric, non-space characters
for i, c in enumerate(text):
    if not c.isalpha() and not c.isspace():
        print(f'Index {i}: {repr(c)} ord={ord(c)}')

# Test regex patterns
patterns = [
    r'\$([A-Z]{1,5})',
    r'\$([A-Z]{1,5})\b',
]

for p in patterns:
    matches = re.findall(p, text)
    print(f'Pattern {p}: {matches}')

# Manual extraction
tickers = []
i = 0
while i < len(text):
    if text[i] == '$':
        j = i + 1
        while j < len(text) and text[j].isupper():
            j += 1
        ticker = text[i+1:j]
        if ticker:
            tickers.append(ticker)
        i = j
    else:
        i += 1

print(f'Manual extraction: {tickers}')
