// 重拍 docs/screenshots/ 的圖：起幾個 dry-run 的 GestureToy（其中一個用模擬鏡頭），用 Playwright 的 Chromium 截圖。
//
//   node tools/screenshots.cjs [python 執行檔]
//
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
const SIDEBAR = { width: 440, height: 860 };  // 側邊欄（1080p 螢幕扣掉工作列的高度再矮一點）
const WIDE = { width: 1280, height: 820 };
const PRACTICE = { width: 980, height: 720 };   // 原生視窗裡練習場會把視窗拉到這麼寬

const children = [];
const temps = [];
process.on('exit', () => {
  children.forEach((c) => { try { c.kill(); } catch (e) { /* 已經結束 */ } });
  temps.forEach((d) => fs.rmSync(d, { recursive: true, force: true }));
});

// 一個乾淨的家：設定、備份、圖示都在這裡；加一個假的瀏覽器帳號清單（虛構的名字）
function freshHome() {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-shots-'));
  temps.push(home);
  const local = path.join(home, 'local');
  for (const sub of [['Microsoft', 'Edge'], ['Google', 'Chrome']]) {
    const dir = path.join(local, ...sub, 'User Data');
    for (const p of ['Default', 'Profile 1']) fs.mkdirSync(path.join(dir, p), { recursive: true });
    fs.writeFileSync(path.join(dir, 'Local State'), JSON.stringify({ profile: {
      info_cache: { Default: { name: '個人' }, 'Profile 1': { name: '工作' } }, last_used: 'Default' } }));
  }
  return { home, local };
}

function startApp(port, extra) {
  const { home, local } = freshHome();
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
  // JPEG：背景的大片漸層用 PNG 存一張要好幾 MB，JPEG 85 只要一兩百 KB、字一樣清楚
  await page.screenshot({ path: path.join(OUT, name), type: 'jpeg', quality: 85 });
  console.log('saved', name);
}

