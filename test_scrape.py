import urllib.request
import re

req = urllib.request.Request('https://www.youtube.com/watch?v=dQw4w9WgXcQ', headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
html = urllib.request.urlopen(req).read().decode('utf-8')

if 'captionTracks' in html:
    print('FOUND captionTracks')
    match = re.search(r'"captions"\s*:\s*(\{.+?\})\s*,\s*"videoDetails"', html)
    if match:
        print('Regex 1 matched!', match.group(1)[:50])
    else:
        print('Regex 1 failed!')
    
    # Method 2 fallback equivalent
    match2 = re.search(r'"baseUrl":"(https:[^"]+api\\?/timedtext[^"]+)"', html)
    if match2:
        print('Regex 2 matched!', match2.group(1)[:50])
    else:
        print('Regex 2 failed!')
else:
    print('MISSING captionTracks in payload')
