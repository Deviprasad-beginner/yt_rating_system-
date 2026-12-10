import urllib.request
import json
import re

def test_web_api(video_id="JxgmHe2NyeY"):
    print("Fetching web HTML to get INNERTUBE_API_KEY and CLIENT_VERSION...")
    req_html = urllib.request.Request(f"https://www.youtube.com/watch?v={video_id}")
    html = ""
    with urllib.request.urlopen(req_html) as response:
        html = response.read().decode('utf-8')
    
    api_key = html.split('"INNERTUBE_API_KEY":"')[1].split('"')[0]
    client_version = html.split('"INNERTUBE_CONTEXT_CLIENT_VERSION":"')[1].split('"')[0]
    
    print(f"API KEY: {api_key}")
    print(f"CLIENT VERSION: {client_version}")
    
    url = f"https://www.youtube.com/youtubei/v1/player?key={api_key}"
    
    payload = {
        "context": {
            "client": {
                "hl": "en",
                "clientName": "WEB",
                "clientVersion": client_version,
            }
        },
        "videoId": video_id
    }
    
    print("\nRequesting WEB player response...")
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            
            try:
                tracks = data['captions']['playerCaptionsTracklistRenderer']['captionTracks']
                print(f"Found {len(tracks)} tracks!")
                for t in tracks:
                    if 'en' in t['languageCode'] or 'English' in t['name']['runs'][0]['text']:
                        c_url = t['baseUrl']
                        if 'fmt=' not in c_url:
                            c_url += '&fmt=json3'
                        print(f"EN URL: {c_url}")
                        
                        print("Fetching caption URL...")
                        c_req = urllib.request.Request(c_url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(c_req) as c_resp:
                            c_bytes = c_resp.read()
                            print(f"Caption fetch STATUS: {c_resp.status}")
                            print(f"Caption fetch LENGTH: {len(c_bytes)}")
                        break
            except KeyError as e:
                print("Captions not found in response")
    except Exception as e:
        print("API Error:", e)

if __name__ == "__main__":
    test_web_api()
