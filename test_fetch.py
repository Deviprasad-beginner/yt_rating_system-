import yt_dlp
import json
import urllib.request

def test_fetch():
    ydl_opts = {
        'format': 'bestvideo+bestaudio/best',
        'quiet': True,
        'extract_flat': True,
        'skip_download': True,
    }

    print(f"SEARCHING FOR: machine learning")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        result = ydl.extract_info(f"ytsearch1:machine learning", download=False)
        vid = result['entries'][0]['id']
        title = result['entries'][0]['title']
        print(f"\nProcessing {vid}: {title}")
        
        vydl_opts = {
            'quiet': True,
            'skip_download': True,
            'writesubtitles': True,
            'writeautomaticsub': True,
            'subtitleslangs': ['en'],
        }
        with yt_dlp.YoutubeDL(vydl_opts) as vydl:
            vinfo = vydl.extract_info(vid, download=False)
            subs = vinfo.get('requested_subtitles')
            if subs and 'en' in subs:
                sub_url = subs['en'].get('url')
                print(f"  -> Found EN subtitle URL: {sub_url[:100]}...")
                
                # Strip yt-dlp fmt and make it json3 like our extension does
                json3_url = sub_url.split('&fmt=')[0] + '&fmt=json3'
                print(f"  -> Mod URL: {json3_url[:100]}...")
                
                print("\n  -> Fetching with urllib (no cookies)...")
                req = urllib.request.Request(json3_url, headers={'User-Agent': 'Mozilla/5.0'})
                try:
                    with urllib.request.urlopen(req) as response:
                        content = response.read()
                        print(f"  -> STATUS: {response.status}")
                        print(f"  -> LENGTH: {len(content)}")
                        if len(content) > 10:
                            data = json.loads(content.decode('utf-8'))
                            if 'events' in data: print("  -> SUCCESS! Parsed JSON3.")
                        else: print("  -> EMPTY RESPONSE")
                except Exception as e: print("  -> Fetch Error: ", e)
                
                print("\n  -> Fetching with yt-dlp's exactly formed URL...")
                req2 = urllib.request.Request(sub_url, headers={'User-Agent': 'Mozilla/5.0'})
                try:
                    with urllib.request.urlopen(req2) as response:
                        content = response.read()
                        print(f"  -> STATUS: {response.status}")
                        print(f"  -> LENGTH: {len(content)}")
                except Exception as e: print("  -> Fetch Error: ", e)
            else:
                print("  -> NO 'en' subtitles found.")

if __name__ == "__main__":
    test_fetch()
