import urllib.request
import json

def test_api():
    payload = {
        "videos": [
            {"id": "JxgmHe2NyeY", "title": "Test 1", "channel": "Krish Naik"},
            {"id": "ukzFI9rgwfU", "title": "Test 2", "channel": "Hello"}
        ]
    }
    req = urllib.request.Request("http://127.0.0.1:8000/score_batch", data=json.dumps(payload).encode('utf-8'), headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print("API SUCCESS!")
            for r in data['results']:
                print(r['title'], "->", r['scores'])
    except Exception as e:
        print("API Error:", e)

if __name__ == "__main__":
    test_api()
