#!/usr/bin/env python3
"""
scripts/migrate_workspace_default_to_ibc.py
─────────────────────────────────────────────────────────────────────────────
Atomic PostgreSQL Migration: Re-keys workspace 'default' to 'ibc' across
all LightRAG tables in `lightrag_db`.

Tables Updated:
  • lightrag_doc_full
  • lightrag_doc_status
  • lightrag_doc_chunks
  • lightrag_graph_nodes
  • lightrag_graph_edges
  • lightrag_entity_chunks
  • lightrag_relation_chunks
  • lightrag_full_entities
  • lightrag_full_relations
  • lightrag_llm_cache
  • lightrag_vdb_chunks_text_embedding_3_small_1536d
  • lightrag_vdb_entity_text_embedding_3_small_1536d
  • lightrag_vdb_relation_text_embedding_3_small_1536d
  • lightrag_config (copies $default/* keys to ibc/*)

Usage:
  python scripts/migrate_workspace_default_to_ibc.py [--target local|azure] [--dry-run]
─────────────────────────────────────────────────────────────────────────────
"""

import os
import sys
import argparse
import psycopg2
import psycopg2.extras

DB_TARGETS = {
    "local": {
        "host": "localhost",
        "port": 5432,
        "user": "db",
        "password": "resolutionbazaar2026",
        "dbname": "lightrag_db",
    },
    "azure": {
        "host": "20.198.0.59",
        "port": 5432,
        "user": "db",
        "password": "resolutionbazaar2026",
        "dbname": "lightrag_db",
    }
}

TABLES_TO_MIGRATE = [
    "lightrag_doc_full",
    "lightrag_doc_status",
    "lightrag_doc_chunks",
    "lightrag_graph_nodes",
    "lightrag_graph_edges",
    "lightrag_entity_chunks",
    "lightrag_relation_chunks",
    "lightrag_full_entities",
    "lightrag_full_relations",
    "lightrag_llm_cache",
    "lightrag_vdb_chunks_text_embedding_3_small_1536d",
    "lightrag_vdb_entity_text_embedding_3_small_1536d",
    "lightrag_vdb_relation_text_embedding_3_small_1536d",
]


def get_connection(target: str = "local"):
    """Connect to lightrag_db for target environment."""
    cfg = DB_TARGETS.get(target, DB_TARGETS["local"])
    try:
        conn = psycopg2.connect(
            dbname=cfg["dbname"],
            user=cfg["user"],
            password=cfg["password"],
            host=cfg["host"],
            port=cfg["port"],
            connect_timeout=10,
        )
        return conn
    except Exception:
        if target == "local":
            return psycopg2.connect(
                dbname="lightrag_db",
                user=os.environ.get("USER", "atulgrover"),
                host="localhost",
                port=5432,
                connect_timeout=5,
            )
        raise


def verify_workspace_counts(conn, workspace: str = "default") -> dict:
    """Return row counts for each table for a given workspace."""
    counts = {}
    cur = conn.cursor()
    for tbl in TABLES_TO_MIGRATE:
        cur.execute(f"SELECT count(*) FROM {tbl} WHERE workspace = %s;", (workspace,))
        counts[tbl] = cur.fetchone()[0]
    return counts


