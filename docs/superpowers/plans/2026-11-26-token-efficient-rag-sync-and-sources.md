# Token-Efficient RAG Synchronization & Multi-Source Onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ingest pending legal YouTube masterclasses and high-value court headnotes into LightRAG with maximum token efficiency, cryptographic idempotency, and automated status ledger tracking.

**Architecture:** A dual-database staging and synchronization architecture. Master corpus records in `ibclaw_db` are extracted with zero/minimal LLM token consumption (free transcript API for YouTube, synthesized headnotes for judgments), staged as structured Markdown files, ingested into LightRAG on `workspace='ibc'`, and tracked with two-way SHA-256 ledger hashes.

**Tech Stack:** Python 3.12, PostgreSQL (pgvector HNSW + Apache AGE), FastAPI, LightRAG v1.5.8, OpenAI `gpt-4o-mini` & `text-embedding-3-small`, `youtube-transcript-api`.

**Spec:** [docs/superpowers/specs/2026-11-26-token-efficient-rag-sync-and-sources.md](file:///Users/atulgrover/Desktop/rbz_lightrag/docs/superpowers/specs/2026-11-26-token-efficient-rag-sync-and-sources.md)

## Global Constraints

- **Zero Raw Boilerplate Court Orders**: Strictly ingest `summary` (headnote) + `order_summary`. Never ingest raw multi-page court order body text.
- **Zero-Token Phase 1 Video Capture**: Video caption acquisition must use `youtube-transcript-api` without invoking LLM models.
- **Strict Multi-Workspace Isolation**: All ingested records must target `workspace = 'ibc'`. Never ingest into `workspace = 'default'`.
- **Cryptographic Idempotency**: Verify `rag_hash == content_hash` before pushing; update `lightrag_status = 'ingested'` only upon confirmed ingestion.
- **Local DB Execution**: All pipeline scripts run against local PostgreSQL on `localhost:5432` (`ibclaw_db` and `lightrag_db`).

## Review Focus

1. **Missing or Broken Captions**: When a YouTube video has auto-generated captions disabled, record `transcript_status = 'no_captions'` and continue without failing the batch.
2. **LLM JSON Extraction Malformations**: When `gpt-4o-mini` returns malformed JSON during transcript scrubbing, catch parsing errors, record fallback structured data, and prevent worker exit.
3. **Workspace Header Forwarding**: In `scripts/youtube/ingester.py` and `scripts/sync_to_lightrag.cjs`, verify `LIGHTRAG-WORKSPACE: ibc` header is passed in every HTTP POST to prevent writing to default storage.
4. **LightRAG Server Liveness Pre-Check**: Before initiating any batch push, confirm `http://localhost:9621/health` returns `{"status": "healthy"}`.
5. **Vector Embedding Parity**: After each ingestion batch, verify that entity, chunk, and relationship counts in `lightrag_db` have zero missing vector embeddings.

---

### Task 1: Environment & Virtualenv Dependency Parity

Ensure the local virtual environment (`.venv`) has all necessary database drivers and CLI tools installed to communicate seamlessly with both `ibclaw_db` and `lightrag_db`.

**Files:**
- Modify: `.venv/` (install `psycopg2-binary`)
- Test: `tests/test_db_connectivity.py`

- [ ] **Step 1: Write connectivity verification test**  
  Create `tests/test_db_connectivity.py` verifying that both `ibclaw_db` and `lightrag_db` can be queried using `psycopg2` from within `.venv`.
- [ ] **Step 2: Run test to confirm failure**  
  Run `./.venv/bin/python tests/test_db_connectivity.py` and confirm `ModuleNotFoundError: No module named 'psycopg2'`.
- [ ] **Step 3: Install psycopg2-binary into virtualenv**  
  Execute `./.venv/bin/pip install psycopg2-binary`.
- [ ] **Step 4: Re-run connectivity test**  
  Verify `./.venv/bin/python tests/test_db_connectivity.py` succeeds with exit code 0.
- [ ] **Step 5: Verify LightRAG server health**  
  Confirm `curl -s http://localhost:9621/health` returns status healthy.

---

### Task 2: YouTube Pipeline Raw Transcript Ingestion ($0 Token Cost)

Fetch available raw transcripts for pending YouTube videos in `youtube_transcripts` table using `youtube-transcript-api` without using any LLM tokens.

**Files:**
- Modify: `scripts/youtube/pipeline.py`
- Modify: `scripts/youtube/extractor.py`
- Test: `scripts/youtube/pipeline.py --status`

- [ ] **Step 1: Check existing raw captured transcripts**  
  Run `python3 -m scripts.youtube.pipeline --status` to verify baseline numbers (10 raw captured, 325 pending).
- [ ] **Step 2: Execute batch transcript scraper**  
  Run a controlled batch to pull raw captions for the first 25 pending videos:  
  `./.venv/bin/python -m scripts.youtube.pipeline --scrape-channel "https://www.youtube.com/@aaainsolvency" --limit 25`.
- [ ] **Step 3: Handle videos without captions gracefully**  
  Ensure videos without captions are marked `transcript_status = 'no_captions'` and do not break the batch.
- [ ] **Step 4: Verify ledger update in ibclaw_db**  
  Query `SELECT transcript_status, count(*) FROM youtube_transcripts GROUP BY transcript_status;` to verify newly captured raw transcripts.

---

### Task 3: YouTube Transcript Scrubbing with gpt-4o-mini & Markdown Staging

Scrub raw captured legal transcripts into objective, structured legal treatises using `gpt-4o-mini` and stage formatted `.md` files with statutory references.

**Files:**
- Modify: `scripts/youtube/cleaner.py`
- Modify: `scripts/youtube/profiles/`
- Target: `/Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest/transcripts/`

- [ ] **Step 1: Verify channel profile rules**  
  Inspect `scripts/youtube/profiles/aaa_insolvency.json` to ensure channel disclaimers and introductory noise are properly stripped.
- [ ] **Step 2: Execute scrubbing on raw captured transcripts**  
  Run `./.venv/bin/python -m scripts.youtube.pipeline --scrub-channel "AAA Insolvency" --limit 10`.
- [ ] **Step 3: Verify staged Markdown files**  
  Check `/Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest/transcripts/` for generated `yt_<video_id>.md` files with valid YAML frontmatter and statutory citations.
- [ ] **Step 4: Verify database scrub status**  
  Verify `SELECT count(*) FROM youtube_transcripts WHERE scrub_status = 'scrubbed';` increases accordingly.

---

### Task 4: Ingest Scrubbed YouTube Treatises into LightRAG Knowledge Graph

Push staged YouTube legal treatises into LightRAG under `workspace='ibc'` and record completion in `youtube_transcripts`.

**Files:**
- Modify: `scripts/youtube/ingester.py`
- Verify: `http://localhost:9621/query/data`

- [ ] **Step 1: Verify workspace header forwarding**  
  Ensure `scripts/youtube/ingester.py` sets headers `{"LIGHTRAG-WORKSPACE": "ibc"}` when making requests to `POST http://localhost:9621/documents/text`.
- [ ] **Step 2: Execute RAG synchronization**  
  Run `./.venv/bin/python -m scripts.youtube.pipeline --sync-pending-rag`.
- [ ] **Step 3: Verify ingestion in LightRAG doc status**  
  Query `lightrag_db` table `lightrag_doc_status` for newly ingested `transcripts/yt_*.md` files.
- [ ] **Step 4: Verify ledger update**  
  Confirm `SELECT count(*) FROM youtube_transcripts WHERE lightrag_status = 'ingested';` matches the number of pushed documents.

---

### Task 5: Headnote-Only Court Judgments & Treatises Batch Ingestion

Synchronize a controlled test batch of pending synthesized Supreme Court / NCLAT judgments using only headnotes and order summaries, strictly excluding multi-page court order bodies.

**Files:**
- Script: `scripts/corpus_lifecycle.py`
- Staging Target: `/Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest/ibc/`

- [ ] **Step 1: Run dry-run audit on pending synthesized judgments**  
  Run `python3 scripts/corpus_lifecycle.py check-stale` and review pending candidates with valid `summary` and `order_summary`.
- [ ] **Step 2: Stage headnote-only Markdown files**  
  Run `node scripts/export_dual_targets.cjs 25` to format and stage the top 25 landmark judgments.
- [ ] **Step 3: Execute controlled sync to LightRAG**  
  Run `node scripts/sync_to_lightrag.cjs 25` to push staged documents to LightRAG.
- [ ] **Step 4: Confirm status and ledger update**  
  Confirm `UPDATE ibc_judgments SET lightrag_status = 'ingested', rag_hash = content_hash` occurred for all 25 records.

---

### Task 6: Comprehensive Verification & Retrieval Benchmarking

Verify overall vector parity across `lightrag_db` and test live query retrieval on both newly ingested YouTube treatises and landmark court headnotes.

**Files:**
- Script: `scripts/audit_data_status_and_delta.py`
- Endpoint: `POST http://localhost:9621/query/data`

- [ ] **Step 1: Run full data delta audit**  
  Run `python3 scripts/audit_data_status_and_delta.py --target local` and confirm:
  - Vector Parity remains at ~100% across chunks, entities, and relations.
  - Successfully processed document count in `lightrag_db` has increased.
- [ ] **Step 2: Test live retrieval on YouTube statutory topic**  
  Query `http://localhost:9621/query/data` with `workspace='ibc'` for concepts covered in the newly scrubbed YouTube videos.
- [ ] **Step 3: Test live retrieval on newly ingested court judgments**  
  Query `http://localhost:9621/query/data` with `workspace='ibc'` for ratio decidendi from the newly ingested judgments.
- [ ] **Step 4: Git status check and cleanup**  
  Verify all logs, artifacts, and test scripts are cleanly recorded.
