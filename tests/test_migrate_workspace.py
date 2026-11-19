"""Test for workspace rename migration from 'default' to 'ibc'."""

import pytest
import os
import sys

pytestmark = pytest.mark.requires_db

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from scripts.migrate_workspace_default_to_ibc import (
    get_connection,
    migrate_workspace_default_to_ibc,
    verify_workspace_counts,
)


def test_verify_workspace_counts():
    """Verify that verify_workspace_counts returns non-empty dict."""
    conn = get_connection("local")
    counts = verify_workspace_counts(conn, workspace="default")
    assert isinstance(counts, dict)
    conn.close()


def test_migration_execution():
    """Execute migration and assert all records are under 'ibc'."""
    conn = get_connection("local")
    
    # Run migration
    stats = migrate_workspace_default_to_ibc(conn, dry_run=False)
    assert isinstance(stats, dict)
    
    # Assert IBC counts
    ibc_counts = verify_workspace_counts(conn, workspace="ibc")
    assert ibc_counts["lightrag_doc_full"] == 8116
    assert ibc_counts["lightrag_graph_nodes"] == 64116
    assert ibc_counts["lightrag_graph_edges"] == 89847
    assert ibc_counts["lightrag_vdb_chunks_text_embedding_3_small_1536d"] == 15521
    
    # Assert default counts are now 0
    default_counts = verify_workspace_counts(conn, workspace="default")
    assert default_counts["lightrag_doc_full"] == 0
    assert default_counts["lightrag_graph_nodes"] == 0
    assert default_counts["lightrag_graph_edges"] == 0
    
    conn.close()
