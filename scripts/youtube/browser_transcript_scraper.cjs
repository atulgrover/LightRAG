/**
 * Automated Browser Scraper for YouTube Transcripts
 * Uses Puppeteer Core with Google Chrome to extract transcripts
 * directly from YouTube's native UI without API rate limits or extensions.
 */

const puppeteer = require('puppeteer-core');
const { Client } = require('pg');
const fs = require('fs');
const path = require('path');

const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const DB_URL = process.env.DATABASE_URL || 'postgres://atulgrover@localhost:5432/ibclaw_db';
const TRANSCRIPTS_DIR = path.resolve(__dirname, '../../inputs/transcripts');

function cleanTranscript(rawText) {
  const lines = rawText.split('\n').map(l => l.trim()).filter(Boolean);
  const timeRegex = /^\d{1,2}:\d{2}(:\d{2})?$/;
  const secRegex = /^\d+\s*(second|minute|hour|sec|min)s?.*$/i;
  
  const entries = [];
  let currentTime = '';
  
  for (const line of lines) {
    const lower = line.toLowerCase();
    if (lower === 'transcript' || lower === 'search transcript') continue;
    if (secRegex.test(line)) continue;
    
    if (timeRegex.test(line)) {
      currentTime = line;
    } else {
      if (currentTime) {
        entries.push(`${currentTime} ${line}`);
        currentTime = '';
      } else {
        entries.push(line);
      }
    }
  }
  return entries.join('\n');
}

async function extractVideoTranscript(page, videoId, maxRetries = 2) {
  for (let attempt = 1; attempt <= maxRetries; attempt++) {
    try {
      const url = `https://www.youtube.com/watch?v=${videoId}`;
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 30000 });

      // Check for expandable description and click
      await page.evaluate(() => {
        const expandBtn = document.querySelector('#expand, #description-inline-expander #expand');
        if (expandBtn) expandBtn.click();
      }).catch(() => {});

      await new Promise(r => setTimeout(r, 1200));

      // Click "Show transcript" button
      const clicked = await page.evaluate(() => {
        // Preferred: button inside structured description
        const secBtn = document.querySelector('ytd-video-description-transcript-section-renderer button');
        if (secBtn) {
          secBtn.click();
          return true;
        }
        // Fallback: any button with text "Show transcript"
        const btns = Array.from(document.querySelectorAll('button'));
        for (const b of btns) {
          if (b.innerText && b.innerText.includes('Show transcript')) {
            b.click();
            return true;
          }
        }
        return false;
      });

      if (!clicked) {
        // Check if captions/transcripts are truly not available
        const hasNoCaptions = await page.evaluate(() => {
          return !document.querySelector('ytd-video-description-transcript-section-renderer');
        });
        if (hasNoCaptions && attempt === maxRetries) {
          return { status: 'unavailable', transcript: null };
        }
        await new Promise(r => setTimeout(r, 2000));
        continue;
      }

      // Wait for modern transcript view to populate
      let rawText = '';
      for (let w = 0; w < 10; w++) {
        await new Promise(r => setTimeout(r, 1000));
        rawText = await page.evaluate(() => {
          const panel = document.querySelector('[target-id="PAmodern_transcript_view"], [target-id="engagement-panel-searchable-transcript"]');
          return panel ? panel.innerText : '';
        });
        if (rawText && rawText.length > 80) break;
      }

      if (rawText && rawText.length > 50) {
        const cleaned = cleanTranscript(rawText);
        if (cleaned.length > 50) {
          return { status: 'success', transcript: cleaned };
        }
      }

      if (attempt === maxRetries) {
        return { status: 'empty', transcript: null };
      }
    } catch (err) {
      if (attempt === maxRetries) {
        return { status: 'error', error: err.message, transcript: null };
      }
      await new Promise(r => setTimeout(r, 2000));
    }
  }
  return { status: 'failed', transcript: null };
}

