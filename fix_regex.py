import re

with open('pickfeed/twitter.py', 'r') as f:
    content = f.read()

# The broken line has //status/ which is a JS comment - we need to fix it
content = content.replace(
    'const match = href.match(//status/(\d+)/);',
    'const match = href.match(/\/status\/(\d+)/);'
)

with open('pickfeed/twitter.py', 'w') as f:
    f.write(content)

print('Fixed regex')
