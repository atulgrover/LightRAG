# Architectural Specification: Token-Efficient Knowledge Graph Synchronization & Multi-Source Onboarding

**Date:** 2026-11-26  
**Status:** Approved for Implementation  
**Domain:** Commercial & Statutory Law AI (IBC, Company Law, Jurisprudence)  
**Primary Repositories / Databases:**  
- Master Corpus Staging: PostgreSQL `ibclaw_db` (`localhost:5432`)  
- Knowledge Graph & Vector Store: PostgreSQL `lightrag_db` (`localhost:5432`, Azure `20.198.0.59`)  
- Staged Artifacts: `/Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest/`  

---

## 1. Executive Summary & Problem Statement

LightRAG currently powers statutory multi-workspace legal retrieval across two active domains (`ibc` with 64,116 graph nodes and `bns` with 6,340 nodes). The master staging database (`ibclaw_db`) holds a substantial backlog of legal content:
* **38,350 Court Judgments** (34,585 pending ingestion)
* **2,204 Legal Articles** (275 pending ingestion)
* **3,535 Statutory Provisions**
* **338 YouTube Legal Masterclasses** (325 pending raw transcript capture, 10 raw captured, 1 scrubbed)

Pushing raw multi-page court orders, full PDF transcripts, or unvetted text directly into LightRAG introduces two severe risks:
1. **Token Exhaustion & Excessive Cost**: Raw court orders contain 80–90% noise (court appearances, procedural dates, registrar boilerplates) that waste expensive LLM extraction and embedding tokens.
2. **Context Window Degradation & Entity Pollution**: Injecting procedural boilerplate creates irrelevant graph nodes and diluted relationship weights.

This specification defines a **token-efficient, dual-ledger architecture** that enables continuous, idempotent synchronization across multiple sources with zero token waste.

---

## 2. Core Architectural Principles

1. **Decoupled 4-Phase Ingestion for Audio/Video (YouTube)**:
   - **Phase 1 (Free Ingestion, $0 LLM Cost)**: Extract raw transcripts directly via `youtube-transcript-api` and browser scrapers. Stored in `youtube_transcripts.raw_transcript`.
   - **Phase 2 (Profile Analysis)**: Discover channel-specific intro/outro boilerplate and legal disclaimer signatures.
   - **Phase 3 (Targeted Scrubbing)**: Run high-efficiency structured synthesis using `gpt-4o-mini` to generate anonymized, objective legal treatises.
   - **Phase 4 (RAG Ingress & Ledger Stamping)**: Stage formatted Markdown (`yt_<video_id>.md`), push to LightRAG (`POST /documents/text`), and update status.

2. **Tiered Headnote-Only Strategy for Court Orders**:
   - Strictly prohibit ingesting raw court order `body_text`.
   - Only ingest `summary` (verified headnote) + `order_summary` (disposition/ratio decidendi) + statutory citations.
   - Saves ~85% of LLM extraction and embedding tokens while increasing retrieval precision.

3. **Cryptographic Idempotency & Two-Way Ledger Tracking**:
   - Source database (`ibclaw_db`) maintains `content_hash` and `rag_hash` (SHA-256).
   - Only records where `rag_hash IS NULL` (pending) or `rag_hash != content_hash` (stale) are submitted.
   - Upon successful HTTP 200/201 or 409 (already exists) from LightRAG, `lightrag_status = 'ingested'` and `rag_hash = content_hash` are stamped atomically.

4. **Multi-Workspace Statutory Isolation**:
   - Every document pushed to LightRAG explicitly targets `workspace = 'ibc'` (or other statutory domain).
   - Zero ingestion into the deprecated `workspace = 'default'`.

---

## 3. Data Models & Synchronization Ledger

