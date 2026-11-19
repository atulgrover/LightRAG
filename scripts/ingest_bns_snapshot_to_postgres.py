#!/usr/bin/env python3
"""
scripts/ingest_bns_snapshot_to_postgres.py
─────────────────────────────────────────────────────────────────────────────
Ingests pre-computed Bharatiya Nyaya Sanhita (BNS) LightRAG Knowledge Graph
and 1536-dimensional vector embeddings from `bns_lightrag.tar.gz` into
PostgreSQL `lightrag_db` under `workspace = 'bns'`.

Zero OpenAI API calls ($0.00 cost) — preserves all pre-computed graph
relationships, text chunks, and embedding vectors.

Usage:
  python scripts/ingest_bns_snapshot_to_postgres.py [--target local|azure] [--tar-path PATH]
─────────────────────────────────────────────────────────────────────────────
"""

import os
import sys
import json
import base64
import tarfile
import argparse
import tempfile
import numpy as np
import networkx as nx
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

DEFAULT_TAR_PATH = "/Volumes/RBZ_DATA/Seagate_Archive/bns_lightrag.tar.gz"
FALLBACK_STAGING_DIR = "/Users/atulgrover/.gemini/antigravity/brain/bd10a70b-9a2b-4c75-bd4a-28c512f83b83/scratch/bns_staging"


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


def extract_archive(tar_path: str, extract_to: str):
    """Extract tar.gz snapshot to directory."""
    print(f"📦 Extracting {tar_path} to {extract_to}...")
    with tarfile.open(tar_path, "r:gz") as tar:
        tar.extractall(path=extract_to)


def decode_vdb_matrix(vdb_json: dict) -> tuple[list[dict], np.ndarray]:
    """Decode NanoVectorDB JSON into records list and numpy float32 matrix."""
    dim = vdb_json["embedding_dim"]
    records = vdb_json["data"]
    matrix_bytes = base64.b64decode(vdb_json["matrix"])
    matrix = np.frombuffer(matrix_bytes, dtype=np.float32).reshape(-1, dim)
    if matrix.shape[0] != len(records):
        raise ValueError(f"Matrix rows ({matrix.shape[0]}) != record count ({len(records)})")
    return records, matrix


