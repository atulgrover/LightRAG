#!/usr/bin/env python3
"""
scripts/youtube/official_api.py
─────────────────────────────────────────────────────────────────────────────
Official Google YouTube Data API v3 Integration Client for LightRAG.

Features:
  1. Fast, quota-efficient bulk discovery via Google YouTube Data API v3.
  2. Batch metadata resolution (up to 50 videos in a single HTTP request).
  3. Direct ingestion into `ibclaw_db.youtube_transcripts` for downstream
     scrubbing and LightRAG embedding.
─────────────────────────────────────────────────────────────────────────────
"""

import os
import re
import sys
import json
import urllib.request
import urllib.parse
from typing import Any, Dict, List, Optional
from pathlib import Path
from dotenv import load_dotenv

# Ensure .env is loaded
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT_DIR / ".env")


def get_api_key() -> str:
    """Retrieve Google YouTube Data API key from environment."""
    key = os.getenv("YOUTUBE_API_KEY", "")
    if not key:
        # Fallback check from sibling skills project if running locally
        skills_env = Path("/Users/atulgrover/Desktop/AgenticProfessionals/skills.agenticprofessionals/.env")
        if skills_env.exists():
            load_dotenv(skills_env)
            key = os.getenv("YOUTUBE_API_KEY", "")
    return key.strip()


