"""YouTube discovery (yt-dlp fallback) and transcript extraction helpers."""

from __future__ import annotations

import html
import json
import re
import urllib.request
from typing import Any, Dict, List, Optional, Set

import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi

VIDEO_ID_PATTERN = re.compile(r"([a-zA-Z0-9_-]{11})")
ENGLISH_LANG_CODES = ("en", "en-US", "en-GB", "en-IN", "en-CA", "en-AU")
MIN_DURATION_SECONDS = 90
MIN_TRANSCRIPT_CHARS = 50


def normalize_video_id(raw_value: str) -> Optional[str]:
    """Extract an 11-character YouTube video ID from a raw ID or watch/youtu.be URL."""
    if not raw_value:
        return None
    cleaned = raw_value.strip()
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", cleaned):
        return cleaned
    match = re.search(r"(?:v=|youtu\.be/|/embed/)([a-zA-Z0-9_-]{11})", cleaned)
    return match.group(1) if match else None


def build_thumbnail_url(video_id: str) -> str:
    return f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg"


def _is_disqualified_entry(entry: Dict[str, Any]) -> bool:
    url = str(entry.get("url") or entry.get("webpage_url") or "")
    if "/shorts/" in url or entry.get("is_live"):
        return True
    duration = entry.get("duration")
    if isinstance(duration, (int, float)) and 0 < duration < MIN_DURATION_SECONDS:
        return True
    return False


def discover_videos_ytdlp(
    query: str,
    exclude_ids: Set[str],
    target_count: int = 10,
) -> List[Dict[str, Any]]:
    """Search YouTube via yt-dlp while skipping seen IDs, Shorts, and ultra-short clips."""
    # Expand the search depth on later iterations so unseen candidates keep appearing.
    fetch_limit = min(80, max(25, len(exclude_ids) + target_count * 3))
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch{fetch_limit}:{query}", download=False) or {}

    candidates: List[Dict[str, Any]] = []
    batch_seen: Set[str] = set()

    for entry in info.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        vid = normalize_video_id(str(entry.get("id") or entry.get("url") or ""))
        if not vid or vid in exclude_ids or vid in batch_seen:
            continue
        if _is_disqualified_entry(entry):
            continue

        batch_seen.add(vid)
        title = html.unescape(str(entry.get("title") or f"Video {vid}")).strip()
        channel = html.unescape(
            str(entry.get("channel") or entry.get("uploader") or "Unknown Channel")
        ).strip()
        duration = int(entry.get("duration") or 0)

        candidates.append(
            {
                "video_id": vid,
                "title": title,
                "channel_name": channel,
                "duration_sec": duration,
                "thumbnail_url": build_thumbnail_url(vid),
            }
        )
        # Keep a buffer over target_count in case some candidates lack English captions.
        if len(candidates) >= target_count + 8:
            break

    return candidates


def fetch_video_metadata_ytdlp(video_id: str) -> Dict[str, Any]:
    """Fetch metadata for a single video ID when only an ID was provided."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
    }
    fallback = {
        "video_id": video_id,
        "title": f"Video {video_id}",
        "channel_name": "Unknown Channel",
        "duration_sec": 0,
        "thumbnail_url": build_thumbnail_url(video_id),
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        if not isinstance(info, dict):
            return fallback
        return {
            "video_id": video_id,
            "title": html.unescape(str(info.get("title") or fallback["title"])).strip(),
            "channel_name": html.unescape(
                str(info.get("channel") or info.get("uploader") or fallback["channel_name"])
            ).strip(),
            "duration_sec": int(info.get("duration") or 0),
            "thumbnail_url": build_thumbnail_url(video_id),
        }
    except Exception:
        return fallback


def _clean_transcript_text(raw_text: str) -> str:
    unescaped = html.unescape(raw_text or "")
    return " ".join(unescaped.split()).strip()


def _fetch_transcript_via_api(video_id: str) -> Optional[Dict[str, Any]]:
    api = YouTubeTranscriptApi()

    def _build_result(fetched_snippets) -> Optional[Dict[str, Any]]:
        segments: List[Dict[str, Any]] = []
        parts: List[str] = []
        for snippet in fetched_snippets:
            cleaned = _clean_transcript_text(getattr(snippet, "text", ""))
            if not cleaned:
                continue
            start_sec = max(0, int(float(getattr(snippet, "start", 0) or 0)))
            segments.append({"start_sec": start_sec, "text": cleaned})
            parts.append(cleaned)
        text = " ".join(parts).strip()
        if len(text) < MIN_TRANSCRIPT_CHARS:
            return None
        return {"transcript": text, "segments": segments}

    try:
        fetched = api.fetch(video_id, languages=ENGLISH_LANG_CODES)
        res = _build_result(fetched)
        if res:
            return res
    except Exception:
        pass

    try:
        transcript_list = api.list(video_id)
        try:
            transcript_obj = transcript_list.find_transcript(list(ENGLISH_LANG_CODES))
        except Exception:
            first_available = next(iter(transcript_list))
            transcript_obj = first_available.translate("en")
        fetched = transcript_obj.fetch()
        return _build_result(fetched)
    except Exception:
        return None


def _fetch_transcript_via_ytdlp(video_id: str) -> Optional[Dict[str, Any]]:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": list(ENGLISH_LANG_CODES),
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        subs = (info or {}).get("requested_subtitles") or {}
        sub_entry = next((subs[lang] for lang in ENGLISH_LANG_CODES if lang in subs), None)
        if not sub_entry or not sub_entry.get("url"):
            return None

        sub_url = re.sub(r"&fmt=[^&]+", "", sub_entry["url"]) + "&fmt=json3"
        req = urllib.request.Request(sub_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        events = payload.get("events") or []
        segments: List[Dict[str, Any]] = []
        parts: List[str] = []
        for event in events:
            if not event.get("segs"):
                continue
            seg_text = _clean_transcript_text(
                "".join(seg.get("utf8", "") for seg in event.get("segs", []))
            )
            if not seg_text:
                continue
            start_sec = max(0, int((event.get("tStartMs") or 0) // 1000))
            segments.append({"start_sec": start_sec, "text": seg_text})
            parts.append(seg_text)
        text = " ".join(parts).strip()
        if len(text) < MIN_TRANSCRIPT_CHARS:
            return None
        return {"transcript": text, "segments": segments}
    except Exception:
        return None


def fetch_transcript_and_metadata_sync(
    video_id: str,
    existing_meta: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch transcript (youtube-transcript-api -> yt-dlp fallback) and ensure metadata."""
    transcript_data = _fetch_transcript_via_api(video_id)
    if not transcript_data:
        transcript_data = _fetch_transcript_via_ytdlp(video_id)
    if not transcript_data:
        return None

    meta = dict(existing_meta) if existing_meta else fetch_video_metadata_ytdlp(video_id)
    if not meta.get("title") or meta["title"] == f"Video {video_id}":
        refreshed = fetch_video_metadata_ytdlp(video_id)
        meta["title"] = refreshed["title"]
        meta["channel_name"] = refreshed["channel_name"]
        meta["duration_sec"] = meta.get("duration_sec") or refreshed["duration_sec"]
    meta["thumbnail_url"] = meta.get("thumbnail_url") or build_thumbnail_url(video_id)
    meta["transcript"] = transcript_data["transcript"]
    meta["segments"] = transcript_data["segments"]
    return meta