async function main() {
  console.log('='.repeat(60));
  console.log('Automated YouTube Browser Transcript Scraper');
  console.log('='.repeat(60));

  if (!fs.existsSync(TRANSCRIPTS_DIR)) {
    fs.mkdirSync(TRANSCRIPTS_DIR, { recursive: true });
    console.log(`Created output directory: ${TRANSCRIPTS_DIR}`);
  }

  const client = new Client({ connectionString: DB_URL });
  await client.connect();
  console.log('Connected to PostgreSQL (ibclaw_db)');

  const queryRes = await client.query(
    `SELECT video_id, title FROM youtube_transcripts 
     WHERE raw_transcript IS NULL 
     ORDER BY id ASC`
  );

  const pendingVideos = queryRes.rows;
  const total = pendingVideos.length;
  console.log(`Found ${total} pending videos needing transcripts.`);

  if (total === 0) {
    console.log('All transcripts are already captured! Exiting.');
    await client.end();
    return;
  }

  console.log(`Launching Google Chrome (${CHROME_PATH})...`);
  const browser = await puppeteer.launch({
    executablePath: CHROME_PATH,
    headless: 'new',
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-dev-shm-usage',
      '--disable-accelerated-2d-canvas',
      '--disable-gpu',
      '--lang=en-US,en'
    ]
  });

  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 800 });
  await page.setUserAgent(
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36'
  );

  // Mute audio/video media to save bandwidth & CPU
  await page.setRequestInterception(true);
  page.on('request', req => {
    const resourceType = req.resourceType();
    if (resourceType === 'media') {
      req.abort();
    } else {
      req.continue();
    }
  });

  const startTime = Date.now();
  let capturedCount = 0;
  let unavailableCount = 0;
  let failedCount = 0;

  for (let i = 0; i < total; i++) {
    const { video_id, title } = pendingVideos[i];
    const shortTitle = title ? (title.length > 40 ? title.substring(0, 37) + '...' : title) : video_id;
    const progress = `[${i + 1}/${total}] (${(((i + 1) / total) * 100).toFixed(1)}%)`;

    const txtPath = path.join(TRANSCRIPTS_DIR, `${video_id}.txt`);

    // Check if .txt already exists on disk
    if (fs.existsSync(txtPath)) {
      const diskContent = fs.readFileSync(txtPath, 'utf8');
      if (diskContent && diskContent.length > 50) {
        await client.query(
          `UPDATE youtube_transcripts 
           SET raw_transcript = $1, transcript_status = 'raw_captured', scrub_status = 'pending', updated_at = NOW() 
           WHERE video_id = $2`,
          [diskContent, video_id]
        );
        capturedCount++;
        console.log(`${progress} ${video_id}: Reclaimed from disk (${diskContent.length} chars) - ${shortTitle}`);
        continue;
      }
    }

    const t0 = Date.now();
    const result = await extractVideoTranscript(page, video_id);
    const elapsedSec = ((Date.now() - t0) / 1000).toFixed(1);

    if (result.status === 'success' && result.transcript) {
      // 1. Save to disk
      fs.writeFileSync(txtPath, result.transcript, 'utf8');

      // 2. Save to database
      await client.query(
        `UPDATE youtube_transcripts 
         SET raw_transcript = $1, transcript_status = 'raw_captured', scrub_status = 'pending', updated_at = NOW() 
         WHERE video_id = $2`,
        [result.transcript, video_id]
      );

      capturedCount++;
      const words = result.transcript.split(/\s+/).length;
      console.log(`${progress} ${video_id}: Captured ${words} words (${elapsedSec}s) - ${shortTitle}`);
    } else if (result.status === 'unavailable') {
      await client.query(
        `UPDATE youtube_transcripts 
         SET transcript_status = 'unavailable', updated_at = NOW() 
         WHERE video_id = $1`,
        [video_id]
      );
      unavailableCount++;
      console.log(`${progress} ${video_id}: No transcript available (${elapsedSec}s) - ${shortTitle}`);
    } else {
      failedCount++;
      console.log(`${progress} ${video_id}: FAILED (${result.status || 'unknown'}) (${elapsedSec}s) - ${shortTitle}`);
    }

    // Pace requests polite delay between videos (1-2 sec)
    await new Promise(r => setTimeout(r, 1200));

    // Periodic stats every 10 videos
    if ((i + 1) % 10 === 0 || i === total - 1) {
      const elapsedMin = (Date.now() - startTime) / 60000;
      const rate = ((i + 1) / elapsedMin).toFixed(1);
      const remaining = total - (i + 1);
      const etaMin = (remaining / (parseFloat(rate) || 1)).toFixed(1);
      console.log(`--> Progress: ${capturedCount} captured | ${unavailableCount} unavailable | ${failedCount} failed | Rate: ${rate} vids/min | ETA: ~${etaMin} min`);
    }
  }

  await browser.close();
  await client.end();

  const totalTimeMin = ((Date.now() - startTime) / 60000).toFixed(1);
  console.log('='.repeat(60));
  console.log(`Scraper Finished in ${totalTimeMin} minutes!`);
  console.log(`Total Processed: ${total}`);
  console.log(`Successfully Captured: ${capturedCount}`);
  console.log(`Transcripts Unavailable: ${unavailableCount}`);
  console.log(`Failed/Retried: ${failedCount}`);
  console.log('='.repeat(60));
}

main().catch(err => {
  console.error('Fatal Scraper Error:', err);
  process.exit(1);
});