def ingest_bns_to_postgres(conn, staging_dir: str, workspace: str = "bns") -> dict:
    """Atomically ingest all BNS files into PostgreSQL lightrag_db."""
    conn.autocommit = False
    cur = conn.cursor()
    stats = {}

    try:
        print(f"\n🚀 Beginning ingestion for workspace '{workspace}'...")

        # -------------------------------------------------------------
        # 1. Full Documents (lightrag_doc_full)
        # -------------------------------------------------------------
        full_docs_path = os.path.join(staging_dir, "kv_store_full_docs.json")
        if os.path.exists(full_docs_path):
            with open(full_docs_path) as f:
                full_docs = json.load(f)
            doc_rows = []
            for doc_id, doc_val in full_docs.items():
                content = doc_val.get("content", "")
                doc_name = doc_val.get("doc_name", doc_id)
                meta = json.dumps(doc_val.get("meta", {}))
                doc_rows.append((doc_id, workspace, doc_name, content, meta))
            
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_doc_full (id, workspace, doc_name, content, meta)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE 
                SET content = EXCLUDED.content, doc_name = EXCLUDED.doc_name, meta = EXCLUDED.meta;
                """,
                doc_rows,
                page_size=500
            )
            stats["lightrag_doc_full"] = len(doc_rows)
            print(f"  • Ingested {len(doc_rows):>6,d} rows into lightrag_doc_full")

        # -------------------------------------------------------------
        # 2. Document Status (lightrag_doc_status)
        # -------------------------------------------------------------
        doc_status_path = os.path.join(staging_dir, "kv_store_doc_status.json")
        if os.path.exists(doc_status_path):
            with open(doc_status_path) as f:
                doc_statuses = json.load(f)
            status_rows = []
            for doc_id, sval in doc_statuses.items():
                status_rows.append((
                    workspace,
                    doc_id,
                    sval.get("content_summary", ""),
                    sval.get("content_length", 0),
                    sval.get("chunks_count", 0),
                    sval.get("status", "processed"),
                    sval.get("file_path", ""),
                    json.dumps(sval.get("chunks_list", [])),
                    json.dumps(sval.get("metadata", {}))
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_doc_status (workspace, id, content_summary, content_length, chunks_count, status, file_path, chunks_list, metadata)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE
                SET status = EXCLUDED.status, chunks_count = EXCLUDED.chunks_count;
                """,
                status_rows,
                page_size=500
            )
            stats["lightrag_doc_status"] = len(status_rows)
            print(f"  • Ingested {len(status_rows):>6,d} rows into lightrag_doc_status")

        # -------------------------------------------------------------
        # 3. Document Text Chunks (lightrag_doc_chunks)
        # -------------------------------------------------------------
        chunks_path = os.path.join(staging_dir, "kv_store_text_chunks.json")
        if os.path.exists(chunks_path):
            with open(chunks_path) as f:
                chunks = json.load(f)
            chunk_rows = []
            for chunk_id, cval in chunks.items():
                chunk_rows.append((
                    chunk_id,
                    workspace,
                    cval.get("full_doc_id", ""),
                    cval.get("chunk_order_index", 0),
                    cval.get("tokens", 0),
                    cval.get("content", ""),
                    cval.get("file_path", ""),
                    json.dumps(cval.get("llm_cache_list", []))
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_doc_chunks (id, workspace, full_doc_id, chunk_order_index, tokens, content, file_path, llm_cache_list)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE
                SET content = EXCLUDED.content, tokens = EXCLUDED.tokens;
                """,
                chunk_rows,
                page_size=1000
            )
            stats["lightrag_doc_chunks"] = len(chunk_rows)
            print(f"  • Ingested {len(chunk_rows):>6,d} rows into lightrag_doc_chunks")

        # -------------------------------------------------------------
        # 4. Knowledge Graph Nodes (lightrag_graph_nodes)
        # -------------------------------------------------------------
        graph_path = os.path.join(staging_dir, "graph_chunk_entity_relation.graphml")
        if os.path.exists(graph_path):
            G = nx.read_graphml(graph_path)
            node_rows = []
            for node_id, attrs in G.nodes(data=True):
                node_rows.append((
                    workspace,
                    "chunk_entity_relation",
                    node_id,
                    json.dumps(attrs)
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_graph_nodes (workspace, namespace, id, properties)
                VALUES %s
                ON CONFLICT (workspace, namespace, id) DO UPDATE
                SET properties = EXCLUDED.properties;
                """,
                node_rows,
                page_size=1000
            )
            stats["lightrag_graph_nodes"] = len(node_rows)
            print(f"  • Ingested {len(node_rows):>6,d} rows into lightrag_graph_nodes")

            # ---------------------------------------------------------
            # 5. Knowledge Graph Edges (lightrag_graph_edges)
            # ---------------------------------------------------------
            edge_rows = []
            for u, v, attrs in G.edges(data=True):
                edge_rows.append((
                    workspace,
                    "chunk_entity_relation",
                    u,
                    v,
                    json.dumps(attrs)
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_graph_edges (workspace, namespace, src_id, tgt_id, properties)
                VALUES %s
                ON CONFLICT (workspace, namespace, src_id, tgt_id) DO UPDATE
                SET properties = EXCLUDED.properties;
                """,
                edge_rows,
                page_size=1000
            )
            stats["lightrag_graph_edges"] = len(edge_rows)
            print(f"  • Ingested {len(edge_rows):>6,d} rows into lightrag_graph_edges")

            # ---------------------------------------------------------
            # 6. Entity & Relation Chunk Tracking
            # ---------------------------------------------------------
            entity_chunk_rows = []
            for node_id, attrs in G.nodes(data=True):
                src_ids = attrs.get("source_id", "").split("<SEP>") if attrs.get("source_id") else []
                entity_chunk_rows.append((
                    node_id,
                    workspace,
                    json.dumps(src_ids),
                    len(src_ids)
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_entity_chunks (id, workspace, chunk_ids, count)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE
                SET chunk_ids = EXCLUDED.chunk_ids, count = EXCLUDED.count;
                """,
                entity_chunk_rows,
                page_size=1000
            )
            stats["lightrag_entity_chunks"] = len(entity_chunk_rows)

            relation_chunk_rows = []
            for u, v, attrs in G.edges(data=True):
                rel_id = f"{u}<SEP>{v}"
                src_ids = attrs.get("source_id", "").split("<SEP>") if attrs.get("source_id") else []
                relation_chunk_rows.append((
                    rel_id,
                    workspace,
                    json.dumps(src_ids),
                    len(src_ids)
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_relation_chunks (id, workspace, chunk_ids, count)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE
                SET chunk_ids = EXCLUDED.chunk_ids, count = EXCLUDED.count;
                """,
                relation_chunk_rows,
                page_size=1000
            )
            stats["lightrag_relation_chunks"] = len(relation_chunk_rows)

        # -------------------------------------------------------------
        # 7. Write-Ahead Recovery Anchors
        # -------------------------------------------------------------
        full_entities_path = os.path.join(staging_dir, "kv_store_full_entities.json")
        if os.path.exists(full_entities_path):
            with open(full_entities_path) as f:
                full_ent = json.load(f)
            fe_rows = []
            for doc_id, val in full_ent.items():
                fe_rows.append((
                    doc_id,
                    workspace,
                    json.dumps(val.get("entity_names", [])),
                    val.get("count", len(val.get("entity_names", [])))
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_full_entities (id, workspace, entity_names, count)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE SET entity_names = EXCLUDED.entity_names;
                """,
                fe_rows,
                page_size=500
            )
            stats["lightrag_full_entities"] = len(fe_rows)

        full_rel_path = os.path.join(staging_dir, "kv_store_full_relations.json")
        if os.path.exists(full_rel_path):
            with open(full_rel_path) as f:
                full_rel = json.load(f)
            fr_rows = []
            for doc_id, val in full_rel.items():
                fr_rows.append((
                    doc_id,
                    workspace,
                    json.dumps(val.get("relation_pairs", [])),
                    val.get("count", len(val.get("relation_pairs", [])))
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_full_relations (id, workspace, relation_pairs, count)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE SET relation_pairs = EXCLUDED.relation_pairs;
                """,
                fr_rows,
                page_size=500
            )
            stats["lightrag_full_relations"] = len(fr_rows)

        # -------------------------------------------------------------
        # 8. LLM Extraction Cache
        # -------------------------------------------------------------
        cache_path = os.path.join(staging_dir, "kv_store_llm_response_cache.json")
        if os.path.exists(cache_path):
            with open(cache_path) as f:
                cache_data = json.load(f)
            cache_rows = []
            for cid, cval in cache_data.items():
                cache_rows.append((
                    workspace,
                    cid,
                    cval.get("original_prompt", ""),
                    cval.get("return", ""),
                    cval.get("cache_type", "extract")
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_llm_cache (workspace, id, original_prompt, return_value, cache_type)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE SET return_value = EXCLUDED.return_value;
                """,
                cache_rows,
                page_size=1000
            )
            stats["lightrag_llm_cache"] = len(cache_rows)
            print(f"  • Ingested {len(cache_rows):>6,d} rows into lightrag_llm_cache")

        # -------------------------------------------------------------
        # 9. Chunk Vector Embeddings (1536-dim)
        # -------------------------------------------------------------
        vdb_chunks_path = os.path.join(staging_dir, "vdb_chunks.json")
        if os.path.exists(vdb_chunks_path):
            with open(vdb_chunks_path) as f:
                vdb_chunks = json.load(f)
            records, mat = decode_vdb_matrix(vdb_chunks)
            vdb_chunk_rows = []
            for i, rec in enumerate(records):
                vec_str = "[" + ",".join(map(str, mat[i].tolist())) + "]"
                vdb_chunk_rows.append((
                    rec["__id__"],
                    workspace,
                    rec.get("tokens", 0),
                    rec.get("chunk_order_index", 0),
                    rec.get("full_doc_id", ""),
                    rec.get("content", ""),
                    vec_str,
                    rec.get("file_path", "")
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_vdb_chunks_text_embedding_3_small_1536d
                (id, workspace, tokens, chunk_order_index, full_doc_id, content, content_vector, file_path)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE 
                SET content_vector = EXCLUDED.content_vector, content = EXCLUDED.content;
                """,
                vdb_chunk_rows,
                page_size=500
            )
            stats["lightrag_vdb_chunks"] = len(vdb_chunk_rows)
            print(f"  • Ingested {len(vdb_chunk_rows):>6,d} vectors into lightrag_vdb_chunks")

        # -------------------------------------------------------------
        # 10. Entity Vector Embeddings (1536-dim)
        # -------------------------------------------------------------
        vdb_entities_path = os.path.join(staging_dir, "vdb_entities.json")
        if os.path.exists(vdb_entities_path):
            with open(vdb_entities_path) as f:
                vdb_ent = json.load(f)
            records, mat = decode_vdb_matrix(vdb_ent)
            vdb_ent_rows = []
            for i, rec in enumerate(records):
                vec_str = "[" + ",".join(map(str, mat[i].tolist())) + "]"
                src_ids = rec.get("source_id", "").split("<SEP>") if rec.get("source_id") else []
                vdb_ent_rows.append((
                    rec["__id__"],
                    workspace,
                    rec.get("entity_name", rec["__id__"]),
                    rec.get("content", ""),
                    vec_str,
                    src_ids,
                    rec.get("file_path", "")
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_vdb_entity_text_embedding_3_small_1536d
                (id, workspace, entity_name, content, content_vector, chunk_ids, file_path)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE 
                SET content_vector = EXCLUDED.content_vector, content = EXCLUDED.content;
                """,
                vdb_ent_rows,
                page_size=500
            )
            stats["lightrag_vdb_entities"] = len(vdb_ent_rows)
            print(f"  • Ingested {len(vdb_ent_rows):>6,d} vectors into lightrag_vdb_entities")

        # -------------------------------------------------------------
        # 11. Relationship Vector Embeddings (1536-dim)
        # -------------------------------------------------------------
        vdb_rel_path = os.path.join(staging_dir, "vdb_relationships.json")
        if os.path.exists(vdb_rel_path):
            with open(vdb_rel_path) as f:
                vdb_rel = json.load(f)
            records, mat = decode_vdb_matrix(vdb_rel)
            vdb_rel_rows = []
            for i, rec in enumerate(records):
                vec_str = "[" + ",".join(map(str, mat[i].tolist())) + "]"
                src_ids = rec.get("source_id", "").split("<SEP>") if rec.get("source_id") else []
                vdb_rel_rows.append((
                    rec["__id__"],
                    workspace,
                    rec.get("src_id", ""),
                    rec.get("tgt_id", ""),
                    rec.get("content", ""),
                    vec_str,
                    src_ids,
                    rec.get("file_path", "")
                ))
            psycopg2.extras.execute_values(
                cur,
                """
                INSERT INTO lightrag_vdb_relation_text_embedding_3_small_1536d
                (id, workspace, source_id, target_id, content, content_vector, chunk_ids, file_path)
                VALUES %s
                ON CONFLICT (workspace, id) DO UPDATE 
                SET content_vector = EXCLUDED.content_vector, content = EXCLUDED.content;
                """,
                vdb_rel_rows,
                page_size=500
            )
            stats["lightrag_vdb_relations"] = len(vdb_rel_rows)
            print(f"  • Ingested {len(vdb_rel_rows):>6,d} vectors into lightrag_vdb_relations")

        # Commit entire transaction
        conn.commit()
        print(f"\n✅ All BNS records successfully committed to workspace '{workspace}'!")
        return stats

    except Exception as e:
        conn.rollback()
        print(f"\n❌ Ingestion failed! Rolled back. Error: {e}")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest BNS Knowledge Graph & Vectors into PostgreSQL.")
    parser.add_argument("--target", choices=["local", "azure"], default="local", help="Target database environment")
    parser.add_argument("--tar-path", default=DEFAULT_TAR_PATH, help="Path to bns_lightrag.tar.gz")
    parser.add_argument("--staging-dir", default=FALLBACK_STAGING_DIR, help="Path to already extracted staging directory")
    args = parser.parse_args()

    conn = get_connection(args.target)
    
    staging = args.staging_dir
    if not os.path.exists(staging) or not os.path.exists(os.path.join(staging, "vdb_chunks.json")):
        if os.path.exists(args.tar_path):
            tmp_dir = tempfile.mkdtemp(prefix="bns_ingest_")
            extract_archive(args.tar_path, tmp_dir)
            staging = tmp_dir
        else:
            raise FileNotFoundError(f"Neither staging dir nor tar archive found at {args.tar_path}")

    stats = ingest_bns_to_postgres(conn, staging_dir=staging, workspace="bns")
    conn.close()
