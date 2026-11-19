# PROJECT_MEMORY_STATE: Commercial Laws & Multi-Statute 4-Layer Architecture
**Last Updated**: 2026-11-20T01:34:00+05:30  
**Status**: DUAL STATUTORY WORKSPACES (`ibc`, `bns`) 100% LIVE & FEDERATED ON AZURE  
**Storage Tier**: POSTGRESQL (`lightrag_db` with Apache AGE / PGTableGraph & pgvector HNSW)  
**Primary Architect / User**: Atul Grover  

---

## 1. Executive Summary & Accomplishments

1. **Multi-Workspace Dynamic Routing Implemented (Single-Process Architecture)**:
   - Successfully eliminated multi-port/multi-process sprawl on Azure (`Standard_B2ts_v2`, ~900 MB RAM). A single LightRAG instance on port `9621` behind Nginx routes statutory queries dynamically via `LIGHTRAG-WORKSPACE` HTTP header and `workspace` request body parameter.
   - Dynamic workspace caching (`get_active_rag`) shares the same Python interpreter and PostgreSQL pool, initializing only ~50 MB extra RAM per statutory domain.
   - Supported endpoints: `/query` (non-streaming), `/query/stream` (NDJSON streaming), and `/query/data` (raw graph/vector retrieval).

2. **Azure Database Re-Keying & Data Ingestion (`lightrag_db`)**:
   - **`workspace = 'ibc'`**: 564,940 records updated from `default` to `ibc` across all 13 tables. All 3 HNSW vector indexes rebuilt cleanly (64,116 entity vectors, 89,847 relation vectors, 15,521 chunk vectors).
   - **`workspace = 'bns'` (Bharatiya Nyaya Sanhita)**: Ingested pre-computed knowledge graph & vectors from snapshot (6,340 nodes, 4,110 edges, 445 text chunks, 5,733 entity vectors, 4,110 relation vectors).
   - **Strict Isolation**: `workspace = 'default'` count is exactly 0 across all tables. Zero cross-workspace contamination.

3. **Federated Portal Wiring (`AgenticProfessionals`)**:
   - **IBC Practice Portal** (`http://localhost:3002`, `openibc-server`): Custom Go proxy handler in `server/lightrag.go` forwarding queries to `http://20.198.0.59` with `workspace = 'ibc'` and `X-API-Key`. UI Answers dock (`#answers-query-dock`) active.
   - **BNS Criminal Law Portal** (`http://localhost:3003`, `openbns-server`): Custom Go proxy handler in `server/lightrag.go` forwarding queries to `http://20.198.0.59` with `workspace = 'bns'` and `X-API-Key`. UI Answers dock active.
   - Live query test verified on both portals: Section 14 IBC returns IBC statutes/cases; BNS query returns Bharatiya Nyaya Sanhita provisions with Markdown-to-HTML formatting and source citations.

---

## 2. Active Statutory Workspaces in PostgreSQL (`lightrag_db`)

| Metric / Table | `workspace = 'ibc'` | `workspace = 'bns'` | `workspace = 'default'` |
| :--- | :--- | :--- | :--- |
| **Knowledge Graph Nodes** (`lightrag_graph_nodes`) | 64,116 | 6,340 | **0** |
| **Knowledge Graph Edges** (`lightrag_graph_edges`) | 89,847 | 4,110 | **0** |
| **Text Chunks** (`lightrag_vdb_chunks`) | 15,521 | 445 | **0** |
| **Entity Vectors** (`lightrag_vdb_entity`) | 64,116 | 5,733 | **0** |
| **Relation Vectors** (`lightrag_vdb_relation`) | 89,863 | 4,110 | **0** |
| **Full Documents** (`lightrag_doc_full`) | 8,116 | 17 | **0** |
| **LLM Cache** (`lightrag_llm_cache`) | 36,069 | 1,131 | **0** |

---

## 3. Infrastructure & Network Topology

1. **Azure Cloud Production Instance**:
   - **Host / IP**: `20.198.0.59` (SSH: `ssh azureuser@20.198.0.59`)
   - **LightRAG Server**: `http://127.0.0.1:9621` (Managed via `lightrag.service`)
   - **Nginx Reverse Proxy**:
     - `http://20.198.0.59` (Port 80 `default_server` -> proxies to `127.0.0.1:9621`)
     - `https://chat.agenticprofessionals.net` (Port 443 with SSL -> proxies to `127.0.0.1:9621`)
   - **API Key**: `20b8aa6253d9e09e9c70417d4938f8c7` (Passed as `X-API-Key`)
   - **PostgreSQL**: Collocated on Azure localhost:5432 (`lightrag_db`)

2. **AgenticProfessionals Federated Ports (Local macOS)**:
   - **Port 3001**: Skills Academy (`skills.agenticprofessionals`)
   - **Port 3002**: IBC Practice Portal (`ibc.agenticprofessionals` -> Azure `ibc` workspace)
   - **Port 3003**: BNS Criminal Law Portal (`bns.agenticprofessionals` -> Azure `bns` workspace)
   - **Port 3004**: AICafe / HackNStay Super-App (`aicafe.agenticprofessionals`)
   - **Management**: Run `./start.sh`, `./stop.sh`, `./status.sh` from `/Users/atulgrover/Desktop/AgenticProfessionals/`

---

## 4. Key Engineering Fixes Applied

1. **FastAPI Query Routing**:
   - Updated `lightrag/api/routers/query_routes.py` with `get_active_rag` to resolve dynamic workspace from `LIGHTRAG-WORKSPACE` header, `workspace` header, or body parameter.
   - Excluded `"workspace"` from `QueryRequest.to_query_params` to avoid `TypeError: QueryParam.__init__() got an unexpected keyword argument 'workspace'`.
   - Explicitly iterated through all 12 storage components for `await s.initialize()` during dynamic workspace initialization to ensure database connections and table handlers are initialized without relying on internal mixin naming variations.
2. **Nginx Header Forwarding & Routing**:
   - Configured `/etc/nginx/sites-available/lightrag-ip` on Azure to proxy port 80 traffic to `127.0.0.1:9621`, forwarding custom headers without dropping connections.
3. **Go Proxy Handler**:
   - `server/lightrag.go` in both portals forwards requests using `X-API-Key` (avoiding JWT decode collisions from bare `Authorization: Bearer`), sets `LIGHTRAG-WORKSPACE`, and includes `workspace` in the JSON body.

---

## 5. Agenda & Tasks for Tomorrow

1. **Audit `rbz_data/Archived_Zips/Zotero_lightrag.zip`**:
   - Review the Zotero LightRAG workspace snapshot on the external SSD (`RBZ_DATA/Archived_Zips/Zotero_lightrag.zip`).
   - Audit the code, schemas, and indexing pipelines to determine reuse potential for citations, literature review, and academic research workflows.
2. **Extend Dynamic Workspaces**:
   - Evaluate onboarding additional statutory domains (e.g., `mca`, `arbitration`, `taxation`) into the single Azure LightRAG PostgreSQL instance.
3. **Frontend Answers Enhancements**:
   - Wire live token streaming (`/query/stream`) into the Radar query dock for word-by-word UI rendering.
