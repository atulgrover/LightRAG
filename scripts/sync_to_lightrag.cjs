/**
 * sync_to_lightrag.cjs
 * ─────────────────────────────────────────────────────────────────
 * Synchronizes prepared legal documents (Headnote + Summary judgments,
 * chunked statutes/regulations, cleaned YouTube transcripts) from:
 *   /Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest/
 * to the running LightRAG server (http://localhost:9621/documents/text).
 *
 * Tracks synced hashes in .sync_cache.json and updates Postgres:
 *   UPDATE ibc_judgments SET lightrag_status = 'ingested' WHERE id = ...
 * ─────────────────────────────────────────────────────────────────
 */

'use strict';

const fs     = require('fs');
const path   = require('path');
const crypto = require('crypto');
const http   = require('http');
const pg     = require('pg');

const LIGHTRAG_URL = process.env.LIGHTRAG_API_URL || 'http://localhost:9621';
const INGEST_ROOT   = '/Users/atulgrover/Desktop/haya_vaults_ide/output/lightrag_ingest';
const CACHE_FILE    = path.join(INGEST_ROOT, '.sync_cache.json');

const pool = new pg.Pool({
  connectionString: 'postgresql://db:resolutionbazaar2026@localhost:5432/ibclaw_db'
});

function sha256(str) {
  return crypto.createHash('sha256').update(str).digest('hex');
}

function loadCache() {
  if (fs.existsSync(CACHE_FILE)) {
    try {
      return JSON.parse(fs.readFileSync(CACHE_FILE, 'utf8'));
    } catch (e) {
      console.warn('[sync] Cache read error, starting fresh.');
    }
  }
  return {};
}

function saveCache(cache) {
  fs.writeFileSync(CACHE_FILE, JSON.stringify(cache, null, 2), 'utf8');
}

function getAllFiles(dir, list = []) {
  if (!fs.existsSync(dir)) return list;
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      getAllFiles(full, list);
    } else if (entry.isFile() && entry.name.endsWith('.md') && !entry.name.startsWith('.')) {
      list.push(full);
    }
  }
  return list;
}

function postDocument(text, fileSource) {
  return new Promise((resolve, reject) => {
    const payload = JSON.stringify({
      text: text,
      file_source: fileSource
    });

    const parsed = new URL(`${LIGHTRAG_URL}/documents/text`);
    const options = {
      hostname: parsed.hostname,
      port: parsed.port,
      path: parsed.pathname,
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(payload),
        'LIGHTRAG-WORKSPACE': 'ibc'
      },
      timeout: 15000
    };

    const req = http.request(options, (res) => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', chunk => body += chunk);
      res.on('end', () => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(JSON.parse(body || '{}'));
        } else if (res.statusCode === 409) {
          // Document already exists in LightRAG
          resolve({ status: 'already_exists', message: body });
        } else {
          reject(new Error(`HTTP ${res.statusCode}: ${body}`));
        }
      });
    });

    req.on('error', reject);
    req.on('timeout', () => {
      req.destroy();
      reject(new Error('Request timed out'));
    });

    req.write(payload);
    req.end();
  });
}

function extractDocId(content) {
  const match = content.match(/^document_id:\s*(\d+)/m);
  return match ? parseInt(match[1], 10) : null;
}

async function main() {
  const args = process.argv.slice(2);
  let targetSubdir = '';
  let limit = 50;

  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--dir' && args[i + 1]) {
      targetSubdir = args[++i];
    } else if (args[i] === '--all') {
      limit = Infinity;
    } else if (!isNaN(parseInt(args[i], 10))) {
      limit = parseInt(args[i], 10);
    }
  }

  const scanDir = targetSubdir ? path.join(INGEST_ROOT, targetSubdir) : INGEST_ROOT;
  console.log(`[sync-lightrag] Scanning target directory: ${scanDir}...`);
  const cache = loadCache();
  const allFiles = getAllFiles(scanDir);
  console.log(`[sync-lightrag] Found ${allFiles.length} candidate markdown documents.`);
  console.log(`[sync-lightrag] Processing batch size: ${limit === Infinity ? 'ALL' : limit}`);

  let pgClient = null;
  try {
    pgClient = await pool.connect();
  } catch (e) {
    console.warn('[sync-lightrag] Warning: Could not connect to Postgres, running sync without db status update.');
  }

  let syncedCount = 0;
  let skippedCount = 0;
  let errorCount = 0;

  for (const filePath of allFiles) {
    if (syncedCount >= limit) break;

    const relPath = path.relative(INGEST_ROOT, filePath);
    const content = fs.readFileSync(filePath, 'utf8');
    const hash    = sha256(content);

    if (cache[relPath] === hash) {
      skippedCount++;
      continue;
    }

    try {
      const res = await postDocument(content, relPath);
      cache[relPath] = hash;
      syncedCount++;

      // Update Postgres if document has numeric ID
      const docId = extractDocId(content);
      if (docId && pgClient) {
        await pgClient.query(
          "UPDATE ibc_judgments SET lightrag_status = 'ingested' WHERE id = $1",
          [docId]
        );
      }

      if (syncedCount % 10 === 0 || syncedCount === limit) {
        console.log(`[sync-lightrag] Progress: ${syncedCount}/${limit} synced (Skipped cached: ${skippedCount})...`);
        saveCache(cache);
      }

      // Small delay between requests to prevent overwhelming the server
      await new Promise(r => setTimeout(r, 100));

    } catch (err) {
      errorCount++;
      console.error(`[sync-lightrag] Error syncing ${relPath}:`, err.message);
    }
  }

  saveCache(cache);
  if (pgClient) pgClient.release();
  await pool.end();

  console.log('\n[sync-lightrag] Synchronization batch complete!');
  console.log(`  - Uploaded/Accepted: ${syncedCount}`);
  console.log(`  - Already Cached:    ${skippedCount}`);
  console.log(`  - Errors:            ${errorCount}`);
}

main();
