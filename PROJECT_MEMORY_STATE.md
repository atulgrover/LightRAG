# PROJECT_MEMORY_STATE: Commercial Laws & Multi-Statute 4-Layer Architecture
**Last Updated**: 2026-12-08T17:13:00+05:30  
**Status**: UPGRADED TO LIGHTRAG v1.5.9 (`0357`) + JINA RERANKER LIVE ON LOCAL & AZURE  
**Storage Tier**: POSTGRESQL (`lightrag_db` with PGTableGraphStorage & pgvector HNSW)  
**Primary Architect / User**: Atul Grover  

---

## 1. Executive Summary & Accomplishments (2026-12-08)

1. **Azure Post-Sync Verification (`20.198.0.59`)**:
   - Verified `lightrag.service` active and all 3 HNSW vector indexes (`chunks`, `entity`, `relation`) rebuilt cleanly.
   - Confirmed exact database parity with local: `workspace = 'ibc'` (**73,554** nodes) and `workspace = 'bns'` (**6,340** nodes).

2. **Merged Upstream `HKUDS/LightRAG` (`v1.5.9` / API `0357`)**:
   - Merged `origin/main` (`5d355af92`, 1,563 commits) cleanly into `main` (`fe1dbc821`).
   - Preserved custom dynamic multi-workspace routing (`get_active_rag` in `lightrag/api/routers/query_routes.py`) across `/query`, `/query/stream`, and `/query/data`.
   - Gained upstream PostgreSQL in-DB edge ranking (`PGTableGraphStorage`), `hnsw.ef_search` recall widening, `DELETE /documents/query_cache`, `lightrag-cli` / `lightrag-cli[mcp]`, and `migrate_kv_storage`.

3. **Enabled Jina AI Reranker (`jina-reranker-v2-base-multilingual`)**:
   - Configured `RERANK_BINDING=jina`, `RERANK_MODEL=jina-reranker-v2-base-multilingual`, `RERANK_BINDING_HOST=https://api.jina.ai/v1/rerank`, and `RERANK_BINDING_API_KEY` on both Local and Azure.
   - Verified `mix` mode retrieval reranking chunks cleanly (`20 chunks from 173 original chunks` → `200 OK`).

---

## 2. Active Statutory Workspaces in PostgreSQL (`lightrag_db`)

| Metric / Table | Local & Azure (`ibc` + `bns`) | Status |
| :--- | :--- | :--- |
| **Knowledge Graph Nodes (`ibc`)** | **73,554** | Live & Indexed (HNSW) |
| **Knowledge Graph Nodes (`bns`)** | **6,340** | Live & Indexed (HNSW) |
| **Full Documents** | **8,852** | `100%` processed |
| **Reranker** | `jina-reranker-v2-base-multilingual` | Enabled (`mix` mode active) |

---

## 3. Agenda & Tasks for Tomorrow
1. **Rebuild WebUI Assets (`lightrag_webui`)**:
   - Run `cd lightrag_webui && bun install --frozen-lockfile && bun run build` if needed to align WebUI bundle with `v1.5.9`.
2. **Continue Controlled Headnote-Only Judgment Sync**:
   - Resume controlled batch ingestion of pending Supreme Court / NCLAT headnotes (`scripts/export_dual_targets.cjs` + `scripts/sync_to_lightrag.cjs`).
3. **Onboard Additional Statutory Workspaces**:
   - Prepare next domain workspaces (e.g., `mca`, `arbitration`, `taxation`) and evaluate Zotero corpus (`Zotero_lightrag.zip`).
