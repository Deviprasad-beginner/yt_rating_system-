import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.formatters import TextFormatter

def search_youtube_videos(query, max_results):
    """Fetches video IDs and titles using yt-dlp (No API Key, Highly Reliable)."""
    # Configure yt-dlp to only extract metadata, not download the video
    ydl_opts = {
        'quiet': True,
        'extract_flat': True,
    }
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        # 'ytsearchN:query' tells it to search YouTube and return the top N results
        search_query = f"ytsearch{max_results}:{query}"
        result = ydl.extract_info(search_query, download=False)
        
        return [
            {'id': entry['id'], 'title': entry['title']}
            for entry in result.get('entries', [])
        ]

from youtube_transcript_api import YouTubeTranscriptApi



def fetch_transcript(video_id):
    """Universal fetcher: handles both dicts/objects and bypasses translation blocks."""
    try:
        # 1. Get the list of all available transcripts
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        
        # 2. Try to find English first
        try:
            transcript = transcript_list.find_transcript(['en', 'en-US', 'en-GB', 'en-IN'])
        except:
            # Grab the first available language if English is missing
            transcript = next(iter(transcript_list))
            # Attempt translation, but gracefully fallback to the original if YouTube blocks it
            try:
                transcript = transcript.translate('en')
            except:
                pass 
            
        # 3. Fetch the raw data
        transcript_data = transcript.fetch()
        
        # 4. Safely extract text whether the library returns an object or a dictionary
        text_chunks = []
        for chunk in transcript_data:
            if hasattr(chunk, 'text'):
                text_chunks.append(chunk.text)
            elif isinstance(chunk, dict):
                text_chunks.append(chunk.get('text', ''))
                
        clean_text = " ".join(text_chunks)
        
        return clean_text, None
        
    except Exception as e:
        return None, str(e)

def main():
    # 1. Get user inputs
    prompt = input("Enter the specific content you want to search for: ")
    
    while True:
        try:
            limit = int(input("How many videos do you want to fetch? (e.g., 5): "))
            if limit > 0:
                break
            print("Please enter a valid number greater than 0.")
        except ValueError:
            print("Invalid input. Please enter a whole number.")
            
    print(f"\nSearching for the top {limit} videos about '{prompt}' without an API key...\n")
    
    # 2. Fetch Video IDs using yt-dlp
    videos = search_youtube_videos(prompt, limit)
    
    # 3. Extract Transcripts
    for idx, video in enumerate(videos, 1):
        print(f"--- {idx}. {video['title']} ---")
        
        transcript, error = fetch_transcript(video['id'])
        
        if transcript:
            print(f"Transcript preview: {transcript[:200]}...\n")
        else:
            print(f"Error fetching transcript: {error}\n")

if __name__ == "__main__":
    main()

    