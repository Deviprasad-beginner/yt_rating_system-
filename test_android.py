import urllib.request
import json

def test_android_api(video_id="JxgmHe2NyeY"):
    # Often INNERTUBE_API_KEY is standard across youtube, or we can use the TV client
    # Let's try grabbing it from HTML or use a known one. Actually yt-dlp uses TV HTML5
    # The client name "WEB" works but requires cookies. "ANDROID" works without cookies.
    # We need the visitor API key. We can extract it from the web HTML search page.
    
    print("Fetching web HTML to get INNERTUBE_API_KEY...")
    req_html = urllib.request.Request(f"https://www.youtube.com/watch?v={video_id}")
    html = ""
    with urllib.request.urlopen(req_html) as response:
        html = response.read().decode('utf-8')
    
    api_key = html.split('"INNERTUBE_API_KEY":"')[1].split('"')[0]
    print(f"API KEY: {api_key}")
    
    url = f"https://www.youtube.com/youtubei/v1/player?key={api_key}"
    
    payload = {
        "context": {
            "client": {
                "hl": "en",
                "clientName": "ANDROID",
                "clientVersion": "17.31.35",
                "androidSdkVersion": 31,
                "userAgent": "com.google.android.youtube/17.31.35 (Linux; U; Android 12; eng.com.google.android.youtube) gzip"
            }
        },
        "videoId": video_id
    }
    
    print("\nRequesting Android player response...")
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            
            # Navigate to captions
            try:
                tracks = data['captions']['playerCaptionsTracklistRenderer']['captionTracks']
                print(f"Found {len(tracks)} tracks!")
                for t in tracks:
                    if 'en' in t['languageCode'] or 'English' in t['name']['runs'][0]['text']:
                        c_url = t['baseUrl']
                        if 'fmt=' not in c_url:
                            c_url += '&fmt=json3'
                        print(f"EN URL: {c_url}")
                        
                        # Test if we can fetch this URL without cookies!
                        print("Fetching caption URL...")
                        c_req = urllib.request.Request(c_url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(c_req) as c_resp:
                            c_bytes = c_resp.read()
                            print(f"Caption fetch STATUS: {c_resp.status}")
                            print(f"Caption fetch LENGTH: {len(c_bytes)}")
                        break
            except KeyError as e:
                print("Captions not found in response:", e)
    except Exception as e:
        print("API Error:", e)

if __name__ == "__main__":
    test_android_api()