### 3.1 `ibclaw_db.youtube_transcripts`
```sql
CREATE TABLE IF NOT EXISTS youtube_transcripts (
    id SERIAL PRIMARY KEY,
    video_id VARCHAR(64) NOT NULL UNIQUE,
    channel_id VARCHAR(128),
    channel_title VARCHAR(255),
    title TEXT NOT NULL,
    video_url TEXT NOT NULL,
    published_at TIMESTAMP WITHOUT TIME ZONE,
    duration_seconds INTEGER,
    raw_transcript TEXT,
    cleaned_analysis TEXT,
    metadata JSONB DEFAULT '{}',
    sections_referenced JSONB DEFAULT '[]',
    transcript_status VARCHAR(20) DEFAULT 'pending', -- pending, raw_captured, no_captions
    scrub_status VARCHAR(20) DEFAULT 'pending',      -- pending, scrubbed
    lightrag_status VARCHAR(20) DEFAULT 'pending',   -- pending, ingested, failed
    workspace VARCHAR(50) DEFAULT 'ibc',
    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now(),
    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);
```

### 3.2 `ibclaw_db.ibc_judgments` Ledger Fields
```sql
ALTER TABLE ibc_judgments ADD COLUMN IF NOT EXISTS content_hash VARCHAR(64);
ALTER TABLE ibc_judgments ADD COLUMN IF NOT EXISTS rag_hash VARCHAR(64);
ALTER TABLE ibc_judgments ADD COLUMN IF NOT EXISTS rag_synced_at TIMESTAMPTZ;
ALTER TABLE ibc_judgments ADD COLUMN IF NOT EXISTS lightrag_status VARCHAR(20) DEFAULT 'pending';
```

---

## 4. Ingestion Workflow & Interface Contracts

### 4.1 Markdown Staging Format (`transcripts/yt_<video_id>.md`)
```markdown
---
title: "Corporate Insolvency Resolution Process: Statutory Analysis"
video_id: "dQw4w9WgXcQ"
channel: "AAA Insolvency"
domain: "ibc"
source: "youtube"
sections_referenced: ["Section 7", "Section 9", "Section 14"]
---

# Corporate Insolvency Resolution Process: Statutory Analysis

## Executive Summary
[Synthesized legal essence]

## Core Legal Principles
1. Principle A: Statutory trigger thresholds under Section 7...
2. Principle B: Moratorium implications under Section 14...

## Statutory & Case Law Citations
- Insolvency and Bankruptcy Code, 2016 (Section 7, Section 14)
```

### 4.2 LightRAG API Ingress Contract
- **Endpoint**: `POST http://localhost:9621/documents/text`
- **Headers**: 
  - `Content-Type: application/json`
  - `LIGHTRAG-WORKSPACE: ibc`
- **Body**:
  ```json
  {
    "text": "<Markdown Content>",
    "file_source": "transcripts/yt_<video_id>.md"
  }
  ```
- **Responses**:
  - `200 / 201`: Success → stamp `lightrag_status = 'ingested'`.
  - `409 Conflict`: Duplicate / already exists → stamp `lightrag_status = 'ingested'`.
  - `4xx / 5xx`: Error → record error in log, keep `lightrag_status = 'failed'` or `'pending'`.

---

## 5. Token Conservation & Cost Model

| Step | Data Volume | Raw Token Exposure | Optimized Token Exposure | Cost Saving |
| :--- | :--- | :--- | :--- | :--- |
| **YouTube Captions** | 338 Videos | ~1.5M tokens | **0 tokens** (Scraped via API/DOM) | **100% Free** |
| **YouTube Scrubbing**| 338 Videos | ~1.5M tokens | ~400k tokens (`gpt-4o-mini` JSON prompt) | **~75% reduction** |
| **Court Judgments**  | 38k Orders  | ~150M tokens | ~15M tokens (Headnote + Order Summary only)| **~90% reduction** |
| **LightRAG Ingest**  | Staged `.md`| Full doc | Synthesized chunking (1200 chunk size) | **High density KG** |

---

## 6. Auditability & Verification Gates

1. **Pre-Flight Ingestion Audit**:
   - `python scripts/audit_data_status_and_delta.py --target local` verifies vector parity across chunks, entities, and relations before and after ingestion batches.
2. **Ledger Consistency**:
   - Confirmed row count match: `SELECT COUNT(*) FROM youtube_transcripts WHERE lightrag_status = 'ingested'` matches LightRAG `lightrag_doc_status` entries.
3. **Retrieval Verification**:
   - Automated query verification testing both keywords and semantic similarity for newly ingested topics on `POST http://localhost:9621/query/data`.
