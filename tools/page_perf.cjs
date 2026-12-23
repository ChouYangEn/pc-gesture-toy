// 網頁畫面花多少：真的起 GestureToy（dry-run），用 Chromium（Playwright）開真的網頁，CPU 節流 ×4（接近一台普通筆電），
// 量三個情境各幾秒——收著不動的側邊欄（鏡頭關）、手在動（--fake-camera：骨架、武裝動畫、事件）、練習場開著。
//
//   node tools/page_perf.cjs [python] [--seconds 6] [--json out.json]
//
// 每個情境量：
//   frame    requestAnimationFrame 兩格之間的 ms（p50／p95／最長）、超過 50 ms 的格數
//   long     long task（主執行緒一口氣佔 50 ms 以上）幾個、合計幾 ms
//   main     主執行緒忙的比例（CDP Performance.getMetrics：Script／Layout／RecalcStyle／Task 的秒數 ÷ 經過的秒數）
//   cpu      Chromium 整棵行程樹、Python 行程用掉的 CPU（一顆核心的 %；讀 /proc，只有 Linux 有；這一段不節流）
//   events   server 推給網頁的事件：每秒幾個、每秒幾 KB、哪一種最多
//   anim     正在跑的 CSS 動畫幾個（document.getAnimations()）
//
// 沒有 GPU 的 headless Chromium 用軟體畫，模糊與大片陰影在這裡比有顯示卡的機器貴——可是 WebView2 的透明視窗、內顯的筆電
// 一樣吃這些，所以拿它當「最壞的那一台」。數字記在 docs/research.md「畫面的效能」；守門的測試：tests/test_web_lean.py。
// 結束碼：0＝量完；77＝這台沒有 Playwright／Chromium。
'use strict';
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (e) {
  console.log('SKIP: playwright is not installed (' + e.message.split('\n')[0] + ')');
  process.exit(77);
}

let ROOT = path.resolve(__dirname, '..');
const args = process.argv.slice(2);
const flag = (name, dflt) => { const i = args.indexOf(name); return i < 0 ? dflt : args.splice(i, 2)[1]; };
const SECONDS = Number(flag('--seconds', 6));
ROOT = path.resolve(flag('--root', ROOT));  // 量別的 checkout（比較改之前、改之後）
const JSON_OUT = flag('--json', '');
const FRAME_SECONDS = 3;
const THROTTLE = Number(flag('--throttle', 4));
const PY = args[0] || (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python');

const children = [];
const temps = [];
function cleanup() {
  children.forEach((c) => { try { c.kill(); } catch (e) { /* 已經結束 */ } });
  temps.forEach((d) => fs.rmSync(d, { recursive: true, force: true }));
}
process.on('exit', cleanup);
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => { cleanup(); process.exit(1); });

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = require('net').createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => { const { port } = srv.address(); srv.close(() => resolve(port)); });
  });
}

async function startApp(extra) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-perf-'));
  temps.push(home);
  fs.writeFileSync(path.join(home, 'onboarding.json'), JSON.stringify({ state: 'done', step: 3, t: 0 }) + '\n');
  const port = await freePort();
  const t0 = Date.now();
  return new Promise((resolve, reject) => {
    const child = spawn(PY, ['-m', 'gesture_toy', '--dry-run', '--no-browser', '--port', String(port), ...extra], {
      cwd: ROOT, env: { ...process.env, PYTHONIOENCODING: 'utf-8', GESTURE_TOY_HOME: home, LOCALAPPDATA: path.join(home, 'local'),
        GESTURE_TOY_MODEL_CACHE: path.join(home, 'no-model') },
    });
    children.push(child);
    let buf = '';
    const timer = setTimeout(() => reject(new Error('app did not start:\n' + buf)), 30000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (d) => {
      buf += d;
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+\/\?token=[\w-]+/);
      if (m) { clearTimeout(timer); resolve({ child, url: m[0], startMs: Date.now() - t0 }); }
    });
    child.stderr.on('data', (d) => { buf += d; });
    child.on('exit', (code) => reject(new Error('app exited ' + code + ':\n' + buf)));
  });
}