async function open(browser, url, viewport) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2 });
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
  for (const f of fs.readdirSync(OUT)) if (f.endsWith('.jpg')) fs.unlinkSync(path.join(OUT, f));
  const browser = await chromium.launch();

  // 1) 側邊欄（鏡頭關著）：升起來的中途、收著、打開一顆、展開下一層、指令輸出
  let app = await startApp(8796, ['--camera', 'off']);
  let page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(330);
  await page.evaluate(() => document.getAnimations().forEach((a) => a.pause()));
  await shot(page, 'sidebar-rise.jpg');
  await page.evaluate(() => document.getAnimations().forEach((a) => a.play()));
  await page.waitForTimeout(1200);
  await page.keyboard.press('1');  // 先做兩件事，讓「最近」不是空的
  await page.waitForTimeout(300);
  await page.keyboard.press('2');
  await page.waitForTimeout(300);
  await page.keyboard.press('Escape');
  await page.keyboard.press('5');
  await page.mouse.move(120, 520);
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));  // 第一次啟動的提示
  await page.waitForTimeout(3200);
  await shot(page, 'sidebar.jpg');
  const sidebarPng = await page.screenshot({ type: 'png' });

  await page.keyboard.press('3');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await page.waitForTimeout(1100);
  await shot(page, 'sidebar-open.jpg');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.waitForTimeout(1200);
  await shot(page, 'sidebar-submenu.jpg');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#drawer.open');
  await page.waitForTimeout(800);
  await shot(page, 'sidebar-output.jpg');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  // 2) 從選單直接編輯：滑鼠停在「網路」裡的一列，右上角出現筆
  await page.keyboard.press('4');
  await page.waitForTimeout(800);
  await page.hover('.o-row[data-id="youtube-main"]');
  await page.waitForTimeout(500);
  await shot(page, 'sidebar-pen.jpg');

  // 3) 設定：網址（帳號、無痕）、圖示、球的清單、CLI 的編輯、匯入預覽
  await page.click('.o-row[data-id="youtube-main"]', { button: 'right' });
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
  await page.click('.set-item[data-id="tools"] .set-item-main');
  await page.waitForTimeout(400);
  await page.click('.set-item[data-id="dev"] .set-item-main');
  await page.waitForTimeout(400);
  await page.click('.set-item[data-id="repo-status"] .set-item-main');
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
  await wide.keyboard.press('2');
  await wide.waitForTimeout(1200);
  await shot(wide, 'sidebar-wide.jpg');

  const locked = await open(browser, app.url.replace(/\?token=.*/, ''), SIDEBAR);
  await locked.waitForTimeout(500);
  await shot(locked, 'no-token.jpg');

  // 4) 收成右邊的一條光（原生視窗；這裡用同一個網頁在那麼小的視窗裡畫），再拼成「螢幕右邊」的示意圖
  const strip = await open(browser, app.url, { width: 12, height: 168 });
  await strip.waitForSelector('.o-slot');
  await strip.evaluate(() => document.body.classList.add('is-strip'));
  await strip.waitForTimeout(300);
  const stripPng = await strip.screenshot({ type: 'png' });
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
  </style>
  <div class="scr"><div class="win"></div><img class="strip" src="${b64(stripPng)}"><div class="bar"></div>
    <div class="cap">收起來：右邊一小條光<small>永遠在最上層、不佔工作列；點它或滑鼠碰右邊停 0.25 秒</small></div></div>
  <div class="scr"><div class="win"></div><img class="side" src="${b64(sidebarPng)}"><div class="bar"></div>
    <div class="cap">展開：球從下面彈上來<small>滑鼠離開 0.8 秒後收回去；設定、練習場開著時不收</small></div></div>`);
  await demo.waitForTimeout(300);
  await shot(demo, 'edge-strip.jpg');
  for (const p of [page, wide, locked, strip, demo]) await p.context().close();  // 先關頁面，免得它們在 app 結束後一直重連
  app.child.kill();

  // 5) 一鍵安裝鏡頭套件：假裝這台沒有鏡頭套件（攔截 /api/state 與 SSE），拍「要不要裝」與「安裝中」（假的進度）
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

  // 6) 模擬鏡頭（合成的手）：狀態球「已武裝」、手勢盒（指標＋捏）、練習場（兩隻手）
  app = await startApp(8797, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(1200);
  await page.click('#o-status');
  // 「已武裝」只有 0.6～1.4 秒，而這麼多模糊的玻璃，截一張就要半秒以上：
  // 先截，截完再確認還是「已武裝」（中間不可能跳走又跳回來），不是的話等下一輪
  const armed = '#o-cam[data-state="armed"].has-hand';
  for (let tries = 0; ; tries++) {
    await page.waitForSelector(armed, { timeout: 40000 });
    const buf = await page.screenshot({ type: 'jpeg', quality: 85 });
    if (await page.$(armed)) { fs.writeFileSync(path.join(OUT, 'sidebar-camera.jpg'), buf); console.log('saved sidebar-camera.jpg'); break; }
    if (tries > 8) throw new Error('沒拍到「已武裝」');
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

  // 7) 舊的方塊格還在：[app] layout = "grid"、window = "app"
  const example = fs.readFileSync(path.join(ROOT, 'config', 'actions.example.toml'), 'utf8');
  const gridDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-grid-'));
  temps.push(gridDir);
  const gridToml = path.join(gridDir, 'actions.toml');
  fs.writeFileSync(gridToml, example.replace(/^window = .*$/m, 'window = "app"').replace(/^layout = .*$/m, 'layout = "grid"'), 'utf8');
  app = await startApp(8798, ['--camera', 'off', '--config', gridToml]);
  page = await open(browser, app.url, WIDE);
  await page.waitForSelector('.tile');
  await page.waitForTimeout(1000);
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(600);
  await shot(page, 'grid.jpg');
  await page.context().close();
  app.child.kill();

  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
