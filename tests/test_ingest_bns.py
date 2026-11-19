"""Test for BNS Knowledge Graph & Vector ingestion into workspace 'bns'."""

import pytest
import os
import sys
import json

pytestmark = pytest.mark.requires_db

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from scripts.ingest_bns_snapshot_to_postgres import (
    get_connection,
    decode_vdb_matrix,
    ingest_bns_to_postgres,
    FALLBACK_STAGING_DIR,
)
from scripts.migrate_workspace_default_to_ibc import verify_workspace_counts


def test_decode_vdb_matrix():
    """Verify matrix decoding from NanoVectorDB JSON."""
    chunks_path = os.path.join(FALLBACK_STAGING_DIR, "vdb_chunks.json")
    if not os.path.exists(chunks_path):
        pytest.skip(f"Staging file not found at {chunks_path}")
    
    with open(chunks_path) as f:
        vdb_json = json.load(f)
    
    records, mat = decode_vdb_matrix(vdb_json)
    assert len(records) == 445
    assert mat.shape == (445, 1536)


def test_ingest_bns_execution():
    """Execute BNS ingestion and verify strict workspace isolation."""
    if not os.path.exists(FALLBACK_STAGING_DIR):
        pytest.skip(f"Staging dir not found at {FALLBACK_STAGING_DIR}")
    
    conn = get_connection("local")
    
    # Run ingestion
    stats = ingest_bns_to_postgres(conn, staging_dir=FALLBACK_STAGING_DIR, workspace="bns")
    assert isinstance(stats, dict)
    assert stats["lightrag_doc_full"] == 17
    assert stats["lightrag_graph_nodes"] == 6340
    assert stats["lightrag_graph_edges"] == 4110
    assert stats["lightrag_vdb_chunks"] == 445
    assert stats["lightrag_vdb_entities"] == 5733
    assert stats["lightrag_vdb_relations"] == 4110
    
    # Verify BNS workspace counts
    bns_counts = verify_workspace_counts(conn, workspace="bns")
    assert bns_counts["lightrag_doc_full"] == 17
    assert bns_counts["lightrag_graph_nodes"] == 6340
    assert bns_counts["lightrag_graph_edges"] == 4110
    assert bns_counts["lightrag_vdb_chunks_text_embedding_3_small_1536d"] == 445
    assert bns_counts["lightrag_vdb_entity_text_embedding_3_small_1536d"] == 5733
    assert bns_counts["lightrag_vdb_relation_text_embedding_3_small_1536d"] == 4110
    
    # Verify IBC workspace is 100% UNTOUCHED
    ibc_counts = verify_workspace_counts(conn, workspace="ibc")
    assert ibc_counts["lightrag_doc_full"] == 8116
    assert ibc_counts["lightrag_graph_nodes"] == 64116
    assert ibc_counts["lightrag_graph_edges"] == 89847
    assert ibc_counts["lightrag_vdb_chunks_text_embedding_3_small_1536d"] == 15521
    
    # Verify default workspace remains empty
    default_counts = verify_workspace_counts(conn, workspace="default")
    assert default_counts["lightrag_doc_full"] == 0
    assert default_counts["lightrag_graph_nodes"] == 0
    
    conn.close()