// ---------------------------------------------------------------- CPU（/proc）
const TICK = 100;  // Linux 的 USER_HZ
function procTree(root) {
  const kids = new Map();
  for (const d of fs.readdirSync('/proc')) {
    if (!/^\d+$/.test(d)) continue;
    try {
      const stat = fs.readFileSync('/proc/' + d + '/stat', 'utf8');
      const rest = stat.slice(stat.lastIndexOf(')') + 2).split(' ');
      const ppid = Number(rest[1]);
      if (!kids.has(ppid)) kids.set(ppid, []);
      kids.get(ppid).push(Number(d));
    } catch (e) { /* 剛好結束 */ }
  }
  const out = [];
  const walk = (p) => { out.push(p); (kids.get(p) || []).forEach(walk); };
  walk(root);
  return out;
}
function cpuSeconds(pids) {
  let ticks = 0;
  for (const p of pids) {
    try {
      const stat = fs.readFileSync('/proc/' + p + '/stat', 'utf8');
      const rest = stat.slice(stat.lastIndexOf(')') + 2).split(' ');
      ticks += Number(rest[11]) + Number(rest[12]);
    } catch (e) { /* 剛好結束 */ }
  }
  return ticks / TICK;
}
const hasProc = fs.existsSync('/proc/self/stat');

// ---------------------------------------------------------------- 一個情境
async function measure(browser, browserPid, app, name, viewport, prepare) {
  const ctx = await browser.newContext({ viewport, reducedMotion: 'no-preference' });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Performance.enable');
  const ev = { n: 0, bytes: 0, types: {} };
  cdp.on('Network.eventSourceMessageReceived', (m) => {
    ev.n++;
    ev.bytes += m.data.length;
    let type = '?';
    try { type = JSON.parse(m.data).type || '?'; } catch (e) { /* 不是 JSON */ }
    ev.types[type] = (ev.types[type] || 0) + 1;
  });
  const tLoad = Date.now();
  await page.goto(app.url);
  await page.waitForSelector('body[data-ready], .o-slot, .tile', { timeout: 15000 }).catch(() => {});
  const loadMs = Date.now() - tLoad;
  if (prepare) await prepare(page);
  await page.waitForTimeout(1500);  // 進場的動畫播完
  // 1) CPU 與事件：**不節流**（CDP 的節流是在 renderer 裡空轉一條執行緒，開著它量 CPU 會多出 75% 左右的假數字），
  //    也不放 requestAnimationFrame 的探針（探針自己會逼瀏覽器每一格都出一張畫面）
  ev.n = 0; ev.bytes = 0; ev.types = {};
  const chromePids = hasProc ? procTree(browserPid) : [];
  const c0 = cpuSeconds(chromePids);
  const p0 = cpuSeconds([app.child.pid]);
  const t0 = Date.now();
  await page.waitForTimeout(SECONDS * 1000);
  const secs = (Date.now() - t0) / 1000;
  const c1 = cpuSeconds(chromePids);
  const p1 = cpuSeconds([app.child.pid]);
  const evs = { per_second: ev.n / secs, kb: ev.bytes / secs / 1024, types: { ...ev.types } };
  // 2) 主執行緒：節流 ×4，看 Script／Layout／RecalcStyle 各佔多少、有沒有 long task
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: THROTTLE });
  await page.evaluate(() => {
    window.__pf = { frames: [], long: [] };
    new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__pf.long.push(e.duration))).observe({ type: 'longtask' });
  });
  const metrics = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((m) => [m.name, m.value]));
  const m0 = await metrics();
  const t2 = Date.now();
  await page.waitForTimeout(SECONDS * 1000);
  const secs2 = (Date.now() - t2) / 1000;
  const m1 = await metrics();
  const long = await page.evaluate(() => window.__pf.long.slice());
  // 3) 每一格隔多久（這時才放探針；還在節流）
  await page.evaluate(() => {
    let last = 0;
    const tick = (t) => { window.__pf.frames.push(t - last); last = t; requestAnimationFrame(tick); };
    requestAnimationFrame((t) => { last = t; requestAnimationFrame(tick); });
  });
  await page.waitForTimeout(FRAME_SECONDS * 1000);
  const pf = await page.evaluate(() => ({ ...window.__pf, anim: document.getAnimations().length,
    nodes: document.getElementsByTagName('*').length }));
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: 1 });
  await ctx.close();
  const fr = pf.frames.slice().sort((a, b) => a - b);
  const q = (p) => (fr.length ? fr[Math.min(fr.length - 1, Math.floor(p * fr.length))] : 0);
  const d = (k) => m1[k] - m0[k];
  const r1 = (x) => Math.round(x * 10) / 10;
  return {
    name, seconds: r1(secs), load_ms: loadMs,
    frame: { n: fr.length, fps: r1(fr.length / FRAME_SECONDS), p50: r1(q(0.5)), p95: r1(q(0.95)), max: r1(fr[fr.length - 1] || 0),
      over_50ms: fr.filter((x) => x > 50).length },
    long: { n: long.length, total_ms: Math.round(long.reduce((a, b) => a + b, 0)) },
    main_pct: { task: r1(d('TaskDuration') / secs2 * 100), script: r1(d('ScriptDuration') / secs2 * 100),
      layout: r1(d('LayoutDuration') / secs2 * 100), style: r1(d('RecalcStyleDuration') / secs2 * 100) },
    per_second: { layouts: r1(d('LayoutCount') / secs2), style_recalcs: r1(d('RecalcStyleCount') / secs2) },
    cpu_pct: hasProc ? { chromium: r1((c1 - c0) / secs * 100), python: r1((p1 - p0) / secs * 100) } : null,
    events: { per_second: r1(evs.per_second), kb_per_second: r1(evs.kb),
      types: Object.fromEntries(Object.entries(evs.types).map(([k, v]) => [k, r1(v / secs)])) },
    anim: pf.anim, nodes: pf.nodes,
  };
}

