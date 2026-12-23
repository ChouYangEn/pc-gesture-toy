// 重拍 docs/screenshots/ 的圖：起幾個 dry-run 的 GestureToy（其中一個用模擬鏡頭），用 Playwright 的 Chromium 截圖。
//
//   node tools/screenshots.cjs [python 執行檔] [檔名 …]
//
// 給了檔名（例如 settings-gestures.jpg practice-swipe-miss.jpg）就只重拍那幾張、其他的不動（git 裡的圖不會每次全部換掉）；
// 沒給就全部重拍。
// 需要 Node 與 playwright（npm i -g playwright && npx playwright install chromium）。
// 只是開發用的工具，GestureToy 本身不需要 Node。不連網：鏡頭安裝的對話框用攔截 API 的方式拍（假的進度），
// 瀏覽器帳號用一個假的 %LOCALAPPDATA%（虛構的「個人」「工作」），設定都寫在暫存的 GESTURE_TOY_HOME。
'use strict';
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'docs', 'screenshots');
const PY = process.argv[2] || (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python');
const ONLY = new Set(process.argv.slice(3));
const wanted = (name) => !ONLY.size || ONLY.has(name);
const SIDEBAR = { width: 440, height: 860 };  // 側邊欄（1080p 螢幕扣掉工作列的高度再矮一點）
const WIDE = { width: 1280, height: 820 };
const PRACTICE = { width: 980, height: 720 };   // 原生視窗裡練習場會把視窗拉到這麼寬

const children = [];
const temps = [];
process.on('exit', () => {
  children.forEach((c) => { try { c.kill(); } catch (e) { /* 已經結束 */ } });
  temps.forEach((d) => fs.rmSync(d, { recursive: true, force: true }));
});

// 一個乾淨的家：設定、備份、圖示都在這裡；加一個假的瀏覽器帳號清單（虛構的名字）。
// 設定＝v0.4.0 的種子，但拿掉「第一次啟動」那一行（[kits] choose）：別的截圖不要被第一次的導覽（P11）蓋住；
// opts.firstRun＝照原樣（拍導覽）；opts.mine＝「我的」裡多一個使用者自己加的子選單（MINE：開發 → 兩個 git 指令），
// 拍子選單、指令的輸出抽屜、指令的編輯畫面用（種子本身沒有指令：v0.4.0 計畫 1.10）
const MINE = `
[[actions]]
id = "my.dev"
type = "menu"
label = "開發"
icon = "git"
color = "#f97316"
category = "我的"
hint = "git 指令，輸出顯示在抽屜裡"
items = ["my.repo-status", "my.repo-log"]

[[actions]]
id = "my.repo-status"
type = "command"
label = "專案 git status"
icon = "git"
color = "#f97316"
category = "我的"
hint = "改 cwd 成你自己的專案資料夾"
argv = ["git", "status", "--short", "--branch"]
cwd = "C:/work/sandbox-app"
mode = "capture"
timeout = 10

[[actions]]
id = "my.repo-log"
type = "command"
label = "最近的 commit"
icon = "clock"
color = "#f97316"
category = "我的"
argv = ["git", "log", "--oneline", "-8"]
cwd = "C:/work/sandbox-app"
mode = "capture"
timeout = 10
`;
function freshHome(opts) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-shots-'));
  temps.push(home);
  if (!(opts && opts.firstRun)) {
    let seed = fs.readFileSync(path.join(ROOT, 'config', 'actions.example.toml'), 'utf8').replace(/^choose = true.*$/m, '');
    if (opts && opts.mine) seed = seed.replace('items = ["my.downloads", "my.documents", "my.youtube", "my.search"]',
      'items = ["my.downloads", "my.documents", "my.youtube", "my.search", "my.dev"]') + MINE;
    fs.writeFileSync(path.join(home, 'actions.toml'), seed, 'utf8');
  }
  const local = path.join(home, 'local');
  for (const sub of [['Microsoft', 'Edge'], ['Google', 'Chrome']]) {
    const dir = path.join(local, ...sub, 'User Data');
    for (const p of ['Default', 'Profile 1']) fs.mkdirSync(path.join(dir, p), { recursive: true });
    fs.writeFileSync(path.join(dir, 'Local State'), JSON.stringify({ profile: {
      info_cache: { Default: { name: '個人' }, 'Profile 1': { name: '工作' } }, last_used: 'Default' } }));
  }
  return { home, local };
}

// 一個現在沒人用的 port（同一台機器上可能同時跑著別的 GestureToy、e2e）：呼叫端給的號碼只是提示，被佔了就換一個
function freePort(want) {
  const net = require('net');
  const listen = (p) => new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(p, '127.0.0.1', () => { const { port } = srv.address(); srv.close(() => resolve(port)); });
  });
  return listen(want).catch(() => listen(0));
}

async function startApp(want, extra, opts) {
  const { home, local } = freshHome(opts);
  const port = await freePort(want);
  return new Promise((resolve, reject) => {
    const child = spawn(PY, ['-m', 'gesture_toy', '--dry-run', '--no-browser', '--port', String(port), ...extra], {
      cwd: ROOT, env: { ...process.env, PYTHONIOENCODING: 'utf-8', GESTURE_TOY_HOME: home, LOCALAPPDATA: local },
    });
    children.push(child);
    let buf = '';
    const timer = setTimeout(() => reject(new Error('app did not start:\n' + buf)), 20000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (d) => {
      buf += d;
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+\/\?token=[\w-]+/);
      if (m) { clearTimeout(timer); setTimeout(() => resolve({ child, url: m[0], home }), 600); }
    });
    child.stderr.on('data', (d) => { buf += d; });
    child.on('exit', (code) => reject(new Error('app exited ' + code + ':\n' + buf)));
  });
}

async function shot(page, name) {
  if (!wanted(name)) return;
  // 提示（toast）疊在設定、練習場上面（app.css）：第一次啟動的提示、剛存好的「已儲存」會蓋住要拍的畫面，拍之前拿掉
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove())).catch(() => {});
  // JPEG：背景的大片漸層用 PNG 存一張要好幾 MB，JPEG 85 只要一兩百 KB、字一樣清楚
  await page.screenshot({ path: path.join(OUT, name), type: 'jpeg', quality: 85 });
  console.log('saved', name);
}
// 這一段有沒有要拍的（沒有就整段跳過，省時間）
const anyOf = (...names) => names.some(wanted);

async function open(browser, url, viewport, init) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2 });
  if (init) await ctx.addInitScript(init);
  const page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error' && !/422|409|ERR_/.test(m.text())) console.log('console:', m.text()); });
  page.on('pageerror', (e) => console.log('pageerror:', e.message));
  if (url) await page.goto(url);
  return page;
}

