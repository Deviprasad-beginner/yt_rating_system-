from youtube_transcript_api import YouTubeTranscriptApi
print([d for d in dir(YouTubeTranscriptApi) if not d.startswith('_')])