(async () => {
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    console.log('SKIP: chromium is not available (' + e.message.split('\n')[0] + ')');
    process.exit(77);
  }
  // Playwright 不直接給瀏覽器的 pid：用一個 CDP 的 SystemInfo 問
  let browserPid = 0;
  try {
    const bs = await browser.newBrowserCDPSession();
    const info = await bs.send('SystemInfo.getProcessInfo');
    browserPid = (info.processInfo.find((p) => p.type === 'browser') || {}).id || 0;
  } catch (e) { /* 沒有就不量 Chromium 的 CPU */ }
  const SIDEBAR = { width: 440, height: 860 };
  const PRACTICE = { width: 980, height: 720 };
  const token = (page) => page.evaluate(() => sessionStorage.getItem('gesturetoy.token'));
  const post = async (page, p) => page.evaluate(([p, t]) => fetch(p, { method: 'POST', body: '{}',
    headers: { 'X-GestureToy-Token': t, 'Content-Type': 'application/json' } }).then((r) => r.status), [p, await token(page)]);
  const results = [];
  const idle = await startApp(['--camera', 'off']);
  results.push(await measure(browser, browserPid, idle, 'idle (camera off)', SIDEBAR,
    async (page) => { await page.keyboard.press('Escape'); }));
  idle.child.kill();
  const fake = await startApp(['--fake-camera']);
  results.push(await measure(browser, browserPid, fake, 'hand moving (fake camera)', SIDEBAR,
    async (page) => { await page.keyboard.press('Escape'); }));
  results.push(await measure(browser, browserPid, fake, 'practice panel', PRACTICE,
    async (page) => { await post(page, '/api/actions/ui.practice'); await page.waitForSelector('#practice:not([hidden])'); }));
  fake.child.kill();
  await browser.close();
  const out = { throttle: THROTTLE, startup_ms: { camera_off: idle.startMs, fake_camera: fake.startMs }, scenarios: results };
  if (JSON_OUT) fs.writeFileSync(JSON_OUT, JSON.stringify(out, null, 2) + '\n');
  console.log('startup (process start -> URL printed): camera off ' + idle.startMs + ' ms, fake camera ' + fake.startMs + ' ms');
  console.log('CPU throttle x' + THROTTLE + ', ' + SECONDS + ' s per scenario\n');
  for (const r of results) {
    console.log('== ' + r.name);
    console.log('   frame  fps ' + r.frame.fps + '  p50 ' + r.frame.p50 + '  p95 ' + r.frame.p95 + '  max ' + r.frame.max +
      ' ms  (>50 ms: ' + r.frame.over_50ms + ')');
    console.log('   long   ' + r.long.n + ' tasks, ' + r.long.total_ms + ' ms');
    console.log('   main   (x' + THROTTLE + ') task ' + r.main_pct.task + '%  script ' + r.main_pct.script + '%  layout ' + r.main_pct.layout +
      '%  style ' + r.main_pct.style + '%   layouts/s ' + r.per_second.layouts + '  style recalcs/s ' + r.per_second.style_recalcs);
    if (r.cpu_pct) console.log('   cpu    (no throttle) chromium ' + r.cpu_pct.chromium + '%  python ' + r.cpu_pct.python + '%');
    console.log('   events ' + r.events.per_second + '/s  ' + r.events.kb_per_second + ' KB/s  ' + JSON.stringify(r.events.types));
    console.log('   anim   ' + r.anim + ' running, ' + r.nodes + ' DOM nodes, page load ' + r.load_ms + ' ms');
  }
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