def migrate_workspace_default_to_ibc(conn, dry_run: bool = False) -> dict:
    """Atomically migrate all records from workspace 'default' to 'ibc'."""
    conn.autocommit = False
    cur = conn.cursor()

    before_counts = verify_workspace_counts(conn, workspace="default")
    total_records = sum(before_counts.values())

    if total_records == 0:
        print("  ℹ️ No records found under workspace 'default'. Already migrated?")
        return {"before": before_counts, "after": verify_workspace_counts(conn, workspace="ibc"), "updated": 0}

    print(f"\n[1/4] Found {total_records:,d} total records under workspace 'default' across {len(TABLES_TO_MIGRATE)} tables.")

    if dry_run:
        print("  [DRY RUN] Rolled back without executing changes.")
        conn.rollback()
        return {"before": before_counts, "updated": 0, "dry_run": True}

    try:
        # Step 1: Detect and temporarily drop HNSW vector indexes to accelerate bulk update
        print("\n[2/5] Detecting HNSW indexes on vector tables...")
        cur.execute("""
            SELECT tablename, indexname, indexdef 
            FROM pg_indexes 
            WHERE indexdef ILIKE '%%hnsw%%' 
              AND tablename = ANY(%s);
        """, (TABLES_TO_MIGRATE,))
        hnsw_indexes = cur.fetchall()
        for tbl, idx_name, idx_def in hnsw_indexes:
            print(f"  • Found HNSW index: {idx_name} on {tbl}")
            cur.execute(f"DROP INDEX IF EXISTS {idx_name};")
            print(f"    ↳ Dropped {idx_name} for high-speed tuple update")

        # Step 2: Temporarily drop composite non-deferrable foreign keys
        print("\n[3/5] Dropping composite foreign key constraints on lightrag_graph_edges...")
        cur.execute("ALTER TABLE lightrag_graph_edges DROP CONSTRAINT IF EXISTS fk_lightrag_graph_edges_src;")
        cur.execute("ALTER TABLE lightrag_graph_edges DROP CONSTRAINT IF EXISTS fk_lightrag_graph_edges_tgt;")

        # Step 3: Update all 13 tables from 'default' to 'ibc'
        print("\n[4/5] Updating workspace = 'ibc' across all data and vector tables...")
        for tbl in TABLES_TO_MIGRATE:
            cur.execute(f"UPDATE {tbl} SET workspace = 'ibc' WHERE workspace = 'default';")
            print(f"  • {tbl:<50}: {cur.rowcount:>8,d} rows re-keyed")

        # Step 4: Re-add composite foreign key constraints
        print("\n[5/5] Restoring constraints and indexes...")
        cur.execute("""
            ALTER TABLE lightrag_graph_edges 
            ADD CONSTRAINT fk_lightrag_graph_edges_src 
            FOREIGN KEY (workspace, namespace, src_id) 
            REFERENCES lightrag_graph_nodes(workspace, namespace, id) 
            ON DELETE CASCADE;
        """)
        cur.execute("""
            ALTER TABLE lightrag_graph_edges 
            ADD CONSTRAINT fk_lightrag_graph_edges_tgt 
            FOREIGN KEY (workspace, namespace, tgt_id) 
            REFERENCES lightrag_graph_nodes(workspace, namespace, id) 
            ON DELETE CASCADE;
        """)
        print("  • Restored foreign keys on lightrag_graph_edges")

        # Step 5: Duplicate lightrag_config baseline shards to 'ibc' (if table exists)
        cur.execute("SELECT to_regclass('public.lightrag_config');")
        if cur.fetchone()[0] is not None:
            cur.execute("""
                INSERT INTO lightrag_config (workspace, id, value, create_time, update_time)
                SELECT 
                    workspace, 
                    REPLACE(id, '$default/', 'ibc/'), 
                    jsonb_set(value, '{workspace}', '"ibc"'), 
                    NOW(), 
                    NOW()
                FROM lightrag_config 
                WHERE id LIKE '$default/%'
                ON CONFLICT (workspace, id) DO NOTHING;
            """)
            print(f"  • lightrag_config baseline shards duplicated to 'ibc/*': {cur.rowcount} entries")

        # Step 6: Recreate HNSW vector indexes cleanly
        if hnsw_indexes:
            print("\n  • Rebuilding HNSW vector indexes with clean batch graph structures...")
            cur.execute("SET maintenance_work_mem = '128MB';")
            for tbl, idx_name, idx_def in hnsw_indexes:
                print(f"    Building {idx_name} on {tbl}...")
                cur.execute(idx_def)
                print(f"    ↳ Rebuilt {idx_name} successfully")

        # Commit transaction
        conn.commit()
        print("\n✅ Transaction COMMITTED successfully.")

        after_counts = verify_workspace_counts(conn, workspace="ibc")
        return {"before": before_counts, "after": after_counts, "updated": total_records}

    except Exception as e:
        conn.rollback()
        print(f"\n❌ Migration failed! Transaction ROLLED BACK. Error: {e}")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate LightRAG workspace 'default' to 'ibc'.")
    parser.add_argument("--target", choices=["local", "azure"], default="local", help="Target database environment")
    parser.add_argument("--dry-run", action="store_true", help="Simulate migration without committing")
    parser.add_argument("--verify", action="store_true", help="Only check current workspace counts")
    args = parser.parse_args()

    conn = get_connection(args.target)
    if args.verify:
        print(f"\n--- Workspace Counts on {args.target.upper()} ---")
        for ws in ["default", "ibc", "bns"]:
            counts = verify_workspace_counts(conn, workspace=ws)
            tot = sum(counts.values())
            print(f"Workspace '{ws}': {tot:,d} total records")
    else:
        migrate_workspace_default_to_ibc(conn, dry_run=args.dry_run)
    conn.close()
