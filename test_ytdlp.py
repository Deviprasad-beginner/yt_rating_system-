import yt_dlp
import json

def test_ytdlp(query="machine learning"):
    ydl_opts = {
        'format': 'bestvideo+bestaudio/best',
        'quiet': True,
        'extract_flat': True,
        'skip_download': True,
    }

    # Search for top 5 videos
    print(f"SEARCHING FOR: {query}")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        result = ydl.extract_info(f"ytsearch5:{query}", download=False)
        entries = result.get('entries', [])
        print(f"FOUND {len(entries)} VIDEOS.")
        for e in entries:
            vid = e['id']
            title = e['title']
            print(f"\nProcessing {vid}: {title}")
            
            # Now download captions
            vydl_opts = {
                'quiet': True,
                'skip_download': True,
                'writesubtitles': True,
                'writeautomaticsub': True,
                'subtitleslangs': ['en'],
            }
            try:
                with yt_dlp.YoutubeDL(vydl_opts) as vydl:
                    vinfo = vydl.extract_info(vid, download=False)
                    subs = vinfo.get('requested_subtitles')
                    if subs and 'en' in subs:
                        sub_url = subs['en'].get('url')
                        print(f"  -> SUCCESS! Found EN subtitle URL: {sub_url[:100]}...")
                        # Just getting the URL means it works. 
                        # We can fetch this URL directly.
                    else:
                        print("  -> NO 'en' subtitles found.")
            except Exception as ex:
                print(f"  -> ERROR: {ex}")

if __name__ == "__main__":
    test_ytdlp()
