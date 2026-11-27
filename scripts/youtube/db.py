"""PostgreSQL database operations for YouTube video transcripts."""

import json
from typing import Any, Dict, List, Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from .config import DB_HOST, DB_NAME, DB_PASSWORD, DB_PORT, DB_USER


def get_connection():
    """Establish and return a connection to PostgreSQL."""
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
    )


def init_db():
    """Ensure the youtube_transcripts table, new columns, and indexes exist."""
    create_table_sql = """
    CREATE TABLE IF NOT EXISTS youtube_transcripts (
        id SERIAL PRIMARY KEY,
        video_id VARCHAR(64) UNIQUE NOT NULL,
        channel_id VARCHAR(128),
        channel_title VARCHAR(255),
        title TEXT NOT NULL,
        video_url TEXT NOT NULL,
        published_at TIMESTAMP,
        duration_seconds INT,
        raw_transcript TEXT,
        cleaned_analysis TEXT,
        metadata JSONB DEFAULT '{}'::jsonb,
        sections_referenced JSONB DEFAULT '[]'::jsonb,
        transcript_status VARCHAR(20) DEFAULT 'pending',
        scrub_status VARCHAR(20) DEFAULT 'pending',
        lightrag_status VARCHAR(20) DEFAULT 'pending',
        created_at TIMESTAMP DEFAULT NOW(),
        updated_at TIMESTAMP DEFAULT NOW()
    );

    ALTER TABLE youtube_transcripts ADD COLUMN IF NOT EXISTS transcript_status VARCHAR(20) DEFAULT 'pending';
    ALTER TABLE youtube_transcripts ADD COLUMN IF NOT EXISTS scrub_status VARCHAR(20) DEFAULT 'pending';

    CREATE INDEX IF NOT EXISTS idx_yt_transcripts_status ON youtube_transcripts(lightrag_status);
    CREATE INDEX IF NOT EXISTS idx_yt_transcripts_scrub ON youtube_transcripts(scrub_status);
    CREATE INDEX IF NOT EXISTS idx_yt_transcripts_video_id ON youtube_transcripts(video_id);
    CREATE INDEX IF NOT EXISTS idx_yt_transcripts_channel ON youtube_transcripts(channel_title);
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(create_table_sql)
        conn.commit()


def is_video_processed(video_id: str) -> bool:
    """Check whether a video transcript has already been successfully captured."""
    query = "SELECT 1 FROM youtube_transcripts WHERE video_id = %s AND raw_transcript IS NOT NULL LIMIT 1;"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (video_id,))
            return cur.fetchone() is not None


def save_raw_video_record(
    video_id: str,
    channel_id: Optional[str],
    channel_title: Optional[str],
    title: str,
    video_url: str,
    published_at: Optional[str],
    duration_seconds: Optional[int],
    raw_transcript: Optional[str],
    transcript_status: str = "raw_captured",
) -> int:
    """Phase 1: Insert or update raw video metadata and transcript ($0 LLM cost)."""
    query = """
    INSERT INTO youtube_transcripts (
        video_id,
        channel_id,
        channel_title,
        title,
        video_url,
        published_at,
        duration_seconds,
        raw_transcript,
        transcript_status,
        scrub_status,
        lightrag_status,
        updated_at
    ) VALUES (
        %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', 'pending', NOW()
    )
    ON CONFLICT (video_id) DO UPDATE SET
        channel_id = EXCLUDED.channel_id,
        channel_title = EXCLUDED.channel_title,
        title = EXCLUDED.title,
        video_url = EXCLUDED.video_url,
        published_at = EXCLUDED.published_at,
        duration_seconds = EXCLUDED.duration_seconds,
        raw_transcript = COALESCE(EXCLUDED.raw_transcript, youtube_transcripts.raw_transcript),
        transcript_status = EXCLUDED.transcript_status,
        updated_at = NOW()
    RETURNING id;
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    video_id,
                    channel_id,
                    channel_title,
                    title,
                    video_url,
                    published_at,
                    duration_seconds,
                    raw_transcript,
                    transcript_status,
                ),
            )
            inserted_id = cur.fetchone()[0]
        conn.commit()
        return inserted_id


