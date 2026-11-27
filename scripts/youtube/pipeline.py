"""Unified CLI and orchestration pipeline for YouTube Decoupled Architecture.

Phases:
1. --scrape-channel URL    : Ingest raw transcripts into PostgreSQL ($0 LLM cost).
2. --profile-channel NAME  : Analyze raw transcripts to discover channel intro/outro noise.
3. --scrub-channel NAME    : Apply channel-specific profile & LLM synthesis to produce legal treatises.
4. --sync-pending-rag      : Ingest scrubbed treatises into LightRAG Knowledge Graph.
5. --status                : Show pipeline tracking dashboard across all channels.
"""

import argparse
import sys
from typing import Any, Dict, Optional
from .cleaner import analyze_transcript, format_to_markdown
from .config import OUTPUT_TRANSCRIPTS_DIR
from .db import (
    get_channel_raw_transcripts,
    get_pending_records,
    get_pending_scrub_records,
    get_pipeline_status_summary,
    init_db,
    is_video_processed,
    save_raw_video_record,
    save_video_record,
    update_lightrag_status,
    update_scrubbed_record,
)
from .extractor import (
    YouTubeRateLimitError,
    extract_video_id,
    get_channel_videos,
    get_video_info,
    get_video_transcript,
)
from .ingester import push_to_lightrag, stage_markdown_file
from .profiles import load_channel_profile, profile_channel_noise


# ── PHASE 1: Scrape Raw Channel Transcripts ($0 LLM Tokens) ─────────────────────

def scrape_channel_raw(
    channel_url: str,
    limit: Optional[int] = None,
    force: bool = False,
) -> None:
    """Crawl a YouTube channel and save all video metadata and raw transcripts to PostgreSQL."""
    init_db()
    print(f"\n[scraper] Fetching video list from: {channel_url}...")
    videos = get_channel_videos(channel_url, max_videos=limit)
    print(f"[scraper] Found {len(videos)} videos on channel.")

    saved_count = 0
    skipped_count = 0
    no_transcript_count = 0

    delay: float = 2.5
    for i, v in enumerate(videos, start=1):
        v_id = v["video_id"]
        v_title = v["title"]
        print(f"[{i}/{len(videos)}] Video {v_id}: '{v_title[:55]}...'")

        if not force and is_video_processed(v_id):
            print("  -> Already in database, skipping.")
            skipped_count += 1
            continue

        try:
            raw_text = get_video_transcript(v_id)
        except YouTubeRateLimitError as e:
            print(f"\n[scraper] ⚠️ YouTube IP rate limit encountered: {e}")
            print(f"[scraper] Safely halting scraper. All previously captured transcripts ({saved_count}) remain saved.")
            print("[scraper] Tip: Wait ~15 minutes for cooldown or switch network/VPN to continue.\n")
            break

        if raw_text:
            word_count = len(raw_text.split())
            print(f"  -> Transcript extracted ({word_count:,} words). Saving raw text to DB...")
            save_raw_video_record(
                video_id=v_id,
                channel_id=v.get("channel_id"),
                channel_title=v.get("channel_title"),
                title=v_title,
                video_url=v.get("video_url") or f"https://www.youtube.com/watch?v={v_id}",
                published_at=v.get("published_at"),
                duration_seconds=v.get("duration_seconds"),
                raw_transcript=raw_text,
                transcript_status="raw_captured",
            )
            saved_count += 1
        else:
            print("  -> No transcript or captions available on this video.")
            save_raw_video_record(
                video_id=v_id,
                channel_id=v.get("channel_id"),
                channel_title=v.get("channel_title"),
                title=v_title,
                video_url=v.get("video_url") or f"https://www.youtube.com/watch?v={v_id}",
                published_at=v.get("published_at"),
                duration_seconds=v.get("duration_seconds"),
                raw_transcript=None,
                transcript_status="no_transcript",
            )
            no_transcript_count += 1

        import time
        time.sleep(delay)

    print("\n[scraper] ========================================================")
    print("[scraper] Phase 1 Raw Ingestion Complete:")
    print(f"  - Total Cataloged:       {len(videos)}")
    print(f"  - Raw Transcripts Saved: {saved_count}")
    print(f"  - Already in Database:   {skipped_count}")
    print(f"  - No Transcript/Captions: {no_transcript_count}")
    print("[scraper] ========================================================\n")


