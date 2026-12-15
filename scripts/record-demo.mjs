#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const IMAGE = process.env.N8N_IMAGE || 'n8nio/n8n:3.5.6';
const CONTAINER = 'n8n-recorder';
const PORT = 5678;
const BASE = `http://localhost:${PORT}`;
const OWNER_EMAIL = 'demo@example.com';
const OWNER_PASSWORD = 'DemoPass1234';
const FFMPEG = existsSync('/usr/sbin/ffmpeg') ? '/usr/sbin/ffmpeg' : 'ffmpeg';
const GIF_FPS = 8;
const GIF_WIDTH = 1100;
const GIF_MAX_BYTES = 5 * 1024 * 1024;
const VIEWPORT = { width: 1280, height: 800 };

const SUB_FILES = [
  ['sub-lead-order-router.demo.json', 'lead-order'],
  ['sub-inbox-triage.demo.json', 'inbox'],
  ['sub-feed-monitor.demo.json', 'feed'],
  ['sub-report-approval.demo.json', 'report'],
];

const LINKS = {
  'Execute: Lead & Order Router': 'lead-order',
  'Execute: Inbox Triage': 'inbox',
  'Execute: Feed Monitor': 'feed',
  'Execute: Report & Approval': 'report',
};

const CAPTIONS = {
  intro: 'Store Ops Orchestrator · parent workflow + 4 sub-workflows',
  '01-lead-hot': '01 lead (hot) → accepted · notify_sales',
  '04-message-support': '04 support message → draft_queued · create_draft_and_task',
  '07-order-high-value': '07 high-value order → flagged · notify_ops',
  '10-feed-run-2-again': '10 feed run (again) → no_changes · new_count=0',
  '11-approval-approve': '11 approval (approve) → approved_simulated · sent=false',
  '13-report': '13 report → report_ready · events_processed=12',
};

const SHOT_EVENTS = new Set([
  '01-lead-hot',
  '04-message-support',
  '07-order-high-value',
  '10-feed-run-2-again',
  '11-approval-approve',
  '13-report',
]);

const HOLD_SECONDS = {
  intro: 4,
  '01-lead-hot': 5,
  '04-message-support': 5,
  '07-order-high-value': 5,
  '10-feed-run-2-again': 5,
  '11-approval-approve': 5,
  '13-report': 6,
};

const EVENT_FILES = [
  '01-lead-hot.json',
  '02-lead-warm.json',
  '03-lead-duplicate.json',
  '04-message-support.json',
  '05-message-spam.json',
  '06-order-normal.json',
  '07-order-high-value.json',
  '08-feed-run-1.json',
  '09-feed-run-2.json',
  '10-feed-run-2-again.json',
  '11-approval-approve.json',
  '12-approval-reject.json',
  '13-report.json',
];

function docker(...args) {
  return spawnSync('docker', args, { encoding: 'utf8' });
}

