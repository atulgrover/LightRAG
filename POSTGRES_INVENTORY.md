# Local PostgreSQL Inventory & Backup Reference

**Host:** `localhost:5432`  
**Superuser / Role:** `db` (`resolutionbazaar2026`)  
**Total Databases:** 9 (6 active application databases + 3 empty system/scratch databases)  
**Total Live Size:** ~16.0 GB (~4.5–5.5 GB compressed)

---

## 1. Database Overview

| # | Database | Live Size | Tables | Primary Domain / Role |
| :---: | :--- | :---: | :---: | :--- |
| 1 | **`postgres_db`** | 8,850 MB | 179 | Resolution Bazaar Section 29A due diligence, MCA/CIBIL/CRIF/SEBI/OFAC/ICIJ reference tables, IBBI orders, investor outreach |
| 2 | **`lightrag_db`** | 4,856 MB | 14 | LightRAG Knowledge Graph (`ibc`, `bns`), pgvector HNSW 1536d embeddings, LLM cache, doc status |
| 3 | **`ibclaw_db`** | 1,890 MB | 11 | Master legal corpus (`ibc_judgments`, `ibc_laws`, `youtube_transcripts`, `atticus_*`, `crawler_queue`) |
| 4 | **`hayadb`** | 366 MB | 29 | Skills Academy / NSQF curriculum, ECCP assessments, video curations |
| 5 | **`resolution_bazaar`** | 8.9 MB | 18 | Resolution Bazaar applicant/investor matching & outreach logs |
| 6 | **`evoting_cirp`** | 8.6 MB | 13 | CIRP e-voting, claims verification, homebuyer agendas & audit ledger |
| 7 | `postgres` | 7.6 MB | 0 | Default PostgreSQL system DB |
| 8 | `default` | 7.5 MB | 0 | Empty scratch DB |
| 9 | `test` | 7.5 MB | 0 | Empty scratch DB |

---

## 2. Table Breakdown by Database

### `lightrag_db` (4,856 MB — 14 Tables)
* `public.lightrag_vdb_relation_text_embedding_3_small_1536d` (2,000 MB)
* `public.lightrag_vdb_entity_text_embedding_3_small_1536d` (1,522 MB)
* `public.lightrag_llm_cache` (416 MB)
* `public.lightrag_vdb_chunks_text_embedding_3_small_1536d` (378 MB)
* `public.lightrag_graph_edges` (128 MB)
* `public.lightrag_graph_nodes` (93 MB)
* `public.lightrag_relation_chunks` (83 MB)
* `public.lightrag_doc_chunks` (70 MB)
* `public.lightrag_entity_chunks` (55 MB)
* `public.lightrag_doc_full` (48 MB)
* `public.lightrag_doc_status` (29 MB)
* `public.lightrag_full_relations` (15 MB)
* `public.lightrag_full_entities` (11 MB)
* `public.lightrag_config` (64 kB)

### `ibclaw_db` (1,890 MB — 11 Tables)
* `public.ibc_judgments` (1,673 MB)
* `public.atticus_maud_dealpoints` (51 MB)
* `public.atticus_contract_risks` (48 MB)
* `public.youtube_transcripts` (36 MB — 862 videos)
* `public.crawler_queue` (32 MB)
* `public.atticus_clauses` (20 MB)
* `public.ibc_templates` (13 MB)
* `public.ibc_laws` (9.2 MB)
* `public.legislative_acts` (168 kB)
* `public.apnet_professionals` (32 kB)
* `public.ibc_forms` (24 kB)

### `postgres_db` (8,850 MB — 179 Tables, Top Tables by Size)
* **Credit / Defaulters / Sanctions**: `ref_cibil_defaulters` (4,070 MB), `ref_crif_highmark_defaulters` (111 MB), `29a_sebi_prohibitions` (105 MB), `ref_ofac_sanctions` (25 MB), `ref_eu_sanctions` (24 MB), `ref_uk_sanctions` (17 MB), `ref_worldbank_debarred` (1.9 MB), `ref_nfra_debarred_auditors` (520 kB), `ref_cppp_debarred_vendors` (264 kB)
* **MCA / Corporate / ICIJ**: `ref_mca` (1,544 MB), `archive_mca_data2` (1,104 MB), `archive_mca_data` (735 MB), `mca_monthly_incorporations` (582 MB), `ref_icij_offshore_entities` (121 MB), `ref_icij_officers` (104 MB), `mca_monthly_struck_off` (98 MB), `ref_mca_disqualified_directors` (43 MB), `ref_company_profiles` (10 MB)
* **IBBI / NCLT / NCLAT / SEBI**: `ref_ibbi_nclt_orders` (23 MB), `ibbi_public_announcements` (22 MB), `ref_sebi_orders` (7.5 MB), `ref_ibbi_pa_tsv` (6.8 MB), `ibbi_auction_notices` (6.8 MB), `ref_ibbi_nclat_orders` (3.8 MB), `ref_cci_combination_orders` (3.8 MB), `ibbi_resolution_plans` (1.5 MB)
* **Pipelines & App**: `29a_screening_results`, `pipe_investor_candidates`, `pipe_investor_emails`, `rbz_work_registry`, `sys_data_ingest_manifest`, `section65_*`, `pufe_analyses`, `cirp_matters` *(179 tables total across `public` and `archive` schemas)*

### `hayadb` (366 MB — 29 Tables)
* `public.nsqf_pcs` (282 MB), `public.nsqf_kus` (30 MB), `public.nsqf_gs` (24 MB), `public.eccp_knowledge_corpus` (7.9 MB), `public.nsqf_modules` (4.2 MB), `public.nsqf_qps` (2.8 MB), `public.video_swap_suggestions` (2.5 MB), `public.nsqf_nos` (2.3 MB), plus `eccp_*`, `nsqf_*`, `users`, `licenses`, `subscriptions`, `custom_skills`, `hil_video_curations`.

### `resolution_bazaar` (8.9 MB — 18 Tables)
* `applicants`, `matches`, `insolvent_companies`, `investor_opportunity_letters*`, `investor_candidates`, `investor_email_lookup`, `resolution_plan_cd_details`, `debtor_resolution_*`, `investor_master`, `rp_marketing_*`, `outreach_log`, `cin_matching_log`, `scrape_history`.

### `evoting_cirp` (8.6 MB — 13 Tables)
* `claims_registrations`, `claims_submissions`, `voting_tokens`, `claims_form_schemas`, `homebuyers`, `auth.users`, `agendas`, `audit_ledger`, `claims_documents`, `claims_audit_log`, `claims_verification_register`, `claims_process_config`, `alembic_version`.

---

## 3. Backup & Restore Commands

### Backup (Custom Compressed Format)
```bash
BACKUP_DIR="/Volumes/RBZ_BACKUPS/ARCHIVE/pg_backup_$(date +%Y-%m-%d)"
mkdir -p "$BACKUP_DIR"

# Roles & globals
PGPASSWORD='resolutionbazaar2026' pg_dumpall -h localhost -p 5432 -U db --globals-only > "$BACKUP_DIR/globals.sql"

# Individual databases
for DB in lightrag_db ibclaw_db postgres_db hayadb resolution_bazaar evoting_cirp; do
  PGPASSWORD='resolutionbazaar2026' pg_dump -h localhost -p 5432 -U db -Fc "$DB" -f "$BACKUP_DIR/${DB}.dump"
done
```

### Restore a Single Database
```bash
PGPASSWORD='resolutionbazaar2026' pg_restore -h localhost -p 5432 -U db -d <target_db> --clean --if-exists "<file>.dump"
```
