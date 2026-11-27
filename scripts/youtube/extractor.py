"""YouTube video and transcript extraction utilities."""

import os
import re
from typing import Any, Dict, List, Optional
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.proxies import GenericProxyConfig
import yt_dlp
from . import config as _yt_config  # ensures .env is loaded


def extract_video_id(url_or_id: str) -> str:
    """Extract YouTube 11-character video ID from a URL or raw ID."""
    if len(url_or_id) == 11 and re.match(r"^[A-Za-z0-9_-]{11}$", url_or_id):
        return url_or_id

    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"youtu\.be\/([0-9A-Za-z_-]{11})",
        r"embed\/([0-9A-Za-z_-]{11})",
        r"shorts\/([0-9A-Za-z_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url_or_id)
        if match:
            return match.group(1)
    return url_or_id.strip()


def normalize_channel_url(url: str) -> str:
    """Ensure channel URL points to the /videos tab for predictable list extraction."""
    url = url.strip()
    if not url.startswith("http"):
        if url.startswith("@"):
            url = f"https://www.youtube.com/{url}"
        else:
            url = f"https://www.youtube.com/@{url}"

    clean_url = url.rstrip("/")
    if not any(
        clean_url.endswith(sub)
        for sub in ("/videos", "/streams", "/playlists", "/shorts")
    ):
        clean_url = f"{clean_url}/videos"
    return clean_url


def get_channel_videos(
    channel_url: str, max_videos: Optional[int] = None
) -> List[Dict[str, Any]]:
    """Retrieve metadata for all or top N videos from a YouTube channel."""
    norm_url = normalize_channel_url(channel_url)
    ydl_opts: Dict[str, Any] = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
    }
    if max_videos is not None and max_videos > 0:
        ydl_opts["playlistend"] = max_videos

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(norm_url, download=False)
        entries = info.get("entries", []) or []

    videos = []
    for entry in entries:
        if not entry:
            continue
        v_id = entry.get("id")
        if not v_id:
            continue
        videos.append(
            {
                "video_id": v_id,
                "title": entry.get("title", ""),
                "channel_id": entry.get("channel_id") or info.get("channel_id"),
                "channel_title": entry.get("channel") or info.get("channel") or info.get("title"),
                "video_url": f"https://www.youtube.com/watch?v={v_id}",
                "duration_seconds": entry.get("duration"),
                "published_at": entry.get("upload_date"),
            }
        )
    return videos


def get_video_info(video_url_or_id: str) -> Dict[str, Any]:
    """Fetch metadata for a single YouTube video."""
    v_id = extract_video_id(video_url_or_id)
    url = f"https://www.youtube.com/watch?v={v_id}"

    ydl_opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    return {
        "video_id": v_id,
        "title": info.get("title", ""),
        "channel_id": info.get("channel_id", ""),
        "channel_title": info.get("channel", "") or info.get("uploader", ""),
        "video_url": url,
        "duration_seconds": info.get("duration"),
        "published_at": info.get("upload_date"),
        "description": info.get("description", ""),
    }


class YouTubeRateLimitError(Exception):
    """Raised when YouTube blocks the IP or throttles requests."""
    pass


def get_video_transcript(video_id: str) -> Optional[str]:
    """Retrieve the text transcript of a video via youtube-transcript-api.

    Tries manual/automatic transcripts in en, en-IN, hi, and attempts translation
    to English if only non-English is available.
    """
    proxy_url = os.getenv("YOUTUBE_PROXY_URL", "").strip()
    if proxy_url:
        api = YouTubeTranscriptApi(
            proxy_config=GenericProxyConfig(http_url=proxy_url, https_url=proxy_url)
        )
    else:
        api = YouTubeTranscriptApi()

    # 1. Direct fetch attempt with preferred languages
    preferred_languages = ["en", "en-IN", "en-GB", "en-US", "hi"]
    try:
        fetched = api.fetch(video_id, languages=preferred_languages)
        text_parts = [snippet.text.strip() for snippet in fetched if snippet.text]
        return " ".join(text_parts)
    except Exception as e:
        err_msg = f"{type(e).__name__} {e}".lower()
        if "ipblocked" in err_msg or "requestblocked" in err_msg or "too many requests" in err_msg or "429" in err_msg:
            raise YouTubeRateLimitError(f"YouTube IP Rate Limit: {e}")

    # 2. Inspect transcript list for translations or any auto-generated transcript
    try:
        t_list = api.list(video_id)
        # Check if any transcript can be translated to english
        for t in t_list:
            if t.is_translatable:
                translated = t.translate("en").fetch()
                text_parts = [
                    snippet.text.strip() for snippet in translated if snippet.text
                ]
                return " ".join(text_parts)

        # Fallback to first available transcript
        first_t = next(iter(t_list))
        fetched = first_t.fetch()
        text_parts = [snippet.text.strip() for snippet in fetched if snippet.text]
        return " ".join(text_parts)
    except Exception as e:
        err_msg = f"{type(e).__name__} {e}".lower()
        if "ipblocked" in err_msg or "requestblocked" in err_msg or "too many requests" in err_msg or "429" in err_msg:
            raise YouTubeRateLimitError(f"YouTube IP Rate Limit: {e}")
        print(f"[extractor] No transcript available for {video_id}: {type(e).__name__}")
        return None