# ── PHASE 2A: Profile Channel Noise ────────────────────────────────────────────

def profile_channel_cmd(channel_title: str) -> None:
    """Analyze raw transcripts for a channel to identify recurring boilerplate and intro noise."""
    init_db()
    profile_channel_noise(channel_title)


# ── PHASE 2B: Profile-Driven Scrubber & Legal Treatise Synthesis ───────────────

def scrub_channel_cmd(
    channel_title: Optional[str],
    limit: Optional[int] = None,
    dry_run: bool = False,
    workers: int = 1,
) -> None:
    """Apply channel profile rules and LLM synthesis to pending raw transcripts."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import threading

    init_db()
    target_channel = None if (not channel_title or channel_title.upper() == "ALL") else channel_title
    records = get_pending_scrub_records(channel_title=target_channel, limit=limit)
    print(f"\n[scrubber] Found {len(records)} pending raw transcripts ready for scrubbing (workers={workers}).", flush=True)
    if not records:
        return

    print_lock = threading.Lock()
    counters = {"scrubbed": 0, "failed": 0, "done": 0}
    total = len(records)

    def _process_one(r: Dict[str, Any]) -> None:
        v_id = r["video_id"]
        title = r["title"]
        raw = r["raw_transcript"]
        ch_name = r.get("channel_title") or target_channel
        profile = load_channel_profile(ch_name)

        try:
            analysis_data = analyze_transcript(
                title=title,
                raw_transcript=raw,
                channel_title=ch_name,
                video_url=r.get("video_url"),
                profile=profile,
            )
        except Exception as e:
            with print_lock:
                counters["failed"] += 1
                counters["done"] += 1
                print(f"[{counters['done']}/{total}] ✗ Failed {v_id} ({ch_name}): {e}", flush=True)
            return

        markdown_doc = format_to_markdown(
            video_id=v_id,
            analysis_data=analysis_data,
            channel_title=ch_name,
            video_url=r.get("video_url"),
            profile=profile,
        )

        if dry_run:
            with print_lock:
                counters["done"] += 1
                print(f"[{counters['done']}/{total}] DRY RUN {v_id}: {len(markdown_doc.split())} words", flush=True)
            return

        staged_path = stage_markdown_file(v_id, markdown_doc)
        sections_ref = analysis_data.get("sections_referenced", [])
        metadata = {
            "clean_title": analysis_data.get("clean_title"),
            "domain": analysis_data.get("domain"),
            "judgments_cited": analysis_data.get("judgments_cited", []),
            "core_issues": analysis_data.get("core_issues", []),
            "executive_summary": analysis_data.get("executive_summary", ""),
        }
        update_scrubbed_record(
            video_id=v_id,
            cleaned_analysis=markdown_doc,
            metadata=metadata,
            sections_referenced=sections_ref,
            scrub_status="scrubbed",
        )
        with print_lock:
            counters["scrubbed"] += 1
            counters["done"] += 1
            print(
                f"[{counters['done']}/{total}] ✓ {v_id} ({ch_name}) -> {len(markdown_doc.split())} words | {staged_path.name}",
                flush=True,
            )

    if workers <= 1:
        for r in records:
            _process_one(r)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_process_one, r) for r in records]
            for fut in as_completed(futures):
                fut.result()

    print("\n[scrubber] ========================================================", flush=True)
    print("[scrubber] Phase 2 Scrubbing Complete:", flush=True)
    print(f"  - Successfully Scrubbed: {counters['scrubbed']}", flush=True)
    print(f"  - Failed:                {counters['failed']}", flush=True)
    print("[scrubber] ========================================================\n", flush=True)


# ── PHASE 3: Ingest Scrubbed Treatises into LightRAG ───────────────────────────

def sync_pending_to_rag(limit: Optional[int] = None) -> None:
    """Push any scrubbed, pending records from PostgreSQL to LightRAG."""
    init_db()
    print("[pipeline] Querying scrubbed records pending LightRAG ingestion...")
    records = get_pending_records(limit=limit)
    print(f"[pipeline] Found {len(records)} pending records.")

    synced = 0
    for r in records:
        v_id = r["video_id"]
        content = r.get("cleaned_analysis")
        if not content:
            continue
        print(f"[pipeline] Syncing video {v_id} ({r.get('title', '')[:40]})...")
        success, msg = push_to_lightrag(v_id, content)
        print(f"  -> {msg}")
        if success:
            synced += 1

    print(f"\n[pipeline] LightRAG Sync complete: {synced}/{len(records)} successfully ingested.")


# ── DASHBOARD: Pipeline Status Summary ─────────────────────────────────────────

def display_dashboard() -> None:
    """Print the YouTube tracking dashboard table."""
    init_db()
    rows = get_pipeline_status_summary()
    print("\n" + "=" * 90)
    print(f"{'YOUTUBE TRANSCRIPT & RAG INGESTION DASHBOARD':^90}")
    print("=" * 90)
    print(f"{'Channel Name':<28} {'Total':<8} {'Raw OK':<8} {'No Capt':<8} {'Scrubbed':<10} {'Ragged':<8} {'Pending RAG':<12}")
    print("-" * 90)

    total_all = 0
    total_raw = 0
    total_no_capt = 0
    total_scrubbed = 0
    total_ragged = 0
    total_pending_rag = 0

    for r in rows:
        ch = r["channel_name"][:26]
        tot = r["total_videos"]
        raw = r["raw_captured"]
        no_capt = r["no_transcript"]
        scr = r["scrubbed"]
        rag = r["ragged"]
        pen = r["pending_rag"]

        total_all += tot
        total_raw += raw
        total_no_capt += no_capt
        total_scrubbed += scr
        total_ragged += rag
        total_pending_rag += pen

        print(f"{ch:<28} {tot:<8} {raw:<8} {no_capt:<8} {scr:<10} {rag:<8} {pen:<12}")

    print("-" * 90)
    print(f"{'TOTALS':<28} {total_all:<8} {total_raw:<8} {total_no_capt:<8} {total_scrubbed:<10} {total_ragged:<8} {total_pending_rag:<12}")
    print("=" * 90 + "\n")


# ── Single Video Helper ────────────────────────────────────────────────────────

def process_single_video(
    video_url_or_id: str,
    enable_rag: bool = True,
    force: bool = False,
    dry_run: bool = False,
) -> bool:
    """Run full pipeline for a single YouTube video."""
    init_db()
    video_id = extract_video_id(video_url_or_id)
    print(f"\n[pipeline] ========================================================")
    print(f"[pipeline] Processing Video ID: {video_id}")

    if not force and not dry_run and is_video_processed(video_id):
        print(f"[pipeline] Video {video_id} already exists in database. Skipping.")
        return True

    meta = get_video_info(video_id)
    title = meta.get("title", f"YouTube Video {video_id}")
    channel_title = meta.get("channel_title") or "YouTube Channel"

    raw_transcript = get_video_transcript(video_id)
    if not raw_transcript:
        print(f"[pipeline] No transcript available for {video_id}. Flagging.")
        save_raw_video_record(
            video_id=video_id,
            channel_id=meta.get("channel_id"),
            channel_title=channel_title,
            title=title,
            video_url=meta.get("video_url") or f"https://www.youtube.com/watch?v={video_id}",
            published_at=meta.get("published_at"),
            duration_seconds=meta.get("duration_seconds"),
            raw_transcript=None,
            transcript_status="no_transcript",
        )
        return False

    # Save raw first
    save_raw_video_record(
        video_id=video_id,
        channel_id=meta.get("channel_id"),
        channel_title=channel_title,
        title=title,
        video_url=meta.get("video_url") or f"https://www.youtube.com/watch?v={video_id}",
        published_at=meta.get("published_at"),
        duration_seconds=meta.get("duration_seconds"),
        raw_transcript=raw_transcript,
        transcript_status="raw_captured",
    )

    profile = load_channel_profile(channel_title)
    analysis_data = analyze_transcript(
        title=title,
        raw_transcript=raw_transcript,
        channel_title=channel_title,
        video_url=meta.get("video_url"),
        profile=profile,
    )

    markdown_doc = format_to_markdown(
        video_id=video_id,
        analysis_data=analysis_data,
        channel_title=channel_title,
        video_url=meta.get("video_url"),
        profile=profile,
    )

    if dry_run:
        print("\n[pipeline] DRY RUN PREVIEW:\n", markdown_doc[:800] + "...")
        return True

    staged_path = stage_markdown_file(video_id, markdown_doc)
    update_scrubbed_record(
        video_id=video_id,
        cleaned_analysis=markdown_doc,
        metadata=analysis_data,
        sections_referenced=analysis_data.get("sections_referenced", []),
        scrub_status="scrubbed",
    )

    if enable_rag:
        push_to_lightrag(video_id, markdown_doc)

    return True


def main():
    parser = argparse.ArgumentParser(
        description="YouTube Decoupled Pipeline: Scrape Raw -> Profile Noise -> Scrub Treatise -> Ingest RAG"
    )
    # Phase 1: Scrape
    parser.add_argument("--scrape-channel", type=str, help="Scrape all raw transcripts from a channel URL or handle ($0 LLM)")
    # Phase 2A: Profile
    parser.add_argument("--profile-channel", type=str, help="Profile raw transcripts for a channel to detect recurring intro/outro noise")
    # Phase 2B: Scrub
    parser.add_argument("--scrub-channel", type=str, help="Run profile-driven LLM scrubbing on pending raw transcripts for a channel")
    # Phase 3: RAG
    parser.add_argument("--sync-pending-rag", action="store_true", help="Push all scrubbed treatises into LightRAG")
    # Status & Single Video
    parser.add_argument("--status", action="store_true", help="Display pipeline tracking dashboard table")
    parser.add_argument("--video", type=str, help="Process a single video ID or URL")
    # Control flags
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of videos to process")
    parser.add_argument("--workers", type=int, default=1, help="Parallel worker threads for scrubbing")
    parser.add_argument("--force", action="store_true", help="Re-process video even if already present in database")
    parser.add_argument("--dry-run", action="store_true", help="Preview output without database or RAG writes")
    parser.add_argument("--init-db", action="store_true", help="Initialize PostgreSQL schema and tables")

    args = parser.parse_args()

    if args.init_db:
        init_db()
        print("[pipeline] ✓ Database initialized.")
        return

    if args.status:
        display_dashboard()
        return

    if args.scrape_channel:
        scrape_channel_raw(
            channel_url=args.scrape_channel,
            limit=args.limit,
            force=args.force,
        )
        return

    if args.profile_channel:
        profile_channel_cmd(args.profile_channel)
        return

    if args.scrub_channel:
        scrub_channel_cmd(
            channel_title=args.scrub_channel,
            limit=args.limit,
            dry_run=args.dry_run,
            workers=args.workers,
        )
        return

    if args.sync_pending_rag:
        sync_pending_to_rag(limit=args.limit)
        return

    if args.video:
        process_single_video(
            video_url_or_id=args.video,
            enable_rag=False,
            force=args.force,
            dry_run=args.dry_run,
        )
        return

    parser.print_help()


if __name__ == "__main__":
    main()
