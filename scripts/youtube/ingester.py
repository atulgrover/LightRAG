"""Staging markdown and pushing documents into LightRAG knowledge graph."""

from pathlib import Path
from typing import Optional, Tuple
import requests
from .config import LIGHTRAG_API_URL, OUTPUT_TRANSCRIPTS_DIR
from .db import update_lightrag_status


def stage_markdown_file(video_id: str, markdown_content: str) -> Path:
    """Save formatted markdown into the staging directory for client vaults and LightRAG."""
    OUTPUT_TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_TRANSCRIPTS_DIR / f"yt_{video_id}.md"
    out_path.write_text(markdown_content, encoding="utf-8")
    return out_path


def push_to_lightrag(
    video_id: str,
    markdown_content: str,
    file_source: Optional[str] = None,
) -> Tuple[bool, str]:
    """Push the formatted document text to the running LightRAG REST server."""
    endpoint = f"{LIGHTRAG_API_URL}/documents/text"
    payload = {
        "text": markdown_content,
        "file_source": file_source or f"transcripts/yt_{video_id}.md",
        "chunking": {
            "strategy": "recursive_character",
        },
    }

    headers = {
        "Content-Type": "application/json",
        "LIGHTRAG-WORKSPACE": "ibc",
    }

    try:
        response = requests.post(endpoint, json=payload, headers=headers, timeout=30)
        if response.status_code in (200, 201):
            update_lightrag_status(video_id, "ingested")
            return True, "Ingested successfully into LightRAG"
        elif response.status_code == 409:
            # Document already exists in LightRAG
            update_lightrag_status(video_id, "ingested")
            return True, "Document already exists in LightRAG"
        else:
            msg = f"HTTP {response.status_code}: {response.text[:200]}"
            update_lightrag_status(video_id, "failed")
            return False, msg
    except requests.exceptions.RequestException as e:
        msg = f"Connection error to LightRAG at {LIGHTRAG_API_URL}: {e}"
        # Leave as pending or mark failed
        print(f"[ingester] Warning: {msg}")
        return False, msg
