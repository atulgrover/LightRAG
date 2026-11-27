"""Resilient background scraper for YouTube channel raw transcripts.

Features:
- Queries pending un-transcribed videos from PostgreSQL.
- Polite jitter delay (3.0s - 5.0s) between video requests.
- Automatic exponential backoff on YouTube rate limits (sleeps 15 mins and auto-resumes).
- Saves every transcript directly to PostgreSQL on completion.
- Zero LLM tokens ($0 cost).
"""

import os
import random
import sys
import time
from typing import Optional
from psycopg2.extras import RealDictCursor
from .db import get_connection, save_raw_video_record
from .extractor import YouTubeRateLimitError, get_video_transcript


def get_untranscribed_videos(channel_keyword: str = ""):
    """Fetch all cataloged videos that don't yet have raw transcripts."""
    if channel_keyword:
        query = """
        SELECT video_id, title, channel_id, channel_title, video_url, published_at, duration_seconds
        FROM youtube_transcripts
        WHERE channel_title ILIKE %s
          AND raw_transcript IS NULL
          AND transcript_status = 'pending'
        ORDER BY published_at DESC NULLS LAST, id ASC;
        """
        params = (f"%{channel_keyword}%",)
    else:
        query = """
        SELECT video_id, title, channel_id, channel_title, video_url, published_at, duration_seconds
        FROM youtube_transcripts
        WHERE raw_transcript IS NULL
          AND transcript_status = 'pending'
        ORDER BY published_at DESC NULLS LAST, id ASC;
        """
        params = ()

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(r) for r in cur.fetchall()]


def run_polite_scraper(
    channel_keyword: str = "",
    max_backoff_sleep: int = 900,
    min_delay: float = 10.0,
    max_delay: float = 16.0,
):
    """Loop through pending videos with slow polite rate limiting and automated cooldown backoff."""
    pending = get_untranscribed_videos(channel_keyword)
    total = len(pending)
    label = channel_keyword or "ALL CHANNELS"
    print(f"[polite_scraper] Starting background scraper for '{label}' (delay {min_delay}-{max_delay}s).")
    print(f"[polite_scraper] Found {total} videos awaiting raw transcript extraction.\n", flush=True)

    if total == 0:
        print("[polite_scraper] No pending videos found. All transcripts are already captured.")
        return

    success_count = 0
    no_captions_count = 0
    idx = 0
    retries_for_current = 0
    using_proxy = bool(os.getenv("YOUTUBE_PROXY_URL", "").strip())

    while idx < len(pending):
        video = pending[idx]
        v_id = video["video_id"]
        title = video["title"]

        print(f"[{idx + 1}/{total}] Fetching transcript for {v_id}: '{title[:50]}...'", flush=True)

        try:
            raw_text = get_video_transcript(v_id)
            retries_for_current = 0
        except YouTubeRateLimitError as e:
            if using_proxy and retries_for_current < 3:
                retries_for_current += 1
                print(f"  ↻ Proxy IP throttled on {v_id}; rotating IP in 3s (retry {retries_for_current}/3)...", flush=True)
                time.sleep(3)
                continue
            elif using_proxy:
                print(f"  ✗ Skipping {v_id} after 3 proxy retries.", flush=True)
                retries_for_current = 0
                idx += 1
                continue
            print(f"\n[polite_scraper] ⚠️ YouTube IP rate limit encountered on {v_id}.", flush=True)
            print(f"[polite_scraper] Entering cooldown mode: sleeping for {max_backoff_sleep // 60} minutes...", flush=True)
            time.sleep(max_backoff_sleep)
            print(f"[polite_scraper] Waking up from cooldown. Retrying {v_id}...\n", flush=True)
            continue  # retry same index

        if raw_text:
            word_count = len(raw_text.split())
            save_raw_video_record(
                video_id=v_id,
                channel_id=video.get("channel_id"),
                channel_title=video.get("channel_title"),
                title=title,
                video_url=video.get("video_url"),
                published_at=video.get("published_at"),
                duration_seconds=video.get("duration_seconds"),
                raw_transcript=raw_text,
                transcript_status="raw_captured",
            )
            success_count += 1
            print(f"  ✓ Saved to DB ({word_count:,} words). Total captured: {success_count}/{total}", flush=True)
        else:
            save_raw_video_record(
                video_id=v_id,
                channel_id=video.get("channel_id"),
                channel_title=video.get("channel_title"),
                title=title,
                video_url=video.get("video_url"),
                published_at=video.get("published_at"),
                duration_seconds=video.get("duration_seconds"),
                raw_transcript=None,
                transcript_status="no_transcript",
            )
            no_captions_count += 1
            print(f"  ○ No captions available on this video. Flagged as no_transcript.", flush=True)

        idx += 1

        # Polite jitter delay between requests
        delay = random.uniform(min_delay, max_delay)
        time.sleep(delay)

    print("\n[polite_scraper] ========================================================", flush=True)
    print(f"[polite_scraper] All pending videos processed:", flush=True)
    print(f"  - Successfully Captured: {success_count}", flush=True)
    print(f"  - No Captions Available: {no_captions_count}", flush=True)
    print("[polite_scraper] ========================================================\n", flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Slow polite background YouTube transcript scraper")
    parser.add_argument("--channel", type=str, default="", help="Optional channel filter (default: all)")
    parser.add_argument("--min-delay", type=float, default=10.0, help="Min seconds between requests")
    parser.add_argument("--max-delay", type=float, default=16.0, help="Max seconds between requests")
    args = parser.parse_args()
    run_polite_scraper(
        channel_keyword=args.channel,
        min_delay=args.min_delay,
        max_delay=args.max_delay,
    )