const post = (page, p, body) => page.evaluate(([p, body]) => fetch(p, { method: 'POST', body: JSON.stringify(body || {}),
  headers: { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' } })
  .then((r) => r.status), [p, body]);
const scrollSettings = (page, y) => page.evaluate((y) => document.querySelector('#set-body').scrollTo(0, y), y);

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  for (const f of fs.readdirSync(OUT)) if (f.endsWith('.jpg') && wanted(f)) fs.unlinkSync(path.join(OUT, f));
  const browser = await chromium.launch();

  let app = null;
  let page = null;
  // 1) 側邊欄（鏡頭關著，v0.4.0 的種子＋「我的」裡自己加的「開發」）：升起來的中途、收著、打開一顆（視窗與桌面）、
  //    「我的」展開下一層（開發）、指令輸出
  if (anyOf('sidebar-rise.jpg', 'sidebar.jpg', 'sidebar-open.jpg', 'sidebar-submenu.jpg', 'sidebar-output.jpg', 'sidebar-pen.jpg',
    'settings-url.jpg', 'settings-icons.jpg', 'settings.jpg', 'settings-cli.jpg', 'settings-import.jpg', 'sidebar-wide.jpg',
    'no-token.jpg', 'edge-strip.jpg')) {
  app = await startApp(8796, ['--camera', 'off'], { mine: true });
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(180);  // 升起來全部約 0.35 秒（orbs.js 的 RISE）：停在半路上拍
  await page.evaluate(() => document.getAnimations().forEach((a) => a.pause()));
  await shot(page, 'sidebar-rise.jpg');
  await page.evaluate(() => document.getAnimations().forEach((a) => a.play()));
  await page.waitForTimeout(1200);
  // 先做兩件事，讓「最近」不是空的（媒體與聲音做完不收起：after_run = stay）
  await post(page, '/api/actions/media.next');
  await page.waitForTimeout(300);
  await post(page, '/api/actions/sound.volume_up');
  await page.waitForTimeout(300);
  await page.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
  await page.mouse.move(120, 520);
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));  // 第一次啟動的提示
  await page.waitForTimeout(3200);
  await shot(page, 'sidebar.jpg');
  const sidebarPng = await page.screenshot({ type: 'png' });

  await page.keyboard.press('3');  // 視窗與桌面（內建工具組）：鍵帽、說明
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await page.waitForTimeout(1100);
  await shot(page, 'sidebar-open.jpg');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  await page.keyboard.press('5');  // 我的 → 最後一列「開發」（自己加的子選單）→ 展開
  await page.waitForSelector('.o-row[data-id="my.dev"]');
  for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.o-row[data-id="my.repo-status"]');
  await page.waitForTimeout(1200);
  await shot(page, 'sidebar-submenu.jpg');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#drawer.open');
  await page.waitForTimeout(800);
  await shot(page, 'sidebar-output.jpg');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  // 2) 從選單直接編輯：滑鼠停在「我的」裡的一列，右上角出現筆
  await page.keyboard.press('5');
  await page.waitForTimeout(800);
  await page.hover('.o-row[data-id="my.youtube"]');
  await page.waitForTimeout(500);
  await shot(page, 'sidebar-pen.jpg');

  // 3) 設定：網址（帳號、無痕）、圖示、球的清單、CLI 的編輯、匯入預覽
  await page.click('.o-row[data-id="my.youtube"]', { button: 'right' });
  await page.waitForSelector('#set-body .set-preview');
  await page.waitForTimeout(700);
  await page.selectOption('.set-type-form select >> nth=0', 'chrome');
  await page.waitForTimeout(300);
  await page.selectOption('.set-type-form select >> nth=1', 'Profile 1');
  await page.click('.set-seg-btn >> text=無痕');
  await scrollSettings(page, 430);
  await page.waitForTimeout(400);
  await shot(page, 'settings-url.jpg');
  await scrollSettings(page, 0);
  await page.waitForTimeout(200);
  await page.click('.set-icon-pick');
  await page.waitForTimeout(500);
  await page.fill('.set-field input[type=search]', 'o');
  await page.waitForTimeout(300);
  await shot(page, 'settings-icons.jpg');
  await page.click('#set-back');
  await page.waitForTimeout(300);
  await page.click('#set-foot >> text=取消');
  await page.waitForTimeout(300);
  await page.click('#set-back');
  await page.waitForTimeout(500);
  await shot(page, 'settings.jpg');
  await page.click('.set-item[data-id="my"] .set-item-main');
  await page.waitForTimeout(400);
  await page.click('.set-item[data-id="my.dev"] .set-item-main');
  await page.waitForTimeout(400);
  await page.click('.set-item[data-id="my.repo-status"] .set-item-main');
  await page.waitForTimeout(600);
  await scrollSettings(page, 330);
  await page.waitForTimeout(400);
  await shot(page, 'settings-cli.jpg');
  await page.click('#set-foot >> text=取消');
  for (let i = 0; i < 2; i++) { await page.waitForTimeout(250); await page.click('#set-back'); }
  await page.waitForTimeout(300);
  await page.click('.set-link >> text=匯入');
  await page.waitForTimeout(500);
  await page.fill('.set-textarea', [
    '[launcher]', 'items = ["music"]', '',
    '[[actions]]', 'id = "music"', 'type = "menu"', 'label = "我的音樂"', 'icon = "headphones"', 'color = "#e879f9"', 'items = ["radio", "lofi"]', '',
    '[[actions]]', 'id = "radio"', 'type = "url"', 'label = "晚上的電台"', 'icon = "radio"', 'color = "#60a5fa"', 'url = "https://radio.example.com/"', '',
    '[[actions]]', 'id = "lofi"', 'type = "url"', 'label = "Lo-fi（換成播放清單）"', 'icon = "music"', 'url = "https://www.youtube.com/playlist?list=PL-example"', '',
  ].join('\n'));
  await page.click('.set-row >> text=預覽');
  await page.waitForTimeout(800);
  await shot(page, 'settings-import.jpg');

  const wide = await open(browser, app.url, WIDE);
  await wide.waitForSelector('.o-slot');
  await wide.waitForTimeout(1600);
  await wide.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
  await wide.keyboard.press('2');       // 瀏覽器（內建工具組）
  await wide.waitForTimeout(1200);
  await shot(wide, 'sidebar-wide.jpg');

  const locked = await open(browser, app.url.replace(/\?token=.*/, ''), SIDEBAR);
  await locked.waitForTimeout(500);
  await shot(locked, 'no-token.jpg');

  // 4) 收成右邊的一條光（原生視窗；這裡用同一個網頁在那麼小的視窗裡畫），再拼成「螢幕右邊」的示意圖。
  //    收著也看得到做到哪一步（P4）：事件從頁面的 EventSource 注入（跟 tests/e2e 一樣），一個狀態拍一條
  const strip = await open(browser, app.url, { width: 12, height: 168 }, () => {
    const Real = window.EventSource;
    window.EventSource = function (u, o) { const es = new Real(u, o); window.__es = es; return es; };
    window.EventSource.prototype = Real.prototype;
    Object.assign(window.EventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });
    window.__inject = (ev) => window.__es.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(ev) }));
  });
  await strip.waitForSelector('.o-slot');
  await strip.waitForFunction(() => !!window.__es);
  await strip.waitForTimeout(400);
  const inj = (ev) => strip.evaluate((ev) => window.__inject(Object.assign({ ts: Date.now() / 1000 }, ev)), ev);
  const pts = Array.from({ length: 21 }, (_, i) => [0.5 + (i % 5) * 0.02, 0.5 + Math.floor(i / 5) * 0.03]);
  await inj({ type: 'ui', op: 'strip' });
  await inj({ type: 'camera', state: 'watching', message: '' });
  await strip.waitForTimeout(300);
  const stripPng = await strip.screenshot({ type: 'png' });
  const states = [['收著', stripPng]];
  const snapStrip = async (label, evs, wait) => {
    for (const ev of evs) await inj(ev);
    await strip.waitForTimeout(wait || 220);
    states.push([label, await strip.screenshot({ type: 'png' })]);
  };
  await snapStrip('看到手', [{ type: 'landmarks', points: pts, aspect: 1.333, hands: [{ hand: 'right', points: pts, pointer: pts[8], pinch: false, open: true }] }]);
  await snapStrip('停住…', [{ type: 'detector', state: 'arming', progress: 0.3, hand: true }], 120);
  await snapStrip('準備好', [{ type: 'detector', state: 'armed', remaining: 2.5, window: 2.5, hand: true }]);
  await snapStrip('差一點', [{ type: 'detector', state: 'idle', hand: true }, { type: 'miss', hand: 'right', reason: 'too_short', direction: 'up' }], 300);
  await inj({ type: 'detector', state: 'idle', hand: true });
  await strip.waitForTimeout(1700);
  await snapStrip('接手中', [{ type: 'presence', state: 'engaged', mode: 'mouse', hand: 'right', occupied: false, edge: '', reason: '' }]);
  await snapStrip('暫停', [{ type: 'presence', state: 'off', mode: '', hand: null, occupied: false, edge: '', reason: '' },
    { type: 'lock', locked: true }], 400);
  const demo = await open(browser, null, { width: 1200, height: 520 });
  const b64 = (buf) => 'data:image/png;base64,' + buf.toString('base64');
  await demo.setContent(`<!doctype html><meta charset="utf-8"><style>
    body{margin:0;background:#04050b;font:600 15px "Noto Sans TC","WenQuanYi Zen Hei",sans-serif;color:#c9cdf0;display:flex;gap:24px;padding:24px;box-sizing:border-box;height:100vh}
    .scr{position:relative;flex:1;border-radius:14px;overflow:hidden;border:1px solid #23264a;
      background:radial-gradient(120% 90% at 20% 10%,#1d3557 0%,#0c1426 55%,#070b16 100%)}
    .win{position:absolute;left:28px;top:30px;width:58%;height:62%;border-radius:10px;background:#e9edf5;opacity:.13}
    .bar{position:absolute;left:0;right:0;bottom:0;height:22px;background:rgba(10,12,24,.92)}
    .strip{position:absolute;right:0;top:calc(50% - 11px - 42px);width:6px;height:84px}
    .side{position:absolute;right:0;top:0;height:calc(100% - 22px)}
    .cap{position:absolute;left:16px;bottom:34px;color:#e9ecff;text-shadow:0 2px 8px #000}
    .cap small{display:block;font-weight:400;color:#9aa1c8;margin-top:4px}
    .legend{position:absolute;left:16px;right:16px;top:16px;display:flex;gap:14px;justify-content:center}
    .legend figure{margin:0;display:flex;flex-direction:column;align-items:center;gap:6px;font:600 11.5px sans-serif;color:#c9cdf0}
    .legend img{width:12px;height:168px;border-radius:3px;outline:1px solid #23264a}
  </style>
  <div class="scr"><div class="win" style="top:230px;height:40%"></div><img class="strip" src="${b64(stripPng)}"><div class="bar"></div>
    <div class="legend">${states.map(([label, png]) => '<figure><img src="' + b64(png) + '"><figcaption>' + label + '</figcaption></figure>').join('')}</div>
    <div class="cap">收起來：右邊一小條光<small>看得到做到哪一步：看到手、停住（填滿）、準備好（綠）、沒滑成（琥珀＋為什麼）、接手中、暫停</small></div></div>
  <div class="scr"><div class="win"></div><img class="side" src="${b64(sidebarPng)}"><div class="bar"></div>
    <div class="cap">展開：球從下面彈上來<small>滑鼠離開 0.8 秒後收回去；設定、練習場開著時不收</small></div></div>`);
  await demo.waitForTimeout(300);
  await shot(demo, 'edge-strip.jpg');
  for (const p of [page, wide, locked, strip, demo]) await p.context().close();  // 先關頁面，免得它們在 app 結束後一直重連
  app.child.kill();
  }

  // 5) 一鍵安裝鏡頭套件：假裝這台沒有鏡頭套件（攔截 /api/state 與 SSE），拍「要不要裝」與「安裝中」（假的進度）
  if (anyOf('camera-install.jpg', 'camera-install-progress.jpg')) {
  app = await startApp(8799, ['--camera', 'off']);
  page = await open(browser, null, SIDEBAR);
  let phase = 'ask';
  const patch = (st) => Object.assign(st, { camera_supported: false, camera_unsupported_reason: '還沒安裝鏡頭套件（opencv, mediapipe）',
    camera_install: { available: true, reason: '', running: phase !== 'ask', estimate_mb: 130, model_mb: 8,
      manual: '.venv\\Scripts\\python -m pip install -r requirements-camera.txt', last: {} } });
  await page.route('**/api/state', async (route) => {
    const r = await route.fetch();
    await route.fulfill({ response: r, json: patch(await r.json()) });
  });
  await page.route('**/api/events*', async (route) => {
    const token = new URL(route.request().url()).searchParams.get('token');
    const r = await route.fetch({ url: route.request().url().replace(/\/api\/events.*/, '/api/state'), headers: { 'X-GestureToy-Token': token } });
    const evs = [{ type: 'hello', state: patch(await r.json()) }];
    if (phase === 'install') {
      evs.push({ type: 'camera_install', phase: 'pip', step: '準備安裝 MediaPipe 和 OpenCV…', line: '', done: 0 });
      for (const line of ['Collecting mediapipe>=0.10.14 (from -r requirements-camera.txt (line 3))',
        'Downloading mediapipe-1.5.0-py3-none-win_amd64.whl (32.2 MB)', 'Collecting opencv-contrib-python (from mediapipe>=0.10.14)',
        'Downloading opencv_contrib_python-5.1.0.95-cp37-abi3-win_amd64.whl (56.5 MB)', 'Collecting numpy (from mediapipe>=0.10.14)',
        'Downloading numpy-2.5.5-cp312-cp312-win_amd64.whl (12.0 MB)']) {
        const m = /^(Collecting|Downloading) (\S+)/.exec(line);
        evs.push({ type: 'camera_install', phase: 'pip', step: (m[1] === 'Collecting' ? '找套件：' : '下載：') + m[2].split('/').pop(), line });
      }
    }
    // 送完就斷：EventSource 0.3 秒後重連，下一次拿到的就是安裝中的進度
    await route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' },
      body: 'retry: 300\n\n' + evs.map((e) => 'data: ' + JSON.stringify(e) + '\n\n').join('') });
  });
  await page.route('**/api/camera/install', (route) => { phase = 'install'; return route.fulfill({ status: 202, json: { started: true } }); });
  await page.goto(app.url);
  await page.waitForSelector('.o-slot');
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  await page.waitForTimeout(1500);
  await page.keyboard.press('c');
  await page.waitForSelector('.modal');
  await page.waitForTimeout(700);
  await shot(page, 'camera-install.jpg');
  await page.click('.modal .btn-primary');
  await page.waitForFunction(() => (document.querySelector('.modal-log') || {}).textContent, null, { timeout: 10000 });
  await page.waitForTimeout(500);
  await shot(page, 'camera-install-progress.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 6) 模擬鏡頭（合成的手）：狀態球「準備好」、手勢盒（指標＋捏）、練習場（兩隻手）
  if (anyOf('sidebar-camera.jpg', 'gesture-box.jpg', 'practice.jpg')) {
  app = await startApp(8797, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(1200);
  if (!await page.$('#o-cam')) await page.click('#o-status');  // 啟動時狀態那一疊本來就開著（[app] start_view）
  await page.waitForTimeout(1200);  // 第一次啟動的提示 0.9 秒後才出來：等它出來再拿掉（這一張不經過 shot()）
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  // 「準備好」只有 0.6～1.4 秒，而這麼多模糊的玻璃，截一張就要半秒以上：
  // 先截，截完再確認還是「準備好」（中間不可能跳走又跳回來），不是的話等下一輪
  const armed = '#o-cam[data-state="armed"].has-hand';
  for (let tries = 0; ; tries++) {
    await page.waitForSelector(armed, { timeout: 40000 });
    // 截圖的那半秒裡狀態有沒有變過（觸發了又進入下一次武裝也算變過）
    await page.evaluate(() => {
      window.__camChanged = false;
      // 每一格都會重設 data-state（值一樣也算一次變動）：只看「之前的值不是 armed」的那幾筆
      const obs = new MutationObserver((list) => { if (list.some((m) => m.oldValue !== 'armed')) window.__camChanged = true; });
      obs.observe(document.querySelector('#o-cam'), { attributes: true, attributeFilter: ['data-state'], attributeOldValue: true });
      window.__camObs = obs;
    });
    const buf = await page.screenshot({ type: 'jpeg', quality: 85 });
    const steady = await page.evaluate(() => { window.__camObs.disconnect(); return !window.__camChanged; });
    if (!wanted('sidebar-camera.jpg')) break;
    if (steady && await page.$(armed)) { fs.writeFileSync(path.join(OUT, 'sidebar-camera.jpg'), buf); console.log('saved sidebar-camera.jpg'); break; }
    if (tries > 20) throw new Error('沒拍到「準備好」');
    await page.waitForFunction((sel) => !document.querySelector(sel), armed);
  }
  await page.keyboard.press('Escape');
  await post(page, '/api/actions/ui.box');
  await page.waitForSelector('#practice:not([hidden]) .box-tile');
  await page.waitForSelector('.box-cursor.is-pinch', { timeout: 40000 });
  await page.waitForTimeout(80);
  await shot(page, 'gesture-box.jpg');
  await page.context().close();
  page = await open(browser, app.url, PRACTICE);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(800);
  await post(page, '/api/actions/ui.practice');
  await page.waitForSelector('#practice:not([hidden])');
  await page.waitForFunction(() => ['left', 'right'].every((h) => {
    const c = document.querySelector('#pr-chip-' + h);
    return c && c.dataset.tone && c.dataset.tone !== 'off';
  }), null, { timeout: 40000 });
  await page.waitForTimeout(300);
  await shot(page, 'practice.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 7) 舊的方塊格還在：[app] layout = "grid"、window = "app"
  if (anyOf('grid.jpg')) {
  const example = fs.readFileSync(path.join(ROOT, 'config', 'actions.example.toml'), 'utf8');
  const gridDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-grid-'));
  temps.push(gridDir);
  const gridToml = path.join(gridDir, 'actions.toml');
  fs.writeFileSync(gridToml, example.replace(/^window = .*$/m, 'window = "app"').replace(/^layout = .*$/m, 'layout = "grid"')
    .replace(/^choose = true.*$/m, ''), 'utf8');  // 不是全新的設定資料夾：第一次的導覽（P11）不要蓋住
  app = await startApp(8798, ['--camera', 'off', '--config', gridToml]);
  page = await open(browser, app.url, WIDE);
  await page.waitForSelector('.tile');
  await page.waitForTimeout(1000);
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(600);
  await shot(page, 'grid.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 8) 手勢（模擬鏡頭）：設定的「手勢」目錄、一個手勢的綁定、揮手的提醒、錄自訂手勢（錄到一半、被拒絕）、
  //    練習場任選一個手勢（手勢庫看到的姿勢）
  if (anyOf('settings-gestures.jpg', 'settings-gesture.jpg', 'settings-gesture-risk.jpg', 'settings-record.jpg',
    'settings-record-conflict.jpg', 'practice-pose.jpg')) {
  app = await startApp(8795, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  // 先綁幾個（跟設定畫面同一條路：/api/settings/apply），清單上才看得到「已綁」的樣子
  await page.evaluate(() => {
    const h = { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' };
    return fetch('/api/settings', { headers: h }).then((r) => r.json()).then((s) => fetch('/api/settings/apply', {
      method: 'POST', headers: h, body: JSON.stringify({ rev: s.rev, ops: [{ op: 'set_bindings',
        bindings: { 'pose.thumbs_up': 'media.play_pause', 'right.pose.v_sign': 'media.next', 'left.pose.v_sign': 'kit.capture.snip' } },
      // 讚要停 3 秒（[gestures.params]；合成的手只比 1.4 秒）：練習場那張拍得到「停住…」的進度，
      // 不會在截圖的那半秒裡觸發、被大字蓋住
      { op: 'set_gesture_params', gesture: 'pose.thumbs_up', values: { hold: 3 } }] }) }));
  });
  await page.waitForTimeout(600);
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=手勢');
  await page.waitForSelector('.set-gesture');
  await page.waitForTimeout(700);
  await shot(page, 'settings-gestures.jpg');
  await page.click('.set-gesture[data-id="pose.v_sign"] .set-item-main');
  await page.waitForSelector('.set-ghead');
  await page.waitForTimeout(700);
  await shot(page, 'settings-gesture.jpg');
  await page.click('#set-back');
  await page.waitForTimeout(400);
  await page.click('.set-gesture[data-id="motion.wave"] .set-item-main');
  await page.waitForSelector('.set-ghead');
  await page.selectOption('#set-body select >> nth=0', 'ui.show');
  await page.waitForSelector('.modal');
  await page.waitForTimeout(600);
  await shot(page, 'settings-gesture-risk.jpg');
  await page.click('.modal .btn >> text=取消');
  await page.click('#set-back');
  await page.waitForTimeout(400);
  await page.click('.set-intro .btn-primary');
  await page.waitForSelector('.set-add');
  await page.fill('#set-body input.set-input', '爪子');
  await page.click('.set-seg-btn >> text=3 次');
  await page.click('.set-add');
  await page.waitForSelector('#set-rec-count');
  // 錄到一半：至少一次 OK、而且正在錄下一次（合成的手一直在動，等它停住）
  await page.waitForFunction(() => {
    const c = document.querySelector('#set-rec-count');
    const m = document.querySelector('#set-rec-msg');
    return c && m && /^[12]\//.test(c.textContent) && m.dataset.state === 'capturing';
  }, null, { timeout: 60000 });
  await page.waitForTimeout(250);
  await shot(page, 'settings-record.jpg');
  await page.waitForFunction(() => { const b = document.querySelector('#set-rec-finish'); return b && !b.disabled; }, null, { timeout: 90000 });
  await page.click('#set-rec-finish');
  await page.waitForSelector('.set-conflict');  // 合成的手比的是張開手掌、讚…：一定跟內建的太像
  await page.waitForTimeout(600);
  await shot(page, 'settings-record-conflict.jpg');
  await page.click('#set-foot >> text=取消');
  await page.context().close();
  page = await open(browser, app.url, PRACTICE);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(600);
  await post(page, '/api/actions/ui.practice');
  await page.waitForSelector('#practice:not([hidden])');
  await page.click('.pr-tabs .set-seg-btn >> nth=1');
  await page.waitForSelector('.pr-free .pr-pick');
  // 比讚停住、還沒觸發（看得到停住的進度；觸發之後的大字會蓋住手）
  await page.waitForFunction(() => {
    const m = /讚 停住… (\d+)%/.exec((document.querySelector('#pr-chip-right span') || {}).textContent || '');
    return m && Number(m[1]) >= 15;
  }, null, { timeout: 60000, polling: 30 });
  await shot(page, 'practice-pose.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 9) 手指組合（模擬鏡頭）：設定裡的選擇器（四根手指＋方向，分左右手綁）、小表（哪些綁了）、
  //    練習場用同一個選擇器挑、「手勢庫看到的」顯示看到的組合（模擬鏡頭會比 V＝1100）
  if (anyOf('settings-fingers.jpg', 'settings-fingers-matrix.jpg', 'practice-fingers.jpg')) {
  app = await startApp(8794, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  await page.evaluate(() => {
    const h = { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' };
    return fetch('/api/settings', { headers: h }).then((r) => r.json()).then((s) => fetch('/api/settings/apply', {
      method: 'POST', headers: h, body: JSON.stringify({ rev: s.rev, ops: [{ op: 'set_bindings', bindings: {
        'right.fingers.1000.swipe_right': 'media.next', 'left.fingers.1000.swipe_right': 'kit.windows.desktop_next',
        'fingers.1001.swipe_up': 'media.play_pause', 'fingers.0001.swipe_left': 'sound.volume_down',
        'right.fingers.0110.swipe_up': 'kit.capture.snip' } },
      // 比 V 要停 3 秒才算 pose.v_sign（合成的手只比 1.4 秒）：練習場那張拍得到「停好了：滑！」，不會被觸發的大字蓋住
      { op: 'set_gesture_params', gesture: 'pose.v_sign', values: { hold: 3 } }] }) }));
  });
  await page.waitForTimeout(600);
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=手勢');
  await page.waitForSelector('.set-filter');
  await page.click('.set-filter .set-seg-btn >> text=手指組合');
  await page.waitForSelector('.fx-chips');
  // 選「食指 → 右滑」：點小表的那一格（第 1 欄、第 3 列）
  await page.click('.fx-panel > .fx-matrix .fx-cell[aria-label^="食指 右滑"]');
  await page.waitForSelector('.fx-chip[data-finger="index"][aria-pressed="true"]');
  await page.evaluate(() => { const y = document.querySelector('.fx-panel').getBoundingClientRect().top; const b = document.querySelector('#set-body'); b.scrollTo(0, b.scrollTop + y - 150); });
  await page.waitForTimeout(500);
  await shot(page, 'settings-fingers.jpg');
  await page.evaluate(() => { const y = document.querySelector('.fx-panel > .fx-matrix').getBoundingClientRect().top; const b = document.querySelector('#set-body'); b.scrollTo(0, b.scrollTop + y - 420); });
  await page.waitForTimeout(400);
  await shot(page, 'settings-fingers-matrix.jpg');
  await page.context().close();
  page = await open(browser, app.url, PRACTICE);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(600);
  await post(page, '/api/actions/ui.practice');
  await page.waitForSelector('#practice:not([hidden])');
  await page.click('.pr-tabs .set-seg-btn >> nth=1');
  await page.waitForSelector('.pr-free .pr-pick');
  await page.selectOption('.pr-free .pr-pick', '__fingers');
  await page.waitForSelector('.pr-free .fx-chips');
  // 模擬鏡頭比 V：手勢庫看到的那一欄寫「食指＋中指（1100）停好了：滑！」
  await page.waitForFunction(() => [...document.querySelectorAll('.pr-live-mask[data-tone="ready"]')].some((m) => /1100/.test(m.textContent)),
    null, { timeout: 60000, polling: 20 });
  await page.waitForTimeout(150);
  await shot(page, 'practice-fingers.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 10) 滑動（模擬鏡頭）：練習場「上滑」那一步——沒滑成的原因與量表（模擬的手每一輪有一次太短的上滑）；
  //    狀態球點開——鏡頭的整個畫面（小地圖）、兩隻手都看得到
  if (anyOf('practice-swipe-miss.jpg', 'sidebar-coverage.jpg')) {
  app = await startApp(8793, ['--fake-camera']);
  if (wanted('practice-swipe-miss.jpg')) {
    page = await open(browser, app.url, PRACTICE);
    await page.waitForSelector('.o-slot');
    await page.waitForTimeout(600);
    await post(page, '/api/actions/ui.practice');
    await page.waitForSelector('#practice:not([hidden])');
    await page.click('.pr-step >> text=上滑');
    await page.waitForSelector('.pr-meter');
    await page.waitForFunction(() => {
      const m = document.querySelector('.pr-meter');
      const tip = document.querySelector('#pr-tip');
      return m && m.dataset.state === 'miss' && tip && /距離不夠/.test(tip.textContent);
    }, null, { timeout: 60000, polling: 50 });
    await page.waitForTimeout(500);  // 提示的抖動播完
    // 示範動畫停在「手正往上滑、圈是綠的」那一刻（一輪 2.8 秒的 44%）
    await page.evaluate(() => document.querySelectorAll('.pr-demo *').forEach((n) => n.getAnimations().forEach((a) => {
      a.pause(); a.currentTime = 1230;
    })));
    await shot(page, 'practice-swipe-miss.jpg');
    await page.context().close();
  }
  if (wanted('sidebar-coverage.jpg')) {
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await page.waitForTimeout(800);
    if (!await page.$('.o-cover')) await page.click('#o-status');  // 啟動時狀態那一疊本來就開著（[app] start_view）
    await page.waitForSelector('.o-cover');
    // 模擬的手每一輪有一段兩隻手（左手握拳、右手捏）：等兩個點都在、而且右手不是剛好在觸發
    await page.waitForFunction(() => {
      const c = document.querySelector('.o-cover');
      const cam = document.querySelector('#o-cam');
      return c && c.dataset.n === '2' && cam && cam.dataset.state !== 'fired';
    }, null, { timeout: 60000, polling: 50 });
    await page.waitForTimeout(150);
    await shot(page, 'sidebar-coverage.jpg');
    await page.context().close();
  }
  app.child.kill();
  }

  // 11) 用手操作工具列（捏住上下選、左右換頁）與實驗室的空中滑鼠。真的手勢要真的鏡頭：這裡把 server 會送的
  //    nav／air_mouse 事件直接從 /api/events 送給頁面（跟 5) 一樣攔截），手是合成的 21 個點（--fake-camera 同一個產生器）
  if (anyOf('sidebar-nav.jpg', 'sidebar-hide.jpg', 'settings-lab.jpg', 'settings-nav.jpg')) {
  app = await startApp(8851, ['--camera', 'off']);
  const pinchHand = (x, y, pose) => JSON.parse(require('child_process').execFileSync(PY, ['-c',
    'import json, sys; from gesture_toy.gestures.synthetic import hand; '
    + 'print(json.dumps([[round(a, 4), round(b, 4)] for a, b in hand(float(sys.argv[1]), float(sys.argv[2]), 0.16, '
    + 'pose=sys.argv[3], handedness="right").points]))', String(x), String(y), pose], { cwd: ROOT, encoding: 'utf8' }));
  const watching = (st, extra) => Object.assign(st, { camera: { state: 'watching', message: '' }, camera_supported: true }, extra || {});
  const scripted = async (page, extra, events) => {
    await page.route('**/api/state', async (route) => {
      const r = await route.fetch();
      await route.fulfill({ response: r, json: watching(await r.json(), extra) });
    });
    let served = false;
    await page.route('**/api/events*', async (route) => {
      if (served) return route.abort();  // 只送一次：不要重播
      served = true;
      const token = new URL(route.request().url()).searchParams.get('token');
      const r = await route.fetch({ url: route.request().url().replace(/\/api\/events.*/, '/api/state'), headers: { 'X-GestureToy-Token': token } });
      const evs = [{ type: 'hello', state: watching(await r.json(), extra) }, ...events];
      await route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' },
        body: 'retry: 600000\n\n' + evs.map((e) => 'data: ' + JSON.stringify(e) + '\n\n').join('') });
    });
  };
  const hands = (pts, pinch) => ({ type: 'landmarks', points: pts, aspect: 1.3333,
    hands: [{ hand: 'right', points: pts, pointer: pts[8], pinch, open: false }] });

  if (wanted('sidebar-nav.jpg')) {
    page = await open(browser, null, SIDEBAR);
    // 狀態那一疊開著（啟動的樣子）→ 捏住往下三格（到「視窗與桌面」）→ 往左（進到它的選項）→ 再往下一格
    await scripted(page, {}, [hands(pinchHand(0.58, 0.55, 'pinch'), true),
      { type: 'detector', state: 'idle', hand: true, lib: { hands: [{ hand: 'right', present: true, pose: 'pose.ok' }] } },
      { type: 'nav', op: 'start', hand: 'right', visible: true }, { type: 'nav', op: 'move', hand: 'right', delta: 1 },
      { type: 'nav', op: 'move', hand: 'right', delta: 1 }, { type: 'nav', op: 'move', hand: 'right', delta: 1 },
      { type: 'nav', op: 'page', hand: 'right', dir: 'in' }, { type: 'nav', op: 'move', hand: 'right', delta: 1 }]);
    await page.goto(app.url);
    await page.waitForSelector('#nav-hint:not([hidden])', { timeout: 10000 });
    await page.waitForTimeout(2600);  // 球升起來、那一疊對著到位的球重新擺好、捏的指示跟過去
    await page.evaluate(() => {
      document.querySelectorAll('.toast').forEach((t) => t.remove());  // 第一次啟動的提示
      document.querySelectorAll('[data-conn]').forEach((e) => { e.dataset.ok = 'true'; });  // 事件只送一次：不是斷線
    });
    await shot(page, 'sidebar-nav.jpg');
    await page.context().close();
  }

  if (wanted('sidebar-hide.jpg')) {
    page = await open(browser, null, SIDEBAR);
    // 球那一排捏住一直往下拉：最後一站是內建的「收起」（狀態球 → 5 顆球 → 收起），提示寫「最下面」
    await scripted(page, {}, [hands(pinchHand(0.58, 0.55, 'pinch'), true),
      { type: 'detector', state: 'idle', hand: true, lib: { hands: [{ hand: 'right', present: true, pose: 'pose.ok' }] } },
      { type: 'nav', op: 'start', hand: 'right', visible: true }, { type: 'nav', op: 'move', hand: 'right', delta: 4 },
      { type: 'nav', op: 'move', hand: 'right', delta: 3 }]);
    await page.goto(app.url);
    await page.waitForSelector('#nav-hint:not([hidden])', { timeout: 10000 });
    await page.waitForTimeout(2600);
    await page.evaluate(() => {
      document.querySelectorAll('.toast').forEach((t) => t.remove());
      document.querySelectorAll('[data-conn]').forEach((e) => { e.dataset.ok = 'true'; });
    });
    await shot(page, 'sidebar-hide.jpg');
    await page.context().close();
  }

  if (anyOf('settings-lab.jpg', 'settings-nav.jpg')) {
    page = await open(browser, app.url, SIDEBAR);  // 先打開實驗室（跟設定畫面同一條路寫設定檔）
    await page.waitForSelector('.o-slot');
    await page.evaluate(() => {
      const h = { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' };
      return fetch('/api/settings', { headers: h }).then((r) => r.json()).then((s) => fetch('/api/settings/apply', {
        method: 'POST', headers: h, body: JSON.stringify({ rev: s.rev, ops: [{ op: 'set_section', section: 'air_mouse',
          values: { enabled: true, margin_x: 0.18 } }] }) }));
    });
    await page.context().close();
    page = await open(browser, null, SIDEBAR);
    await scripted(page, { air_mouse: { active: true, enabled: true, hotkey: 'ctrl + alt + m', dry_run: false } },
      [hands(pinchHand(0.62, 0.42, 'open'), false)]);
    await page.goto(app.url);
    await page.waitForSelector('.o-slot');
    await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await page.keyboard.press(',');
    await page.waitForSelector('.set-link');
    await page.click('.set-link >> text=實驗室');
    await page.waitForSelector('#lab-preview');
    await page.waitForTimeout(900);
    await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await shot(page, 'settings-lab.jpg');
    if (wanted('settings-nav.jpg')) {
      await page.click('#set-back');
      await page.waitForTimeout(300);
      await page.click('.set-link >> text=用手操作工具列');
      await page.waitForSelector('.lab-map');
      await page.waitForTimeout(700);
      await page.evaluate(() => { document.body.classList.remove('is-airmouse'); document.querySelector('#air-banner').hidden = true; });
      await shot(page, 'settings-nav.jpg');
    }
    await page.context().close();
  }
  app.child.kill();
  }

  // 12) 媒體控制（dry-run 的示範播放器：在播的 Chrome（YouTube）、暫停的 Spotify；假的音量 50%）：新的設定（v0.4.0 的種子）
  //    首頁第一顆是內建工具組的 kit.media。在播＝小等化器＋一圈淡光；打開是「正在播放」卡片（最下面是音量與麥克風）；
  //    按暫停之後＝暫停記號；設定的「媒體與聲音」（P7）
  if (anyOf('media-playing.jpg', 'media-card.jpg', 'media-paused.jpg', 'settings-media.jpg')) {
  app = await startApp(8852, ['--camera', 'off']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot.m-playing');
  await page.waitForTimeout(900);
  await page.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
  await page.mouse.move(60, 820);
  await page.waitForTimeout(1300);
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  await shot(page, 'media-playing.jpg');
  await page.click('.o-slot[data-id="kit.media"] .o-orb');
  await page.waitForSelector('.m-card .m-img:not([hidden])');
  await page.waitForSelector('.m-card .m-skipbtn.is-ready');  // 示範的 YouTube 出現了「略過」
  await page.waitForSelector('.m-card .m-sound .m-range');
  await post(page, '/api/media/command', { op: 'volume', value: 0.62 });
  await page.waitForFunction(() => document.querySelector('.m-card .m-pct').textContent === '62%');
  await page.mouse.move(60, 820);
  await page.waitForTimeout(1300);
  await shot(page, 'media-card.jpg');
  await page.click('.m-card .m-btn.is-main');
  await page.waitForSelector('.o-slot.m-paused');
  await page.keyboard.press('Escape');
  await page.mouse.move(60, 820);
  await page.waitForTimeout(1300);
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  await shot(page, 'media-paused.jpg');
  if (wanted('settings-media.jpg')) {
    await page.keyboard.press(',');
    await page.waitForSelector('#settings:not([hidden]) .set-link');
    await page.click('.set-link >> text=媒體與聲音');
    await page.waitForSelector('.m-autoskip');
    await page.waitForTimeout(500);
    // 「略過」那一段（自動按＋它的說明）在畫面中間：上面看得到倒退快轉，下面看得到「略過」的字
    await page.evaluate(() => { const b = document.querySelector('#set-body'); const n = document.querySelector('.m-autoskip');
      b.scrollTo(0, n.getBoundingClientRect().top - b.getBoundingClientRect().top + b.scrollTop - 360); });
    await page.waitForTimeout(300);
    await shot(page, 'settings-media.jpg');
  }
  await page.context().close();
  app.child.kill();
  }

  // 13) 內建工具組（P6）：全新的設定資料夾（v0.4.0 的種子），第一次的選擇多勾簡報、編輯也放一顆球到首頁，
  //    每一顆打開拍一張（440 px 寬）：預設開著的項目、鍵帽、圖示。簡報、編輯跟設定畫面同一條路打開、放一顆球到首頁
  const KIT_SHOTS = ['kit-browser.jpg', 'kit-windows.jpg', 'kit-capture.jpg', 'kit-edit.jpg', 'kit-slides.jpg'];
  if (anyOf(...KIT_SHOTS)) {
  app = await startApp(8853, ['--camera', 'off']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.evaluate(() => {
    const h = { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' };
    return fetch('/api/settings', { headers: h }).then((r) => r.json()).then((s) => fetch('/api/settings/apply', {
      method: 'POST', headers: h, body: JSON.stringify({ rev: s.rev, ops: [{ op: 'kits_enable', kit: 'slides', home: true },
        { op: 'kits_enable', kit: 'edit', home: true }] }) }));
  });
  await page.waitForSelector('.o-slot[data-id="kit.slides"]');
  await page.waitForSelector('.o-slot[data-id="kit.edit"]');
  await page.waitForTimeout(800);
  for (const kid of ['browser', 'windows', 'capture', 'edit', 'slides']) {
    if (!wanted('kit-' + kid + '.jpg')) continue;
    await page.click('.o-slot[data-id="kit.' + kid + '"] .o-orb');
    await page.waitForSelector('.o-row[data-id]');
    await page.mouse.move(60, 840);
    await page.waitForTimeout(1300);
    await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await shot(page, 'kit-' + kid + '.jpg');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
  }
  await page.context().close();
  app.child.kill();
  }

  // 13) 新增一個工具的精靈（P8，440 px）：「我的」那一疊最下面的「＋ 新增到這裡」、四步（貼網址 → 名字 → 推薦的手勢 → 試一次）
  if (anyOf('wizard-entry.jpg', 'wizard-1.jpg', 'wizard-2.jpg', 'wizard-3.jpg', 'wizard-4.jpg')) {
  app = await startApp(8858, ['--camera', 'off']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(900);
  await page.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
  await page.click('.o-slot[data-id="my"] .o-orb');
  await page.waitForSelector('#o-stack-foot .wiz-addrow');
  await page.mouse.move(60, 820);
  await page.waitForTimeout(700);
  await shot(page, 'wizard-entry.jpg');
  await page.click('#o-stack-foot .wiz-addrow');
  await page.waitForSelector('.wiz-input');
  await page.waitForTimeout(400);
  await shot(page, 'wizard-1.jpg');
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.setData('text/plain', 'https://example.com/notes');
    document.querySelector('.wiz-input').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
  });
  await page.waitForSelector('.wiz[data-step="2"]');
  await page.fill('.wiz-name-input', 'example.com 筆記');
  await page.waitForTimeout(300);
  await shot(page, 'wizard-2.jpg');
  await page.click('.wiz-foot .btn-primary');
  await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
  await page.waitForTimeout(300);
  await shot(page, 'wizard-3.jpg');
  await page.click('.wiz-pick >> nth=0');
  await page.waitForSelector('.wiz[data-step="4"]');
  await page.click('.wiz .btn >> text=模擬一次');
  await page.waitForSelector('.wiz-result.is-ok');
  await page.waitForTimeout(300);
  await shot(page, 'wizard-4.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 13) 第一次啟動的導覽（四張卡裡的三張）、狀態那一疊的「最近」（每一列的 ✕）、剛剛發生什麼（不是我要的）、紀錄與隱私、
  //     說明與導覽（P11）：全新的設定資料夾、鏡頭關著
  if (anyOf('onboarding.jpg', 'onboarding-kits.jpg', 'onboarding-camera.jpg', 'recent-delete.jpg', 'event-log.jpg',
    'settings-privacy.jpg', 'settings-help.jpg')) {
  app = await startApp(8853, ['--camera', 'off'], { firstRun: true });
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.gd-ob-card');
  await page.waitForTimeout(600);
  await shot(page, 'onboarding.jpg');
  await page.click('.gd-ob-next');
  await page.waitForTimeout(300);
  await page.click('.gd-ob-next');
  await page.waitForSelector('.gd-ob-kits .kit-pick');
  await page.waitForTimeout(500);
  await shot(page, 'onboarding-kits.jpg');
  await page.click('.gd-ob-next');
  await page.waitForSelector('.gd-ob-card[data-step="3"]');
  await page.click('.gd-ob-cam-off');
  await page.waitForTimeout(600);
  await shot(page, 'onboarding-camera.jpg');
  await page.click('.gd-ob-skip');
  await page.waitForTimeout(400);
  for (const id of ['media.play_pause', 'media.next', 'sound.volume_up']) await post(page, '/api/actions/' + id);
  await post(page, '/api/actions/ui.lock');                       // 暫停手勢：比了也不執行（紀錄寫原因）
  await post(page, '/api/gestures/right.motion.swipe_up/simulate');
  await post(page, '/api/actions/ui.lock');
  await page.waitForTimeout(500);
  if (!await page.$('#o-panel-feed')) await page.click('#o-status-more');
  await page.waitForSelector('#o-panel-feed .gd-feed-x');
  await page.hover('#o-panel-feed .gd-feed-item:first-child .gd-feed-x');
  await page.waitForTimeout(300);
  await page.evaluate(() => { const r = document.querySelector('#o-rows'); r.scrollTop = r.scrollHeight; });
  await page.waitForTimeout(400);
  await shot(page, 'recent-delete.jpg');
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=剛剛發生什麼');
  await page.waitForSelector('.gd-log-item[data-result="suppressed"] .gd-log-fix');
  await page.click('.gd-log-item[data-result="suppressed"] .gd-log-fix');
  await page.waitForSelector('.gd-fix');
  await page.mouse.move(10, 10);
  await page.waitForTimeout(400);
  await shot(page, 'event-log.jpg');
  await page.click('#set-back');
  await page.waitForTimeout(300);
  await page.click('.set-link >> text=紀錄與隱私');
  await page.waitForSelector('.gd-modes');
  await page.waitForTimeout(400);
  await shot(page, 'settings-privacy.jpg');
  await page.click('#set-back');
  await page.waitForTimeout(300);
  await page.click('.set-link >> text=說明與導覽');
  await page.waitForSelector('.gd-symptoms');
  await page.waitForTimeout(400);
  await shot(page, 'settings-help.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 15) S-B：空中滑鼠的「更多」環（橫幅上的格子＝游標旁光圈上的同一份，往上選了中鍵）、實驗室的「更多」環／中鍵／縮放。
  //    事件跟 11) 一樣從 /api/events 直接送給頁面（server 真的會送的形狀：lab/air_mouse.py 的 ring／sticky）
  if (anyOf('air-ring.jpg', 'settings-air-more.jpg')) {
  app = await startApp(8861, ['--camera', 'off']);
  const SLOTS = { up: ['middle', '中鍵', '中鍵'], right: ['right', '右鍵', '右鍵'], down: ['cancel', '取消', '取消'],
    left: ['ctrl', '+Ctrl', '下一下加 Ctrl'], up_left: ['shift', '+Shift', '下一下加 Shift'], up_right: ['middle_drag', '中鍵拖', '下一下拖用中鍵'] };
  const ring = (selected, label) => ({ slots: Object.fromEntries(Object.entries(SLOTS).map(([k, [d, w, n]]) => [k, { do: d, word: w, name: n }])),
    selected, label });
  const sticky = { ctrl: '', shift: '', middle_drag: false, label: '' };
  const airState = { active: true, paused: false, status: 'active', hint: '', enabled: true, hotkey: 'ctrl + alt + m', dry_run: false,
    ring: null, sticky, zoom: 'idle' };
  const stream = async (page, events) => {
    await page.route('**/api/state', async (route) => {
      const r = await route.fetch();
      await route.fulfill({ response: r, json: Object.assign(await r.json(), { camera: { state: 'watching', message: '' }, camera_supported: true, air_mouse: airState }) });
    });
    let served = false;
    await page.route('**/api/events*', async (route) => {
      if (served) return route.abort();
      served = true;
      const token = new URL(route.request().url()).searchParams.get('token');
      const r = await route.fetch({ url: route.request().url().replace(/\/api\/events.*/, '/api/state'), headers: { 'X-GestureToy-Token': token } });
      const st = Object.assign(await r.json(), { camera: { state: 'watching', message: '' }, camera_supported: true, air_mouse: airState });
      const evs = [{ type: 'hello', state: st }, ...events];
      await route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' },
        body: 'retry: 600000\n\n' + evs.map((e) => 'data: ' + JSON.stringify(e) + '\n\n').join('') });
    });
  };
  const air = (o) => Object.assign({ type: 'air_mouse', active: true, paused: false, hint: '', ring: null, sticky, zoom: 'idle' }, o);
  if (wanted('air-ring.jpg')) {
    page = await open(browser, null, SIDEBAR);
    await stream(page, [air({ op: 'ring', phase: 'open', ring: ring(null, '移向一格，原地放開＝取消') }),
      air({ op: 'ring', phase: 'select', ring: ring('up', '放開＝中鍵') })]);
    await page.goto(app.url);
    await page.waitForSelector('#air-banner.is-ring .air-chip.is-on');
    await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await page.waitForTimeout(600);
    await shot(page, 'air-ring.jpg');
    await page.context().close();
  }
  if (wanted('settings-air-more.jpg')) {
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await post(page, '/api/settings/apply', await page.evaluate(() => fetch('/api/settings', { headers: { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token') } })
      .then((r) => r.json()).then((s) => ({ rev: s.rev, ops: [{ op: 'set_section', section: 'air_mouse', values: { enabled: true } }] }))));
    await page.waitForTimeout(500);
    await page.keyboard.press(',');
    await page.waitForSelector('.set-link');
    await page.click('.set-link >> text=實驗室');
    await page.waitForSelector('.lab-more');
    await page.evaluate(() => { const m = document.querySelector('.lab-more'); const b = document.querySelector('#set-body');
      b.scrollTo(0, m.getBoundingClientRect().top - b.getBoundingClientRect().top + b.scrollTop - 50); });
    await page.waitForTimeout(500);
    await shot(page, 'settings-air-more.jpg');
    await page.context().close();
  }
  app.child.kill();
  }

  // 14) 我的東西（P9，440 px）：精靈第 2 步的「複製一份到 GestureToy／只連過去」、設定 →「我的東西」一頁。
  //     假的選檔視窗（GESTURE_TOY_FAKE_PICK：只在 dry-run 有用）選虛構的檔（中文檔名、在暫存資料夾裡）
  if (anyOf('myfiles-wizard.jpg', 'myfiles-exec.jpg', 'myfiles-settings.jpg')) {
  const p9dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-p9-'));
  temps.push(p9dir);
  const docs = path.join(p9dir, 'Users', 'me', 'Documents');   // 虛構的使用者資料夾（畫面上看得到路徑）
  fs.mkdirSync(docs, { recursive: true });
  const pickFile = path.join(p9dir, 'pick.txt');
  const choose = (p) => fs.writeFileSync(pickFile, p + '\n', 'utf8');
  const report = path.join(docs, '期末報告.docx');
  fs.writeFileSync(report, Buffer.alloc(1258291, 65));
  choose(report);
  process.env.GESTURE_TOY_FAKE_PICK = pickFile;
  app = await startApp(8859, ['--camera', 'off']);
  delete process.env.GESTURE_TOY_FAKE_PICK;
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(900);
  if (await page.$('.modal .kit-chooser')) await page.click('.modal-actions >> text=開始用');
  await page.waitForTimeout(400);
  await post(page, '/api/camera', { on: false });
  await page.keyboard.press('Escape');
  const addOne = async (file, shotName, setup) => {
    choose(file);
    if (!await page.isVisible('#o-stack-foot .wiz-addrow')) await page.click('.o-slot[data-id="my"] .o-orb');
    await page.waitForSelector('#o-stack-foot .wiz-addrow');
    await page.click('#o-stack-foot .wiz-addrow');
    await page.waitForSelector('.wiz-kind');
    await page.click('.wiz-kind >> text=選檔案或資料夾');
    await page.waitForSelector('.wiz[data-step="2"] .mf-opt');
    if (setup) await setup();
    await page.mouse.move(10, 10);
    await page.waitForTimeout(400);
    if (shotName) await shot(page, shotName);
    await page.click('.wiz-foot .btn >> text=只要放進球，不要手勢');
    await page.waitForSelector('.wiz-undo');
    await page.click('.wiz-undo .wiz-x');
    await page.waitForTimeout(300);
  };
  await addOne(report, 'myfiles-wizard.jpg');
  const sheet = path.join(docs, '家計簿.xlsx');
  fs.writeFileSync(sheet, Buffer.alloc(48000, 66));
  await addOne(sheet);
  const exe = path.join(docs, '小工具.exe');
  fs.writeFileSync(exe, 'MZ');
  await addOne(exe, 'myfiles-exec.jpg', async () => { await page.click('.mf-opt[data-mode="copy"]'); await page.check('.mf-exec-ok input'); });
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=我的東西');
  await page.waitForSelector('.mf-item');
  await page.waitForTimeout(400);
  await shot(page, 'myfiles-settings.jpg');
  await page.context().close();
  app.child.kill();
  }

  // 14) 校正（440 px：哪隻手、量舒服的範圍、結果）與空中滑鼠教學（練習場的寬度）（P12）：模擬鏡頭
  if (anyOf('calibrate-hand.jpg', 'calibrate-region.jpg', 'calibrate-summary.jpg', 'tutorial-click.jpg', 'tutorial-drag.jpg')) {
  app = await startApp(8852, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(800);
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=校正與空中滑鼠教學');
  await page.click('.cal-open');
  await page.waitForSelector('.cal-card[data-step="hand"]');
  await page.waitForTimeout(500);
  await shot(page, 'calibrate-hand.jpg');
  await page.click('.cal-next');
  await page.click('.cal-go');
  await page.waitForSelector('#cal-result[data-ok]', { timeout: 20000 });
  await page.waitForTimeout(600);
  await shot(page, 'calibrate-region.jpg');
  for (let i = 0; i < 5; i++) { await page.click('.cal-next'); await page.waitForTimeout(150); }
  await page.waitForSelector('.cal-sum-item');
  await page.waitForTimeout(400);
  await shot(page, 'calibrate-summary.jpg');
  await page.keyboard.press('Escape');
  await page.context().close();
  page = await open(browser, app.url, PRACTICE, () => {   // 沒成的原因從頁面的 EventSource 注入（跟 tests/e2e 一樣）
    const Real = window.EventSource;
    window.EventSource = function (u, o) { const es = new Real(u, o); window.__es = es; return es; };
    window.EventSource.prototype = Real.prototype;
    Object.assign(window.EventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });
    window.__inject = (ev) => window.__es.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(ev) }));
  });
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(800);
  await page.keyboard.press(',');
  await page.waitForSelector('.set-link');
  await page.click('.set-link >> text=校正與空中滑鼠教學');
  await page.click('.cal-open-tut');
  await page.waitForSelector('.cal-card[data-step="move"]');
  for (const d of await page.$$('.cal-dotgt')) { const b = await d.boundingBox(); await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 3 }); }
  await page.waitForSelector('.cal-card[data-step="click"]');
  await page.click('.cal-btn >> nth=0');
  await page.evaluate(() => window.__inject({ type: 'air_mouse', op: 'click_cancelled', reason: 'unsure', active: true, paused: false, hint: '' }));
  await page.mouse.move(10, 10);
  await page.waitForTimeout(500);
  await shot(page, 'tutorial-click.jpg');
  for (const b of await page.$$('.cal-btn')) await b.click();
  await page.waitForSelector('.cal-card[data-step="double"]');
  await page.dblclick('.cal-folder');
  await page.waitForSelector('.cal-card[data-step="drag"]');
  const a = await (await page.$('.cal-chip')).boundingBox();
  const z = await (await page.$('.cal-drop')).boundingBox();
  await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
  await page.mouse.down();
  await page.mouse.move((a.x + z.x + z.width / 2) / 2 + 30, z.y + z.height / 2 - 10, { steps: 5 });
  await page.waitForTimeout(300);
  await shot(page, 'tutorial-drag.jpg');
  await page.mouse.up();
  await page.context().close();
  app.child.kill();
  }

  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