def parse_iso8601_duration(duration_str: str) -> int:
    """Parse ISO 8601 duration string (e.g., 'PT1H2M10S') into total seconds."""
    if not duration_str:
        return 0
    pattern = re.compile(
        r"P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?"
    )
    match = pattern.match(duration_str)
    if not match:
        return 0
    parts = match.groupdict()
    days = int(parts.get("days") or 0)
    hours = int(parts.get("hours") or 0)
    minutes = int(parts.get("minutes") or 0)
    seconds = int(parts.get("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def search_videos_by_query(query: str, max_results: int = 10) -> List[Dict[str, Any]]:
    """Search YouTube for videos matching a query using the official Data API v3."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("YOUTUBE_API_KEY environment variable is not configured.")

    params = {
        "part": "snippet",
        "type": "video",
        "maxResults": min(max_results, 50),
        "q": query,
        "key": api_key,
    }
    url = f"https://www.googleapis.com/youtube/v3/search?{urllib.parse.urlencode(params)}"

    req = urllib.request.Request(url, headers={"User-Agent": "LightRAG-YouTube-Ingester/1.0"})
    with urllib.request.urlopen(req, timeout=10) as response:
        if response.status != 200:
            raise RuntimeError(f"YouTube Data API returned status HTTP {response.status}")
        data = json.loads(response.read().decode("utf-8"))

    results = []
    for item in data.get("items", []):
        v_id = item.get("id", {}).get("videoId")
        if not v_id:
            continue
        snippet = item.get("snippet", {})
        results.append({
            "video_id": v_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "channel_id": snippet.get("channelId", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "published_at": snippet.get("publishedAt", ""),
            "video_url": f"https://www.youtube.com/watch?v={v_id}",
            "thumbnails": snippet.get("thumbnails", {}),
        })
    return results


def get_video_details_api(video_ids: List[str]) -> List[Dict[str, Any]]:
    """Batch-fetch metadata and durations for up to 50 video IDs in one API call."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError("YOUTUBE_API_KEY environment variable is not configured.")

    if not video_ids:
        return []

    # API allows max 50 IDs per request
    chunk_ids = video_ids[:50]
    params = {
        "part": "snippet,contentDetails,statistics",
        "id": ",".join(chunk_ids),
        "key": api_key,
    }
    url = f"https://www.googleapis.com/youtube/v3/videos?{urllib.parse.urlencode(params)}"

    req = urllib.request.Request(url, headers={"User-Agent": "LightRAG-YouTube-Ingester/1.0"})
    with urllib.request.urlopen(req, timeout=10) as response:
        if response.status != 200:
            raise RuntimeError(f"YouTube Data API returned status HTTP {response.status}")
        data = json.loads(response.read().decode("utf-8"))

    results = []
    for item in data.get("items", []):
        v_id = item.get("id")
        snippet = item.get("snippet", {})
        content = item.get("contentDetails", {})
        stats = item.get("statistics", {})

        duration_sec = parse_iso8601_duration(content.get("duration", ""))
        results.append({
            "video_id": v_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "channel_id": snippet.get("channelId", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "published_at": snippet.get("publishedAt", ""),
            "duration_seconds": duration_sec,
            "view_count": int(stats.get("viewCount", 0)),
            "video_url": f"https://www.youtube.com/watch?v={v_id}",
            "tags": snippet.get("tags", []),
        })
    return results


def extract_vtt_text(vtt_content: str) -> str:
    """Clean WebVTT captions into coherent prose text."""
    lines = vtt_content.splitlines()
    cleaned = []
    seen = set()
    for line in lines:
        line = line.strip()
        if not line or line.startswith("WEBVTT") or "-->" in line or line.startswith("Kind:") or line.startswith("Language:"):
            continue
        # Strip inline timestamps / formatting tags like <00:00:00.000><c>
        clean_line = re.sub(r"<[^>]+>", "", line).strip()
        if clean_line and clean_line not in seen:
            seen.add(clean_line)
            cleaned.append(clean_line)
    return " ".join(cleaned)


def download_and_stage_transcripts(video_ids: List[str]) -> List[Dict[str, Any]]:
    """Fetch official video details and verbatim transcripts, and upsert into ibclaw_db."""
    from youtube_transcript_api import YouTubeTranscriptApi
    import tempfile
    import subprocess
    from .db import init_db, save_raw_video_record

    init_db()
    details = get_video_details_api(video_ids)
    yt_api = YouTubeTranscriptApi()
    cookies_path = ROOT_DIR / "youtube_cookies.txt"

    saved_records = []
    for item in details:
        v_id = item["video_id"]
        print(f"[official-api] Fetching transcript for: {item['title'][:50]}... ({v_id})")

        transcript_text = None
        status = "pending"

        # 1. Try youtube-transcript-api first
        try:
            transcript_list = yt_api.get_transcript(v_id, languages=["en", "en-IN", "hi"])
            lines = [entry.get("text", "") for entry in transcript_list]
            transcript_text = " ".join(lines).replace("\xa0", " ").strip()
            status = "fetched"
            print(f"  ✅ Transcript retrieved via API ({len(transcript_text):,d} chars)")
        except Exception:
            # 2. Resilient fallback: yt-dlp with cookies
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    out_tmpl = os.path.join(tmpdir, "%(id)s.%(ext)s")
                    cmd = [
                        "yt-dlp", "--write-auto-sub", "--sub-lang", "en",
                        "--skip-download", "--sub-format", "vtt",
                        "-o", out_tmpl,
                    ]
                    if cookies_path.exists():
                        cmd.extend(["--cookies", str(cookies_path)])
                    cmd.append(f"https://www.youtube.com/watch?v={v_id}")

                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                    vtt_files = list(Path(tmpdir).glob("*.vtt"))
                    if vtt_files:
                        vtt_content = vtt_files[0].read_text(encoding="utf-8", errors="ignore")
                        transcript_text = extract_vtt_text(vtt_content)
                        if transcript_text:
                            status = "fetched"
                            print(f"  ✅ Transcript retrieved via Authenticated Extractor ({len(transcript_text):,d} chars)")
            except Exception as e2:
                print(f"  ⚠️ Extractor fallback error ({e2})")

        if not transcript_text:
            status = "no_captions"
            print(f"  ⚠️ Transcript unavailable for video {v_id}")

        save_raw_video_record(
            video_id=v_id,
            channel_id=item["channel_id"],
            channel_title=item["channel_title"],
            title=item["title"],
            video_url=item["video_url"],
            published_at=item["published_at"],
            duration_seconds=item["duration_seconds"],
            raw_transcript=transcript_text,
            transcript_status=status,
        )
        item["transcript_status"] = status
        item["has_transcript"] = transcript_text is not None
        saved_records.append(item)

    return saved_records


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python -m scripts.youtube.official_api search <query> [max_results]")
        print("  python -m scripts.youtube.official_api download <video_id1> [video_id2 ...]")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "search":
        q = sys.argv[2] if len(sys.argv) > 2 else "IBC Insolvency Code"
        limit = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        items = search_videos_by_query(q, max_results=limit)
        print(f"\nFound {len(items)} videos for query: '{q}'\n")
        for i, item in enumerate(items, 1):
            print(f"{i}. [{item['video_id']}] {item['title']}")
            print(f"   Channel: {item['channel_title']} | URL: {item['video_url']}")
    elif cmd == "download":
        ids = sys.argv[2:]
        if not ids:
            print("Provide at least one YouTube video ID.")
            sys.exit(1)
        download_and_stage_transcripts(ids)