def update_scrubbed_record(
    video_id: str,
    cleaned_analysis: str,
    metadata: Dict[str, Any],
    sections_referenced: List[str],
    scrub_status: str = "scrubbed",
) -> None:
    """Phase 2: Save the synthesized, anonymized legal treatise and update scrub status."""
    query = """
    UPDATE youtube_transcripts
    SET
        cleaned_analysis = %s,
        metadata = %s,
        sections_referenced = %s,
        scrub_status = %s,
        updated_at = NOW()
    WHERE video_id = %s;
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    cleaned_analysis,
                    json.dumps(metadata),
                    json.dumps(sections_referenced),
                    scrub_status,
                    video_id,
                ),
            )
        conn.commit()


def save_video_record(
    video_id: str,
    channel_id: Optional[str],
    channel_title: Optional[str],
    title: str,
    video_url: str,
    published_at: Optional[str],
    duration_seconds: Optional[int],
    raw_transcript: str,
    cleaned_analysis: str,
    metadata: Dict[str, Any],
    sections_referenced: List[str],
    lightrag_status: str = "pending",
) -> int:
    """Legacy helper: Insert or update full record at once."""
    query = """
    INSERT INTO youtube_transcripts (
        video_id,
        channel_id,
        channel_title,
        title,
        video_url,
        published_at,
        duration_seconds,
        raw_transcript,
        cleaned_analysis,
        metadata,
        sections_referenced,
        transcript_status,
        scrub_status,
        lightrag_status,
        updated_at
    ) VALUES (
        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'raw_captured', 'scrubbed', %s, NOW()
    )
    ON CONFLICT (video_id) DO UPDATE SET
        channel_id = EXCLUDED.channel_id,
        channel_title = EXCLUDED.channel_title,
        title = EXCLUDED.title,
        video_url = EXCLUDED.video_url,
        published_at = EXCLUDED.published_at,
        duration_seconds = EXCLUDED.duration_seconds,
        raw_transcript = EXCLUDED.raw_transcript,
        cleaned_analysis = EXCLUDED.cleaned_analysis,
        metadata = EXCLUDED.metadata,
        sections_referenced = EXCLUDED.sections_referenced,
        scrub_status = 'scrubbed',
        lightrag_status = EXCLUDED.lightrag_status,
        updated_at = NOW()
    RETURNING id;
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    video_id,
                    channel_id,
                    channel_title,
                    title,
                    video_url,
                    published_at,
                    duration_seconds,
                    raw_transcript,
                    cleaned_analysis,
                    json.dumps(metadata),
                    json.dumps(sections_referenced),
                    lightrag_status,
                ),
            )
            inserted_id = cur.fetchone()[0]
        conn.commit()
        return inserted_id


def update_lightrag_status(video_id: str, status: str) -> None:
    """Update the lightrag_status of a given video record."""
    query = """
    UPDATE youtube_transcripts
    SET lightrag_status = %s, updated_at = NOW()
    WHERE video_id = %s;
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (status, video_id))
        conn.commit()


def get_pending_scrub_records(
    channel_title: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Retrieve raw transcripts ready for Phase 2 scrubbing."""
    query = """
    SELECT
        id,
        video_id,
        channel_id,
        channel_title,
        title,
        video_url,
        raw_transcript,
        transcript_status,
        scrub_status
    FROM youtube_transcripts
    WHERE transcript_status = 'raw_captured'
      AND scrub_status = 'pending'
      AND raw_transcript IS NOT NULL
    """
    params: List[Any] = []
    if channel_title:
        query += " AND channel_title ILIKE %s"
        params.append(f"%{channel_title}%")
    query += " ORDER BY id ASC"
    if limit is not None:
        query += f" LIMIT {int(limit)}"
    query += ";"

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]


def get_channel_raw_transcripts(
    channel_title: str,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Fetch sample raw transcripts for a channel to feed the Noise Profiler."""
    query = """
    SELECT video_id, title, raw_transcript
    FROM youtube_transcripts
    WHERE channel_title ILIKE %s
      AND raw_transcript IS NOT NULL
      AND length(raw_transcript) > 50
    ORDER BY id ASC
    LIMIT %s;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (f"%{channel_title}%", limit))
            return [dict(row) for row in cur.fetchall()]


def get_pending_records(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Retrieve records that have been scrubbed but not yet ingested into LightRAG."""
    query = """
    SELECT
        id,
        video_id,
        channel_id,
        channel_title,
        title,
        video_url,
        published_at,
        duration_seconds,
        cleaned_analysis,
        metadata,
        sections_referenced,
        scrub_status,
        lightrag_status
    FROM youtube_transcripts
    WHERE scrub_status = 'scrubbed'
      AND lightrag_status = 'pending'
      AND cleaned_analysis IS NOT NULL
      AND cleaned_analysis != ''
    ORDER BY id ASC
    """
    if limit is not None:
        query += f" LIMIT {int(limit)}"
    query += ";"

    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query)
            return [dict(row) for row in cur.fetchall()]


def get_pipeline_status_summary() -> List[Dict[str, Any]]:
    """Generate pipeline tracking dashboard metrics grouped by channel."""
    query = """
    SELECT
        COALESCE(channel_title, 'Unknown') as channel_name,
        COUNT(*) as total_videos,
        COUNT(*) FILTER (WHERE transcript_status = 'raw_captured') as raw_captured,
        COUNT(*) FILTER (WHERE transcript_status = 'no_transcript') as no_transcript,
        COUNT(*) FILTER (WHERE scrub_status = 'scrubbed') as scrubbed,
        COUNT(*) FILTER (WHERE scrub_status = 'pending') as pending_scrub,
        COUNT(*) FILTER (WHERE lightrag_status IN ('ingested', 'ragged')) as ragged,
        COUNT(*) FILTER (WHERE lightrag_status = 'pending' AND scrub_status = 'scrubbed') as pending_rag
    FROM youtube_transcripts
    GROUP BY COALESCE(channel_title, 'Unknown')
    ORDER BY total_videos DESC;
    """
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query)
            return [dict(row) for row in cur.fetchall()]