function loadPlaywright() {
  const candidates = [];
  if (process.env.PLAYWRIGHT_MODULE) {
    candidates.push(path.join(path.resolve(process.env.PLAYWRIGHT_MODULE), 'package.json'));
  }
  candidates.push(path.join(ROOT, 'package.json'));
  for (const base of candidates) {
    try {
      const req = createRequire(base);
      return req('playwright');
    } catch {}
  }
  return createRequire(import.meta.url)('playwright');
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

class Client {
  constructor() {
    this.cookie = '';
  }

  async request(method, pathname, body) {
    const headers = {};
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (this.cookie) headers.Cookie = this.cookie;
    const res = await fetch(BASE + pathname, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { raw: text };
    }
    return { status: res.status, headers: res.headers, data };
  }

  async api(method, pathname, body) {
    const res = await this.request(method, pathname, body);
    if (res.status >= 400) {
      throw new Error(`${method} ${pathname} -> ${res.status} ${JSON.stringify(res.data)}`);
    }
    return res.data;
  }

  async waitReady() {
    for (let i = 0; i < 120; i += 1) {
      try {
        const res = await this.request('GET', '/rest/settings');
        if (res.status === 200 && res.data && res.data.data) return;
      } catch {}
      await sleep(2000);
    }
    throw new Error('n8n did not become ready');
  }

  async setupOwner() {
    await this.api('POST', '/rest/owner/setup', {
      email: OWNER_EMAIL,
      firstName: 'Demo',
      lastName: 'User',
      password: OWNER_PASSWORD,
    });
    const res = await this.request('POST', '/rest/login', {
      emailOrLdapLoginId: OWNER_EMAIL,
      password: OWNER_PASSWORD,
    });
    if (res.status >= 400) throw new Error(`login -> ${res.status}`);
    const rawCookies = typeof res.headers.getSetCookie === 'function'
      ? res.headers.getSetCookie()
      : [res.headers.get('set-cookie') || ''];
    const auth = rawCookies.map((c) => c.split(';')[0]).find((c) => c.startsWith('n8n-auth='));
    if (!auth) throw new Error('login did not return n8n-auth cookie');
    this.cookie = auth;
    return auth.slice('n8n-auth='.length);
  }

  async createWorkflow(wf) {
    const body = {
      name: wf.name,
      nodes: wf.nodes || [],
      connections: wf.connections || {},
      settings: wf.settings || {},
    };
    const data = await this.api('POST', '/rest/workflows', body);
    const created = data.data || data;
    return { id: created.id, versionId: created.versionId, name: wf.name };
  }

  async activate(id, versionId) {
    await this.api('POST', `/rest/workflows/${id}/activate`, { versionId });
  }

  async importWorkflow(filePath, linkMap) {
    const wf = JSON.parse(readFileSync(filePath, 'utf8'));
    if (linkMap) {
      for (const node of wf.nodes || []) {
        const target = linkMap[node.name];
        if (target) {
          node.parameters = node.parameters || {};
          node.parameters.workflowId = {
            __rl: true,
            value: target.id,
            mode: 'list',
            cachedResultName: target.name,
          };
        }
      }
    }
    return this.createWorkflow(wf);
  }

  async postWebhook(pathname, payload) {
    for (let attempt = 0; attempt < 30; attempt += 1) {
      const res = await this.request('POST', pathname, payload);
      const raw = JSON.stringify(res.data);
      if (res.status === 404 && raw.includes('not registered') && attempt < 29) {
        await sleep(500);
        continue;
      }
      return res;
    }
    throw new Error('webhook retries exhausted');
  }

  async latestExecution(parentId) {
    const queries = [
      `/rest/executions?filter=${encodeURIComponent(JSON.stringify({ workflowId: parentId }))}&limit=1`,
      `/rest/executions?limit=20&filter=${encodeURIComponent(JSON.stringify({ workflowId: parentId }))}`,
      '/rest/executions?limit=50',
    ];
    for (const query of queries) {
      let res;
      try {
        res = await this.request('GET', query);
      } catch {
        continue;
      }
      if (res.status >= 400) continue;
      const payload = res.data && res.data.data !== undefined ? res.data.data : res.data;
      const list = payload && Array.isArray(payload.results)
        ? payload.results
        : Array.isArray(payload) ? payload : [];
      const owned = list.filter((e) => String(e.workflowId) === String(parentId));
      if (owned.length) {
        owned.sort((a, b) => Number(b.id) - Number(a.id));
        return { exec: owned[0], endpoint: query };
      }
    }
    throw new Error(`could not find execution for workflow ${parentId}`);
  }
}

function substituteTokens(event, replacements) {
  let raw = JSON.stringify(event);
  for (const [token, value] of Object.entries(replacements)) {
    raw = raw.split(token).join(value);
  }
  return JSON.parse(raw);
}

async function captureFrames(page, dir, frames) {
  const shot = async (name, caption) => {
    const file = path.join(dir, `${name}.png`);
    await page.screenshot({ path: file });
    frames.push({ file, holdSeconds: HOLD_SECONDS[name] || 3 });
    console.log(`captured ${name} (${caption})`);
  };
  return shot;
}

async function injectCaption(page, text) {
  await page.evaluate((caption) => {
    let el = document.getElementById('demo-caption');
    if (!el) {
      el = document.createElement('div');
      el.id = 'demo-caption';
      Object.assign(el.style, {
        position: 'fixed',
        bottom: '18px',
        left: '50%',
        transform: 'translateX(-50%)',
        background: 'rgba(17, 24, 39, 0.94)',
        color: '#ffffff',
        fontSize: '22px',
        fontFamily: 'ui-sans-serif, system-ui, -apple-system, sans-serif',
        padding: '10px 24px',
        borderRadius: '8px',
        boxShadow: '0 4px 18px rgba(0,0,0,0.35)',
        zIndex: '2147483647',
        whiteSpace: 'nowrap',
        pointerEvents: 'none',
      });
      document.body.appendChild(el);
    }
    el.textContent = caption;
  }, text);
}

async function openCanvas(page, url, caption) {
  await page.goto(url, { waitUntil: 'networkidle', timeout: 60000 });
  await page.waitForTimeout(2000);
  await injectCaption(page, caption);
  await page.waitForTimeout(300);
}

function buildFrameSequence(workDir, frames) {
  let index = 0;
  for (const frame of frames) {
    const count = Math.max(1, Math.round(frame.holdSeconds * GIF_FPS));
    for (let i = 0; i < count; i += 1) {
      const target = path.join(workDir, `frame_${String(index).padStart(4, '0')}.png`);
      copyFileSync(frame.file, target);
      index += 1;
    }
  }
  return index;
}

function encodeGif(workDir, frameCount, outputPath) {
  const vf = [
    `fps=${GIF_FPS}`,
    `scale=${GIF_WIDTH}:-1:flags=lanczos`,
    'split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3',
  ].join(',');
  const run = spawnSync(FFMPEG, [
    '-y',
    '-framerate', String(GIF_FPS),
    '-i', path.join(workDir, 'frame_%04d.png'),
    '-frames:v', String(frameCount),
    '-vf', vf,
    '-loop', '0',
    outputPath,
  ], { encoding: 'utf8' });
  if (run.status !== 0) {
    throw new Error(`ffmpeg failed (${run.status}): ${run.stderr}`);
  }
}

async function main() {
  const { chromium } = loadPlaywright();
  const volume = `n8n_recorder_${process.pid}`;
  const tempRoot = mkdtempSync(path.join(tmpdir(), 'n8n-demo-'));
  const framesDir = path.join(tempRoot, 'shots');
  const seqDir = path.join(tempRoot, 'seq');
  mkdirSync(framesDir, { recursive: true });
  mkdirSync(seqDir, { recursive: true });
  const outputPath = path.join(ROOT, 'docs', 'demo.gif');
  let browser;
  let client;

  try {
    docker('rm', '-f', CONTAINER);
    docker('volume', 'rm', volume);
    const started = docker(
      'run', '-d', '--rm',
      '--name', CONTAINER,
      '-p', `${PORT}:5678`,
      '-v', `${volume}:/home/node/.n8n`,
      '-e', 'N8N_DIAGNOSTICS_ENABLED=false',
      '-e', 'N8N_PERSONALIZATION_ENABLED=false',
      IMAGE,
    );
    if (started.status !== 0) {
      throw new Error(started.stderr || started.stdout || 'docker run failed');
    }

    client = new Client();
    await client.waitReady();
    const authCookie = await client.setupOwner();

    const subs = {};
    for (const [filename, key] of SUB_FILES) {
      const wf = await client.importWorkflow(path.join(ROOT, 'workflows', filename));
      await client.activate(wf.id, wf.versionId);
      subs[key] = wf;
    }
    const linkMap = {};
    for (const [nodeName, key] of Object.entries(LINKS)) linkMap[nodeName] = subs[key];
    const parent = await client.importWorkflow(
      path.join(ROOT, 'workflows', 'store-ops-orchestrator.demo.json'),
      linkMap,
    );
    await client.activate(parent.id, parent.versionId);

    browser = await chromium.launch({ headless: true });
    const context = await browser.newContext({ viewport: VIEWPORT });
    await context.addCookies([{
      name: 'n8n-auth',
      value: authCookie,
      domain: 'localhost',
      path: '/',
      httpOnly: true,
      secure: false,
    }]);
    const page = await context.newPage();
    const captured = [];
    const shot = await captureFrames(page, framesDir, captured);

    await openCanvas(page, `${BASE}/workflow/${parent.id}`, CAPTIONS.intro);
    await shot('intro', CAPTIONS.intro);

    const approvalIds = {};
    let executionEndpoint = null;
    for (const filename of EVENT_FILES) {
      const stem = filename.replace(/\.json$/, '');
      const rawEvent = JSON.parse(readFileSync(path.join(ROOT, 'sample-events', filename), 'utf8'));
      const event = substituteTokens(rawEvent, approvalIds);
      const res = await client.postWebhook('/webhook/store-ops', event);
      const body = res.data || {};
      if (stem === '02-lead-warm' && typeof body.approval_id === 'string' && body.approval_id) {
        approvalIds.$APPROVAL_2 = body.approval_id;
      }
      if (stem === '04-message-support' && typeof body.approval_id === 'string' && body.approval_id) {
        approvalIds.$APPROVAL_4 = body.approval_id;
      }
      console.log(`event ${stem}: HTTP ${res.status} decision=${body.decision ?? body.status ?? 'unknown'}`);
      if (!SHOT_EVENTS.has(stem)) continue;
      const { exec, endpoint } = await client.latestExecution(parent.id);
      if (!executionEndpoint) {
        executionEndpoint = endpoint;
        console.log(`execution endpoint: ${endpoint}`);
      }
      const execUrl = `${BASE}/workflow/${parent.id}/executions/${exec.id}`;
      console.log(`  execution ${exec.id} -> ${execUrl}`);
      await openCanvas(page, execUrl, CAPTIONS[stem]);
      await shot(stem, CAPTIONS[stem]);
    }

    await browser.close();
    browser = undefined;

    const frameCount = buildFrameSequence(seqDir, captured);
    encodeGif(seqDir, frameCount, outputPath);
    const bytes = statSync(outputPath).size;
    const duration = (frameCount / GIF_FPS).toFixed(1);
    console.log(`demo.gif: ${frameCount} frames @ ${GIF_FPS} fps, ${duration}s, ${bytes} bytes (${(bytes / 1024 / 1024).toFixed(2)} MB)`);
    if (bytes > GIF_MAX_BYTES) {
      throw new Error(`demo.gif exceeds ${GIF_MAX_BYTES} bytes`);
    }
  } finally {
    if (browser) await browser.close().catch(() => {});
    docker('rm', '-f', CONTAINER);
    docker('volume', 'rm', volume);
    rmSync(tempRoot, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
