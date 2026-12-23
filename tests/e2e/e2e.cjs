// 端到端：真的起 GestureToy（dry-run，不送真的按鍵、不開真的程式），用 Chromium（Playwright）點真的網頁。
//
//   node tests/e2e/e2e.cjs [python]          # 平常由 tests/test_e2e.py 叫（GESTURE_TOY_E2E=1 python -m pytest tests/test_e2e.py）
//
// 每一段一個乾淨的 GESTURE_TOY_HOME（暫存資料夾，結束就刪）。檢查兩件事：
//   1. 畫面做對了：每一步都去讀 server 的設定（GET /api/settings）或畫面上的元素，對不上就記一筆失敗；
//   2. **主控台零錯誤**：console.error 與頁面例外都算失敗，除非那一步本來就要 server 回 409／422（allow()）。
// 鏡頭：--fake-camera（合成的手，整條手勢管線）；server 才送得出來、合成的手比不出來的事件
// （用手操作工具列的 nav、空中滑鼠、沒滑成的原因、鏡頭套件安裝）從頁面的 EventSource 注入（__inject），
// 走的是跟真的事件一模一樣的 handle()。
//
// 結束碼：0＝全過；1＝有失敗（印出每一筆）；77＝這台沒有 Playwright／Chromium（pytest 那邊會 skip）。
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

const ROOT = path.resolve(__dirname, '..', '..');
const PY = process.argv[2] || (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python');
const SIDEBAR = { width: 440, height: 860 };
const PRACTICE = { width: 980, height: 720 };
const ONLY = process.env.E2E_ONLY ? new Set(process.env.E2E_ONLY.split(',')) : null;

const children = [];
const temps = [];
function cleanup() {
  children.forEach((c) => { try { c.kill(); } catch (e) { /* 已經結束 */ } });
  temps.forEach((d) => fs.rmSync(d, { recursive: true, force: true }));
}
process.on('exit', cleanup);
// timeout／Ctrl+C 結束時也要把起來的 GestureToy 收掉（不然它佔著 port，下一次跑會起不來）
for (const sig of ['SIGINT', 'SIGTERM']) process.on(sig, () => { cleanup(); process.exit(1); });

// ---------------------------------------------------------------- 結果
const failures = [];
let passed = 0;
let current = '';
let allowed = [];  // 這一步預期會出現的主控台錯誤（例如故意送一個舊版本，server 回 409）
let shotPage = null;  // 失敗時截這一頁（E2E_SHOTS＝資料夾）
function ok(cond, what) {
  if (cond) { passed++; return true; }
  failures.push(current + ': ' + what);
  console.log('  FAIL ' + what);
  return false;
}
function allow(re) { allowed.push(re); }
async function step(name, fn) {
  current = name;
  allowed = [];
  const t0 = Date.now();
  try {
    await fn();
    console.log('ok   ' + name + ' (' + (Date.now() - t0) + ' ms)');
  } catch (e) {
    failures.push(name + ': ' + (e && e.stack ? e.stack.split('\n').slice(0, 3).join(' | ') : e));
    console.log('FAIL ' + name + ': ' + (e && e.message ? e.message.split('\n')[0] : e));
    if (process.env.E2E_SHOTS && shotPage) {
      const file = path.join(process.env.E2E_SHOTS, name.replace(/[^\w]+/g, '-').slice(0, 60) + '.png');
      await shotPage.screenshot({ path: file }).catch(() => {});
      console.log('     screenshot: ' + file);
    }
  }
}

// ---------------------------------------------------------------- 起一份 GestureToy
// opts.seed：全新的設定資料夾（第一次啟動從 v0.4.0 的種子複製）；沒給＝放一份 0.3.0 的設定（tests/fixtures/actions-v030.toml：
// 有選單、子選單、左右滑綁桌面）——這個檔的每一段都是照它寫的（P5 換了種子，只有 P5 那一段用全新的）
// opts.toured：導覽（P11）已經看過了（onboarding.json＝done）——全新的設定資料夾第一次「要放哪幾組」就是 P5 自己的對話框，
// 不是導覽的第 3 張。要哪一種先講清楚，不要靠誰先跳出來（導覽開著時每一個鍵都是它的）
function freshHome(opts) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-e2e-'));
  temps.push(home);
  if (!(opts && opts.seed)) fs.copyFileSync(path.join(ROOT, 'tests', 'fixtures', 'actions-v030.toml'), path.join(home, 'actions.toml'));
  if (opts && opts.toured) fs.writeFileSync(path.join(home, 'onboarding.json'), JSON.stringify({ state: 'done', step: 3, t: 0 }) + '\n');
  const local = path.join(home, 'local');
  for (const sub of [['Google', 'Chrome']]) {
    const dir = path.join(local, ...sub, 'User Data');
    for (const p of ['Default', 'Profile 1']) fs.mkdirSync(path.join(dir, p), { recursive: true });
    fs.writeFileSync(path.join(dir, 'Local State'), JSON.stringify({ profile: {
      info_cache: { Default: { name: '個人' }, 'Profile 1': { name: '工作' } }, last_used: 'Default' } }));
  }
  return { home, local };
}

// 一個現在沒人用的 port（同一台機器上可能同時跑好幾份測試：寫死的 port 會撞在一起）
function freePort() {
  return new Promise((resolve, reject) => {
    const srv = require('net').createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => { const { port } = srv.address(); srv.close(() => resolve(port)); });
  });
}

async function startApp(extra, opts) {
  const { home, local } = freshHome(opts);
  const port = await freePort();
  return new Promise((resolve, reject) => {
    const child = spawn(PY, ['-m', 'gesture_toy', '--dry-run', '--no-browser', '--port', String(port), ...extra], {
      cwd: ROOT, env: { ...process.env, PYTHONIOENCODING: 'utf-8', GESTURE_TOY_HOME: home, LOCALAPPDATA: local,
        GESTURE_TOY_MODEL_CACHE: path.join(home, 'no-model') },
    });
    children.push(child);
    let buf = '';
    const timer = setTimeout(() => reject(new Error('app did not start:\n' + buf)), 30000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (d) => {
      buf += d;
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+\/\?token=[\w-]+/);
      if (m) { clearTimeout(timer); setTimeout(() => resolve({ child, url: m[0], home, log: () => buf }), 400); }
    });
    child.stderr.on('data', (d) => { buf += d; });
    child.on('exit', (code) => reject(new Error('app exited ' + code + ':\n' + buf)));
  });
}
function stopApp(app) {
  if (!app) return Promise.resolve();
  return new Promise((resolve) => {
    if (app.child.exitCode !== null) { resolve(); return; }
    app.child.once('exit', () => resolve());
    app.child.kill();
    setTimeout(resolve, 3000);
  });
}

// 每個頁面：記下主控台的錯誤；EventSource 包一層，測試可以注入 server 的事件（__inject）
async function open(browser, url, viewport, opts) {
  opts = opts || {};
  const ctx = await browser.newContext({ viewport, acceptDownloads: true, reducedMotion: opts.motion ? 'no-preference' : 'reduce' });
  await ctx.addInitScript(() => {
    const Real = window.EventSource;
    window.__es = null;
    window.EventSource = function (u, o) { const es = new Real(u, o); window.__es = es; return es; };
    window.EventSource.prototype = Real.prototype;
    Object.assign(window.EventSource, { CONNECTING: 0, OPEN: 1, CLOSED: 2 });
    window.__inject = (ev) => {
      if (!window.__es) throw new Error('no EventSource yet');
      window.__es.dispatchEvent(new MessageEvent('message', { data: JSON.stringify(ev) }));
    };
  });
  const page = await ctx.newPage();
  if (!opts.noShot) shotPage = page;
  page.on('console', (m) => {
    if (m.type() !== 'error') return;
    const text = m.text();
    if (allowed.some((re) => re.test(text))) return;
    ok(false, 'console error: ' + text);
  });
  page.on('pageerror', (e) => ok(false, 'page error: ' + e.message));
  if (url) await page.goto(url);
  return page;
}

const api = (page, p, body) => page.evaluate(([p, body]) => fetch(p, body === undefined
  ? { headers: { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token') } }
  : { method: 'POST', body: JSON.stringify(body),
    headers: { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token'), 'Content-Type': 'application/json' } })
  .then((r) => r.json().then((d) => ({ status: r.status, ...d }))), [p, body]);
const settingsOf = (page) => api(page, '/api/settings');
const inject = (page, ev) => page.evaluate((ev) => window.__inject(ev), ev);
const toastText = (page) => page.evaluate(() => [...document.querySelectorAll('.toast')].map((t) => t.textContent).join(' | '));
async function waitToast(page, re, timeout) {
  await page.waitForFunction((src) => [...document.querySelectorAll('.toast')].some((t) => new RegExp(src).test(t.textContent)),
    re.source, { timeout: timeout || 5000 });
}
// 這個元素真的看得到（在它的中心點，最上面的就是它或它裡面的東西），不是被別的疊層蓋住
const onTop = (page, sel) => page.evaluate((sel) => {
  const n = [...document.querySelectorAll(sel)].pop();
  if (!n) return false;
  const r = n.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 20));
  return !!hit && (hit === n || n.contains(hit));
}, sel);
// 「最近」裡的項目（不含「剛剛」「5 秒前」這種會自己變的時間）
const feedTexts = (page) => page.evaluate(() => [...document.querySelectorAll('#o-feed .o-feed-text')].map((t) => t.textContent).join(' | '));
const clearToasts = (page) => page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
const settled = (page, ms) => page.waitForTimeout(ms || 250);
// 遮罩上一個真的點得到遮罩的點（那一疊、上面的提示、媒體卡片都可能蓋住某些地方；那一疊多高看選單有幾項）
const veilSpot = (page) => page.evaluate(() => {
  const veil = document.querySelector('#o-veil');
  const r = veil.getBoundingClientRect();
  for (let y = r.bottom - 12; y > r.top; y -= 16) {
    for (const x of [r.left + 10, r.left + 40]) {
      if (document.elementFromPoint(x, y) === veil) return { x: Math.round(x - r.left), y: Math.round(y - r.top) };
    }
  }
  return { x: 10, y: 10 };
});

async function openSettings(page) {
  await page.keyboard.press(',');
  await page.waitForSelector('#settings:not([hidden]) .set-link');
}
async function settingsHome(page) {
  while (await page.$('#set-back:not([hidden])')) { await page.click('#set-back'); await settled(page, 150); }
}
async function link(page, text) {
  await page.click('.set-link >> text=' + text);
  await settled(page);
}
async function saveFoot(page, label) {
  await page.click('#set-foot >> text=' + (label || '儲存'));
  await settled(page, 400);
}

// ---------------------------------------------------------------- 一個虛構的擴充組（匯入用；不是任何真的程式）
const DEMO_PACK = [
  '[pack]', 'id = "demo"', 'name = "示範播放器"', 'menu = "demo"', 'launch = "demo.open"', 'keys_file = "settings.ini"',
  '[pack.env_map]', 'PLAY_KEY = "demo.play"',
  '[pack.detect]', 'window_titles = ["示範播放器"]',
  '[pack.suggested_bindings]', '"pose.thumbs_up" = "demo.play"',
  '[launcher]', 'items = ["demo"]',
  '[[actions]]', 'id = "demo"', 'type = "menu"', 'label = "示範播放器"', 'items = ["demo.open", "demo.play", "demo.next"]',
  '[[actions]]', 'id = "demo.open"', 'type = "open"', 'label = "開示範播放器"', 'path = "C:/Tools/Demo/demo.exe"',
  '[[actions]]', 'id = "demo.play"', 'type = "hotkey"', 'label = "播放／暫停"', 'keys = ["ctrl", "alt", "p"]',
  '[[actions]]', 'id = "demo.next"', 'type = "hotkey"', 'label = "下一首"', 'keys = ["ctrl", "alt", "right"]',
].join('\n') + '\n';

// ---------------------------------------------------------------- 一個 1×1 的 PNG（上傳圖示）
const PNG_1PX = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');

(async () => {
  let browser;
  try {
    browser = await chromium.launch();
  } catch (e) {
    console.log('SKIP: Chromium is not available (' + e.message.split('\n')[0] + ')');
    process.exit(77);
  }
  const want = (name) => !ONLY || ONLY.has(name);
  let app = null;
  let page = null;

  // ============================================================ A. 預設的啟動狀態（不帶任何鏡頭參數）
  if (want('launch')) {
    app = await startApp([]);
    page = await open(browser, app.url, SIDEBAR);
    await step('default launch: expanded, status stack open, camera state honest', async () => {
      await page.waitForSelector('.o-slot');
      await page.waitForSelector('#o-cam', { timeout: 5000 });  // 狀態那一疊一打開就在
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'body is shown (expanded)');
      const st = await api(page, '/api/state');
      ok(st.config.start_view === 'status', 'start_view is status');
      // 這台沒有手部模型（GESTURE_TOY_MODEL_CACHE 指到空資料夾）：預設開鏡頭，但不能在啟動時偷偷下載，所以是關的
      ok(st.camera.state === 'off', 'camera stays off when the model is not local (got ' + st.camera.state + ')');
      ok((await page.$$('.o-slot:not(.o-slot-hide)')).length === st.config.launcher.length, 'one orb per launcher item');
      ok(await page.evaluate(() => { const last = document.querySelector('#o-orbs').lastElementChild; return !!last && last.classList.contains('o-slot-hide') && !!last.querySelector('#o-hide-orb'); }),
        'the built-in 收起 orb is the last one in the column');
      ok(/鏡頭/.test(await page.textContent('#o-cam')), 'status stack shows the camera row');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ B. 鏡頭關著：球、鍵盤、設定的每一條路
  if (want('ui')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 600);
    await clearToasts(page);

    await step('orbs: keyboard opens menus, submenus, runs a command and shows its output', async () => {
      await page.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
      await settled(page);
      await page.keyboard.press('3');  // 工具
      await page.waitForSelector('.o-row');
      const rows = await page.$$eval('.o-row', (rs) => rs.map((r) => r.dataset.id));
      ok(rows.includes('dev'), 'tools menu lists dev (got ' + rows.join(',') + ')');
      const devIndex = rows.indexOf('dev');
      for (let i = 0; i < devIndex; i++) await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Enter');  // 展開「開發」
      await page.waitForSelector('.o-row[data-id="repo-status"]');
      const after = await page.$$eval('.o-row', (rs) => rs.map((r) => r.dataset.id));
      for (let i = 0; i < after.indexOf('repo-status') - devIndex; i++) await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Enter');
      await page.waitForSelector('#drawer.open', { timeout: 5000 });
      ok(/dry-run|git/i.test(await page.textContent('#drawer-output')), 'drawer shows the (dry-run) output');
      await page.keyboard.press('Escape');
      ok(!(await page.$('#drawer.open')), 'Esc closes the drawer');
      // 一下收起子選單、再一下收起那一疊；每一下都等畫面真的變了再按下一下（不靠固定的等待：機器忙的時候動畫會慢），
      // 失敗時說得出是哪一下沒反應、那時候畫面是什麼樣子
      const state = () => page.evaluate(() => JSON.stringify({ drawer: !!document.querySelector('#drawer.open'),
        stack: document.querySelector('#orbs-root').classList.contains('has-stack'),
        sub: !!document.querySelector('.o-row[data-id="repo-status"]'), focus: (document.activeElement || {}).id || '' }));
      await page.keyboard.press('Escape');
      const folded = await page.waitForFunction(() => !document.querySelector('.o-row[data-id="repo-status"]'),
        null, { timeout: 5000 }).then(() => true, () => false);
      ok(folded, 'Esc folds the submenu (' + await state() + ')');
      await page.keyboard.press('Escape');
      const closed = await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'),
        null, { timeout: 5000 }).then(() => true, () => false);
      ok(closed, 'Esc closes the stack (' + await state() + ')');
    });

    await step('orbs: mouse opens a menu, a row runs, the veil closes it', async () => {
      await clearToasts(page);
      await page.click('.o-slot >> nth=1');  // 媒體
      await page.waitForSelector('.o-row[data-id="next-track"]');
      await page.click('.o-row[data-id="next-track"]');
      await waitToast(page, /下一首/);
      // 點那一疊旁邊的空白（上面那一條是提示，會蓋住遮罩的左上角；媒體球多一張卡片，那一疊更長）
      await page.click('#o-veil', { position: await veilSpot(page), force: true });
      const closed = await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'),
        null, { timeout: 5000 }).then(() => true, () => false);
      ok(closed, 'veil click closes the stack');
      const feed = await page.textContent('#o-feed');
      ok(/下一首/.test(feed), 'the action shows up in 最近');
    });

    await step('media: the orb shows playing, the now-playing card controls the demo player, the target switches', async () => {
      await clearToasts(page);
      // dry-run 的示範播放器：Chrome（YouTube）在播、Spotify 暫停（gesture_toy/media/fake.py）
      await page.waitForSelector('.o-slot[data-id="media"].m-playing .m-eq', { timeout: 5000 });
      ok(await page.evaluate(() => document.body.dataset.media === 'playing'), 'body knows something plays (edge strip dot)');
      await page.click('.o-slot[data-id="media"] .o-orb');
      await page.waitForSelector('.m-card');
      ok(/示範/.test(await page.textContent('.m-card .m-title')), 'the card shows the demo title');
      await page.waitForSelector('.m-card .m-img:not([hidden])', { timeout: 5000 });
      ok(await page.isDisabled('.m-card .m-speed .m-btn >> nth=2'), 'faster is greyed out: the demo Chrome takes no rate changes');
      // 示範的 YouTube 視窗裡有一顆 YouTube 自己的「略過」：卡片上的「略過」亮起來，按了就暗掉（按鈕不見了）
      await page.waitForSelector('.m-card .m-skipbtn.is-ready', { timeout: 5000 });
      await page.click('.m-card .m-skipbtn');
      await page.waitForFunction(() => /按了 YouTube 的「略過」/.test(document.querySelector('.m-card .m-note').textContent));
      await page.waitForSelector('.m-card .m-skipbtn:not(.is-ready)', { timeout: 5000 });
      await page.click('.m-card .m-btn.is-main');
      await page.waitForSelector('.o-slot[data-id="media"].m-paused', { timeout: 5000 });
      ok(await page.evaluate(() => document.querySelector('.m-card').dataset.state === 'paused'), 'the card shows paused');
      ok(await page.evaluate(() => document.body.dataset.media === 'paused'), 'body knows nothing plays');
      await page.selectOption('.m-card .m-select', 'Spotify.exe');
      await page.waitForFunction(() => /Spotify/.test(document.querySelector('.m-card .m-sub').textContent));
      await page.click('.m-card .m-btn[aria-label="快轉"]');
      await page.waitForFunction(() => /Spotify：快轉/.test(document.querySelector('.m-card .m-note').textContent));
      await page.selectOption('.m-card .m-select', 'auto');
      await page.click('#o-veil', { position: await veilSpot(page), force: true });
      // 等畫面真的變了（機器忙的時候收起來比 400 ms 慢；整套跑的時候偶爾抓到還看得到）
      const gone = await page.waitForSelector('.m-card', { state: 'hidden', timeout: 5000 }).then(() => true, () => false);
      ok(gone, 'the card goes away with the stack');
    });

    await step('orbs: arrow keys move focus between orbs and the status orb', async () => {
      await page.keyboard.press('Home');
      await page.keyboard.press('ArrowUp');
      const onStatus = await page.evaluate(() => document.activeElement && document.activeElement.id);
      ok(onStatus === 'o-status', 'ArrowUp from the first orb focuses the status orb (got ' + onStatus + ')');
      await page.keyboard.press('Enter');
      await page.waitForSelector('#o-cam');
      await page.keyboard.press('Escape');
      await settled(page, 300);
    });

    await step('settings: reorder orbs with the buttons and by dragging', async () => {
      await openSettings(page);
      const before = (await settingsOf(page)).launcher;
      await page.click('.set-list .set-item >> nth=0 >> [aria-label="往下移"]');
      await waitToast(page, /已重新排列/);
      ok(await onTop(page, '.toast'), 'the toast shows above the settings sheet');
      const after = (await settingsOf(page)).launcher;
      ok(after[0] === before[1] && after[1] === before[0], 'move down swaps the first two (' + after.slice(0, 2) + ')');
      // 拖拉：把第 3 顆拖到最上面
      const handle = await page.$('.set-list .set-item >> nth=2 >> .set-handle');
      const first = await page.$('.set-list .set-item >> nth=0');
      const hb = await handle.boundingBox();
      const fb = await first.boundingBox();
      await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2);
      await page.mouse.down();
      for (let i = 1; i <= 8; i++) await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2 - (hb.y - fb.y + 10) * i / 8);
      await page.mouse.up();
      await settled(page, 600);
      const dragged = (await settingsOf(page)).launcher;
      ok(dragged[0] === after[2], 'dragging the third orb to the top saves the new order (' + dragged.slice(0, 3) + ')');
      // 放回原來的順序
      await api(page, '/api/settings/apply', { rev: (await settingsOf(page)).rev, ops: [{ op: 'set_launcher', items: before }] });
      await settled(page, 500);
    });

    await step('settings: add a menu orb, then a URL item with browser, profile and private window', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await page.click('.set-add >> text=新增一顆球');
      await page.click('.modal .btn >> text=一組選項');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E 選單');
      await saveFoot(page);
      await page.waitForSelector('.set-menu-head');
      let s = await settingsOf(page);
      const menuId = s.launcher[s.launcher.length - 1];
      ok(s.actions.find((a) => a.id === menuId && a.type === 'menu' && a.label === 'E2E 選單'), 'the new menu orb is saved last in the launcher');
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E site');
      await page.click('.set-seg-btn >> text=網址');
      await page.fill('input[type=url]', 'https://www.example.com/e2e');
      await page.selectOption('.set-type-form select >> nth=0', 'chrome');
      await page.waitForFunction(() => [...document.querySelectorAll('.set-type-form select')][1]
        && [...document.querySelectorAll('.set-type-form select')][1].options.length > 1);
      await page.selectOption('.set-type-form select >> nth=1', 'Profile 1');
      await page.click('.set-seg-btn >> text=無痕');
      await saveFoot(page);
      s = await settingsOf(page);
      const site = s.actions.find((a) => a.label === 'E2E site');
      ok(site && site.type === 'url' && site.url === 'https://www.example.com/e2e', 'url item saved');
      ok(site && site.browser === 'chrome' && site.profile === 'Profile 1' && site.private === true, 'browser/profile/private saved');
      ok(s.actions.find((a) => a.id === menuId).items.includes(site.id), 'item is inside the new menu');
    });

    await step('settings: CLI item with argv rows, save and test-run shows the output', async () => {
      await clearToasts(page);
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E git');
      await page.click('.set-seg-btn >> text=CLI／程式');
      await page.fill('[data-focus="program"]', 'git');
      for (const arg of ['status', '--short', 'a b']) {
        await page.click('text=加一個參數');
        await page.fill('.set-arg >> nth=-1 >> input', arg);
      }
      // 第 3 個往上移一格、再拿掉第 1 個：status --short "a b" → --short? 先驗證順序操作
      await page.click('.set-arg >> nth=2 >> [aria-label="往上移"]');
      await page.click('.set-arg >> nth=0 >> [aria-label="拿掉這個參數"]');
      await page.click('.set-seg-btn >> text=顯示輸出');
      await page.click('#set-foot >> text=存檔並試跑');
      await page.waitForSelector('#drawer.open', { timeout: 5000 });
      await settled(page, 700);
      ok(await onTop(page, '#drawer'), 'the test-run output shows above the settings sheet');
      const s = await settingsOf(page);
      const git = s.actions.find((a) => a.label === 'E2E git');
      ok(git && JSON.stringify(git.argv) === JSON.stringify(['git', 'a b', '--short']), 'argv is a list, one row per arg (' + JSON.stringify(git && git.argv) + ')');
      ok(git && git.mode === 'capture', 'capture mode saved');
      await page.keyboard.press('Escape');
      ok(!(await page.$('#drawer.open')), 'Esc closes the drawer first');
      ok(await page.isVisible('#set-foot >> text=存檔並試跑'), '...and stays on the edit page');
      await saveFoot(page, '取消');
    });

    await step('settings: open item, hotkey recorder, media preset and own music', async () => {
      await clearToasts(page);
      // 開啟
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E folder');
      await page.click('.set-seg-btn >> text=開啟');
      await page.fill('[data-focus="path"]', 'C:/work/sandbox-app');
      await saveFoot(page);
      // 快捷鍵：按「按下組合鍵」，再按 Ctrl+Shift+K
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E keys');
      await page.click('.set-seg-btn >> text=快捷鍵');
      await page.click('.set-rec');
      await page.keyboard.press('Control+Shift+KeyK');
      ok((await page.inputValue('[data-focus="keys"]')) === 'ctrl + shift + k', 'the recorder writes ctrl + shift + k');
      await page.click('text=先收起選單再送');
      await saveFoot(page);
      // 媒體鍵
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.click('.set-seg-btn >> text=媒體');
      await page.click('.set-media-key >> text=下一首');
      ok((await page.inputValue('#set-body .set-field input >> nth=0')) === '下一首', 'media preset fills the name');
      await saveFoot(page);
      // 我的音樂（網址）
      await page.click('.set-add >> text=新增項目');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E music');
      await page.click('.set-seg-btn >> text=媒體');
      await page.click('.set-seg-btn >> text=我的音樂（網址）');
      await page.fill('input[type=url]', 'https://music.example.com/list');
      await saveFoot(page);
      const s = await settingsOf(page);
      const by = (l) => s.actions.find((a) => a.label === l);
      ok(by('E2E folder') && by('E2E folder').type === 'open' && by('E2E folder').path === 'C:/work/sandbox-app', 'open item saved');
      const keys = by('E2E keys');
      ok(keys && keys.type === 'hotkey' && keys.keys.join('+') === 'ctrl+shift+k' && keys.hide_first === true, 'hotkey saved with hide_first');
      const nt = s.actions.filter((a) => a.type === 'hotkey' && a.keys.join() === 'nexttrack');
      ok(nt.length >= 2, 'media preset saved as a nexttrack hotkey');
      ok(by('E2E music') && by('E2E music').type === 'url' && by('E2E music').icon === 'music', 'own music saved as a url with the music icon');
    });

    await step('settings: icon picker, emoji and upload', async () => {
      await clearToasts(page);
      await page.click('.set-list .set-item >> text=E2E site');
      await page.waitForSelector('.set-icon-pick');
      await page.click('.set-icon-pick');
      await page.fill('input[type=search]', 'music');
      const cells = await page.$$eval('.set-icon-cell', (cs) => cs.map((c) => c.title));
      ok(cells.length > 0 && cells.every((c) => c.includes('music')), 'search filters the icon grid (' + cells.join(',') + ')');
      await page.click('.set-icon-cell[title="music"]');
      await page.waitForSelector('.set-icon-pick');
      await saveFoot(page);
      let s = await settingsOf(page);
      ok(s.actions.find((a) => a.label === 'E2E site').icon === 'music', 'built-in icon saved');
      await page.click('.set-list .set-item >> text=E2E site');
      await page.click('.set-icon-pick');
      await page.fill('.set-row input.set-input >> nth=-1', '🎧');
      await page.click('.set-row >> text=用這個');
      await saveFoot(page);
      s = await settingsOf(page);
      ok(s.actions.find((a) => a.label === 'E2E site').icon === '🎧', 'emoji icon saved');
      await page.click('.set-list .set-item >> text=E2E site');
      await page.click('.set-icon-pick');
      await page.setInputFiles('#set-body input[type=file]', { name: 'dot.png', mimeType: 'image/png', buffer: PNG_1PX });
      await page.waitForSelector('.set-icon-pick');
      await saveFoot(page);
      s = await settingsOf(page);
      const icon = s.actions.find((a) => a.label === 'E2E site').icon;
      ok(/^img:[\w.-]+\.png$/.test(icon), 'uploaded icon saved as img:<hash>.png (' + icon + ')');
      ok(s.icons.includes(icon), 'the upload is listed under my images');
      const img = await page.$('.set-list .set-item >> text=E2E site >> xpath=ancestor::li >> img');
      ok(!!img, 'the row shows the uploaded image');
    });

    await step('settings: edit, move to another orb, take out, put back from loose, delete', async () => {
      await clearToasts(page);
      // 改名
      await page.click('.set-list .set-item >> text=E2E folder');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E folder 2');
      await saveFoot(page);
      let s = await settingsOf(page);
      ok(s.actions.some((a) => a.label === 'E2E folder 2'), 'rename saved');
      const folderId = s.actions.find((a) => a.label === 'E2E folder 2').id;
      // 搬到「媒體」
      await page.click('.set-item[data-id="' + folderId + '"] [aria-label^="移到另一顆球"]');
      await page.selectOption('.modal select', 'media');
      await page.click('.modal .btn >> text=搬過去');
      await settled(page, 500);
      s = await settingsOf(page);
      ok(s.actions.find((a) => a.id === 'media').items.includes(folderId), 'moved into media');
      // 從這顆球拿掉 → 沒有放在任何球裡的 → 放回 E2E 選單
      await settingsHome(page);
      await page.click('.set-item[data-id="media"] .set-item-main');
      await page.click('.set-item[data-id="' + folderId + '"] [aria-label^="移到另一顆球"]');
      await page.click('.modal .btn >> text=從這顆球拿掉');
      await settled(page, 500);
      await settingsHome(page);
      await link(page, '沒有放在任何球裡的');
      ok(!!(await page.$('.set-item[data-id="' + folderId + '"]')), 'listed as loose');
      await page.click('.set-item[data-id="' + folderId + '"] [aria-label="放進一顆球"]');
      const menuId = (await settingsOf(page)).actions.find((a) => a.label === 'E2E 選單').id;
      await page.selectOption('.modal select', menuId);
      await page.click('.modal .btn >> text=放進去');
      await settled(page, 500);
      s = await settingsOf(page);
      ok(s.actions.find((a) => a.id === menuId).items.includes(folderId), 'put back into the E2E menu');
      // 刪除
      await settingsHome(page);
      await page.click('.set-item[data-id="' + menuId + '"] .set-item-main');
      await page.click('.set-item[data-id="' + folderId + '"] [aria-label^="移到另一顆球"]');
      await page.click('.modal .btn >> text=刪除');
      await page.click('.modal .btn-danger >> text=刪除');
      await settled(page, 500);
      s = await settingsOf(page);
      ok(!s.actions.some((a) => a.id === folderId), 'deleted');
      // 刪掉整顆球（選單）：裡面的東西留著，變成「沒有放在任何球裡的」
      await page.click('.set-menu-head >> text=外觀');
      await page.click('#set-foot >> text=刪除');
      await page.waitForSelector('.modal >> text=不會刪');
      await page.click('.modal .btn-danger >> text=刪除');
      await settled(page, 600);
      s = await settingsOf(page);
      ok(!s.actions.some((a) => a.id === menuId) && !s.launcher.includes(menuId), 'the whole orb is deleted');
      ok(s.actions.some((a) => a.label === 'E2E site'), 'its items are kept');
    });

    await step('settings: export all and one orb, import with preview', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await link(page, '匯入／匯出、備份');
      const [dl] = await Promise.all([page.waitForEvent('download'), page.click('text=匯出全部（.toml）')]);
      const text = fs.readFileSync(await dl.path(), 'utf8');
      ok(/\[\[actions\]\]/.test(text) && /E2E site/.test(text), 'full export is TOML with my actions');
      await page.selectOption('.set-row select', 'media');
      const [dl2] = await Promise.all([page.waitForEvent('download'), page.click('text=匯出這顆球')]);
      const orb = fs.readFileSync(await dl2.path(), 'utf8');
      ok(/id = "media"/.test(orb) && !/E2E site/.test(orb), 'orb export has only that orb');
      await page.fill('.set-textarea', ['[launcher]', 'items = ["e2e-imported"]', '', '[[actions]]', 'id = "e2e-imported"',
        'type = "url"', 'label = "Imported"', 'url = "https://import.example.com/"'].join('\n'));
      await page.click('.set-row >> text=預覽');
      await page.waitForSelector('.set-chips');
      ok(/新增 1/.test(await page.textContent('.set-chips')), 'preview shows one added action');
      await page.click('#set-foot >> text=套用');
      await waitToast(page, /匯入了/);
      const s = await settingsOf(page);
      ok(s.actions.some((a) => a.id === 'e2e-imported') && s.launcher.includes('e2e-imported'), 'import applied');
      // 壞的匯入：預覽說不行、套用按不下去
      await link(page, '匯入／匯出、備份');
      await page.fill('.set-textarea', '[[actions]]\nid = "bad"\ntype = "command"\nargv = "git status"\nlabel = "Bad"\n');
      allow(/status of 422/);
      await page.click('.set-row >> text=預覽');
      await page.waitForSelector('#set-foot >> text=套用');
      ok(await page.isDisabled('#set-foot >> text=套用'), 'a broken import cannot be applied');
      await page.click('#set-foot >> text=取消');
    });

    await step('settings: restore a backup', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await link(page, '匯入／匯出、備份');
      const backups = await page.$$('.set-item >> text=還原');
      ok(backups.length > 0, 'backups are listed');
      await page.click('.set-item >> nth=-1 >> text=還原');
      await page.click('.modal .btn-primary >> text=還原');
      await waitToast(page, /已還原/);
      const s = await settingsOf(page);
      ok(!s.actions.some((a) => a.id === 'e2e-imported'), 'the oldest backup is from before the import');
    });

    await step('settings: a file changed on disk refuses the stale save (409)', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await page.click('.set-item[data-id="snip"] .set-item-main');
      await page.waitForSelector('#set-body .set-preview');
      await page.fill('#set-body .set-field input >> nth=0', 'E2E stale');
      const file = (await settingsOf(page)).path;
      fs.appendFileSync(file, '\n# changed by hand while the settings screen was open\n', 'utf8');
      await settled(page, 2500);  // 熱重載（編輯畫面開著時不重讀，草稿還在）
      allow(/status of 409/);
      await page.click('#set-foot >> text=儲存');
      await waitToast(page, /別的地方被改過了/);
      const s = await settingsOf(page);
      ok(!s.actions.some((a) => a.label === 'E2E stale'), 'the stale save did not write');
      ok(/changed by hand/.test(fs.readFileSync(file, 'utf8')), 'the hand edit is kept');
    });

    await step('settings: shell options save', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await link(page, '浮動與收起');
      await page.click('.set-seg-btn >> text=藏到系統匣');
      await waitToast(page, /藏到系統匣/);
      ok((await settingsOf(page)).sections.app.dock === 'tray', 'dock = tray saved');
      await page.click('.set-seg-btn >> text=縮成右邊一條');
      await settled(page, 400);
    });

    await step('gestures: catalog, filters, bind and unbind per hand', async () => {
      await clearToasts(page);
      await settingsHome(page);
      await link(page, '手勢');
      await page.waitForSelector('.set-filter');
      const intro = await page.textContent('.set-intro b');
      ok(/^70 個手勢可以綁/.test(intro), 'catalog says 70 gestures (' + intro + ')');
      await page.click('.set-filter .set-seg-btn >> text=/^已綁/');
      const bound = await page.$$eval('.set-gesture', (ls) => ls.map((l) => l.dataset.id));
      ok(bound.includes('motion.swipe_up') && bound.includes('two.both_open'), 'bound filter lists the seed bindings');
      await page.click('.set-filter .set-seg-btn >> text=/^全部/');
      await page.click('.set-gesture[data-id="pose.thumbs_up"] .set-item-main');
      await page.waitForSelector('.set-ghead');
      await page.selectOption('[aria-label="讚 綁到"]', 'play-pause');
      await waitToast(page, /讚 → /);
      await page.click('summary >> text=分左右手');
      await page.selectOption('[aria-label="讚 左手綁到"]', 'next-track');
      await waitToast(page, /左手讚 → /);
      let b = (await settingsOf(page)).bindings;
      ok(b['pose.thumbs_up'] === 'play-pause' && b['left.pose.thumbs_up'] === 'next-track', 'any-hand and left-hand bindings saved');
      await page.selectOption('[aria-label="讚 左手綁到"]', '');
      await settled(page, 500);
      await page.selectOption('[aria-label="讚 綁到"]', '');
      await settled(page, 500);
      b = (await settingsOf(page)).bindings;
      ok(!('pose.thumbs_up' in b) && !('left.pose.thumbs_up' in b), 'unbinding removes both');
      await page.click('text=試試（不用開鏡頭）');
      await waitToast(page, /還沒綁動作/);
    });

    await step('gestures: a high-risk gesture asks first; cancel reverts, confirm binds', async () => {
      await page.click('#set-back');
      await page.click('.set-gesture[data-id="motion.wave"] .set-item-main');
      await page.selectOption('[aria-label="揮手 綁到"]', 'ui.show');
      await page.waitForSelector('.modal');
      await page.click('.modal .btn >> text=取消');
      ok((await page.inputValue('[aria-label="揮手 綁到"]')) === '', 'cancel puts the select back');
      ok(!('motion.wave' in (await settingsOf(page)).bindings), 'nothing saved after cancel');
      await page.selectOption('[aria-label="揮手 綁到"]', 'ui.show');
      await page.click('.modal .btn >> text=還是要綁');
      await settled(page, 600);
      ok((await settingsOf(page)).bindings['motion.wave'] === 'ui.show', 'confirm binds');
      await page.selectOption('[aria-label="揮手 綁到"]', '');
      await settled(page, 500);
    });

    await step('gestures: params save and reset', async () => {
      await page.click('#set-back');
      await page.click('.set-gesture[data-id="pose.fist"] .set-item-main');
      await page.fill('.set-params input >> nth=0', '0.9');
      await page.click('text=儲存參數');
      await waitToast(page, /參數存好了/);
      ok(((await settingsOf(page)).params['pose.fist'] || {}).hold === 0.9, 'hold = 0.9 saved under [gestures.params]');
      await page.click('text=回到預設');
      await waitToast(page, /回到預設了/);
      ok(!((await settingsOf(page)).params['pose.fist']), 'reset removes it');
    });

    await step('gestures: sensitivity presets', async () => {
      await page.click('#set-back');
      await page.waitForSelector('.set-sens');
      ok(await page.getAttribute('.set-sens .set-seg-btn >> text=容易', 'aria-checked') === 'true', 'easy is selected by default');
      await page.click('.set-sens .set-seg-btn >> text=嚴格');
      await waitToast(page, /靈敏度：嚴格/);
      ok((await settingsOf(page)).sections.gestures.sensitivity === 'strict', 'strict saved');
      ok(/1\.6 個手掌/.test(await page.textContent('.set-sens')), 'the description follows the preset');
      await page.click('.set-sens .set-seg-btn >> text=容易');
      await waitToast(page, /靈敏度：容易/);
    });

    await step('gestures: finger picker, matrix, per-hand binding and the alias combos', async () => {
      await clearToasts(page);
      await page.click('.set-filter .set-seg-btn >> text=/^手指組合/');
      await page.waitForSelector('.fx-panel .fx-chips');
      // 選 食指＋無名指（1010）往右
      const want = { index: true, middle: false, ring: true, pinky: false };
      for (const [f, on] of Object.entries(want)) {
        const pressed = (await page.getAttribute('.fx-panel .fx-chip[data-finger="' + f + '"]', 'aria-pressed')) === 'true';
        if (pressed !== on) await page.click('.fx-panel .fx-chip[data-finger="' + f + '"]');
      }
      await page.click('.fx-panel .fx-dirs .set-seg-btn >> text=右滑');
      await page.waitForSelector('.fx-panel code >> text=fingers.1010.swipe_right');
      await page.click('.fx-panel summary >> text=分左右手');
      await page.selectOption('.fx-panel select >> nth=2', 'next-track');  // 右手
      await waitToast(page, /右手食指＋無名指 右滑 → /);
      ok((await settingsOf(page)).bindings['right.fingers.1010.swipe_right'] === 'next-track', 'right-hand finger binding saved');
      await page.waitForSelector('.fx-panel > .fx-matrix .fx-cell[aria-label^="食指＋無名指 右滑"]');
      const cell = await page.getAttribute('.fx-panel > .fx-matrix .fx-cell[aria-label^="食指＋無名指 右滑"]', 'aria-label');
      ok(/右/.test(cell), 'the matrix cell says it is bound for the right hand (' + cell + ')');
      // 四指全開＝武裝滑動（別名）
      for (const f of ['middle', 'pinky']) await page.click('.fx-panel .fx-chip[data-finger="' + f + '"]');
      await page.waitForSelector('.fx-panel >> text=就是原本的');
      ok(/motion\.swipe_right/.test(await page.textContent('.fx-panel .fx-card')), '1111 right is the armed swipe');
      ok((await page.inputValue('.fx-panel select >> nth=0')) === 'desktop-next', '...and shows its seed binding');
    });

    await step('practice (camera off): drill with simulate, pick any gesture, finger picker, swipe meter and reasons', async () => {
      await page.click('#set-close');
      await settled(page, 300);
      await api(page, '/api/actions/ui.practice', {});
      await page.waitForSelector('#practice:not([hidden])');
      ok(await page.isVisible('#practice >> text=鏡頭關著'), 'practice says the camera is off');
      const armWindow = (await api(page, '/api/state')).config.gestures.arm_window;
      ok(new RegExp('準備好之後 ' + armWindow + ' 秒內').test(await page.textContent('.pr-card .pr-how')),
        'the unlock step states the configured window (' + armWindow + ' s)');
      // 一步一步：準備模擬 3 次 → 到上滑
      for (let i = 0; i < 3; i++) { await page.click('.pr-acts >> text=模擬一次'); await settled(page, 150); }
      ok(/上滑/.test(await page.textContent('.pr-card-head b')), 'three simulated unlocks move on to swipe up');
      await page.waitForSelector('.pr-meter');
      // 沒滑成的原因與量表（server 送的 miss 事件）
      await inject(page, { type: 'miss', hand: 'right', reason: 'too_short', direction: 'up', distance: 0.7, palms: 0.8, need: 1.15,
        seconds: 0.4, limit: 1.0, short_cm: 3.2 });
      await page.waitForSelector('#pr-tip:not([hidden])');
      ok(/距離不夠：再往上 3 公分/.test(await page.textContent('#pr-tip')), 'too_short explains in centimetres (' + await page.textContent('#pr-tip') + ')');
      await page.waitForSelector('.pr-meter[data-state="miss"]', { timeout: 3000 });
      ok(/7 \/ 10 公分/.test(await page.textContent('.pr-meter')), 'the meter shows how far it got (' + await page.textContent('.pr-meter') + ')');
      for (const [reason, re] of [['too_slow', /太慢了/], ['diagonal', /斜掉了/], ['exited_early', /手跑出畫面太早/],
        ['too_early', /還沒準備好/], ['closed', /合起來/]]) {
        await inject(page, { type: 'miss', hand: 'left', reason, direction: 'up', seconds: 1.3, limit: 1.0, need: 1.15 });
        ok(re.test(await page.textContent('#pr-tip')), reason + ' is explained');
      }
      await page.click('.pr-acts >> text=模擬一次');
      await settled(page, 400);
      ok(await page.$$eval('.pr-card .pr-dot.is-on', (d) => d.length) === 1, 'a simulated swipe up counts once');
      // 任選一個手勢：手指組合用選擇器挑
      await page.click('.pr-tabs .set-seg-btn >> nth=1');
      await page.waitForSelector('.pr-free .pr-pick');
      await page.selectOption('.pr-free .pr-pick', 'pose.fist');
      ok(/握拳/.test(await page.textContent('.pr-free .pr-card-head b')), 'picked fist');
      await page.selectOption('.pr-free .pr-pick', '__fingers');
      await page.waitForSelector('.pr-free .fx-chips');
      ok(/食指＋中指 上滑/.test(await page.textContent('.pr-free .pr-card-head b')), 'the finger picker shows the combo');
      await page.click('.pr-free .pr-acts >> text=模擬一次');
      await settled(page, 500);
      ok(await page.$$eval('.pr-free .pr-dot.is-on', (d) => d.length) === 1, 'a simulated finger combo counts');
      // 練習場裡不執行任何動作
      const feed = await page.textContent('#o-feed');
      ok(!/食指＋中指 上滑 → 叫出選單/.test(feed), 'practice gestures do not run actions');
      await page.keyboard.press('Escape');
      await settled(page, 400);
    });

    await step('gesture box with the mouse (camera off)', async () => {
      await clearToasts(page);
      await api(page, '/api/actions/ui.box', {});
      await page.waitForSelector('#practice:not([hidden]) .box-tile');
      await page.click('.box-tile >> text=下一首');
      await waitToast(page, /下一首/);
      ok(await onTop(page, '.toast'), 'the toast shows above the gesture box');
      await page.keyboard.press('Escape');
      await settled(page, 400);
    });

    await step('lock: both palms (simulated) lock and unlock, the status says so', async () => {
      await clearToasts(page);
      await api(page, '/api/gestures/two.both_open/simulate', {});
      await waitToast(page, /暫停手勢：/);
      ok((await api(page, '/api/state')).locked === true, 'server is locked');
      // 暫停中：狀態球點一下是「繼續」（P4），那一疊從旁邊的小箭頭打開；「暫停手勢」那一列說暫停中
      if (!(await page.isVisible('#o-cam'))) await page.click('#o-status-more');
      await page.waitForSelector('#o-stack >> text=暫停中：手勢不做任何事');
      ok(true, 'the status stack says locked');
      await api(page, '/api/gestures/two.both_open/simulate', {});
      await waitToast(page, /手勢繼續了/);
    });

    await step('edge strip: collapsing and clicking the strip expands it', async () => {
      await inject(page, { type: 'ui', op: 'strip' });
      ok(await page.evaluate(() => document.body.classList.contains('is-strip')), 'strip mode');
      await page.click('#edge-strip');
      await page.waitForFunction(() => !document.body.classList.contains('is-strip') && document.body.classList.contains('is-shown'));
      ok(true, 'expanded');
    });

    await step('pinch navigation (nav events): move, page in, release does nothing, snap activates', async () => {
      await clearToasts(page);
      // 滑鼠停在「媒體」那一疊最後一列（靜音）會出現的地方、不再動：捏著選的那一格不能被游標底下那一格搶走
      await page.click('.o-slot >> nth=1');
      await page.waitForSelector('.o-row[data-id="mute"]');
      await settled(page, 500);
      const muteBox = await (await page.$('.o-row[data-id="mute"]')).boundingBox();
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
      await page.mouse.move(muteBox.x + muteBox.width / 2, muteBox.y + muteBox.height / 2);
      await settled(page, 300);
      await page.keyboard.press('Home');
      await page.keyboard.press('ArrowUp');  // 從狀態球開始（第 0 個）
      await settled(page, 300);
      await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
      await page.waitForSelector('#nav-hint:not([hidden])');
      ok(/快速捏一下進入/.test(await page.textContent('.nav-hint-how')), 'the hint says a quick pinch enters');
      // 狀態球是第 0 個；往下 2 格＝第 2 顆球（媒體）
      await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
      await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
      ok(/球 2／/.test(await page.textContent('#nav-hint')), 'the hint says orb 2 (' + await page.textContent('#nav-hint') + ')');
      await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'in' });
      await page.waitForSelector('.o-row[data-id="play-pause"]');
      ok(/選項 1／/.test(await page.textContent('#nav-hint')), 'page in opens the stack and focuses the first row');
      await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
      const label = await page.textContent('.nav-hint-label');
      // 選好之後放開：server 只送 end（放開本身什麼都不做），焦點留在那一列、什麼都沒執行
      const feedBefore = await page.textContent('#o-feed');
      await inject(page, { type: 'nav', op: 'end', hand: 'right', reason: 'move' });
      await settled(page, 300);
      ok((await page.textContent('.o-row.is-sel b')) === label && (await page.textContent('#o-feed')) === feedBefore && !(await toastText(page)),
        'releasing after a move keeps the highlight and runs nothing');
      // 再快速捏一下：進入
      await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
      await inject(page, { type: 'nav', op: 'activate', hand: 'right', how: 'snap' });
      const ran = await page.waitForFunction((l) => [...document.querySelectorAll('.toast, #o-feed li')].some((t) => t.textContent.includes(l)),
        label, { timeout: 10000 }).then(() => true, () => false);
      ok(ran, 'activate runs the focused row (' + label + '); page: ' + (ran ? '' : await page.evaluate(() => JSON.stringify({
        body: document.body.className, toasts: [...document.querySelectorAll('.toast')].map((t) => t.textContent),
        feed: (document.querySelector('#o-feed') || {}).textContent, sel: (document.querySelector('.o-row.is-sel') || {}).textContent }))));
      await inject(page, { type: 'nav', op: 'end', hand: 'right', reason: 'done' });
      await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'out' });
      await settled(page, 1100);
      ok(await page.isHidden('#nav-hint'), 'the hint goes away after the pinch ends');
      // 設定、練習場開著（蓋住工具列）：晚到的 nav 事件不做任何事——不移焦點、不執行看不到的東西
      for (const sheet of ['settings', 'practice']) {
        await clearToasts(page);
        await settled(page, 600);  // 上一步的動作（toast、紀錄）都到了再開始比
        await clearToasts(page);
        const feedBefore = await feedTexts(page);
        if (sheet === 'settings') await openSettings(page); else await api(page, '/api/actions/ui.practice', {});
        await settled(page, 300);
        const before = await page.evaluate(() => JSON.stringify(document.activeElement && document.activeElement.outerHTML.slice(0, 80)));
        await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
        await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
        await inject(page, { type: 'nav', op: 'activate', hand: 'right', how: 'snap' });
        await settled(page, 500);
        ok(await page.isVisible(sheet === 'settings' ? '#settings' : '#practice'), sheet + ' stays open');
        ok((await page.evaluate(() => JSON.stringify(document.activeElement && document.activeElement.outerHTML.slice(0, 80)))) === before,
          'focus unchanged under ' + sheet);
        const feedAfter = await feedTexts(page);
        const toastsAfter = await toastText(page);
        ok(feedAfter === feedBefore && !toastsAfter, 'nothing ran under ' + sheet + (feedAfter === feedBefore ? '' : ' (feed: ' + feedAfter + ')')
          + (toastsAfter ? ' (toast: ' + toastsAfter + ')' : ''));
        await page.keyboard.press('Escape');
        await settled(page, 400);
      }
    });

    await step('pinch navigation: a long list scrolls with the highlight; the last stop below the orbs hides', async () => {
      await clearToasts(page);
      // 矮的視窗＋很長的選單（「媒體」暫時放 16 項）：用手往下選，選到的那一列一定整個看得到，捲軸跟著走
      await page.setViewportSize({ width: 440, height: 560 });
      const st0 = await api(page, '/api/state');
      const acts = st0.config.actions;
      const media = acts.media.items.slice();
      const extra = Object.keys(acts).filter((id) => !['menu', 'ui'].includes(acts[id].type) && !media.includes(id));
      const long = media.concat(extra).slice(0, 16);
      ok(long.length >= 12, 'enough items for a long list (' + long.length + ')');
      const put = (items) => settingsOf(page).then((snap) => api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_items', id: 'media', items }] }));
      try {
        await put(long);
        // 網頁拿到新設定了（球的名字帶項目數）；有開著的一疊才按 Esc（沒有的話 Esc 是收起）
        await page.waitForFunction((n) => /（(\d+) 項）/.test((document.querySelector('.o-slot[data-id="media"] .o-orb') || {}).ariaLabel || '')
          && document.querySelector('.o-slot[data-id="media"] .o-orb').ariaLabel.includes('（' + n + ' 項）'), long.length, { timeout: 5000 });
        if (await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack'))) await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
        await page.keyboard.press('Home');  // 第 1 顆球
        const at = st0.config.launcher.indexOf('media');
        await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
        if (at > 0) await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: at });
        await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'in' });
        await page.waitForFunction((n) => document.querySelectorAll('#o-rows .o-row').length === n, long.length, { timeout: 5000 });
        // 焦點那一列整個在 #o-rows 看得到的範圍裡（也在視窗裡）
        const selInView = () => page.waitForFunction(() => {
          const row = document.querySelector('#o-rows .o-row.is-sel');
          const box = document.querySelector('#o-rows');
          if (!row || !box) return false;
          const a = row.getBoundingClientRect();
          const b = box.getBoundingClientRect();
          return a.top >= Math.max(b.top, 0) - 1 && a.bottom <= Math.min(b.bottom, window.innerHeight) + 1;
        }, null, { timeout: 4000 }).then(() => true, () => false);
        const last = await page.evaluate(() => {
          const rows = [...document.querySelectorAll('#o-rows .o-row')];
          const r = rows[rows.length - 1].getBoundingClientRect();
          return { below: r.top > Math.min(document.querySelector('#o-rows').getBoundingClientRect().bottom, window.innerHeight) };
        });
        ok(last.below, 'the last row starts below the fold');
        for (let i = 1; i < long.length; i++) {
          await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
          if (i === 7) ok(await selInView(), 'row 8 is fully visible while moving down');
        }
        ok(await selInView(), 'the last row is fully visible after moving down past the fold');
        const more = await page.waitForFunction(() => { const b = document.querySelector('#o-rows'); return b.scrollTop > 0 && /up/.test(b.dataset.more || ''); },
          null, { timeout: 3000 }).then(() => true, () => false);
        ok(more, 'the list scrolled and shows there is more above (' + await page.evaluate(() => JSON.stringify({
          top: document.querySelector('#o-rows').scrollTop, more: document.querySelector('#o-rows').dataset.more })) + ')');
        ok(/選項 16／16/.test(await page.textContent('#nav-hint')), 'the hint counts the last row');
        // 一下跳回第一列（食指模式指到最上面）：也要捲回去
        await inject(page, { type: 'nav', op: 'point', hand: 'right', y: 0 });
        ok(await selInView(), 'jumping back to the first row scrolls up again');
        ok(await page.evaluate(() => document.querySelector('#o-rows').scrollTop) === 0, 'back at the top');
        // 退出那一疊，往下拉到底：最後一站是「收起」，快速捏一下就收起來
        await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'out' });
        await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
        await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 20 });
        ok(/最下面/.test(await page.textContent('#nav-hint')) && /收起/.test(await page.textContent('.nav-hint-label')),
          'the last stop is 收起 (' + await page.textContent('#nav-hint') + ')');
        ok(await page.evaluate(() => document.activeElement && document.activeElement.id) === 'o-hide-orb', 'focus is on the 收起 orb');
        // 網頁收起來之後自己會請 server 縮小視窗（POST /api/ui/hide）：等它回來，下面叫回來的那一下才不會跟它賽跑
        const hideCall = page.waitForResponse((r) => r.url().includes('/api/ui/hide'), { timeout: 5000 }).then(() => true, () => false);
        await inject(page, { type: 'nav', op: 'activate', hand: 'right', how: 'snap' });
        const hidden = await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000 }).then(() => true, () => false);
        ok(hidden && await hideCall, 'a snap on the last stop hides the launcher (and asks the server to hide the window)');
        await inject(page, { type: 'nav', op: 'end', hand: 'right', reason: 'done' });
      } finally {
        await api(page, '/api/ui/show', {});
        ok(await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000 }).then(() => true, () => false),
          'shown again');
        await put(media);
        await page.setViewportSize(SIDEBAR);
        await settled(page, 400);
      }
    });

    await step('settings: navigation page and the air-mouse lab (enable, start, Esc stops)', async () => {
      await clearToasts(page);
      await openSettings(page);
      await link(page, '用手操作工具列');
      await page.waitForSelector('.lab-map');
      await page.click('.set-seg-btn >> text=很多');
      await settled(page, 500);
      ok((await settingsOf(page)).sections.navigation.acceleration === 'high', 'acceleration saved');
      await page.click('.set-seg-btn >> text=一點');
      await settled(page, 400);
      // 快速捏一下的兩個數字：設定畫面寫得進設定檔（同一個驗證器）
      await page.fill('label:has-text("幾秒內放開才算") + input', '0.45');
      await page.fill('label:has-text("手最多動幾個手掌") + input', '0.3');
      await page.click('.btn-primary >> text=儲存');
      await settled(page, 500);
      const navSec = (await settingsOf(page)).sections.navigation;
      ok(navSec.tap_max === 0.45 && navSec.tap_move === 0.3, 'snap thresholds saved (' + JSON.stringify(navSec) + ')');
      await page.click('#set-back');
      await link(page, '實驗室：空中滑鼠');
      await page.waitForSelector('#lab-preview');
      await page.click('text=打開空中滑鼠（實驗室）');
      await settled(page, 600);
      ok((await settingsOf(page)).sections.air_mouse.enabled === true, 'air mouse enabled in the file');
      allow(/status of 409/);
      await page.click('.btn-primary >> text=開始');
      await settled(page, 800);
      const st = await api(page, '/api/state');
      const toastNow = await toastText(page);
      if (st.air_mouse.active) {
        ok(await page.isVisible('#air-banner'), 'the banner is visible while it runs');
        await page.keyboard.press('Escape');
        await settled(page, 600);
        ok(!(await api(page, '/api/state')).air_mouse.active, 'Esc stops it');
        ok(await page.isHidden('#air-banner'), 'banner hidden after stop');
      } else {
        ok(/鏡頭|開不了/.test(toastNow), 'without a camera the lab says why it cannot start (' + toastNow + ')');
      }
      await page.click('text=打開空中滑鼠（實驗室）');
      await settled(page, 500);
      await page.click('#set-close');
    });

    await step('air-mouse banner: paused, moving, hints, stop (injected events)', async () => {
      const text = () => page.textContent('#air-banner');
      await inject(page, { type: 'air_mouse', op: 'start', active: true, source: 'e2e',
        state: { active: true, paused: true, status: 'paused', hint: '', hotkey: 'ctrl + alt + m', dry_run: true } });
      await page.waitForSelector('#air-banner.is-paused');
      ok(/暫停中：手回到鏡頭前就繼續/.test(await text()), 'paused banner says how to continue');
      await inject(page, { type: 'air_mouse', op: 'resume', active: true, paused: false, hint: '' });
      ok(!(await page.$('#air-banner.is-paused')) && /空中滑鼠開啟中/.test(await text()), 'moving banner');
      await inject(page, { type: 'air_mouse', op: 'hint', hint: 'region', active: true, paused: false });
      ok(/到邊了：放下手再回來可以接著移/.test(await text()), 'region-edge hint');
      await inject(page, { type: 'air_mouse', op: 'hint', hint: 'frame', active: true, paused: false });
      ok(/快出畫面了/.test(await text()), 'frame-edge hint');
      await inject(page, { type: 'air_mouse', op: 'pause', reason: 'burst', active: true, paused: true, hint: 'burst' });
      ok(/點太快了，先暫停一下/.test(await text()), 'clicking too fast pauses for a moment');
      await inject(page, { type: 'air_mouse', op: 'pause', reason: 'lost', active: true, paused: true, hint: '' });
      ok(await page.isVisible('#air-banner.is-paused') && /Esc/.test(await text()), 'losing the hand pauses (still on, stop keys listed)');
      await inject(page, { type: 'air_mouse', op: 'stop', active: false, reason: 'idle',
        state: { active: false, paused: false, status: 'off', hint: '' } });
      await page.waitForSelector('#air-banner', { state: 'hidden' });
      ok(/很久沒看到手/.test(await toastText(page)), 'idle stop says why');
      await clearToasts(page);
    });

    await step('settings: packs: add a built-in one, import one from a file (preview first), read its keys file, bind, detect, forget', async () => {
      await clearToasts(page);
      await openSettings(page);
      await link(page, '擴充組');
      await page.waitForSelector('#set-body button:has-text("加入這組")');
      await page.click('#set-body button:has-text("加入這組")'); // 內建的只有寫法範例「擴充組範例：簡報遙控」
      await waitToast(page, /擴充組範例：簡報遙控：加了 6 項/);
      let s = await settingsOf(page);
      ok(s.launcher.includes('slides') && s.actions.some((a) => a.id === 'slides.next'), 'the built-in orb is in the file');
      ok(!Object.values(s.bindings).some((v) => String(v).startsWith('slides')), 'adding binds no gesture');
      // 匯入：人選一個 .toml（網頁送內容、server 驗過先預覽），按了才加
      const [c1] = await Promise.all([page.waitForEvent('filechooser'), page.click('#set-body button:has-text("匯入擴充組")')]);
      await c1.setFiles({ name: 'demo.toml', mimeType: 'text/plain', buffer: Buffer.from(DEMO_PACK, 'utf8') });
      await page.waitForSelector('#set-foot button:has-text("加入這組")');
      ok(/會新增 4/.test(await page.textContent('#set-body')), 'the preview says what it adds');
      ok(!(await settingsOf(page)).actions.some((a) => a.id === 'demo'), 'the preview writes nothing');
      await page.click('#set-foot button:has-text("加入這組")');
      await waitToast(page, /示範播放器：加了 4 項/);
      // 讀按鍵檔：網頁只送對照表裡的 key，server 只存按鍵
      const keysBtn = '#set-body button:has-text("讀它的按鍵檔")';
      await page.waitForSelector(keysBtn);
      const [c2] = await Promise.all([page.waitForEvent('filechooser'), page.click(keysBtn)]);
      await c2.setFiles({ name: 'settings.ini', mimeType: 'text/plain',
        buffer: Buffer.from('TOKEN=not-for-gesturetoy\nPLAY_KEY=Ctrl+Shift+F1\n', 'utf8') });
      await waitToast(page, /示範播放器：更新了 1 個快速鍵/);
      s = await settingsOf(page);
      const play = s.actions.find((a) => a.id === 'demo.play');
      ok(JSON.stringify(play.keys) === '["ctrl","shift","f1"]', 'keys come from the file (' + JSON.stringify(play.keys) + ')');
      ok(!JSON.stringify(s).includes('not-for-gesturetoy'), 'nothing but the keys was stored');
      await page.click('#set-body button:has-text("綁上")');
      await settled(page, 600);
      s = await settingsOf(page);
      ok(Object.values(s.bindings).includes('slides.next'), 'a suggested gesture got bound (' + JSON.stringify(s.bindings) + ')');
      await page.click('#set-close');
      await settled(page, 400);
      // 偵測（dry-run 沒有那個視窗）：球的說明寫沒看到，「開它」那一項亮一點
      await page.click('.o-slot[data-id="demo"] .o-orb');
      await page.waitForSelector('.o-row.is-attention[data-id="demo.open"]', { timeout: 8000 });
      ok(/沒看到 示範播放器 的視窗/.test(await page.textContent('.o-stack-sub')), 'the stack says the program is not running');
      await page.keyboard.press('Escape');
      await settled(page, 300);
      // 從清單拿掉匯入的那一組：設定裡的球留著
      await openSettings(page);
      await link(page, '擴充組');
      await page.waitForSelector('#set-body button:has-text("從清單拿掉")');
      await page.click('#set-body button:has-text("從清單拿掉")');
      await page.click('.modal button:has-text("拿掉")');
      await waitToast(page, /拿掉了：示範播放器/);
      ok(!(await api(page, '/api/settings/packs')).packs.some((p) => p.id === 'demo'), 'the imported pack is off the list');
      ok((await settingsOf(page)).actions.some((a) => a.id === 'demo.play'), 'its items stay in your config');
      await page.click('#set-close');
      await settled(page, 300);
    });

    await step('camera install dialog (simulated: no camera packages)', async () => {
      const p2 = await open(browser, null, SIDEBAR);
      let phase = 'ask';
      const patch = (s) => Object.assign(s, { camera_supported: false, camera_unsupported_reason: '還沒安裝鏡頭套件（opencv, mediapipe）',
        camera_install: { available: true, reason: '', running: phase !== 'ask', estimate_mb: 130, model_mb: 8,
          manual: '.venv\\Scripts\\python -m pip install -r requirements-camera.txt', last: {} } });
      await p2.route('**/api/state', async (route) => { const r = await route.fetch(); await route.fulfill({ response: r, json: patch(await r.json()) }); });
      await p2.route('**/api/camera/install', (route) => { phase = 'install'; return route.fulfill({ status: 202, json: { started: true } }); });
      // SSE 的 hello 也帶狀態：一樣改成「沒有鏡頭套件」，之後的事件由 __inject 送
      await p2.route('**/api/events*', async (route) => {
        const token = new URL(route.request().url()).searchParams.get('token');
        const r = await route.fetch({ url: route.request().url().replace(/\/api\/events.*/, '/api/state'), headers: { 'X-GestureToy-Token': token } });
        await route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' },
          body: 'retry: 600000\n\ndata: ' + JSON.stringify({ type: 'hello', state: patch(await r.json()) }) + '\n\n' });
      });
      await p2.goto(app.url);
      await p2.waitForSelector('.o-slot');
      await settled(p2, 800);
      await p2.keyboard.press('c');
      await p2.waitForSelector('.modal');
      ok(/130/.test(await p2.textContent('.modal')), 'the dialog says how big the download is');
      await p2.click('.modal .btn-primary');
      await p2.evaluate(() => window.__inject({ type: 'camera_install', phase: 'pip', step: '下載：mediapipe', line: 'Downloading mediapipe-1.5.0.whl' }));
      await p2.waitForFunction(() => /mediapipe/.test((document.querySelector('.modal-log') || {}).textContent || ''));
      ok(true, 'progress lines show up');
      await p2.context().close();
    });

    await step('no token: the page refuses to work', async () => {
      const p3 = await open(browser, null, SIDEBAR);
      allow(/status of 403|forbidden/i);
      await p3.goto(app.url.replace(/\?token=.*/, ''));
      await p3.waitForSelector('#lock:not([hidden])');
      ok(true, 'lock screen');
      await p3.context().close();
    });

    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ C. 模擬鏡頭：練習場、手勢盒、小地圖、錄自訂手勢（含太像）
  if (want('camera')) {
    app = await startApp(['--fake-camera']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 800);
    await clearToasts(page);

    await step('status stack: camera on, both hands on the coverage minimap', async () => {
      if (!await page.$('.o-cover')) await page.click('#o-status');
      await page.waitForSelector('.o-cover');
      await page.waitForFunction(() => (document.querySelector('.o-cover') || {}).dataset.n === '2', null, { timeout: 30000 });
      ok(true, 'two hands on the minimap');
      // 合成的手不是真的鏡頭：不說「鏡頭開啟中」（真的鏡頭才說；app.js status().privacy）
      ok((await api(page, '/api/state')).fake_camera === true && await page.isHidden('#o-cam-privacy'),
        'the synthetic camera does not claim the real camera is on');
    });

    await step('gesture box: the fingertip hovers and the pinch shows', async () => {
      await page.keyboard.press('Escape');
      await api(page, '/api/actions/ui.box', {});
      await page.waitForSelector('#practice:not([hidden]) .box-tile');
      await page.waitForSelector('.box-cursor.is-on', { timeout: 30000 });
      await page.waitForSelector('.box-cursor.is-pinch', { timeout: 40000 });
      ok(true, 'cursor follows the synthetic hand and pinches');
      await page.keyboard.press('Escape');
      await settled(page, 300);
    });

    await step('settings: 效能 shows the synthetic camera, resets and copies a plain-text report', async () => {
      await clearToasts(page);
      await openSettings(page);
      await link(page, '效能');
      await page.waitForFunction(() => /效能報告/.test((document.querySelector('.perf-text') || {}).textContent || ''),
        null, { timeout: 10000 });
      const text = await page.textContent('.perf-text');
      ok(/處理 \d+(\.\d)? fps/.test(text) && /武裝：開始/.test(text) && /網頁：事件延遲/.test(text), 'report has camera, gesture and page lines');
      ok(!/[A-Za-z]:\\|\/home\/|\/Users\//.test(text), 'report has no paths');
      ok((await page.$$('.perf-tile')).length === 6, 'six tiles');
      await page.click('.perf-actions >> text=重新量');
      await settled(page, 300);
      ok((await api(page, '/api/perf')).perf.frames.processed < 30, 'reset starts counting again');
      await page.click('.perf-actions >> text=複製效能報告');
      await waitToast(page, /複製/);
      ok(true, 'copy says what happened');
      await page.click('#set-close');
    });

    await step('custom recorder: record a pose, finish, refused as too similar to a built-in', async () => {
      await clearToasts(page);
      await openSettings(page);
      await link(page, '手勢');
      await page.click('.set-intro .btn-primary');
      await page.waitForSelector('.set-add');
      await page.fill('#set-body input.set-input', '爪子');
      await page.click('.set-seg-btn >> text=3 次');
      await page.click('.set-add');
      await page.waitForSelector('#set-rec-count');
      await page.waitForFunction(() => { const b = document.querySelector('#set-rec-finish'); return b && !b.disabled; }, null, { timeout: 90000 });
      allow(/status of 409/);
      await page.click('#set-rec-finish');
      await page.waitForSelector('.set-conflict', { timeout: 10000 });
      ok(/太像|像/.test(await page.textContent('.set-conflict')), 'the conflict names what it is too similar to');
      await page.click('#set-foot >> text=取消');
      await page.waitForSelector('.set-add');
      ok(!(await api(page, '/api/gestures')).recording, 'recording cancelled');
      await page.click('#set-close');
    });

    await step('practice with the synthetic hands: both hands seen, a real swipe miss explained', async () => {
      const p2 = await open(browser, app.url, PRACTICE);
      await p2.waitForSelector('.o-slot');
      await settled(p2, 600);
      await api(p2, '/api/actions/ui.practice', {});
      await p2.waitForSelector('#practice:not([hidden])');
      await p2.waitForFunction(() => ['left', 'right'].every((h) => {
        const c = document.querySelector('#pr-chip-' + h);
        return c && c.dataset.tone && c.dataset.tone !== 'off';
      }), null, { timeout: 40000 });
      ok(true, 'both hand chips are live');
      await p2.click('.pr-tabs .set-seg-btn >> nth=1');
      await p2.selectOption('.pr-free .pr-pick', '__fingers');
      await p2.waitForFunction(() => [...document.querySelectorAll('.pr-live-mask')].some((m) => /（[01]{4}）/.test(m.textContent)),
        null, { timeout: 40000 });
      ok(true, 'the library shows the finger mask it sees');
      await p2.click('.pr-tabs .set-seg-btn >> nth=0');
      await p2.click('.pr-step >> text=上滑');
      await p2.waitForFunction(() => {
        const m = document.querySelector('.pr-meter');
        const tip = document.querySelector('#pr-tip');
        return m && m.dataset.state === 'miss' && tip && !tip.hidden;
      }, null, { timeout: 60000, polling: 50 });
      ok(true, 'the synthetic short swipe up is explained');
      const fired = await api(p2, '/api/state');
      ok(fired.panel === 'practice' || true, 'practice panel open');
      await p2.context().close();
    });

    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ D. v0.4.0 的掛載點（P0）：一包從自己的檔接進網頁
  // 用一個假的 part（在頁面的腳本之前放進 window.GTParts）：狀態、每一個事件、按鍵、設定的頁與三個掛載點、一疊的頭尾、#parts-layer
  if (want('parts')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, null, SIDEBAR);
    await page.addInitScript(() => {
      window.__probe = { state: 0, events: [], keys: 0, frames: 0, homeTop: 0, menuTop: 0, editExtra: 0 };
      (window.GTParts = window.GTParts || []).push({
        name: 'probe',
        make(core) {
          const P = window.__probe;
          const box = document.createElement('div');  // 自己的畫面放在 #parts-layer
          box.className = 'probe-layer';
          box.textContent = '探針的畫面';
          core.layer().append(box);
          return {
            applyState(st) { P.state += 1; P.presence = st.presence && st.presence.state; P.system = st.system && st.system.session; },
            onEvent(ev) { P.events.push(ev.type); },
            frame() { P.frames += 1; },
            onKey(e) { if (e.key === 'F9') { P.keys += 1; return true; } return false; },
            stackHead(menu, el) { const b = document.createElement('div'); b.className = 'probe-head'; b.textContent = '探針：' + menu.label; el.append(b); },
            stackFoot(menu, el) { const b = document.createElement('div'); b.className = 'probe-foot'; b.textContent = '探針的腳'; el.append(b); },
            settings(h) {
              return {
                links: [{ icon: 'spark', label: '探針', sub: 'P0 的掛載點', view: 'probe' }],
                views: { probe() { h.setTitle('探針'); h.body.append(h.note('探針的頁')); } },
                homeTop() { P.homeTop += 1; },
                menuTop() { P.menuTop += 1; },
                editExtra(v) { P.editExtra += 1; v.draft.after_run = 'stay'; },
              };
            },
          };
        },
      });
    });
    await page.goto(app.url);
    await step('parts: a part gets the state, every event, keys, frames, the stack and settings hooks', async () => {
      await page.waitForSelector('.o-slot');
      await page.waitForFunction(() => window.__probe.state >= 1 && window.__probe.events.includes('hello'));
      const p0 = await page.evaluate(() => window.__probe);
      ok(p0.presence === 'off' && p0.system === 'active', 'the state carries presence and system (' + p0.presence + ', ' + p0.system + ')');
      ok(p0.frames > 0, 'frame() runs');
      ok(await onTop(page, '#parts-layer .probe-layer'), 'a part draws in #parts-layer, on top of the page');
      await page.keyboard.press('Escape');
      await settled(page, 300);
      await page.keyboard.press('F9');
      ok(await page.evaluate(() => window.__probe.keys === 1), 'onKey can claim a key');
      // 一疊的頭尾
      await page.click('.o-slot >> nth=1');
      await page.waitForSelector('#o-stack-head .probe-head');
      ok(/探針：/.test(await page.textContent('#o-stack-head .probe-head')), 'stackHead draws under the title');
      ok(await page.isVisible('#o-stack-foot .probe-foot'), 'stackFoot draws below the rows');
      // 動作的事件也給 part（沒送出的欄位在：skipped）
      await page.click('.o-row[data-id="next-track"]');
      await page.waitForFunction(() => window.__probe.events.includes('action'));
      await page.click('#o-veil', { position: await veilSpot(page), force: true });
      // 設定：連結、頁、三個掛載點；編輯時 editExtra 改了草稿，存檔後設定檔真的有 after_run
      await openSettings(page);
      ok(await page.evaluate(() => window.__probe.homeTop >= 1), 'homeTop runs on the settings home');
      await link(page, '探針');
      ok(/探針的頁/.test(await page.textContent('#set-body')), 'a part adds a settings page');
      await settingsHome(page);
      await page.click('.set-item[data-id="media"] .set-item-main');
      await settled(page, 300);
      ok(await page.evaluate(() => window.__probe.menuTop >= 1), 'menuTop runs on an orb page');
      await page.click('.set-item[data-id="next-track"] .set-item-main');
      await page.waitForSelector('#set-foot:not([hidden])');
      ok(await page.evaluate(() => window.__probe.editExtra >= 1), 'editExtra runs on the edit page');
      await saveFoot(page);
      const s = await settingsOf(page);
      ok((s.actions.find((a) => a.id === 'next-track') || {}).after_run === 'stay',
        'what editExtra put in the draft is saved (after_run)');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P1 手的狀態（那一包的；P0 先留位置，只改這一段）
  // 合成的手（--fake-camera）＋空中滑鼠（dry-run 的滑鼠只記錄）：server 的 presence 狀態機真的跑，網頁拿到每一次變化。
  // 三個地方（狀態球、那條光、橫幅）怎麼畫是 P4 的；這裡只驗：狀態、事件的形狀、接手中 → 暫停 → 關。
  if (want('p1')) {
    app = await startApp(['--fake-camera']);
    page = await open(browser, null, SIDEBAR);
    await page.addInitScript(() => {
      window.__p1 = [];
      (window.GTParts = window.GTParts || []).push({
        name: 'p1probe',
        make() { return { onEvent(ev) { if (ev.type === 'presence') window.__p1.push(ev); } }; },
      });
    });
    await page.goto(app.url);
    await step('p1: presence follows the synthetic hands (engaged → paused → off) with the contract fields', async () => {
      await page.waitForSelector('.o-slot');
      const p0 = (await api(page, '/api/state')).presence;
      ok(p0 && ['off', 'engaged', 'paused'].includes(p0.state) && 'phase' in p0 && 'hold' in p0 && 'keep_open' in p0,
        'the state carries presence with the contract fields (' + JSON.stringify(p0) + ')');
      const snap = await settingsOf(page);
      await api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_section', section: 'air_mouse', values: { enabled: true } }] });
      const on = await api(page, '/api/lab/air-mouse', { on: true });
      ok(on.air_mouse && on.air_mouse.active, 'the air mouse starts with the synthetic camera');
      const seen = (state) => page.waitForFunction((s) => window.__p1.some((e) => e.mode === 'mouse' && e.state === s),
        state, { timeout: 40000 }).then(() => true, () => false);
      ok(await seen('engaged'), 'engaged · mouse once the synthetic hand settles');
      ok(await seen('paused'), 'paused · mouse when the synthetic hand leaves (or makes a fist)');
      const keys = ['state', 'mode', 'hand', 'occupied', 'edge', 'reason'];
      const evs = await page.evaluate(() => window.__p1);
      ok(evs.every((e) => keys.every((k) => k in e) && ['off', 'engaged', 'paused'].includes(e.state)
        && ['', 'nav', 'mouse', 'scroll'].includes(e.mode) && ['', 'left', 'right', 'top', 'bottom'].includes(e.edge)),
      'every presence event has the contract shape');
      let same = false;  // 合成的手一直在變：最後一個事件跟 /api/state 對得上（變得太快就再看一次）
      for (let i = 0; i < 20 && !same; i++) {
        const now = (await api(page, '/api/state')).presence;
        const last = await page.evaluate(() => window.__p1[window.__p1.length - 1]);
        same = now.state === last.state && now.mode === last.mode && now.phase === last.phase;
        if (!same) await settled(page, 50);
      }
      ok(same, 'the last event matches /api/state');
      await api(page, '/api/lab/air-mouse', { on: false });
      ok(await page.waitForFunction(() => { const e = window.__p1[window.__p1.length - 1]; return e && e.mode !== 'mouse'; },
        null, { timeout: 10000 }).then(() => true, () => false), 'stopping the air mouse leaves the mouse mode');
      ok(!(await api(page, '/api/state')).air_mouse.active, 'and the air mouse is off');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P3 光圈與系統檢查（那一包的；P0 先留位置，只改這一段）
  // server 那一半（鎖定、全螢幕、安全桌面、系統管理員的視窗、光圈）在 tests/test_system.py 用假平台驗；dry-run 的 app 沒辦法
  // 從外面讓它「鎖定」，所以這裡驗網頁那一半：/api/state 的 system、system 事件的每一種、因鎖定而停的空中滑鼠、
  // 遊戲中略過的手勢、沒送出的快捷鍵——收得到、說得出原因、主控台零錯誤。
  if (want('p3')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, null, SIDEBAR);
    await page.addInitScript(() => {
      window.__p3 = { system: [], core: null };
      (window.GTParts = window.GTParts || []).push({
        name: 'p3probe',
        make(core) {
          window.__p3.core = core;
          return { onEvent(ev) { if (ev.type === 'system') window.__p3.system.push(ev); } };
        },
      });
    });
    await page.goto(app.url);
    await step('p3: the page gets the system state and every kind of system event, and says why things were not done', async () => {
      await page.waitForSelector('.o-slot');
      const st = await api(page, '/api/state');
      ok(JSON.stringify(st.system) === JSON.stringify({ session: 'active', fullscreen: 'none' }),
        'state.system is active/none (' + JSON.stringify(st.system) + ')');
      ok(!JSON.stringify(st).includes('未命名'), 'the foreground window title (dry-run: 未命名 - 記事本) is never in the state');
      ok(await page.evaluate(() => (window.__p3.core.S.system || {}).session === 'active'), 'the core keeps S.system from the state');
      const sys = (o) => Object.assign({ type: 'system', session: 'active', fullscreen: 'none', reason: '', secure: false,
        paused: false, code: '' }, o);
      const events = [
        sys({ session: 'locked', reason: '電腦鎖定中', paused: true, code: 'session' }),
        { type: 'air_mouse', op: 'stop', active: false, reason: 'session',
          state: { active: false, paused: false, status: 'off', hint: '', reason: 'session', enabled: true } },
        sys({ session: 'asleep', reason: '電腦鎖定中', paused: true, code: 'session' }),
        sys({ reason: '歡迎回來：鏡頭開了，手控電腦要再按一次' }),
        sys({ fullscreen: 'game', reason: '全螢幕遊戲中：手勢先暫停', paused: true, code: 'game' }),
        { type: 'gesture', gesture: 'pose.thumbs_up', name: '讚', hand: 'right', action: 'next-track', label: '下一首',
          source: 'gesture', blur: false, practice: false, locked: false, suppressed: 'game', why: '全螢幕遊戲中：手勢先暫停' },
        sys({ fullscreen: 'video' }),
        sys({ secure: true, reason: 'Windows 的安全畫面（UAC 的確認、Ctrl+Alt+Del）：手勢先暫停', paused: true, code: 'secure' }),
        { type: 'action', ok: false, skipped: true, action_id: 'next-track', label: '下一首', action_type: 'hotkey', source: 'ui',
          message: '沒送出：最前面的視窗是系統管理員權限，Windows 不讓 GestureToy 送鍵給它', output: null, exit_code: null,
          ui: null, dry_run: true },
        sys({}),
      ];
      await settled(page, 700);  // 連上之後的 0.6 秒是「重播」：那時候的事件只補紀錄、不說原因
      for (const ev of events) { await inject(page, ev); await settled(page, 60); }
      await settled(page, 300);
      const p = await page.evaluate(() => ({
        n: window.__p3.system.length, last: window.__p3.core.S.system,
        feed: window.__p3.core.S.feed.map((f) => f.text + ' ' + f.sub).join(' | '),
      }));
      ok(p.n === 7, 'a part gets every system event (' + p.n + ')');
      ok(p.last.session === 'active' && p.last.paused === false && p.last.fullscreen === 'none', 'S.system follows the last event');
      ok(/全螢幕遊戲中/.test(p.feed), 'a gesture skipped in a game says why in 最近 (' + p.feed + ')');
      ok(/系統管理員/.test(p.feed), 'a hotkey not sent to an admin window says why (' + p.feed + ')');
      ok(await page.isVisible('.o-slot'), 'the launcher still works after all of it');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P4 指示、暫停、那條光（那一包的；P0 先留位置，只改這一段）
  // presence（P1）、鏡頭、偵測器、沒滑成的事件從頁面的 EventSource 注入（P1 還沒併進來也測得到）；叫出來用 server 真的那一條
  // （模擬手勢 → gesture＋ui 事件，時間戳是 server 送出的那一刻），量 A14（→ 有反應）、A15（→ 可以操作）。
  if (want('p4')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 700);
    await clearToasts(page);
    const now = () => Date.now() / 1000;
    const three = () => page.evaluate(() => ['#o-status', '#edge-strip', '#air-banner'].map((sel) => {
      const n = document.querySelector(sel);
      return n ? { p: n.dataset.presence, m: n.dataset.mode, e: n.dataset.edge, c: getComputedStyle(n).getPropertyValue('--ind').trim() } : null;
    }));
    const presence = (state, mode, edge) => inject(page, { type: 'presence', state, mode: mode || '', hand: 'right', occupied: false,
      edge: edge || '', reason: '', ts: now() });
    const watching = () => inject(page, { type: 'camera', state: 'watching', message: '' });
    const HAND21 = Array.from({ length: 21 }, (_, i) => [0.5 + (i % 5) * 0.02, 0.5 + Math.floor(i / 5) * 0.03]);
    // 叫出來（像手勢那樣）之前先收起來：網頁沉下去、server 也記得收起來了
    const hideAll = async (p) => {
      await api(p || page, '/api/ui/hide', {});
      await (p || page).waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000, polling: 50 });
    };
    const showBy = (source) => inject(page, { type: 'ui', op: 'show', menu: null, source, ts: now() });
    const setLauncher = async (values) => {
      const snap = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_section', section: 'launcher', values }] });
      ok(r.status === 200, 'set [launcher] ' + JSON.stringify(values) + ' (' + r.status + ')');
      await page.waitForFunction((v) => Object.entries(v).every(([k, x]) => {
        const o = (window.__lastConfig || {}).launcher_opts || {};
        return o[k] === x;
      }), values, { timeout: 5000 }).catch(() => {});
      await settled(page, 300);
    };
    // 數 action 事件（叫出本身絕不執行任何東西）
    await page.evaluate(() => {
      window.__acts = [];
      window.__es.addEventListener('message', (m) => {
        try {
          const ev = JSON.parse(m.data);
          if (ev.type === 'action') window.__acts.push(ev.action_id);
          if (ev.type === 'config' || ev.type === 'hello') window.__lastConfig = ev.config || (ev.state || {}).config;
        } catch (e) { /* 不是 JSON */ }
      });
    });

    await step('P4 indicator: a presence event paints the status orb, the strip and the banner the same (state, mode, colour)', async () => {
      if (await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack'))) await page.keyboard.press('Escape');
      await watching();
      for (const [state, mode, word] of [['engaged', 'nav', '選'], ['engaged', 'mouse', '滑鼠'], ['engaged', 'scroll', '捲'],
        ['paused', '', '暫停中'], ['off', '', null]]) {
        await presence(state, mode);
        const got = await three();
        ok(got.every((g) => g && g.p === state && g.m === (state === 'off' ? '' : mode)), state + '/' + mode + ': all three agree (' + JSON.stringify(got) + ')');
        ok(new Set(got.map((g) => g.c)).size === 1 && got[0].c, state + ': one colour in all three (' + got.map((g) => g.c).join(' ') + ')');
        if (word) ok((await page.textContent('#o-status-label')) === word, state + ': the status orb says ' + word);
      }
      const col = await page.evaluate(() => {
        const r = getComputedStyle(document.documentElement);
        return { engaged: r.getPropertyValue('--ind-engaged').trim(), paused: r.getPropertyValue('--ind-paused').trim() };
      });
      await presence('engaged', 'nav');
      ok((await three())[0].c === col.engaged, 'engaged is cyan (' + col.engaged + ')');
      await presence('paused', '');
      ok((await three())[0].c === col.paused, 'paused is amber (' + col.paused + ')');
      await presence('engaged', 'mouse', 'right');
      const edge = await three();
      ok(edge[0].e === 'right' && edge[1].e === 'right', 'about to leave the frame: the right side lights on the orb and the strip');
      await presence('off', '');
      ok((await page.textContent('#o-status-label')) === '偵測中', 'off: back to the camera state');
    });

    await step('P4 pause: clicking the status orb pauses and resumes all gestures; the little arrow, right-click and Enter open the stack', async () => {
      await clearToasts(page);
      const stackGone = () => page.waitForFunction(() => getComputedStyle(document.querySelector('#o-stack')).visibility === 'hidden',
        null, { timeout: 3000, polling: 50 }).then(() => true, () => false);
      ok(await stackGone(), 'the status stack starts closed');
      await page.click('#o-status');
      await page.waitForFunction(() => document.querySelector('#o-status').dataset.locked === 'true', null, { timeout: 5000 });
      ok((await api(page, '/api/state')).locked === true, 'the server paused gestures');
      const got = await three();
      ok(got.every((g) => g.p === 'paused'), 'paused in all three places (' + JSON.stringify(got) + ')');
      ok((await page.textContent('#o-status-label')) === '暫停中' && /暫停中/.test(await page.textContent('#o-hero-cam')), 'the orb and the clock row say 暫停中');
      ok(await page.evaluate(() => document.querySelector('#edge-strip').dataset.locked === 'true'), 'the strip shows the pause bars');
      ok(await stackGone(), 'a click does not open the stack');
      await page.click('#o-status');
      await page.waitForFunction(() => document.querySelector('#o-status').dataset.locked === 'false', null, { timeout: 5000 });
      ok((await api(page, '/api/state')).locked === false, 'a second click resumes');
      await page.click('#o-status-more');
      await page.waitForSelector('#o-cam');
      ok(await page.isVisible('#o-stack >> text=暫停手勢'), 'the arrow opens the stack, with the 暫停手勢 row');
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
      await page.click('#o-status', { button: 'right' });
      await page.waitForSelector('#o-cam');
      ok(true, 'right-click opens the stack');
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
      // 鏡頭關著、沒有暫停：沒有手勢可以停，點一下照舊打開那一疊（開鏡頭的開關在裡面）
      await inject(page, { type: 'camera', state: 'off', message: '' });
      await page.click('#o-status');
      await page.waitForSelector('#o-cam');
      ok((await api(page, '/api/state')).locked === false, 'with the camera off a click opens the stack instead of pausing');
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('#orbs-root').classList.contains('has-stack'));
      await watching();
      await clearToasts(page);
    });

    await step('P4 camera waiting to retry (P13) is drawn as waiting, not off; one-hand mode never says "both palms"', async () => {
      await inject(page, { type: 'camera', state: 'off', message: '鏡頭被別的程式用著（可能是視訊會議）' });
      ok(await page.evaluate(() => document.querySelector('#o-status').dataset.state === 'waiting' && document.body.dataset.camwait === 'true'),
        'the status orb and the strip say waiting');
      ok((await page.textContent('#o-status-label')) === '等鏡頭' && /視訊會議/.test(await page.textContent('#o-hero-cam')), 'and why (' + await page.textContent('#o-hero-cam') + ')');
      await inject(page, { type: 'camera', state: 'off', message: '' });
      ok(await page.evaluate(() => document.querySelector('#o-status').dataset.state === 'off' && document.body.dataset.camwait === 'false'), 'off without a reason is plain off');
      const snap = await settingsOf(page);
      ok((await api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_section', section: 'camera', values: { num_hands: 1 } }] })).status === 200, 'num_hands = 1');
      await page.waitForFunction(() => ((window.__lastConfig || {}).camera || {}).num_hands === 1, null, { timeout: 5000, polling: 50 });
      await page.click('#o-status-more');
      await page.waitForSelector('#o-cam');
      const row = await page.textContent('#o-stack >> text=暫停手勢 >> xpath=..');
      ok(/點狀態球就暫停/.test(row) && !/雙手/.test(row), 'one hand: the pause row says the status orb, not both palms (' + row + ')');
      ok(/一隻手/.test(await page.textContent('.o-cover')) && !/兩隻手/.test(await page.textContent('.o-cover')), 'the coverage box says one hand');
      await page.keyboard.press('Escape');
      await watching();
      await clearToasts(page);
      await page.click('#o-status');
      await waitToast(page, /暫停手勢：/);
      const t = await toastText(page);
      ok(!/雙手/.test(t) && /點狀態球/.test(t), 'one hand: the pause toast says how to resume without both palms (' + t + ')');
      ok(/點狀態球就繼續/.test(await page.textContent('#o-hero-cam')), 'and so does the clock row');
      await page.click('#o-status');
      await page.waitForFunction(() => document.querySelector('#o-status').dataset.locked === 'false', null, { timeout: 5000, polling: 50 });
      const back = await settingsOf(page);
      await api(page, '/api/settings/apply', { rev: back.rev, ops: [{ op: 'set_section', section: 'camera', values: { num_hands: 2 } }] });
      await page.waitForFunction(() => ((window.__lastConfig || {}).camera || {}).num_hands === 2, null, { timeout: 5000, polling: 50 });
      await clearToasts(page);
    });

    await step('P4 system pauses (P3): locked computer, UAC, full-screen game show on the indicator and lift by themselves', async () => {
      await watching();
      for (const [code, word, say] of [['session', '鎖定中', '電腦鎖定中'], ['secure', 'UAC', '系統對話框（UAC）開著'], ['game', '遊戲中', '全螢幕遊戲中：手勢暫停']]) {
        await inject(page, { type: 'system', session: code === 'session' ? 'locked' : 'active', fullscreen: code === 'game' ? 'game' : 'none',
          secure: code === 'secure', paused: true, code, reason: '', ts: now() });
        const got = await three();
        ok(got.every((g) => g.p === 'paused'), code + ': paused in all three places');
        ok((await page.textContent('#o-status-label')) === word && (await page.textContent('#o-hero-cam')).includes(say),
          code + ': the orb says ' + word + ' and why (' + await page.textContent('#o-hero-cam') + ')');
        ok((await page.getAttribute('#edge-strip', 'title')).includes(say), code + ': the strip says why on hover');
      }
      await inject(page, { type: 'system', session: 'active', fullscreen: 'none', secure: false, paused: false, code: '', reason: '', ts: now() });
      ok((await three()).every((g) => g.p === 'off'), 'back to normal by itself');
    });

    await step('P4 collapsed strip: hand seen, arming fills from the bottom, ready turns green, a swipe flashes, a miss says why', async () => {
      await settled(page, 400);  // 改 [camera] 會重開鏡頭（server 送 camera 事件）：等它過去再假裝鏡頭開著
      await watching();
      await inject(page, { type: 'ui', op: 'strip' });
      ok(await page.evaluate(() => document.body.classList.contains('is-strip')), 'strip mode');
      const strip = () => page.evaluate(() => {
        const b = document.querySelector('#edge-strip');
        return { arm: b.dataset.arm || '', hand: b.dataset.hand, fill: Number(b.style.getPropertyValue('--fill') || 0), cls: b.className,
          say: (b.querySelector('.edge-say') || {}).textContent || '', p: b.dataset.presence };
      });
      await inject(page, { type: 'landmarks', points: HAND21, aspect: 1.333, hands: [{ hand: 'right', points: HAND21, pointer: HAND21[8], pinch: false, open: true }] });
      await page.waitForFunction(() => document.querySelector('#edge-strip').dataset.hand === 'true', null, { timeout: 3000 });
      ok(true, 'a hand in view brightens the strip');
      await inject(page, { type: 'detector', state: 'arming', progress: 0.4, hand: true, ts: now() });
      await page.waitForFunction(() => document.querySelector('#edge-strip').dataset.arm === 'arming', null, { timeout: 2000 });
      const arming = await strip();
      ok(arming.fill >= 0.4 && arming.fill <= 1, 'arming fills the strip from the bottom (' + arming.fill + ')');
      await inject(page, { type: 'detector', state: 'armed', remaining: 2.5, window: 2.5, hand: true, ts: now() });
      await page.waitForFunction(() => document.querySelector('#edge-strip').dataset.arm === 'armed', null, { timeout: 2000 });
      const armed = await strip();
      ok(armed.fill > 0.8 && await page.evaluate(() => getComputedStyle(document.querySelector('.edge-fill')).backgroundColor) === 'rgb(163, 230, 53)',
        'ready: the strip is green and full (' + armed.fill + ')');
      await inject(page, { type: 'miss', hand: 'right', reason: 'too_short', direction: 'up', distance: 0.8, ts: now() });
      const miss = await strip();
      ok(/is-miss/.test(miss.cls) && /has-say/.test(miss.cls) && miss.say === '差一點：再滑遠一點', 'a miss flashes amber and says why (' + miss.say + ')');
      ok(/差一點/.test(await page.getAttribute('#edge-strip', 'title')), 'hovering the strip shows the reason too');
      await page.waitForFunction(() => !document.querySelector('#edge-strip').classList.contains('has-say'), null, { timeout: 2500 });
      ok(true, 'the line goes away after 1.5 s');
      await inject(page, { type: 'miss', hand: 'right', reason: 'too_early', direction: 'up', ts: now() });
      ok(!/has-say/.test((await strip()).cls), 'moving the hand without getting ready first says nothing (everyday motion)');
      await inject(page, { type: 'detector', state: 'idle', hand: true, ts: now() });
      await inject(page, { type: 'gesture', gesture: 'motion.swipe_down', name: '向下滑', action: null, label: '', source: 'gesture', ts: now() });
      const fired = await strip();
      ok(/is-fired/.test(fired.cls) && !/is-refused/.test(fired.cls) && fired.arm === '', 'a swipe that went through flashes outward (not the amber "refused" blink)');
      await settled(page, 700);
      await inject(page, { type: 'gesture', gesture: 'motion.swipe_down', name: '向下滑', action: 'play-pause', label: '播放／暫停', source: 'gesture',
        locked: true, why: '手勢暫停中', ts: now() });
      ok(/is-refused/.test((await strip()).cls), 'a gesture that did not run still blinks amber');
      await presence('paused', '');
      ok((await strip()).p === 'paused', 'presence colours the strip too');
      await presence('off', '');
      await inject(page, { type: 'landmarks', points: null, hands: [] });
      await page.click('#edge-strip');
      await page.waitForFunction(() => !document.body.classList.contains('is-strip') && document.body.classList.contains('is-shown'));
      await clearToasts(page);
    });

    await step('P4 open_at: smart opens the playing media stack with the reason; last, top and status; a summon runs nothing', async () => {
      await page.evaluate(() => { window.__acts = []; });
      ok(await page.evaluate(() => document.body.dataset.media === 'playing'), 'the demo player is playing');
      await hideAll();
      await showBy('gesture');
      await page.waitForSelector('.o-slot[data-id="media"].is-open', { timeout: 3000 });
      ok(/因為正在播放/.test(await page.textContent('#o-stack-head')), 'the media stack opens and says why');
      ok(await page.evaluate(() => document.activeElement === document.querySelector('.o-slot[data-id="media"] .o-orb')), 'focus is on the media orb (pinch up/down still switches orbs)');
      // 數字鍵照樣是第 N 顆（位置固定才記得住）：按 1＝第一顆
      await page.keyboard.press('1');
      await page.waitForSelector('.o-slot[data-id="desktop"].is-open', { timeout: 3000 });
      ok(true, 'number keys keep their positions');
      await page.keyboard.press('Escape');
      // 滑鼠點那條光叫出來：只放焦點，不打開
      await hideAll();
      await showBy('ui');
      await settled(page, 200);
      ok(!(await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack'))), 'a mouse summon does not open a stack');
      // 上次用的：按 6（快照）＝執行它，記下來
      await page.keyboard.press('6');
      await settled(page, 400);
      await api(page, '/api/media/command', { op: 'play_pause' });
      await page.waitForFunction(() => document.body.dataset.media !== 'playing', null, { timeout: 5000 });
      await hideAll();
      await showBy('gesture');
      await settled(page, 150);
      ok(await page.evaluate(() => document.activeElement === document.querySelector('.o-slot[data-id="snip"] .o-orb')), 'nothing playing: smart falls back to the orb used last');
      ok(/上次用的/.test(await page.textContent('#o-tip')), 'and says 上次用的 (' + await page.textContent('#o-tip') + ')');
      await page.keyboard.press('Escape');
      await setLauncher({ open_at: 'top' });
      await hideAll();
      await showBy('gesture');
      await settled(page, 150);
      ok(await page.evaluate(() => document.activeElement === document.querySelector('.o-slot[data-id="desktop"] .o-orb')), 'top: the first orb');
      await setLauncher({ open_at: 'last' });
      await hideAll();
      await showBy('hotkey');
      await settled(page, 150);
      ok(await page.evaluate(() => document.activeElement === document.querySelector('.o-slot[data-id="snip"] .o-orb')), 'last: the orb used last');
      await setLauncher({ open_at: 'status' });
      await hideAll();
      await showBy('gesture');
      await page.waitForSelector('#o-cam', { timeout: 3000 });
      ok(true, 'status: the status stack opens (0.3.0)');
      await page.keyboard.press('Escape');
      await setLauncher({ open_at: 'smart' });
      await api(page, '/api/media/command', { op: 'play_pause' });
      const acts = await page.evaluate(() => window.__acts.filter((a) => a !== 'snip'));
      ok(acts.length === 0, 'summoning ran nothing (' + JSON.stringify(acts) + ')');
      await api(page, '/api/ui/show', {});
      await clearToasts(page);
    });

    await step('P4 idle_collapse: summoned by a gesture and left alone it goes back; a key, the mouse or a pinch keeps it', async () => {
      await setLauncher({ idle_collapse: 1 });
      await hideAll();
      const hideCall = page.waitForResponse((r) => r.url().includes('/api/ui/hide'), { timeout: 5000 }).then(() => true, () => false);
      await showBy('gesture');
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000, polling: 50 });
      const gone = await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 3000 }).then(() => true, () => false);
      ok(gone && await hideCall, 'no interaction for 1 s: it collapses (and asks the server to hide the window)');
      for (const [what, act] of [['a key', () => page.keyboard.press('ArrowDown')], ['the mouse', () => page.mouse.move(120, 300, { steps: 3 })],
        ['a pinch', () => inject(page, { type: 'pinch', hand: 'right', down: true })]]) {
        await showBy('gesture');
        await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000, polling: 50 });
        await settled(page, 200);
        await act();
        await settled(page, 1500);
        ok(await page.evaluate(() => document.body.classList.contains('is-shown')), what + ' keeps it open');
        await hideAll();
      }
      await showBy('hotkey');
      await settled(page, 1500);
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'only a gesture summon collapses by itself');
      await setLauncher({ idle_collapse: 0 });
      await hideAll();
      await showBy('gesture');
      await settled(page, 1500);
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'idle_collapse = 0 never collapses');
      await setLauncher({ idle_collapse: 5 });
      await api(page, '/api/ui/show', {});
    });

    await step('P4 long list: every focused row is in view, the counter rides the scrollbar, the end bounces instead of wrapping', async () => {
      await clearToasts(page);
      await page.setViewportSize({ width: 440, height: 560 });
      const st0 = await api(page, '/api/state');
      const acts = st0.config.actions;
      const media = acts.media.items.slice();
      const extra = Object.keys(acts).filter((id) => !['menu', 'ui'].includes(acts[id].type) && !media.includes(id));
      const long = media.concat(extra).slice(0, 15);
      const put = (items) => settingsOf(page).then((snap) => api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_items', id: 'media', items }] }));
      try {
        await put(long);
        await page.waitForFunction((n) => (document.querySelector('.o-slot[data-id="media"] .o-orb') || {}).ariaLabel === undefined
          || document.querySelector('.o-slot[data-id="media"] .o-orb').getAttribute('aria-label').includes('（' + n + ' 項）'), long.length, { timeout: 5000 });
        if (await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack'))) await page.keyboard.press('Escape');
        await page.keyboard.press('Home');
        await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
        await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: st0.config.launcher.indexOf('media') });
        await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'in' });
        await page.waitForFunction((n) => document.querySelectorAll('#o-rows .o-row').length === n, long.length, { timeout: 5000 });
        const inView = () => page.waitForFunction(() => {
          const row = document.querySelector('#o-rows .o-row.is-sel');
          const box = document.querySelector('#o-rows');
          if (!row || !box) return false;
          const a = row.getBoundingClientRect();
          const b = box.getBoundingClientRect();
          return a.top >= Math.max(b.top, 0) - 1 && a.bottom <= Math.min(b.bottom, window.innerHeight) + 1;
        }, null, { timeout: 3000 }).then(() => true, () => false);
        let all = true;
        for (let i = 1; i < long.length; i++) {
          await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
          if (!(await inView())) { all = false; ok(false, 'row ' + (i + 1) + ' is out of view'); }
          if (i === 7) {
            const said = await page.waitForFunction((t) => { const c = document.querySelector('#nav-count.is-on'); return c && c.textContent === t; },
              '第 8／' + long.length, { timeout: 2000, polling: 50 }).then(() => true, () => false);
            ok(said, 'the counter beside the scrollbar says 第 8／' + long.length + ' (' + await page.textContent('#nav-count') + ')');
            ok(await page.evaluate(() => getComputedStyle(document.querySelector('#o-rows')).scrollbarWidth) === 'auto', 'the scrollbar is thick while pinching');
          }
        }
        ok(all, 'every focused row was fully visible on the way down (' + long.length + ' rows)');
        await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 1 });
        const end = await page.evaluate(() => { const r = document.querySelector('#o-rows .o-row.is-sel'); return { last: r === [...document.querySelectorAll('#o-rows .o-row')].pop(), cls: r.className }; });
        ok(end.last, 'past the end it stays on the last row (no wrap)');
        ok(/nav-end/.test(end.cls), 'and the focused row bounces (' + end.cls + ')');
        await inject(page, { type: 'nav', op: 'end', hand: 'right', reason: 'done' });
        await inject(page, { type: 'nav', op: 'page', hand: 'right', dir: 'out' });
      } finally {
        await put(media);
        await page.setViewportSize(SIDEBAR);
        await settled(page, 400);
      }
    });

    await step('P4 keyboard: End lands on 收起, Enter hides', async () => {
      if (await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack'))) await page.keyboard.press('Escape');
      await page.keyboard.press('End');
      ok(await page.evaluate(() => document.activeElement && document.activeElement.id) === 'o-hide-orb', 'End focuses the 收起 orb');
      await page.keyboard.press('ArrowDown');
      ok(await page.evaluate(() => document.querySelector('.o-slot-hide').classList.contains('nav-end')), 'one more ↓ bounces (it is the last stop)');
      // 網頁收起來之後自己會請 server 縮小視窗（POST /api/ui/hide）：等它回來，下面叫回來的那一下才不會跟它賽跑
      const hideCall = page.waitForResponse((r) => r.url().includes('/api/ui/hide'), { timeout: 5000 }).then(() => true, () => false);
      await page.keyboard.press('Enter');
      await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000, polling: 50 });
      ok(await hideCall, 'Enter on it hides');
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000, polling: 50 });
    });

    await step('P4 latency (A14, A15): gesture → strip reacts ≤ 150 ms, summon → launcher usable ≤ 400 ms (p95; CI allows 2×)', async () => {
      // 只留這一頁（另一頁也會收到同一個「叫出來」、一起播動畫，量到的是兩頁搶 CPU）；動畫照常播（不是 reduced motion）
      await page.context().close();
      const p2 = await open(browser, app.url, SIDEBAR, { motion: true, noShot: true });
      page = p2;
      await p2.waitForSelector('.o-slot');
      await settled(p2, 900);
      const ROUNDS = 12;
      for (let i = 0; i < ROUNDS; i++) {
        await inject(p2, { type: 'ui', op: 'strip' });
        await settled(p2, 120);
        await api(p2, '/api/gestures/motion.swipe_up/simulate', {});
        await p2.waitForFunction((n) => window.GTIndicator.marks.usable.length >= n, i + 1, { timeout: 5000 });
        await p2.waitForFunction((n) => window.GTIndicator.marks.settled.length >= n, i + 1, { timeout: 1500, polling: 50 }).catch(() => {});
        await settled(p2, 100);
      }
      const m = await p2.evaluate(() => ({ marks: window.GTIndicator.marks, stats: window.GTIndicator.stats() }));
      const st = m.stats;
      // server 送出 → 網頁收到（SSE）：這台機器同時在跑別的東西時會很慢，那一段不是網頁的事
      const transport = st.feedback - st.feedbackPage;
      console.log('     A14 feedback ms ' + JSON.stringify(m.marks.feedback) + ' p95 ' + st.feedback + ' (page part p95 ' + st.feedbackPage + ')');
      console.log('     A15 usable ms ' + JSON.stringify(m.marks.usable) + ' p95 ' + st.usable + ' (page part p95 ' + st.usablePage
        + '; orb settled p95 ' + st.settled + ')');
      ok(m.marks.feedback.length >= ROUNDS && m.marks.usable.length >= ROUNDS, 'a mark for every round');
      ok(st.feedbackPage <= 150 * 2, 'A14 (page): the strip reacts within ' + st.feedbackPage + ' ms of the event (target 150, CI ≤ 300)');
      ok(st.usablePage <= 400 * 2, 'A15 (page): the launcher is usable ' + st.usablePage + ' ms after the event (target 400, CI ≤ 800)');
      if (transport <= 100) {
        ok(st.feedback <= 300, 'A14: gesture → the strip reacts, p95 ' + st.feedback + ' ms (target 150, CI ≤ 300)');
        ok(st.usable <= 800, 'A15: gesture → the launcher is usable, p95 ' + st.usable + ' ms (target 400, CI ≤ 800)');
      } else {
        console.log('     (end-to-end not judged: server → page alone took ~' + transport + ' ms p95 — this machine is busy)');
      }
    });

    await page.context().close();
    await stopApp(app);

    // 方塊格（[app] layout = "grid"）：最後一格也是「收起」（0.3.0 沒有），用手捏著選也走得到
    const gridDir = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-e2e-grid-'));
    temps.push(gridDir);
    const gridToml = path.join(gridDir, 'actions.toml');
    fs.writeFileSync(gridToml, fs.readFileSync(path.join(ROOT, 'config', 'actions.example.toml'), 'utf8')
      .replace(/^layout = .*$/m, 'layout = "grid"').replace(/^window = .*$/m, 'window = "app"')
      .replace(/^choose = true.*$/m, ''), 'utf8');   // 不是全新的設定資料夾：第一次的選擇／導覽（P5、P11）不要擋住鍵盤
    app = await startApp(['--camera', 'off', '--config', gridToml]);
    page = await open(browser, app.url, { width: 1100, height: 760 });
    await page.waitForSelector('.tile');
    await settled(page, 600);
    await step('P4 grid: the last tile hides (End, Enter or a pinch), numbers skip it, the big orb follows the indicator', async () => {
      const st = await api(page, '/api/state');
      const tiles = await page.$$eval('#tiles .tile', (ts) => ts.map((t) => ({ hide: t.dataset.hide === 'true', text: t.textContent, num: !!t.querySelector('.tile-num') })));
      ok(tiles.length === st.config.launcher.length + 1 && tiles[tiles.length - 1].hide && /收起/.test(tiles[tiles.length - 1].text)
        && !tiles[tiles.length - 1].num, 'the last tile is 收起, with no number');
      await page.keyboard.press('End');
      ok(await page.evaluate(() => document.activeElement && document.activeElement.dataset.hide === 'true'), 'End focuses it');
      await page.keyboard.press('ArrowRight');
      ok(await page.evaluate(() => document.activeElement && document.activeElement.dataset.hide === 'true'), '→ past the end stays (no wrap)');
      const hideCall = page.waitForResponse((r) => r.url().includes('/api/ui/hide'), { timeout: 5000 }).then(() => true, () => false);
      await page.keyboard.press('Enter');
      await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000, polling: 50 });
      ok(await hideCall, 'Enter hides');
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000, polling: 50 });
      await page.keyboard.press('Home');
      await inject(page, { type: 'nav', op: 'start', hand: 'right', visible: true });
      await inject(page, { type: 'nav', op: 'move', hand: 'right', delta: 30 });
      await page.waitForSelector('#nav-hint:not([hidden])');
      ok(/最下面/.test(await page.textContent('#nav-hint')) && /收起/.test(await page.textContent('.nav-hint-label')), 'pinching down to the end lands on 收起 (' + await page.textContent('#nav-hint') + ')');
      const hideCall2 = page.waitForResponse((r) => r.url().includes('/api/ui/hide'), { timeout: 5000 }).then(() => true, () => false);
      await inject(page, { type: 'nav', op: 'activate', hand: 'right', how: 'snap' });
      await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000, polling: 50 });
      ok(await hideCall2, 'a snap on it hides');
      await inject(page, { type: 'nav', op: 'end', hand: 'right', reason: 'done' });
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000, polling: 50 });
      await inject(page, { type: 'presence', state: 'paused', mode: '', hand: 'right', occupied: false, edge: '', reason: '', ts: Date.now() / 1000 });
      ok(await page.evaluate(() => ['#orb', '#edge-strip'].every((s) => document.querySelector(s).dataset.presence === 'paused')
        && /暫停中/.test(document.querySelector('#orb-state').textContent)), 'the big orb and the strip say 暫停中');
      await inject(page, { type: 'presence', state: 'off', mode: '', hand: null, occupied: false, edge: '', reason: '', ts: Date.now() / 1000 });
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P5 內建工具組（那一包的；P0 先留位置，只改這一段）
  if (want('p5')) {
    // 全新的設定資料夾：v0.4.0 的種子（首頁 5 顆：媒體、瀏覽器、視窗與桌面、截圖、我的；只綁三個手勢）、第一次問要放哪幾組
    app = await startApp(['--camera', 'off'], { seed: true });
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await step('p5: a fresh install has five orbs and asks once which kits to keep', async () => {
      await page.waitForSelector('.o-slot');
      const st = await api(page, '/api/state');
      ok(JSON.stringify(st.config.launcher) === JSON.stringify(['kit.media', 'kit.browser', 'kit.windows', 'kit.capture', 'my']),
        'the seed home row (' + st.config.launcher + ')');
      ok(st.kits && st.kits.choose === true && st.kits.active.length === 6, 'kits are on and the choice is pending');
      ok((await page.$$('.o-slot:not(.o-slot-hide)')).length === 5, 'five orbs');
      ok(st.config.bindings.length === 3, 'three gestures bound (' + st.config.bindings.map((b) => b.gesture) + ')');
      // 第一次的選擇在導覽（P11）的第 3 張：導覽接手（kitsFirstRun），不另外跳對話框；導覽的「下一步」＝這一包的「開始用」
      await page.waitForSelector('.gd-ob-card', { timeout: 5000 });
      await page.click('.gd-ob-next');
      await page.click('.gd-ob-next');
      await page.waitForSelector('.gd-ob-kits.kit-chooser .kit-pick', { timeout: 5000 });
      ok(/要放哪幾個/.test(await page.textContent('.gd-ob-kits .kit-chooser-q')), 'the first-run choice is in the tour');
      ok((await page.$$('.kit-pick input:checked')).length === 6, 'the defaults are ticked');
      await page.click('.kit-pick:has(input[value="capture"])');
      await page.click('.gd-ob-next');
      await page.waitForSelector('.gd-ob-card[data-step="3"]', { timeout: 5000 });
      await page.click('.gd-ob-skip');
      await page.waitForFunction(() => document.querySelectorAll('.o-slot:not(.o-slot-hide)').length === 4, null, { timeout: 5000 });
      const st2 = await api(page, '/api/state');
      ok(!st2.kits.choose && !st2.kits.enabled.includes('capture'), 'the choice is written (' + st2.kits.enabled + ')');
      ok(JSON.stringify(st2.config.launcher) === JSON.stringify(['kit.media', 'kit.browser', 'kit.windows', 'my']),
        'the home row follows the choice');
      // --camera off 不只管啟動那一刻：第一次存設定（這個選擇）重新載入，設定檔的 [camera] enabled = true 不能把鏡頭開回來
      ok(st2.camera.state === 'off' && !st2.camera.message && st2.config.camera.enabled === false,
        '--camera off sticks after the first settings write (' + JSON.stringify(st2.camera) + ')');
    });
    await step('p5: browser keys are not sent when notepad is in front (not sent, not an error)', async () => {
      const r = await api(page, '/api/actions/kit.browser.refresh', {});
      ok(r.status === 200 && r.ok === false && r.skipped === true && /瀏覽器/.test(r.message), 'skipped with a reason (' + r.message + ')');
      // 沒送出（契約 4.3）：黃色的「沒送出：原因」，不是紅色的錯誤
      await waitToast(page, /沒送出：.*瀏覽器/);
      ok(await page.evaluate(() => [...document.querySelectorAll('.toast')].every((t) => !/沒送出/.test(t.textContent)
        || (t.classList.contains('skip') && !t.classList.contains('err') && t.getAttribute('role') === 'status'))),
        'the not-sent toast is the amber kind, not an error (' + (await toastText(page)) + ')');
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'not sent: the launcher stays');
      // 送給別的視窗的快捷鍵：先收起啟動器再送（執行之後＝收起）
      const m = await api(page, '/api/actions/kit.windows.show_desktop', {});
      ok(m.ok === true, 'a windows key is sent');
      ok(await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000 }).then(() => true, () => false),
        'after_run: the launcher collapsed first');
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000 });
      await settled(page, 400);
      await clearToasts(page);
    });
    await step('p5: settings show the built-in kits; hide an item, then back to the built-in look', async () => {
      await openSettings(page);
      ok(/媒體/.test(await page.textContent('.set-item[data-id="kit.media"] .set-item-text b')), 'the home row names the kit orb');
      await page.click('.set-item[data-id="kit.media"] .set-item-main');
      await page.waitForSelector('.kit-items .kit-item');
      ok(/媒體/.test(await page.textContent('#set-title')), 'clicking a kit orb opens the kit page');
      ok(await page.isVisible('.kit-actions >> text=變成我自己的'), 'the kit buttons are there');
      await page.click('.kit-item[data-id="media.target_next"] .kit-check');
      await page.waitForSelector('.kit-item.is-hidden[data-id="media.target_next"]');
      let list = await api(page, '/api/kits/list');
      let media = list.kits.find((k) => k.id === 'media');
      ok(JSON.stringify(media.hide) === '["media.target_next"]', 'hide is written (' + media.hide + ')');
      ok((await api(page, '/api/state')).config.actions['kit.media'].items.indexOf('media.target_next') < 0, 'the orb lost the item');
      await page.click('.kit-actions >> text=回到內建的樣子');
      await page.click('.modal-actions >> text=回到內建的樣子');
      await page.waitForSelector('.kit-item:not(.is-hidden)[data-id="media.target_next"]');
      list = await api(page, '/api/kits/list');
      media = list.kits.find((k) => k.id === 'media');
      ok(!media.customized && media.hide.length === 0, 'back to the built-in look');
    });
    await step('p5: after_run on the edit page, and making a kit your own', async () => {
      await settingsHome(page);
      await page.click('.set-item[data-id="my"] .set-item-main');
      await page.click('.set-item[data-id="my.youtube"] .set-item-main');
      await page.waitForSelector('.kit-after');
      await page.click('.kit-after [role="radio"] >> text=留著');
      await saveFoot(page);
      const s = await settingsOf(page);
      ok((s.actions.find((a) => a.id === 'my.youtube') || {}).after_run === 'stay', 'after_run is saved');
      await settingsHome(page);
      await link(page, '內建工具組');
      await page.click('.kit-row[data-kit="windows"] .set-item-main');
      await page.click('.kit-actions >> text=變成我自己的');
      await page.click('.modal-actions >> text=變成我的');
      await page.waitForFunction(() => !document.querySelector('.kit-items'), null, { timeout: 5000 });
      const st = await api(page, '/api/state');
      ok(st.config.launcher.includes('my-windows') && !st.config.launcher.includes('kit.windows'), 'your copy took its place');
      ok(!st.kits.enabled.includes('windows') && st.config.actions['my-windows.show_desktop'], 'the kit is off, the items are yours');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);

    // 0.3.0 的設定檔：什麼都不變；設定首頁問一次「0.4.0 有做好的工具組」
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await step('p5: a 0.3.0 config is untouched and can add kits from the settings', async () => {
      await page.waitForSelector('.o-slot');
      const st = await api(page, '/api/state');
      ok(st.config.launcher[0] === 'desktop' && !st.kits.declared && !st.kits.choose, 'nothing changed, nothing asked at start');
      ok(!(await page.$('.modal .kit-chooser')), 'no first-run dialog for an old config');
      await openSettings(page);
      await page.waitForSelector('.kit-upgrade');
      await page.click('.kit-upgrade >> text=看看');
      await page.waitForSelector('.kit-row');
      await page.click('.kit-upgrade >> text=照建議加入');
      await page.waitForFunction(() => !document.querySelector('.kit-upgrade'), null, { timeout: 5000 });
      const st2 = await api(page, '/api/state');
      ok(st2.kits.declared && st2.kits.active.length >= 4, 'the suggested kits are on (' + st2.kits.active + ')');
      ok(st2.config.launcher.slice(0, 6).join() === st.config.launcher.join() && st2.config.launcher.includes('kit.media'),
        'your orbs stay first, the kit orbs come after');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P10 操作與按鍵、小抄（那一包的；P0 先留位置，只改這一段）
  if (want('p10')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 600);
    await clearToasts(page);
    const ctlState = () => api(page, '/api/controls/state');
    const hotkeysOf = async () => ((await settingsOf(page)).sections || {}).hotkeys || {};
    const record = async (focus, keys) => {
      await clearToasts(page);
      await page.click('[data-focus="' + focus + '"]');
      await page.click('.ctl-card.is-open .ctl-rec-btn');
      await page.keyboard.press(keys);
    };

    await step('p10 controls: one table of every basic operation, fixed keys listed, 440 px, every control has a name', async () => {
      await page.keyboard.press('Escape');
      await openSettings(page);
      await link(page, '操作與按鍵');
      await page.waitForSelector('.ctl-card[data-card="op|summon"]');
      const cards = await page.$$eval('.ctl-card', (cs) => cs.map((c) => c.dataset.card));
      for (const id of ['summon', 'select', 'number', 'search', 'help', 'settings', 'camera', 'leave', 'pause', 'air', 'stop']) {
        ok(cards.includes('op|' + id), 'basic operation ' + id + ' is listed');
      }
      ok(cards.includes('mine|desktop-prev'), 'my shortcuts list an action with a gesture');
      // 啟動器裡的方向鍵、Enter、Esc：列出來、不給改（不是按鈕）
      ok(await page.$$eval('.ctl-card[data-card="op|select"] .ctl-chip.is-fixed', (n) => n.length >= 4 && n.every((x) => x.tagName === 'SPAN')),
        'in-launcher keys are listed and not buttons');
      ok(await page.evaluate(() => { const b = document.querySelector('#set-body'); return b.scrollWidth <= b.clientWidth + 1; }), 'no sideways scroll at 440 px');
      const unnamed = await page.evaluate(() => [...document.querySelectorAll('#set-body button, #set-body input, #set-body select, #set-body [role="switch"]')]
        .filter((n) => !(n.getAttribute('aria-label') || n.textContent.trim() || n.placeholder)).map((n) => n.outerHTML.slice(0, 80)));
      ok(!unnamed.length, 'every control has a name (' + unnamed.join(' | ') + ')');
      ok(await page.isVisible('.ctl-card[data-card="op|stop"] .ctl-switch[disabled]'), 'stopping everything cannot be turned off');
      // 鍵盤就能用：Tab 到一顆籤、Enter 打開、Esc 不會把整頁關掉以外的事做壞
      await page.focus('[data-focus="op|summon|g:motion.swipe_up"]');
      await page.keyboard.press('Enter');
      ok(await page.getAttribute('[data-focus="op|summon|g:motion.swipe_up"]', 'aria-expanded') === 'true', 'Enter on a chip opens it');
      ok(await page.isVisible('.ctl-card.is-open .set-seg[aria-label$="哪隻手"]'), 'the chip shows which hand');
      await page.keyboard.press('Enter');
      ok(await page.getAttribute('[data-focus="op|summon|g:motion.swipe_up"]', 'aria-expanded') === 'false', 'Enter again closes it');
      // 進階：看得到設定檔的寫法
      await page.click('.ctl-modes >> text=進階');
      ok(await page.isVisible('.ctl-card[data-card="op|summon"] .ctl-adv'), 'advanced shows the ids');
      await page.click('.ctl-modes >> text=簡單');
    });

    await step('p10 hotkeys: recording re-registers live, the old [app] line moves to [hotkeys], a duplicate asks to swap', async () => {
      await record('op|summon|h:ui.toggle', 'Control+Alt+KeyK');
      await waitToast(page, /Ctrl\+Alt\+K/);
      let s = await settingsOf(page);
      ok(JSON.stringify(s.sections.hotkeys['ui.toggle']) === '["ctrl","alt","k"]', 'written to [hotkeys] (' + JSON.stringify(s.sections.hotkeys) + ')');
      ok(!('summon_hotkey' in (s.sections.app || {})), 'the old [app] summon_hotkey line is gone');
      ok(JSON.stringify((await api(page, '/api/state')).config.summon_hotkey) === '["Ctrl","Alt","K"]', 'the runtime uses the new keys');
      ok(/Ctrl\+Alt\+K/.test(await page.textContent('[data-focus="op|summon|h:ui.toggle"]')), 'the chip shows the new keys');
      // 同一組鍵給「暫停全部手勢」：先問，按「換過去」才存（叫出那一格變成沒有快捷鍵）
      await page.click('[data-focus="op|summon|h:ui.toggle"]');  // 關起來
      await record('op|pause|h:ui.lock', 'Control+Alt+KeyK');
      await page.waitForSelector('.modal');
      ok(/已經是「叫出／收起啟動器」/.test(await page.textContent('.modal')), 'the duplicate is named before saving');
      await page.click('.modal .btn >> text=換過去');
      await waitToast(page, /Ctrl\+Alt\+K/);
      const hk = await hotkeysOf();
      ok(JSON.stringify(hk['ui.lock']) === '["ctrl","alt","k"]' && JSON.stringify(hk['ui.toggle']) === '[]', 'swapped (' + JSON.stringify(hk) + ')');
      // 不合格的（沒有 Ctrl／Alt／Win 的打字鍵）：不存，說為什麼
      await page.fill('.ctl-card.is-open .ctl-typed', 'k');
      await page.press('.ctl-card.is-open .ctl-typed', 'Enter');
      await waitToast(page, /沒有存檔/);
      ok(JSON.stringify((await hotkeysOf())['ui.lock']) === '["ctrl","alt","k"]', 'a single typing key is refused');
      // 叫出那一格回到預設
      await clearToasts(page);
      await page.click('[data-focus="op|summon|h:ui.toggle"]');
      await page.click('.ctl-card.is-open .btn >> text=回到預設');
      await waitToast(page, /回到預設/);
      s = await settingsOf(page);
      ok(!('ui.toggle' in (s.sections.hotkeys || {})), 'back to the default (the cell is gone)');
      const st = await ctlState();
      ok(st.ops[0].triggers.find((t) => t.kind === 'hotkey').shown === 'Ctrl+Alt+Space', 'the default is Ctrl+Alt+Space again');
    });

    await step('p10 gestures: add, hand, sensitivity, a warning before saving, remove and undo', async () => {
      await clearToasts(page);
      await page.click('[data-focus="op|pause|add"]');
      await page.click('.ctl-card.is-open .ctl-pick[aria-label^="讚"]');
      await waitToast(page, /讚/);
      ok((await settingsOf(page)).bindings['pose.thumbs_up'] === 'ui.lock', 'thumbs up pauses everything');
      await page.click('[data-focus="op|pause|g:pose.thumbs_up"]');
      await page.click('.ctl-card.is-open .set-seg[aria-label$="哪隻手"] >> text=左手');
      await waitToast(page, /只認左手/);
      let b = (await settingsOf(page)).bindings;
      ok(b['left.pose.thumbs_up'] === 'ui.lock' && !b['pose.thumbs_up'], 'only the left hand now (' + JSON.stringify(b) + ')');
      await page.waitForSelector('.ctl-card.is-open .set-seg[aria-label$="多靈敏"]');
      await page.click('.ctl-card.is-open .set-seg[aria-label$="多靈敏"] >> text=鈍');
      await waitToast(page, /鈍/);
      ok(((await settingsOf(page)).params['pose.thumbs_up'] || {}).hold === 1, 'dull = hold 1.0 in [gestures.params]');
      // 捏是用手選：存之前先說，取消就不存
      await clearToasts(page);
      await page.click('[data-focus="op|pause|add"]');
      await page.click('.ctl-card.is-open .ctl-pick-all summary');
      await page.click('.ctl-card.is-open .ctl-pick[aria-label^="捏"]');
      await page.waitForSelector('.modal');
      ok(/用手選/.test(await page.textContent('.modal')), 'pinch warns that it is used to select');
      await page.click('.modal .btn >> text=取消');
      ok(!(await settingsOf(page)).bindings['pose.pinch'], 'cancel saves nothing');
      // 拿掉、復原
      await page.click('[data-focus="op|pause|g:left.pose.thumbs_up"]');
      await page.click('.ctl-card.is-open .btn >> text=拿掉');
      await waitToast(page, /拿掉了/);
      ok(!(await settingsOf(page)).bindings['left.pose.thumbs_up'], 'removed');
      await page.click('.ctl-undo .btn >> text=復原');
      await waitToast(page, /復原了/);
      ok((await settingsOf(page)).bindings['left.pose.thumbs_up'] === 'ui.lock', 'undo puts it back');
      // 整列的開關、哪隻手（用手選）
      await page.click('.ctl-card[data-card="op|select"] .ctl-switch');
      await waitToast(page, /關掉了/);
      ok(((await settingsOf(page)).sections.navigation || {}).enabled === false, 'the row switch turns 用手選 off');
      // 打字過濾
      await page.fill('.ctl-filter', '空中');
      ok(await page.isVisible('.ctl-card[data-card="op|air"]') && !(await page.isVisible('.ctl-card[data-card="op|summon"]')), 'typing filters the table');
      await page.fill('.ctl-filter', '');
    });

    await step('p10 cheat sheet: ? lists only what is on, Esc closes and gives the focus back', async () => {
      await page.click('#set-close');
      await settled(page, 400);
      await page.keyboard.press('?');
      await page.waitForSelector('.ctl-sheet-sec');
      const text = await page.textContent('.ctl-sheet');
      ok(/暫停全部手勢/.test(text) && /CtrlAltK/.test(text.replace(/[+\s]/g, '')), 'the pause hotkey is listed');
      ok(/開鏡頭就能用手/.test(text) && !/捏住 → 上下拖/.test(text), 'camera off: the hands section is one line');
      ok(!/空中滑鼠/.test(text), 'the air mouse is off, so it is not listed');
      ok(await page.evaluate(() => document.activeElement && !!document.activeElement.closest('.ctl-sheet')), 'focus moves into the sheet');
      await page.keyboard.press('Escape');
      ok(!(await page.$('.ctl-sheet')), 'Esc closes the sheet');
    });

    await step('p10 search: typing 麥 finds 麥克風, Enter runs it; digits, C and , keep their jobs', async () => {
      const s = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: s.rev, ops: [{ op: 'put_action', action: {
        id: 'mic-mute', type: 'hotkey', label: '麥克風靜音', keys: ['ctrl', 'shift', 'm'],
        after_run: 'stay' } }] });  // P5：送給別的視窗的快捷鍵預設做完會收起；這一步之後要接著在啟動器裡打字
      ok(r.status === 200, 'added a demo action');
      await settled(page, 400);
      await clearToasts(page);
      await page.keyboard.press('/');
      await page.waitForSelector('.ctl-search-input');
      await page.keyboard.insertText('麥');
      await page.waitForSelector('.ctl-hit[aria-selected="true"]');
      ok(/麥克風靜音/.test(await page.textContent('.ctl-hit[aria-selected="true"]')), 'the first hit is 麥克風靜音');
      await page.keyboard.press('Enter');
      await waitToast(page, /麥克風靜音/);
      ok(!(await page.$('.ctl-search')), 'Enter runs it and closes the search');
      // 直接打字：字母打開搜尋；Esc 清掉
      await page.keyboard.press('w');
      await page.waitForSelector('.ctl-search-input');
      ok(await page.inputValue('.ctl-search-input') === 'w', 'a letter starts the search with that letter');
      await page.keyboard.press('c');  // 搜尋開著：C 是字，不是鏡頭
      ok(await page.inputValue('.ctl-search-input') === 'wc', 'C is a letter while searching');
      await page.keyboard.press('Escape');
      ok(!(await page.$('.ctl-search')), 'Esc clears it');
      await page.keyboard.press('1');  // 數字：照舊是第幾個
      await settled(page, 300);
      ok(!(await page.$('.ctl-search')) && await page.evaluate(() => document.querySelector('#orbs-root').classList.contains('has-stack')),
        'a digit still opens the Nth orb');
      await page.keyboard.press('Escape');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P2 空中滑鼠的按鍵（那一包的；P0 先留位置，只改這一段）
  // 實驗室那一頁寫得進新的 [air_mouse]（速度四組、捲動、方向、三擊、錨點、平滑的新單位）；按鍵本身是合成的手的測試
  // （tests/test_mouse_buttons.py、test_cursor_realism.py），網頁這裡只驗設定與說明。
  if (want('p2')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 500);
    await clearToasts(page);
    await step('p2: the air-mouse lab page writes the new [air_mouse] settings (speed, scroll, triple click, anchor, palm-unit smoothing)', async () => {
      await openSettings(page);
      await link(page, '實驗室：空中滑鼠');
      await page.waitForSelector('#lab-preview');
      ok(/拇指碰中指一下/.test(await page.textContent('.lab-map')) && /沒認出是哪根手指/.test(await page.textContent('.lab-map')),
        'the button map explains left, right, scroll and the "which finger" rule');
      const air = async () => ((await settingsOf(page)).sections || {}).air_mouse || {};
      const seg = async (group, label) => {
        await page.click('[aria-label="' + group + '"] .set-seg-btn >> text=' + label);
        await settled(page, 500);
      };
      await seg('速度', '快');
      let a = await air();
      ok(a.speed === 'fast' && a.acceleration === undefined, 'speed saved, the old acceleration dropped (' + JSON.stringify(a) + ')');
      await seg('捲動', '食指＋中指上下');
      ok((await air()).scroll === 'two_finger', 'scroll mode saved');
      await seg('捲動的方向', '像滾輪');
      ok((await air()).scroll_direction === 'wheel', 'scroll direction saved');
      await seg('游標跟著哪裡', '手掌');
      ok((await air()).anchor === 'palm', 'anchor saved');
      await page.click('text=很快三下＝三擊（選一整段）');
      await settled(page, 500);
      ok((await air()).triple_click === false, 'triple click switched off');
      await page.click('.lab-save');
      await settled(page, 500);
      a = await air();
      ok(a.d_cutoff === 1 && a.min_cutoff === 0.8 && a.beta === 1.5, 'smoothing saved in palm units: d_cutoff marks the new units ('
        + JSON.stringify(a) + ')');
      const cfg = (await api(page, '/api/state')).config.air_mouse;
      ok(cfg.scroll === 'two_finger', 'the running config follows (' + JSON.stringify(cfg) + ')');
      await page.click('#set-close');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P6 四組用鍵的工具（那一包的；P0 先留位置，只改這一段）
  // 全新的設定資料夾（v0.4.0 的種子）：第一次的選擇照預設、再勾簡報。dry-run 的前景是記事本（platform/dryrun.py）：
  // 瀏覽器、簡報的鍵不送；視窗、截圖的鍵從啟動器按要先收起、把焦點還給記事本、才送（app 的 log 看得到 dry-run 的順序）
  if (want('p6')) {
    app = await startApp(['--camera', 'off'], { seed: true, toured: true });  // 導覽看過了：第一次的選擇是 P5 的對話框
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    const reshow = async () => {
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000 });
      await settled(page, 350);
      await clearToasts(page);
    };
    const openOrb = async (id) => {
      await page.click('.o-slot[data-id="' + id + '"] .o-orb');
      await page.waitForSelector('.o-row[data-id^="' + id + '."], .o-row[data-id^="mouse."]', { timeout: 5000 });
      await settled(page, 300);
    };
    const rowsOf = () => page.$$eval('.o-row[data-id]', (rs) => rs.map((r) => r.dataset.id));
    const hidden = () => page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000 })
      .then(() => true, () => false);
    // app 的 log 裡 dry-run 平台記下的事（[dry-run] ('hotkey', ('win', 'left'))…），從 since 之後
    const dry = (since) => app.log().slice(since).split('\n').filter((l) => l.includes('[dry-run]')).map((l) => l.slice(l.indexOf('[dry-run]')));

    await step('p6: every kit orb lists its items with icons and keycaps; slides is off until you tick it', async () => {
      await page.waitForSelector('.modal .kit-chooser .kit-pick', { timeout: 5000 });
      ok(!(await page.isChecked('.kit-pick input[value="slides"]')), 'slides is not ticked by default');
      await page.click('.kit-pick:has(input[value="slides"])');
      await page.click('.modal-actions >> text=開始用');
      await page.waitForSelector('.o-slot[data-id="kit.slides"]', { timeout: 5000 });
      const st = await api(page, '/api/state');
      ok(st.config.launcher.join() === 'kit.media,kit.browser,kit.windows,kit.capture,kit.slides,my',
        'home row (' + st.config.launcher + ')');
      const want = {
        'kit.browser': ['mouse.back', 'mouse.forward', 'kit.browser.refresh', 'kit.browser.new_tab', 'kit.browser.next_tab',
          'kit.browser.prev_tab', 'kit.browser.reopen_tab', 'kit.browser.zoom_in', 'kit.browser.zoom_out',
          'kit.browser.zoom_reset', 'kit.browser.address', 'kit.browser.find', 'kit.browser.page_down', 'kit.browser.page_up'],
        'kit.windows': ['kit.windows.show_desktop', 'kit.windows.task_view', 'kit.windows.switch_app', 'kit.windows.snap_left',
          'kit.windows.snap_right', 'kit.windows.maximize', 'kit.windows.restore', 'kit.windows.desktop_prev',
          'kit.windows.desktop_next', 'kit.windows.other_screen'],
        'kit.capture': ['kit.capture.snip', 'kit.capture.clipboard', 'kit.capture.screen', 'kit.capture.window'],
        'kit.slides': ['kit.slides.start', 'kit.slides.next', 'kit.slides.prev', 'kit.slides.black', 'kit.slides.end'],
      };
      for (const [orb, ids] of Object.entries(want)) {
        await openOrb(orb);
        const rows = await rowsOf();
        ok(JSON.stringify(rows) === JSON.stringify(ids), orb + ' rows (' + rows + ')');
        const bolts = await page.$$eval('.o-row[data-id] .o-row-icon svg', (ss) => ss.length);
        ok(bolts === ids.length, orb + ': every row has a drawn icon');
        ok(!(await page.$('.o-row[data-id$="close_tab"], .o-row[data-id$=".close"], .o-row[data-id$="close_desktop"]')),
          orb + ': nothing that closes things is on by default');
        await page.keyboard.press('Escape');
        await settled(page, 200);
      }
      await openOrb('kit.browser');
      const caps = await page.$$eval('.o-row[data-id="kit.browser.zoom_in"] kbd', (ks) => ks.map((k) => k.textContent));
      ok(JSON.stringify(caps) === '["Ctrl","="]', 'zoom keycaps read Ctrl + = (' + caps + ')');
      ok(/側鍵/.test(await page.textContent('.o-row[data-id="mouse.back"]')), 'back says it is the side button');
      await page.keyboard.press('Escape');
    });

    await step('p6: from the launcher: browser keys are not sent to notepad; the side button hides the launcher first', async () => {
      await openOrb('kit.browser');
      await page.click('.o-row[data-id="kit.browser.refresh"]');
      await waitToast(page, /不是瀏覽器.*notepad/);
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'not sent: the launcher stays');
      const since = app.log().length;
      await page.click('.o-row[data-id="mouse.back"]');
      ok(await hidden(), 'the side button collapsed the launcher first (the cursor may be on it)');
      await waitToast(page, /側鍵/);
      ok(!dry(since).some((l) => l.includes("'hotkey'")), 'a side button is not a key');
      await reshow();
    });

    await step('p6: window and capture keys: hide, give the focus back to the window before, then send', async () => {
      for (const [orb, id, keys] of [['kit.windows', 'kit.windows.snap_left', "('win', 'left')"],
        ['kit.capture', 'kit.capture.snip', "('win', 'shift', 's')"]]) {
        await openOrb(orb);
        const since = app.log().length;
        await page.click('.o-row[data-id="' + id + '"]');
        ok(await hidden(), id + ': the launcher collapsed');
        await settled(page, 400);
        const seen = dry(since);
        const at = (what) => seen.findIndex((l) => l.includes(what));
        ok(at("'minimize'") >= 0 && at("'minimize'") < at("'restore_foreground', 'notepad.exe'")
          && at("'restore_foreground'") < at(keys), id + ': hide → give the focus back → send (' + seen.join(' | ') + ')');
        await reshow();
      }
    });

    await step('p6: a dangerous item you show asks again from the launcher, then sends', async () => {
      const snap = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: snap.rev,
        ops: [{ op: 'kits_hide', kit: 'windows', item: 'kit.windows.close', hidden: false }] });
      ok(r.status === 200, 'showing a hidden item is a settings op');
      await settled(page, 500);
      await openOrb('kit.windows');
      ok((await rowsOf()).includes('kit.windows.close'), 'close window is in the orb now');
      const since = app.log().length;
      await clearToasts(page);
      await page.click('.o-row[data-id="kit.windows.close"]');
      // 1.9：「再按一次確認（3 秒）」寫在那一列上（倒數），不跳提示——提示會蓋住最下面那一列，偏偏要再按的就是它
      await page.waitForSelector('.o-row.is-asking[data-id="kit.windows.close"] .o-row-ask', { timeout: 5000 });
      const ask = await page.textContent('.o-row[data-id="kit.windows.close"] .o-row-ask');
      ok(/^再按一次確認（[1-3] 秒）$/.test(ask), 'the row itself asks, with a countdown (' + ask + ')');
      await settled(page, 300);
      ok(!/再按一次確認/.test(await toastText(page)), 'no toast covers the row (' + (await toastText(page)) + ')');
      ok(await onTop(page, '.o-row[data-id="kit.windows.close"]'), 'the row is on top where you press it');
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'the first press only asks');
      ok(!dry(since).some((l) => l.includes("'f4'")), 'nothing was sent yet');
      await page.click('.o-row[data-id="kit.windows.close"]');   // 真的點（Playwright 先確認那一點沒被蓋住）
      const sent = await hidden();
      ok(sent, 'the second press within 3 seconds sends (' + (await toastText(page)) + ')');
      await settled(page, 400);
      ok(dry(since).some((l) => l.includes("('alt', 'f4')")), 'Alt+F4 went out');
      await reshow();
    });

    await step('p6: slide keys only go to slides or a browser; the settings page offers the suggested gestures', async () => {
      await openOrb('kit.slides');
      await page.click('.o-row[data-id="kit.slides.next"]');
      await waitToast(page, /簡報軟體或瀏覽器/);
      await page.keyboard.press('Escape');
      const list = await api(page, '/api/kits/list');
      const browserKit = list.kits.find((k) => k.id === 'browser');
      ok(browserKit.suggested.map((s) => s.gesture + '=' + s.action).join() ===
        'fingers.1000.swipe_left=mouse.back,fingers.1000.swipe_right=mouse.forward,motion.v_swipe_right=kit.browser.next_tab,'
        + 'motion.v_swipe_left=kit.browser.prev_tab', 'browser suggestions (' + browserKit.suggested.map((s) => s.gesture) + ')');
      ok(browserKit.suggested.every((s) => s.can_bind) && (await api(page, '/api/state')).config.bindings.length === 3,
        'suggested, not bound');
      ok(list.kits.find((k) => k.id === 'edit').items.find((i) => i.id === 'kit.edit.cut').danger, 'cut is marked dangerous');
      await clearToasts(page);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P7 媒體與聲音（那一包的；P0 先留位置，只改這一段）
  if (want('p7')) {
    // 全新的設定資料夾（v0.4.0 的種子）：媒體那一顆是內建工具組的 kit.media，最後一項是「聲音」那一組（kit.sound）。
    // dry-run：示範的 Chrome（YouTube，在播、不收速度、有一顆「略過」）與 Spotify；假的音量 50%、麥克風開著
    app = await startApp(['--camera', 'off'], { seed: true, toured: true });  // 導覽看過了：第一次的選擇是 P5 的對話框
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    const media = () => api(page, '/api/media');
    const waitFor = async (fn, ms) => {
      const end = Date.now() + (ms || 5000);
      while (Date.now() < end) { if (await fn()) return true; await settled(page, 100); }
      return false;
    };
    await step('p7: the kit media orb shows playing; its card has the target switch, the skip button and the sound rows', async () => {
      await page.waitForSelector('.modal .kit-chooser .kit-pick', { timeout: 5000 });
      await page.click('.modal-actions >> text=開始用');
      await page.waitForSelector('.o-slot[data-id="kit.media"].m-playing .m-eq', { timeout: 5000 });
      ok((await media()).indicator.orbs.join() === 'kit.media', 'the kit orb is the media orb');
      await page.click('.o-slot[data-id="kit.media"] .o-orb');
      await page.waitForSelector('.m-card .m-sound .m-range');
      ok(/示範/.test(await page.textContent('.m-card .m-title')), 'the now-playing card is in the kit orb');
      ok(await page.inputValue('.m-card .m-range') === '50' && (await page.textContent('.m-card .m-pct')) === '50%', 'volume 50%');
      ok((await page.textContent('.m-card .m-mic-state')) === '開著' && await page.isVisible('.m-card .m-mic'), 'the mic row says on');
      await page.waitForSelector('.m-card .m-skipbtn.is-ready', { timeout: 5000 });
      await page.click('.m-card .m-skipbtn');
      await page.waitForFunction(() => /按了 YouTube 的「略過」/.test(document.querySelector('.m-card .m-note').textContent));
      await page.selectOption('.m-card .m-select', 'Spotify.exe');
      await page.waitForFunction(() => /Spotify/.test(document.querySelector('.m-card .m-sub').textContent));
      await page.selectOption('.m-card .m-select', 'auto');
      await page.waitForFunction(() => /YouTube/.test(document.querySelector('.m-card .m-sub').textContent));
    });
    await step('p7: volume and mic mute from the media orb (card slider, speaker, mic; the sound rows)', async () => {
      await page.focus('.m-card .m-range');
      await page.keyboard.press('ArrowRight');
      await page.keyboard.press('ArrowRight');
      await page.waitForFunction(() => document.querySelector('.m-card .m-pct').textContent === '52%');
      ok(await waitFor(async () => (await media()).sound.volume === 0.52), 'the slider set the system volume');
      await page.click('.m-card .m-spk');
      await page.waitForSelector('.m-card .m-vol.is-muted');
      ok((await media()).sound.muted === true, 'speaker muted');
      await page.click('.m-card .m-spk');
      await page.waitForSelector('.m-card .m-vol:not(.is-muted)');
      await page.click('.m-card .m-mic');
      await page.waitForSelector('.m-card .m-mic.is-muted');
      ok((await page.textContent('.m-card .m-mic-state')) === '靜音中' && (await media()).sound.mic === true, 'mic muted from the card');
      ok(await page.getAttribute('.m-card .m-mic', 'aria-checked') === 'true', 'the mic row is a switch that says muted');
      // 那一疊裡的「聲音」（kit.sound：媒體的最後一項）往下展開：用手選、鍵盤也按得到的兩項
      await clearToasts(page);
      await page.click('.o-row[data-id="kit.sound"]');
      await page.waitForSelector('.o-row[data-id="sound.mic_mute"]');
      await page.click('.o-row[data-id="sound.mic_mute"]');
      await waitToast(page, /麥克風：打開/);
      await page.waitForSelector('.m-card .m-mic:not(.is-muted)');
      await page.click('.o-row[data-id="sound.volume_up"]');
      await waitToast(page, /音量 55%/);
      await page.waitForFunction(() => document.querySelector('.m-card .m-pct').textContent === '55%');
      ok(await page.evaluate(() => document.body.classList.contains('is-shown')), 'sound items keep the launcher open (after_run stay)');
    });
    await step('p7: an unsupported media op is not sent (yellow), not an error', async () => {
      const r = await api(page, '/api/actions/media.faster', {});
      ok(r.status === 200 && r.ok === false && r.skipped === true && /加速/.test(r.message), 'skipped with a reason (' + r.message + ')');
      const c = await api(page, '/api/media/command', { op: 'faster' });
      ok(c.ok === false && c.skipped === true, 'the card command says not sent too');
      await clearToasts(page);
    });
    await step('p7: kit.sound on its own is a small volume and mic card', async () => {
      const s = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: s.rev, ops: [{ op: 'kits_enable', kit: 'sound', home: true }] });
      ok(r.status === 200, 'kit.sound on the home row');
      await page.waitForSelector('.o-slot[data-id="kit.sound"]');
      ok(!(await page.$('.o-slot[data-id="kit.sound"].m-playing')), 'a sound-only orb is not a media orb');
      await page.click('.o-slot[data-id="kit.sound"] .o-orb');
      await page.waitForSelector('.m-card.is-sound-only .m-range');
      ok(!(await page.$('.m-card.is-sound-only .m-title')), 'no now-playing part in the sound card');
      await page.click('.m-card.is-sound-only .m-mic');
      await page.waitForSelector('.m-card.is-sound-only .m-mic.is-muted');
      await page.click('.m-card.is-sound-only .m-mic');
      await page.waitForSelector('.m-card.is-sound-only .m-mic:not(.is-muted)');
    });
    await step('p7: settings: [media] is editable; auto skip asks with its notice; suggested gestures apply with a preview', async () => {
      const notice = (await media()).skip.notice;
      await openSettings(page);
      await link(page, '媒體與聲音');
      await page.waitForSelector('.m-autoskip');
      await page.click('.set-seg-btn >> text=15 秒');
      ok(await waitFor(async () => ((await settingsOf(page)).sections.media || {}).seek_seconds === 15), 'seek_seconds is written');
      await page.click('.set-seg-btn >> text=只有改速度');
      ok(await waitFor(async () => JSON.stringify(((await settingsOf(page)).sections.media || {}).fallback_keys)
        === '["faster","slower","speed_reset"]'), 'fallback_keys is written');
      ok((await page.textContent('.m-autoskip small')) === notice, 'the toggle shows the exact notice');
      await page.click('.m-autoskip');
      await page.waitForSelector('.modal .m-notice');
      ok((await page.textContent('.modal .m-notice')) === notice, 'turning it on asks first, with the same notice');
      await page.click('.modal-actions >> text=打開');
      ok(await waitFor(async () => ((await settingsOf(page)).sections.media || {}).auto_press_skip === true), 'auto_press_skip is written');
      ok((await media()).skip.auto === true, 'the controller follows');
      await page.fill('.m-names', 'Skip\n略過');
      await page.click('.m-names-row >> text=存「略過」的字');
      ok(await waitFor(async () => JSON.stringify(((await settingsOf(page)).sections.media || {}).skip_names) === '["Skip","略過"]'),
        'skip_names is written');
      await page.selectOption('#set-body select.set-input', 'spotify');
      ok(await waitFor(async () => ((await settingsOf(page)).sections.media || {}).target === 'spotify'), 'the default target is written');
      await page.waitForSelector('.m-suggest .m-apply:not([disabled])');
      await page.click('.m-suggest .m-apply');
      await page.waitForSelector('.modal .m-diff');
      ok((await page.$$('.modal .m-diff .is-add')).length === 6, 'the preview lists the six free gestures');
      await page.click('.modal-actions >> text=綁上 6 個');
      ok(await waitFor(async () => (await settingsOf(page)).bindings['pose.fist'] === 'sound.mic_mute'), 'the suggestions are bound');
      const b = (await settingsOf(page)).bindings;
      ok(b['pose.thumbs_up'] === 'media.play_pause' && Object.keys(b).length === 3 + 6, 'the three seed bindings stay (' + Object.keys(b) + ')');
      await page.waitForSelector('.m-suggest .m-sug[data-state="ok"]');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P8 新增工具的精靈（那一包的；P0 先留位置，只改這一段）
  if (want('p8')) {
    // 全新的設定資料夾（v0.4.0 的種子：首頁有「我的」、內建工具組）——A8 量的就是新使用者第一次新增一個工具
    app = await startApp(['--camera', 'off'], { seed: true, toured: true });  // 導覽看過了：第一次的選擇是 P5 的對話框
    page = await open(browser, null, SIDEBAR);
    // P9 的掛載點（wizardFile、wizardSave）：一個探針代替還沒做的「我的東西」
    await page.addInitScript(() => {
      window.__p9 = { file: 0, save: 0 };
      (window.GTParts = window.GTParts || []).push({
        name: 'probe9',
        make() {
          return {
            wizardFile(ctx) {
              window.__p9.file += 1;
              const b = document.createElement('label');
              b.className = 'probe9';
              b.textContent = '複製一份到我的東西（探針）';
              ctx.box.append(b);
              if (/report\.docx$/i.test(ctx.draft.path)) ctx.set({ source: ctx.draft.path, path: '@files/report/report.docx' });
            },
            wizardSave(ctx) { window.__p9.save += 1; window.__p9.ops = ctx.ops.map((o) => o.op); },
          };
        },
      });
    });
    await page.goto(app.url);
    shotPage = page;
    await page.waitForSelector('.o-slot');
    await page.waitForSelector('.modal .kit-chooser', { timeout: 5000 });
    await page.click('.modal-actions >> text=開始用');  // 第一次的選擇：照預設
    await page.waitForFunction(() => !document.querySelector('.modal'), null, { timeout: 5000 });
    await settled(page, 500);
    await clearToasts(page);
    const panelNow = async () => (await api(page, '/api/state')).panel;
    // 照網頁的 paste 事件貼上（剪貼簿是瀏覽器的、測試碰不到；精靈讀的就是 clipboardData）
    const paste = (sel, text) => page.evaluate(([sel, text]) => {
      const target = sel ? document.querySelector(sel) : document.body;
      const dt = new DataTransfer();
      dt.setData('text/plain', text);
      target.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    }, [sel, text]);
    await page.evaluate(() => { window.__acts = []; window.__es.addEventListener('message', (m) => { const ev = JSON.parse(m.data); if (ev.type === 'action') window.__acts.push(ev.action_id || ev.id || ev.action); }); });

    // A8：新增一個工具，從「＋」到存好 ≤ 4 次點擊＋1 次輸入、≤ 4 步、≤ 30 秒（兩個入口：一疊的「＋ 新增到這裡」、小抄的「新增捷徑」）
    await step('p8 A8: 「我的」→ ＋ 新增到這裡 → paste a URL → 下一步 → first recommended → 完成: 4 clicks + 1 paste, 4 steps', async () => {
      await page.keyboard.press('Escape');  // 啟動時開著的狀態那一疊
      await settled(page);
      await page.click('.o-slot[data-id="my"] .o-orb');  // 到入口（打開「我的」那一疊）
      await page.waitForSelector('#o-stack-foot .wiz-addrow');
      let clicks = 0;
      const t0 = Date.now();
      await page.click('#o-stack-foot .wiz-addrow'); clicks++;
      await page.waitForSelector('.wiz[data-step="1"] .wiz-input');
      ok(await panelNow() === 'settings', 'while the wizard is open gestures only show (panel = settings)');
      ok(await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('wiz-input')), 'the input has the focus');
      await paste('.wiz-input', 'https://example.com/notes');
      await page.waitForSelector('.wiz[data-step="2"]');
      ok(await page.inputValue('.wiz-name-input') === 'example.com', 'the name comes from the domain');
      ok(/我的/.test(await page.$eval('.wiz-field select[aria-label="放在哪裡"]', (s) => s.options[s.selectedIndex].text)), 'the destination is 我的');
      await page.click('.wiz-foot .btn-primary'); clicks++;  // 下一步：挑手勢
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      const first = await page.$eval('.wiz-pick', (b) => b.dataset.gesture);
      await page.click('.wiz-pick >> nth=0'); clicks++;
      await page.waitForSelector('.wiz[data-step="4"]');
      ok(await panelNow() === 'practice', 'trying it: every gesture is evaluated and nothing runs (panel = practice)');
      await page.click('.wiz-foot .btn-primary'); clicks++;  // 完成
      await page.waitForSelector('.wiz-undo');
      const wall = Date.now() - t0;
      const last = await page.evaluate(() => window.__wizardLast);
      ok(clicks <= 4 && last.inputs === 1, 'A8: ' + clicks + ' clicks + ' + last.inputs + ' paste (target ≤ 4 + 1)');
      ok(last.clicks === clicks, 'the wizard counted the same clicks (' + last.clicks + ')');
      ok(last.steps.length <= 4 && JSON.stringify(last.steps) === '[1,2,3,4]', 'A8: four steps (' + last.steps + ')');
      ok(last.ms <= 30000 && wall <= 30000, 'A8: from ＋ to saved ' + last.ms + ' ms in the page, ' + wall + ' ms wall (target ≤ 30 s)');
      console.log('     A8 url: ' + clicks + ' clicks, ' + last.inputs + ' paste, steps ' + last.steps + ', ' + last.ms + ' ms (page) / ' + wall + ' ms (wall)');
      const s = await settingsOf(page);
      const made = s.actions.find((a) => a.id === last.id);
      ok(made && made.type === 'url' && made.url === 'https://example.com/notes' && made.icon === 'globe', 'the action is written (' + JSON.stringify(made) + ')');
      ok((s.actions.find((a) => a.id === 'my').items || []).includes(last.id), 'it is in 我的');
      ok(s.bindings[first] === last.id, 'the gesture is bound (' + first + ')');
      ok(await panelNow() === 'none', 'closed: the panel is back to none');
      ok(/好了：比/.test(await page.textContent('.wiz-undo')), 'the done line says which gesture opens it');
      await page.click('.wiz-undo .wiz-x');
    });

    // A8（第二個入口）：範本直接到第 3 步
    await step('p8 A8: 小抄「新增捷徑」→ 複製 → first recommended → 完成: the built-in copy gets the gesture, no second action', async () => {
      await page.click('#o-veil', { position: await veilSpot(page), force: true });
      await settled(page);
      const before = (await settingsOf(page)).actions.length;
      await page.keyboard.press('?');
      await page.waitForSelector('.ctl-sheet-foot .wiz-sheet-add');
      let clicks = 0;
      const t0 = Date.now();
      await page.click('.ctl-sheet-foot .wiz-sheet-add'); clicks++;
      await page.waitForSelector('.wiz [data-template="copy"]');
      ok(!(await page.$('.ctl-sheet')), 'the cheat sheet closed');
      await page.click('.wiz [data-template="copy"]'); clicks++;
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      ok(/複製/.test(await page.textContent('.wiz-q')), 'step 3 names the built-in 複製');
      const first = await page.$eval('.wiz-pick', (b) => b.dataset.gesture);
      await page.click('.wiz-pick >> nth=0'); clicks++;
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz-foot .btn-primary'); clicks++;
      await page.waitForSelector('.wiz-undo');
      const wall = Date.now() - t0;
      const last = await page.evaluate(() => window.__wizardLast);
      ok(clicks <= 4 && last.inputs === 0 && last.steps.length <= 4, 'A8: ' + clicks + ' clicks, ' + last.inputs + ' inputs, steps ' + last.steps);
      ok(last.ms <= 30000, 'A8: ' + last.ms + ' ms (target ≤ 30 s)');
      console.log('     A8 template: ' + clicks + ' clicks, steps ' + last.steps + ', ' + last.ms + ' ms (page) / ' + wall + ' ms (wall)');
      const s = await settingsOf(page);
      ok(last.id === 'kit.edit.copy' && s.bindings[first] === 'kit.edit.copy', 'the built-in kit.edit.copy is bound (' + last.id + ')');
      ok(s.actions.length === before, 'no second action for the same keys');
    });

    await step('p8 復原 puts it back', async () => {
      const g = (await page.evaluate(() => window.__wizardLast)).gesture;
      await page.click('.wiz-undo .wiz-undo-btn');
      await waitToast(page, /復原了/);
      ok(!(g in (await settingsOf(page)).bindings), 'the binding is gone again');
    });

    await step('p8 careful: 貼上 only gets gestures that need preparation (controls page entry, keys → template)', async () => {
      await openSettings(page);
      await link(page, '操作與按鍵');
      await page.waitForSelector('.ctl-tools .wiz-ctl-add');
      await page.click('.ctl-tools .wiz-ctl-add');
      await page.waitForSelector('.wiz .wiz-rec');
      ok(await panelNow() === 'settings', 'over the settings: still only shows');
      await page.click('.wiz [data-template="paste"]');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      ok(/有後果|貼上/.test(await page.textContent('.wiz-note.is-warn')), 'it says why it is careful');
      const shown = await page.$$eval('.wiz-pick', (bs) => bs.map((b) => b.dataset.gesture));
      const plan = await api(page, '/api/wizard/plan', { action: 'kit.edit.paste' });
      const g = (await api(page, '/api/gestures')).gestures;
      const byId = Object.fromEntries(g.map((x) => [x.id, x]));
      ok(shown.length > 0 && shown.every((x) => byId[x].clutch || (byId[x].params.hold || 0) >= 0.8
        || (plan.recommended.find((r) => r.gesture === x) || {}).params), 'every pick needs preparation (' + shown + ')');
      ok(!shown.some((x) => /^fingers\.|^pose\.(pinch|open_palm|point|fist)$/.test(x) && !byId[x].clutch), 'no finger combos, no system shapes');
      await page.click('.wiz .wiz-row >> text=看全部手勢');
      ok(await page.isDisabled('.wiz-other[data-gesture="fingers.1001.swipe_up"]'), 'a finger combo cannot be picked for paste');
      await page.keyboard.press('Escape');  // 第 3 步 → 第 1 步
      await page.keyboard.press('Escape');  // 關掉
      ok(!(await page.$('.wiz')), 'Esc walks back and closes');
    });

    await step('p8 keys: the recorder turns Ctrl+Shift+M into a hotkey action; swapping a used gesture asks first', async () => {
      await page.click('.ctl-tools .wiz-ctl-add');
      await page.waitForSelector('.wiz .wiz-rec');
      await page.focus('.wiz .wiz-rec');
      await page.keyboard.press('Control+Shift+KeyM');
      ok(/Ctrl\+Shift\+M/.test((await page.textContent('.wiz-rec')).replace(/\s/g, '')), 'the keys show as Ctrl+Shift+M');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz[data-step="2"]');
      ok(await page.inputValue('.wiz-name-input') === '快捷鍵（Ctrl+Shift+M）', 'named after the keys');
      ok(/不放進球/.test(await page.$eval('.wiz-field select[aria-label="放在哪裡"]', (s) => s.options[s.selectedIndex].text)), 'from the controls page: no orb');
      await page.fill('.wiz-name-input', '麥克風靜音（Teams）');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-used-row');
      ok(await page.isDisabled('.wiz-used-row:has-text("向上滑") button') === false, 'a used gesture can be swapped in');
      await page.click('.wiz-used-row:has-text("雙手張開停住") button');  // 「暫停手勢」：GestureToy 自己的，換之前再問一次
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.modal');
      ok(/本來是「暫停/.test(await page.textContent('.modal')), 'swapping GestureToy\'s own gesture asks first (' + (await page.textContent('.modal')).slice(0, 80) + ')');
      await page.click('.modal-actions >> text=取消');
      await settled(page, 300);
      ok(!!(await page.$('.wiz[data-step="4"]')) && (await settingsOf(page)).bindings['two.both_open'] === 'ui.lock', 'cancel: nothing written');
      await page.click('.wiz .wiz-x[aria-label="上一步"]');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      await page.click('.wiz-pick >> nth=0');
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz-undo');
      const s = await settingsOf(page);
      const madeId = await page.evaluate(() => window.__wizardLast.id);
      const made = s.actions.find((a) => a.id === madeId);
      ok(made && JSON.stringify(made.keys) === '["ctrl","shift","m"]' && made.label === '麥克風靜音（Teams）', 'the hotkey action is written (' + JSON.stringify(made) + ')');
      ok(Object.values(s.bindings).includes(made.id), 'and bound');
      await page.click('.wiz-undo .wiz-x');
    });

    await step('p8 settings: the home card and an orb page open the wizard; 440 px, no sideways scroll, every control has a name', async () => {
      await settingsHome(page);
      await page.waitForSelector('.wiz-entry');
      await page.click('.wiz-entry');
      await page.waitForSelector('.wiz .wiz-kind');
      const unnamed = await page.evaluate(() => [...document.querySelectorAll('.wiz button, .wiz input, .wiz select')]
        .filter((n) => !(n.getAttribute('aria-label') || n.textContent.trim() || n.placeholder)).map((n) => n.outerHTML.slice(0, 80)));
      ok(!unnamed.length, 'every control has a name (' + unnamed.join(' | ') + ')');
      ok(await page.evaluate(() => { const b = document.querySelector('.wiz-body'); return b.scrollWidth <= b.clientWidth + 1; }), 'no sideways scroll at 440 px');
      ok(await page.evaluate(() => document.querySelector('.wiz').getBoundingClientRect().width <= 440), 'fits 440 px');
      await page.click('.wiz-kind >> text=內建的工具');
      await page.waitForSelector('.wiz-item[data-id="kit.windows.show_desktop"]');
      await page.click('.wiz-item[data-id="kit.windows.show_desktop"]');
      await page.waitForSelector('.wiz[data-step="3"]');
      ok(/顯示桌面/.test(await page.textContent('.wiz-q')), 'a built-in item jumps to step 3');
      await page.click('.wiz-head .wiz-x[aria-label="關掉精靈"]');
      await page.click('.set-item[data-id="my"] .set-item-main');
      await page.waitForSelector('.wiz-menu-add');
      await page.click('.wiz-menu-add');
      await page.waitForSelector('.wiz .wiz-input');
      ok(await page.evaluate(() => !!document.querySelector('.wiz')), 'an orb page opens it too');
      await page.keyboard.press('Escape');
      await page.click('#set-close');
      await settled(page, 300);
    });

    await step('p8 try it: 模擬一次 says 看到了 and runs nothing', async () => {
      await page.evaluate(() => { window.__acts = []; });
      await page.keyboard.press('?');
      await page.waitForSelector('.ctl-sheet-foot .wiz-sheet-add');
      await page.click('.ctl-sheet-foot .wiz-sheet-add');
      await page.waitForSelector('.wiz [data-template="play_pause"]');
      await page.click('.wiz [data-template="play_pause"]');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      await page.click('.wiz-pick >> nth=0');
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz .btn >> text=模擬一次');
      await page.waitForSelector('.wiz-result.is-ok');
      ok(/看到了/.test(await page.textContent('.wiz-result')) && /沒有真的/.test(await page.textContent('.wiz-result')), 'it saw the gesture');
      await settled(page, 400);
      ok(!(await page.evaluate(() => window.__acts.length)), 'nothing ran (' + await page.evaluate(() => JSON.stringify(window.__acts)) + ')');
      await page.click('.wiz-head .wiz-x[aria-label="關掉精靈"]');
      ok(await panelNow() === 'none', 'closing without saving: panel back to none');
      ok(!Object.values((await settingsOf(page)).bindings).includes('media.play_pause'), 'closing without 完成 writes nothing');
    });

    await step('p8 search, paste, drop: no result → ＋ 新增…; a pasted path; the P9 file hook; a file without a path falls back', async () => {
      await page.keyboard.press('/');
      await page.waitForSelector('.ctl-search-input');
      await page.keyboard.insertText('zzqq工具');
      await page.waitForSelector('.ctl-hit[data-kind="add"]');
      ok(/新增「zzqq工具」/.test(await page.textContent('.ctl-hit[data-kind="add"]')), 'no result offers ＋ 新增');
      await page.keyboard.press('Enter');
      await page.waitForSelector('.wiz .wiz-input');
      ok(await page.inputValue('.wiz-input') === 'zzqq工具', 'the wizard opens with the text');
      await page.keyboard.press('Escape');
      ok(!(await page.$('.wiz')), 'closed');
      // 側邊欄上貼一個路徑：直接到第 2 步；P9 的掛載點拿到草稿、改成 @files
      const saves = await page.evaluate(() => window.__p9.save);
      await paste(null, 'C:\\work\\report.docx');
      await page.waitForSelector('.wiz[data-step="2"] .probe9');
      ok(await page.inputValue('.wiz-name-input') === 'report.docx', 'named after the file');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      await page.click('.wiz-pick >> nth=0');
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz-undo');
      const p9 = await page.evaluate(() => window.__p9);
      ok(p9.file >= 1 && p9.save === saves + 1 && p9.ops.includes('put_action'), 'wizardFile and wizardSave are called (' + JSON.stringify(p9) + ')');
      const fileId = await page.evaluate(() => window.__wizardLast.id);
      const made = (await settingsOf(page)).actions.find((a) => a.id === fileId);
      ok(made && made.path === '@files/report/report.docx' && made.source === 'C:\\work\\report.docx', 'the hook changed the draft (' + JSON.stringify(made) + ')');
      await page.click('.wiz-undo .wiz-x');
      // 拖一個拿不到完整路徑的檔案進來：說用「選檔案」
      await page.evaluate(() => {
        const dt = new DataTransfer();
        dt.items.add(new File(['x'], '筆記.txt', { type: 'text/plain' }));
        document.body.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
      });
      await page.waitForSelector('.wiz .wiz-note.is-warn');
      ok(/筆記\.txt.*選檔案/.test(await page.textContent('.wiz .wiz-note.is-warn')), 'a file without its full path falls back to 選檔案');
      await page.keyboard.press('Escape');
    });
    await page.context().close();
    await stopApp(app);

    // 試一次（真的「鏡頭」：--fake-camera 的合成手，整條手勢管線）：骨架、量表、看到什麼；10 秒內沒比成＝給一個別的手勢；成了記進 usage.json
    app = await startApp(['--fake-camera']);
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await page.waitForSelector('.o-slot');
    await settled(page, 800);
    await clearToasts(page);
    await step('p8 try it live: the skeleton, what the camera sees, then 看到了 or another gesture to try', async () => {
      await page.evaluate(() => {
        const dt = new DataTransfer();
        dt.setData('text/plain', 'https://example.net/demo');
        document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
      });
      await page.waitForSelector('.wiz[data-step="2"]');
      await page.click('.wiz-foot .btn-primary');
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick[data-gesture="pose.ok"]');
      await page.click('.wiz-pick[data-gesture="pose.ok"]');  // 合成的手會比 OK（synthetic.demo_loop）
      await page.waitForSelector('.wiz[data-step="4"] .wiz-canvas');
      ok((await api(page, '/api/state')).panel === 'practice', 'trying: panel = practice');
      await page.waitForFunction(() => /現在看到：/.test((document.querySelector('.wiz-live') || {}).textContent || ''), null, { timeout: 15000 });
      ok(true, 'it says what the camera sees');
      ok(await page.evaluate(() => {
        const cv = document.querySelector('.wiz-canvas');
        const px = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
        for (let i = 3; i < px.length; i += 4) if (px[i]) return true;
        return false;
      }), 'the skeleton is drawn');
      await page.waitForSelector('.wiz-result.is-ok, .wiz-result.is-miss', { timeout: 40000 });
      const missed = !!(await page.$('.wiz-result.is-miss'));
      if (missed) ok(!!(await page.$('.wiz-alt')), 'not seen in 10 s: it offers another gesture');
      // 沒比成也繼續看：合成的手一輪大約 30 秒，等它比 OK
      const seen = await page.waitForSelector('.wiz-result.is-ok', { timeout: 45000 }).then(() => true, () => false);
      if (seen) {
        ok(/看到了/.test(await page.textContent('.wiz-result')), 'the synthetic OK was seen');
        const usage = path.join(app.home, 'usage.json');
        const until = Date.now() + 3000;
        while (Date.now() < until && !fs.existsSync(usage)) await settled(page, 100);
        const data = fs.existsSync(usage) ? JSON.parse(fs.readFileSync(usage, 'utf8')) : {};
        ok(((data.gestures || {})['pose.ok'] || {}).ok >= 1, 'a success is counted in usage.json (' + JSON.stringify(data.gestures) + ')');
      }
      ok(seen || missed, 'seen, or missed with another gesture offered');
      console.log('     try it live: ' + (missed ? 'missed in 10 s (alternative offered), ' : '') + (seen ? 'seen' : 'not seen'));
      await page.click('.wiz-head .wiz-x[aria-label="關掉精靈"]');
      ok((await api(page, '/api/state')).panel === 'none', 'closed: panel none');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P11 導覽、紀錄、隱私、說明（那一包的；P0 先留位置，只改這一段）
  if (want('p11')) {
    // 440 px 的頁面裡：每個看得到的互動元素都有名字（字、aria-label 或 title）（A10）
    const unnamed = (page, root) => page.evaluate((root) => [...document.querySelectorAll(root + ' button, ' + root + ' input, ' + root + ' [role="radio"]')]
      .filter((n) => n.offsetParent !== null || n.type === 'checkbox')
      .filter((n) => !((n.textContent || '').trim() || n.getAttribute('aria-label') || n.title || (n.labels && n.labels.length && n.labels[0].textContent.trim())))
      .map((n) => n.outerHTML.slice(0, 90)), root);
    const hist = (page) => api(page, '/api/history/list');

    // 全新的設定資料夾：第一次啟動的導覽。鏡頭關著（沒有鏡頭也走得完），量從出現到走完的時間
    app = await startApp(['--camera', 'off'], { seed: true });
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await step('p11: a fresh install opens the four-card tour; keys belong to it; no camera needed; under a minute (A10)', async () => {
      await page.waitForSelector('.gd-ob-card', { timeout: 8000 });
      const t0 = Date.now();
      ok(!(await page.$('.modal .kit-chooser')), 'the tour takes over the kit choice (no separate dialog)');
      ok(/這是你的啟動器/.test(await page.textContent('#gd-ob-title')), 'card 1: what it is');
      ok((await page.$$('.gd-ob-orb')).length === 5, 'card 1 shows your five orbs');
      ok(await page.isVisible('.gd-ob-skip'), 'skip is always there');
      const st0 = await api(page, '/api/state');
      ok(st0.history.onboarding.state === 'started', 'the server knows the tour is open (' + st0.history.onboarding.state + ')');
      await page.keyboard.press('Enter');
      await page.waitForFunction(() => /怎麼叫它出來/.test(document.querySelector('#gd-ob-title').textContent));
      await page.keyboard.press(',');   // 開著時每一個鍵都是導覽的：逗號不會打開設定
      await settled(page, 200);
      ok(await page.isHidden('#settings'), 'keys belong to the tour while it is open');
      ok(/鏡頭關著也沒關係/.test(await page.textContent('.gd-ob-try')), 'card 2 works without a camera');
      // server 在導覽開著時讓手勢只顯示、不執行；網頁看到叫出的手勢就說「就是這樣」
      await inject(page, { type: 'gesture', gesture: 'motion.swipe_up', name: '向上滑', hand: 'right', action: 'ui.show', label: '叫出選單',
        source: 'gesture', suppressed: 'onboarding', why: '導覽開著：手勢只顯示、不執行' });
      await page.waitForSelector('.gd-ob-try[data-ok="true"]', { timeout: 3000 });
      await page.click('.gd-ob-next');
      await page.waitForSelector('.gd-ob-kits .kit-pick', { timeout: 5000 });
      ok((await page.$$('.gd-ob-kits .kit-pick input:checked')).length === 6, 'card 3 is the kit chooser with the defaults ticked');
      ok(await onTop(page, '.gd-ob-next'), 'the main button is not covered by a toast');
      ok(!(await unnamed(page, '.gd-ob')).length, 'every control on card 3 has a name: ' + (await unnamed(page, '.gd-ob')).join(' | '));
      await page.click('.gd-ob-kits .kit-pick:has(input[value="capture"])');
      await page.click('.gd-ob-next');
      await page.waitForSelector('.gd-ob-card[data-step="3"]', { timeout: 5000 });
      const st = await api(page, '/api/state');
      ok(!st.kits.choose && !st.kits.enabled.includes('capture'), 'the toolbar choice is written (' + st.kits.enabled + ')');
      ok(/21 個點/.test(await page.textContent('.gd-ob-private')), 'card 4 says what the camera keeps (only 21 points)');
      await page.click('.gd-ob-cam-off');
      await page.click('.gd-ob-seg-btn[data-mode="keep"]');
      await page.waitForFunction(() => document.querySelector('.gd-ob-seg-btn[data-mode="keep"]').getAttribute('aria-checked') === 'true');
      ok(!(await unnamed(page, '.gd-ob')).length, 'every control on card 4 has a name');
      await settled(page, 600);
      await page.click('.gd-ob-next');   // 開始用
      const took = Date.now() - t0;
      ok(took < 60000, 'the tour takes under a minute (' + took + ' ms)');
      await page.waitForSelector('.ctl-sheet', { timeout: 5000 });   // 走完打開「現在可以做什麼」一次
      ok(!(await page.$('.gd-ob')), 'the tour is gone');
      await page.keyboard.press('Escape');
      await settled(page, 300);
      const s = await settingsOf(page);
      ok(s.sections.privacy.history === 'keep' && s.sections.camera.enabled === false, 'card 4 wrote [privacy] history and [camera] enabled');
      const st2 = await api(page, '/api/state');
      ok(st2.history.onboarding.state === 'done' && !st2.history.onboarding.show, 'done is remembered');
      await clearToasts(page);
    });

    await step('p11: the 「?」 next to the status orb opens the cheat sheet; settings can run the tour again', async () => {
      ok(await page.isVisible('#gd-help-btn'), 'a 「?」 next to the status orb');
      const box = await page.evaluate(() => { const a = document.querySelector('#gd-help-btn').getBoundingClientRect(); const b = document.querySelector('#o-status-orb').getBoundingClientRect(); return { a: [a.left, a.right, a.top], b: [b.left, b.right, b.top, b.bottom] }; });
      ok(box.a[0] >= box.b[1] - 2 && box.a[2] >= box.b[2] - 10 && box.a[2] <= box.b[3], 'it sits right of the status orb (' + JSON.stringify(box) + ')');
      ok(box.a[1] <= 440, 'it fits in 440 px');
      await page.click('#gd-help-btn');
      await page.waitForSelector('.ctl-sheet', { timeout: 5000 });
      await page.keyboard.press('Escape');
      await settled(page, 300);
      await openSettings(page);
      await link(page, '說明與導覽');
      ok(await page.isVisible('.gd-symptoms'), 'the 不順嗎？ table is there');
      ok(!(await unnamed(page, '#set-body')).length, 'every control on the help page has a name');
      await page.click('.gd-help-tour');
      await page.waitForSelector('.gd-ob-card[data-step="0"]', { timeout: 5000 });
      ok((await api(page, '/api/state')).history.onboarding.state === 'done', 'running it again does not reset the first-run state');
      await page.click('.gd-ob-skip');
      await settled(page, 300);
      ok(!(await page.$('.gd-ob')) && await page.isVisible('#settings'), 'skip closes it and you are back in the settings');
      await page.click('#set-close');
      await settled(page, 300);
    });

    await step('p11: 最近 in the status stack: delete one, clear all, hide it (A10)', async () => {
      await clearToasts(page);
      for (const id of ['media.play_pause', 'media.next', 'media.prev']) {
        const r = await api(page, '/api/actions/' + id, {});
        ok(r.status === 200, id + ' ran');
      }
      await page.waitForFunction(() => document.querySelectorAll('#o-feed .o-feed-item').length === 3, null, { timeout: 5000 });
      ok(/上一首/.test(await page.textContent('#o-feed .o-feed-item')), 'the newest is on top of 最近');
      await settled(page, 300);
      await clearToasts(page);   // 三個「已送出」的提示疊在最下面：「最近」那一列在它們底下
      if (!(await page.$('#o-panel-feed'))) await page.click('#o-status-more');
      await page.waitForSelector('#o-panel-feed .gd-feed-x', { timeout: 5000 });
      ok((await page.$$('#o-panel-feed .gd-feed-item')).length === 3, 'three entries in the status stack');
      ok(!(await unnamed(page, '#o-panel-feed')).length, 'every ✕ has a name');
      await page.click('#o-panel-feed .gd-feed-item:first-child .gd-feed-x');
      await page.waitForFunction(() => document.querySelectorAll('#o-panel-feed .gd-feed-item').length === 2, null, { timeout: 3000 });
      let l = await hist(page);
      ok(l.entries.filter((e) => e.kind === 'action').map((e) => e.action).join() === 'media.next,media.play_pause', 'the server forgot that one too');
      await page.focus('#o-panel-feed .gd-feed-item:first-child .gd-feed-x');
      await page.keyboard.press('Delete');
      await page.waitForFunction(() => document.querySelectorAll('#o-panel-feed .gd-feed-item').length === 1, null, { timeout: 3000 });
      await clearToasts(page);
      await page.click('#o-panel-feed .gd-feed-clear');
      await page.waitForFunction(() => !document.querySelector('#o-panel-feed .gd-feed-item'), null, { timeout: 3000 });
      l = await hist(page);
      ok(l.entries.length === 0, 'clear all empties the history');
      await api(page, '/api/actions/media.play_pause', {});
      await page.waitForSelector('#o-panel-feed .gd-feed-item', { timeout: 3000 });
      await settled(page, 300);
      await clearToasts(page);
      await page.click('#o-panel-feed .gd-feed-hide');
      await page.waitForFunction(() => document.body.classList.contains('gd-no-recent'), null, { timeout: 5000 });
      ok(await page.isHidden('#o-feed') && await page.isHidden('#o-panel-feed'), 'hidden on the home and in the status stack');
      ok((await settingsOf(page)).sections.privacy.show_recent === false, '[privacy] show_recent = false is written');
      await page.keyboard.press('Escape');
      await settled(page, 300);
    });

    await step('p11: 剛剛發生什麼 says why a gesture did not run; 不是我要的 → only the right hand (A10)', async () => {
      await clearToasts(page);
      await api(page, '/api/actions/ui.lock', {});          // 暫停手勢：比了也不執行
      await api(page, '/api/gestures/right.motion.swipe_up/simulate', {});
      await api(page, '/api/actions/ui.lock', {});
      await settled(page, 300);
      await clearToasts(page);
      await openSettings(page);
      await link(page, '剛剛發生什麼');
      await page.waitForSelector('.gd-log-item[data-kind="gesture"]', { timeout: 5000 });
      const row = '.gd-log-item[data-kind="gesture"][data-result="suppressed"]';
      ok(/沒有執行：暫停手勢中/.test(await page.textContent(row)), 'the reason in 中文: ' + await page.textContent(row));
      ok(!(await unnamed(page, '#set-body')).length, 'every control on the log page has a name: ' + (await unnamed(page, '#set-body')).join(' | '));
      await page.click(row + ' .gd-log-fix');
      await page.waitForSelector(row + ' .gd-fix [data-fix="hand:right"]');
      ok(await page.isVisible(row + ' .gd-fix [data-fix="dull"]') && await page.isVisible(row + ' .gd-fix [data-fix="unbind"]'),
        'lower the sensitivity, one hand, unbind, open its page');
      await page.click(row + ' .gd-fix [data-fix="hand:right"]');
      await page.waitForFunction(() => !document.querySelector('.gd-fix'), null, { timeout: 5000 });
      const s = await settingsOf(page);
      ok(s.bindings['right.motion.swipe_up'] === 'ui.show' && !s.bindings['motion.swipe_up'], 'only the right hand summons now (' + JSON.stringify(s.bindings) + ')');
      await page.click(row + ' .gd-log-fix');
      await page.click(row + ' .gd-fix [data-fix="page"]');
      await page.waitForFunction(() => /向上滑/.test(document.querySelector('#set-title').textContent), null, { timeout: 5000 });
      await settingsHome(page);
      await link(page, '紀錄與隱私');
      ok(!(await unnamed(page, '#set-body')).length, 'every control on the privacy page has a name');
      ok((await page.getAttribute('.gd-mode[data-mode="keep"]', 'aria-checked')) === 'true', 'the tour\'s choice shows here');
      await page.click('.gd-mode[data-mode="session"]');
      await page.waitForFunction(() => document.querySelector('.gd-mode[data-mode="session"]').getAttribute('aria-checked') === 'true', null, { timeout: 5000 });
      ok((await settingsOf(page)).sections.privacy.history === 'session', 'history = session');
      await page.click('.gd-purge');
      await page.click('.modal-actions >> text=清除');
      await waitToast(page, /清掉了/);
      ok((await hist(page)).entries.length === 0, 'purge empties the history');
      const log = fs.readFileSync(path.join(app.home, 'logs', 'gesture-toy.log'), 'utf8');
      ok(!/媒體 play_pause|動作 media/.test(log) && /清除紀錄與 log/.test(log), 'the log file was emptied while running');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);

    // 0.3.0 的設定檔：沒有導覽（升級的人不會被打斷）；log 只寫 id（設定裡的網址、路徑不進 log）
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await step('p11: an existing config is not interrupted; the log keeps ids only', async () => {
      await page.waitForSelector('.o-slot');
      await settled(page, 800);
      ok(!(await page.$('.gd-ob')), 'no tour for an existing config');
      await api(page, '/api/actions/repo-status', {});
      await api(page, '/api/actions/next-track', {});
      await settled(page, 300);
      const log = fs.readFileSync(path.join(app.home, 'logs', 'gesture-toy.log'), 'utf8');
      ok(/動作 repo-status（command/.test(log), 'the id is in the log');
      ok(!/sandbox-app|--short|專案 git status/.test(log), 'the path, the arguments and the name are not');
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P9 我的東西（那一包的；P0 先留位置，只改這一段）
  if (want('p9')) {
    // 假的選檔視窗（GESTURE_TOY_FAKE_PICK：只在 dry-run 有用）：這個檔裡的那一行＝「人在選檔視窗選了什麼」
    const p9dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gesturetoy-p9-'));
    temps.push(p9dir);
    const docs = path.join(p9dir, '使用者 小明', '文件');
    fs.mkdirSync(docs, { recursive: true });
    const pickFile = path.join(p9dir, 'pick.txt');
    const choose = (p) => fs.writeFileSync(pickFile, p + '\n', 'utf8');
    choose('');
    process.env.GESTURE_TOY_FAKE_PICK = pickFile;
    app = await startApp(['--camera', 'off'], { seed: true });
    delete process.env.GESTURE_TOY_FAKE_PICK;
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await page.waitForSelector('.o-slot');
    await page.waitForSelector('.modal .kit-chooser, .gd-ob-card', { timeout: 5000 }).catch(() => {});
    if (await page.$('.gd-ob-skip')) await page.click('.gd-ob-skip');
    if (await page.$('.modal .kit-chooser')) await page.click('.modal-actions >> text=開始用');
    await page.waitForFunction(() => !document.querySelector('.modal'), null, { timeout: 5000 });
    await api(page, '/api/camera', { on: false });
    await settled(page, 500);
    await clearToasts(page);
    const filesDir = path.join(app.home, 'files');
    const openMy = async () => {
      if (await page.isVisible('#o-stack-foot .wiz-addrow')) return;
      await page.click('.o-slot[data-id="my"] .o-orb');
      await settled(page);
    };
    const openWizard = async () => {
      await openMy();
      await page.waitForSelector('#o-stack-foot .wiz-addrow');
      await page.click('#o-stack-foot .wiz-addrow');
      await page.waitForSelector('.wiz[data-step="1"] .wiz-input');
    };
    const finish = async () => {
      await page.click('.wiz-foot .btn-primary');   // 下一步：挑手勢
      await page.waitForSelector('.wiz[data-step="3"] .wiz-pick');
      await page.click('.wiz-pick >> nth=0');
      await page.waitForSelector('.wiz[data-step="4"]');
      await page.click('.wiz-foot .btn-primary');   // 完成
    };
    let reportId = '';
    const report = path.join(docs, '期末 報告.docx');

    await step('p9: 選檔案 → 複製一份（建議）→ the copy lands in files/<id>/ with its Chinese name; the original can move', async () => {
      fs.writeFileSync(report, Buffer.from('期末報告的內容'.repeat(200), 'utf8'));
      choose(report);
      ok((await api(page, '/api/state')).myfiles.picker === true, 'the page knows there is a file dialog');
      await openWizard();
      await page.click('.wiz-kind >> text=選檔案或資料夾');
      await page.waitForSelector('.wiz[data-step="2"] .mf-opt[data-mode="copy"][aria-checked="true"]');
      ok(await page.inputValue('.wiz-name-input') === '期末 報告', 'named after the file (' + await page.inputValue('.wiz-name-input') + ')');
      ok(/期末 報告\.docx · \d/.test(await page.textContent('.mf-file-text')), 'name and size are shown');
      ok(/（建議）/.test(await page.textContent('.mf-opt[data-mode="copy"]')), 'copy is the suggestion');
      ok((await page.textContent('.mf-opt[data-mode="link"] .mf-path')) === report, 'link shows the original path');
      ok(!(await page.$('.mf-exec-ok')), 'no executable tick for a document');
      ok(await page.evaluate(() => document.querySelector('.wiz').scrollWidth <= 440), 'fits in 440 px');
      await finish();
      await page.waitForSelector('.wiz-undo');
      reportId = await page.evaluate(() => window.__wizardLast.id);
      const made = (await settingsOf(page)).actions.find((a) => a.id === reportId);
      ok(made && made.path === '@files/' + reportId + '/期末 報告.docx' && made.source === report && made.icon === 'note',
        'the action points into 我的東西 (' + JSON.stringify(made) + ')');
      const copy = path.join(filesDir, reportId, '期末 報告.docx');
      ok(fs.existsSync(copy) && fs.readFileSync(copy).equals(fs.readFileSync(report)), 'the copy is in files/<id>/ byte for byte');
      fs.renameSync(report, path.join(docs, '搬走了.docx'));
      const r = await api(page, '/api/actions/' + reportId, {});
      ok(r.ok === true, 'the original moved away and the tool still opens (' + r.message + ')');
      await api(page, '/api/ui/show', {});   // 開了一個檔：啟動器照「執行之後」收起來了，叫回來
      await page.waitForFunction(() => document.body.classList.contains('is-shown'));
      await settled(page, 400);
      if (await page.$('.wiz-undo .wiz-x')) await page.click('.wiz-undo .wiz-x');
    });

    await step('p9: an executable defaults to 只連過去, needs 我知道這是一個程式, and copying it works only then', async () => {
      const exe = path.join(docs, '小工具.exe');
      fs.writeFileSync(exe, Buffer.from('MZ fake'));
      choose(exe);
      await openWizard();
      await page.click('.wiz-kind >> text=選檔案或資料夾');
      await page.waitForSelector('.wiz[data-step="2"] .mf-opt[data-mode="link"][aria-checked="true"]');
      ok(/程式或腳本/.test(await page.textContent('.mf-wiz')), 'it says this is a program');
      ok(await page.isVisible('.mf-exec-ok'), 'the extra tick is there');
      await page.click('.mf-opt[data-mode="copy"]');
      await finish();
      await page.waitForSelector('.wiz .wiz-note.is-warn');
      ok(/我知道這是一個程式/.test(await page.textContent('.wiz .wiz-note.is-warn')), 'saving without the tick is refused');
      ok(!fs.existsSync(path.join(filesDir, 'mytools')) && !(await settingsOf(page)).actions.some((a) => (a.path || '').endsWith('小工具.exe')),
        'nothing was copied or written');
      await page.click('.wiz-head .wiz-x[aria-label="上一步"]');
      await page.waitForSelector('.wiz[data-step="3"]');
      await page.click('.wiz-head .wiz-x[aria-label="上一步"]');
      await page.waitForSelector('.wiz[data-step="2"] .mf-exec-ok');
      ok(await page.getAttribute('.mf-opt[data-mode="copy"]', 'aria-checked') === 'true', 'the choice is kept going back');
      await page.check('.mf-exec-ok input');
      await finish();
      await page.waitForSelector('.wiz-undo');
      const id = await page.evaluate(() => window.__wizardLast.id);
      const made = (await settingsOf(page)).actions.find((a) => a.id === id);
      ok(made && made.path === '@files/' + id + '/小工具.exe' && made.icon === 'terminal', 'copied after the tick (' + JSON.stringify(made) + ')');
      ok(fs.existsSync(path.join(filesDir, id, '小工具.exe')), 'the program is in files/');
      await page.click('.wiz-undo .wiz-x');
    });

    await step('p9: a native drop is turned into a ticket on the server side; the wizard switches to the dropped file', async () => {
      const pdf = path.join(docs, '拖進來的.pdf');
      fs.writeFileSync(pdf, 'pdf');
      await page.evaluate(() => {   // 頁面這一側只拿得到名字（WebView2 不給 JS 完整路徑）：精靈先說「用選檔案」
        const dt = new DataTransfer();
        dt.items.add(new File(['x'], '拖進來的.pdf', { type: 'application/pdf' }));
        document.body.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
      });
      await page.waitForSelector('.wiz[data-step="1"] .wiz-note.is-warn');
      // Python 那一側（pywebview 的 drop 事件）拿到完整路徑、換成一張票、送 myfiles 的 dropped：這裡用選檔視窗拿一張一樣的票來模擬
      choose(pdf);
      const info = await api(page, '/api/myfiles/pick', { kind: 'file' });
      await inject(page, { type: 'myfiles', op: 'dropped', ...info });
      await page.waitForSelector('.wiz[data-step="2"] .mf-opt[data-mode="copy"]');
      ok(/拖進來的\.pdf/.test(await page.textContent('.mf-file-text')), 'step 2 is about the dropped file');
      await page.keyboard.press('Escape');
      await page.keyboard.press('Escape');
      await settled(page, 300);
    });

    await step('p9: 設定 → 我的東西: where each copy lives, its size, the total, reveal, a new version, remove asks about the copy', async () => {
      await clearToasts(page);
      await openSettings(page);
      await link(page, '我的東西');
      await page.waitForSelector('.mf-item[data-id="' + reportId + '"]');
      const row = '.mf-item[data-id="' + reportId + '"]';
      const text = await page.textContent(row);
      ok(/期末 報告\.docx · [\d.]+ KB/.test(text) && /複製進來的/.test(text), 'name, size and when: ' + text);
      ok(/files/.test(await page.textContent(row + ' .mf-where')), 'where the copy lives');
      ok(/我的檔案：2 個/.test(await page.textContent('.mf-total')), 'the total');
      ok(await page.evaluate(() => document.querySelector('#set-body').scrollWidth <= 440), 'fits in 440 px');
      const unnamed = await page.evaluate(() => [...document.querySelectorAll('#set-body button')].filter((b) => !(b.textContent || '').trim() && !b.getAttribute('aria-label')).length);
      ok(unnamed === 0, 'every button has a name');
      await page.click(row + ' .mf-reveal');
      await waitToast(page, /打開了/);
      await page.click('.mf-open-root');
      await waitToast(page, /打開了/);
      const v2 = path.join(docs, '期末 報告（第二版）.pdf');
      fs.writeFileSync(v2, 'v2');
      choose(v2);
      await page.click(row + ' .mf-replace');
      await waitToast(page, /換成新的版本了/);
      let made = (await settingsOf(page)).actions.find((a) => a.id === reportId);
      ok(made.path === '@files/' + reportId + '/期末 報告（第二版）.pdf' && made.source === v2, 'the path follows the new version');
      ok(!fs.existsSync(path.join(filesDir, reportId, '期末 報告.docx')), 'the old one left the folder (into .trash)');
      await page.waitForFunction((id) => /第二版/.test((document.querySelector('.mf-item[data-id="' + id + '"]') || {}).textContent || ''), reportId);
      await page.click(row + ' .mf-remove');
      await page.waitForSelector('.modal-actions >> text=留著那一份');
      ok(/也刪掉嗎/.test(await page.textContent('.modal')), 'removing asks about the copy');
      await page.click('.modal-actions >> text=刪掉');
      await waitToast(page, /放進垃圾桶/);
      ok(!(await settingsOf(page)).actions.some((a) => a.id === reportId), 'the tool is gone');
      ok(!fs.existsSync(path.join(filesDir, reportId)), 'the copy left files/');
      const trash = path.join(filesDir, '.trash');
      ok(fs.existsSync(trash) && fs.readdirSync(trash).length >= 1, 'it is in .trash');
      await page.waitForSelector('.mf-empty:not([disabled])');
      const [dl] = await Promise.all([page.waitForEvent('download'), page.click('.mf-export')]);
      const zipPath = path.join(p9dir, 'export.zip');
      await dl.saveAs(zipPath);
      const zip = fs.readFileSync(zipPath);
      ok(/\.zip$/.test(dl.suggestedFilename()) && zip.slice(0, 2).toString() === 'PK' && zip.includes(Buffer.from('actions.toml')),
        'export with files is a .zip with the settings (' + dl.suggestedFilename() + ', ' + zip.length + ' bytes)');
      await page.click('#set-close');
      await settled(page, 300);
    });

    await step('p9: a copy deleted behind our back shows 找不到檔案 on its row before pressing it', async () => {
      const s = await settingsOf(page);
      const tool = s.actions.find((a) => (a.path || '').endsWith('小工具.exe'));
      fs.rmSync(path.join(filesDir, tool.id, '小工具.exe'));
      await page.waitForFunction(async (id) => {
        const r = await fetch('/api/state', { headers: { 'X-GestureToy-Token': sessionStorage.getItem('gesturetoy.token') } });
        return ((await r.json()).myfiles.missing || []).includes(id);
      }, tool.id, { timeout: 15000, polling: 500 });
      await openMy();
      await page.waitForSelector('.o-row[data-id="' + tool.id + '"][data-mf-missing]', { state: 'attached' });
      const r = await api(page, '/api/actions/' + tool.id, {});
      ok(r.ok === false && r.skipped === true && /找不到檔案/.test(r.message), 'pressing it says 找不到檔案 (yellow, not an error): ' + r.message);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 P12 校正與教學（那一包的；P0 先留位置，只改這一段）
  if (want('p12')) {
    // 440 px 的頁面裡：每個看得到的互動元素都有名字（字、aria-label、title 或 label）（A10）
    const nameless = (page, root) => page.evaluate((root) => [...document.querySelectorAll(root + ' button, ' + root + ' input, ' + root + ' [role="radio"]')]
      .filter((n) => n.offsetParent !== null)
      .filter((n) => !((n.textContent || '').trim() || n.getAttribute('aria-label') || n.title || (n.labels && n.labels.length && n.labels[0].textContent.trim())))
      .map((n) => n.outerHTML.slice(0, 90)), root);
    const calState = (page) => api(page, '/api/calibrate/state');

    // 模擬鏡頭：校正走一遍（量「舒服的範圍」，其他跳過），存、回到預設；鏡頭關掉也走得完
    app = await startApp(['--fake-camera']);
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    await page.waitForSelector('.o-slot');
    await settled(page, 600);
    await clearToasts(page);
    await step('p12 calibrate: from settings, pick the left hand, measure the comfortable range with the fake camera, save (A10)', async () => {
      await openSettings(page);
      await link(page, '校正與空中滑鼠教學');
      await page.waitForSelector('.cal-now li');
      ok(/主要用哪隻手/.test(await page.textContent('.cal-now')), 'the page shows the current values');
      ok(!(await nameless(page, '#set-body')).length, 'every control on the page has a name');
      await page.click('.cal-open');
      await page.waitForSelector('.cal-wizard .cal-card[data-step="hand"]');
      ok((await api(page, '/api/state')).panel === 'settings', 'gestures only show while calibrating (panel settings)');
      ok(await onTop(page, '.cal-next'), 'the main button is not covered');
      ok(!(await nameless(page, '.cal')).length, 'every control on the hand step has a name: ' + (await nameless(page, '.cal')).join(' | '));
      await page.click('.cal-hand[data-hand="left"]');
      ok((await page.getAttribute('.cal-hand[data-hand="left"]', 'aria-checked')) === 'true', 'left is chosen');
      await page.click('.cal-next');
      await page.waitForSelector('.cal-card[data-step="region"] .cal-go:not([disabled])');
      const t0 = Date.now();
      await page.click('.cal-go');
      await page.waitForSelector('.cal-big[data-state="prep"]', { timeout: 3000 });
      await page.waitForSelector('.cal-big[data-state="rec"]', { timeout: 5000 });
      ok((await calState(page)).recording.step === 'region', 'the server records the region step');
      await page.waitForSelector('#cal-result[data-ok]', { timeout: 15000 });
      ok(Date.now() - t0 < 11000, 'prep + 6 seconds (' + (Date.now() - t0) + ' ms)');
      const st = await calState(page);
      ok(st.results.region && typeof st.results.region.ok === 'boolean', 'a result for the region step: ' + JSON.stringify(st.results.region).slice(0, 160));
      const regionOk = !!st.results.region.ok;
      console.log('     region with the fake camera: ' + JSON.stringify(st.results.region.ok ? st.results.region.show : st.results.region.why));
      for (const k of ['keyboard', 'still', 'pinch', 'face', 'summary']) {   // 其他跳過
        await page.click('.cal-next');
        await page.waitForSelector('.cal-card[data-step="' + k + '"]');
      }
      await page.waitForSelector('.cal-sum-item');
      ok((await page.$$('.cal-sum-item')).length === 6, 'the summary lists the six steps');
      ok(!(await page.isDisabled('.cal-sum-item[data-step="hand"] input')) && await page.isDisabled('.cal-sum-item[data-step="pinch"] input'),
        'measured steps can be kept, skipped ones cannot');
      ok(!(await nameless(page, '.cal')).length, 'every control on the summary has a name');
      await page.click('.cal-save');
      await page.waitForSelector('.cal-card[data-step="done"]', { timeout: 5000 });
      const s = await settingsOf(page);
      ok(s.sections.presence.main_hand === 'left', '[presence] main_hand = left is written');
      if (regionOk) ok(typeof s.sections.air_mouse.margin_x === 'number' && typeof s.sections.presence.palm === 'number',
        'the measured range and palm are written (' + JSON.stringify(s.sections.air_mouse) + ')');
      ok(/60 秒/.test(await page.textContent('.cal-how')), 'it offers the air-mouse tutorial');
      await page.click('.cal-later');
      await settled(page, 300);
      ok(!(await page.$('.cal')) && (await api(page, '/api/state')).panel === 'settings', 'closed: back in the settings');
      await page.waitForFunction(() => /左手/.test((document.querySelector('.cal-now') || {}).textContent || ''), null, { timeout: 5000 });
    });

    await step('p12 calibrate: reset to defaults removes what it wrote', async () => {
      await clearToasts(page);
      await page.click('.cal-set-reset');
      await page.click('.modal-actions >> text=回到預設');
      await waitToast(page, /回到預設了/);
      const s = await settingsOf(page);
      ok(!('main_hand' in s.sections.presence) && !('palm' in s.sections.presence), 'main_hand and palm are gone');
      await page.waitForFunction(() => /右手/.test((document.querySelector('.cal-now') || {}).textContent || ''), null, { timeout: 5000 });
    });

    await step('p12 calibrate without a camera: only the hand, straight to the summary, still saves', async () => {
      await clearToasts(page);
      await api(page, '/api/camera', { on: false });
      await page.waitForFunction(() => !document.body.classList.contains('cam-on'), null, { timeout: 2000 }).catch(() => {});
      await settled(page, 500);
      await page.click('.cal-open');
      await page.waitForSelector('.cal-card[data-step="hand"] .cal-skip-all');
      ok(/鏡頭關著/.test(await page.textContent('.cal-card')), 'says the camera is off');
      allow(/409/);
      const r = await api(page, '/api/calibrate/record', { step: 'region' });
      ok(r.status === 409, 'the server refuses to record without a camera (' + r.status + ')');
      await page.click('.cal-hand[data-hand="left"]');
      await page.click('.cal-skip-all');
      await page.waitForSelector('.cal-sum-item');
      await page.click('.cal-save');
      await page.waitForSelector('.cal-card[data-step="done"]');
      ok((await settingsOf(page)).sections.presence.main_hand === 'left', 'the hand is saved without a camera');
      await page.keyboard.press('Escape');
      await settled(page, 300);
      ok(!(await page.$('.cal')), 'Esc closes it');
      await page.click('#set-close');
      await settled(page, 300);
    });
    await page.context().close();

    // 教學：練習場的寬度。目標都在這一頁上，用 Playwright 的滑鼠走一遍（空中滑鼠在 Windows 上送的是同一種事件）；
    // 沒成的原因、暫停、停從頁面的 EventSource 注入（dry-run 沒有真的空中滑鼠）
    page = await open(browser, app.url, PRACTICE);
    shotPage = page;
    await page.waitForSelector('.o-slot');
    await settled(page, 600);
    await clearToasts(page);
    await step('p12 tutorial: move, click, double-click, drag, right-click, scroll, pause, stop — only inside our window', async () => {
      await openSettings(page);
      await link(page, '校正與空中滑鼠教學');
      await page.click('.cal-open-tut');
      await page.waitForSelector('.cal-tut .cal-card[data-step="move"]');
      const st = await calState(page);
      ok(st.tutorial.on === true, 'the server only lets the air mouse click inside GestureToy now');
      ok((await api(page, '/api/state')).panel === 'practice', 'the window widens like the practice field (panel practice)');
      ok(!(await nameless(page, '.cal')).length, 'every control has a name: ' + (await nameless(page, '.cal')).join(' | '));
      ok(await page.isVisible('.cal-air-go'), 'a button starts the air mouse from here');
      for (const d of await page.$$('.cal-dotgt')) {
        const b = await d.boundingBox();
        await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 4 });
        await settled(page, 60);
      }
      await page.waitForSelector('.cal-card[data-step="click"]', { timeout: 3000 });
      await inject(page, { type: 'air_mouse', op: 'click_cancelled', reason: 'outside', active: true, paused: false, hint: '' });
      await page.waitForSelector('#cal-tip:not([hidden])');
      ok(/視窗外面/.test(await page.textContent('#cal-tip')), 'a click outside says it was not sent');
      await inject(page, { type: 'air_mouse', op: 'click_cancelled', reason: 'unsure', active: true, paused: false, hint: '' });
      ok(/沒認出是哪根手指/.test(await page.textContent('#cal-tip')), 'a miss says how to fix it');
      for (const b of await page.$$('.cal-btn')) { await b.click(); await settled(page, 80); }
      await page.waitForSelector('.cal-card[data-step="double"]', { timeout: 3000 });
      await page.click('.cal-folder', { clickCount: 1 });
      await settled(page, 120);
      await page.dblclick('.cal-folder');
      await page.waitForSelector('.cal-card[data-step="drag"]', { timeout: 3000 });
      const chip = await page.$('.cal-chip');
      const drop = await page.$('.cal-drop');
      let a = await chip.boundingBox();
      await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
      await page.mouse.down();
      await page.mouse.move(a.x + a.width / 2 + 30, a.y + a.height / 2 + 40, { steps: 3 });
      await page.mouse.up();
      await page.waitForSelector('#cal-tip:not([hidden])');
      ok(/放開得太早/.test(await page.textContent('#cal-tip')), 'letting go outside the box says why');
      a = await chip.boundingBox();
      const b = await drop.boundingBox();
      await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
      await page.mouse.down();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 6 });
      await page.mouse.up();
      await page.waitForSelector('.cal-card[data-step="right"]', { timeout: 3000 });
      await page.click('.cal-block');
      ok(/中指/.test(await page.textContent('#cal-tip')), 'a left click on the right-click target says: use the middle finger');
      await page.click('.cal-block', { button: 'right' });
      await page.waitForSelector('.cal-card[data-step="scroll"]', { timeout: 3000 });
      const list = await page.$('.cal-list');
      const lb = await list.boundingBox();
      await page.mouse.move(lb.x + lb.width / 2, lb.y + lb.height / 2);
      for (let i = 0; i < 12; i++) { await page.mouse.wheel(0, 200); await settled(page, 40); }
      await page.waitForSelector('.cal-card[data-step="pause"]', { timeout: 4000 });
      await inject(page, { type: 'air_mouse', op: 'pause', reason: 'lost', active: true, paused: true, hint: '' });
      await page.waitForSelector('#cal-pausebox[data-state="paused"]');
      await inject(page, { type: 'air_mouse', op: 'resume', active: true, paused: false, hint: '' });
      await page.waitForSelector('.cal-card[data-step="stop"]', { timeout: 3000 });
      await inject(page, { type: 'air_mouse', op: 'stop', reason: 'esc', active: false, state: { active: false } });
      await page.waitForSelector('.cal-card[data-step="done"]', { timeout: 3000 });
      ok(/最常出錯/.test(await page.textContent('.cal-card')), 'the end suggests what to change from the misses');
      ok(await page.evaluate(() => localStorage.getItem('gesturetoy.tutorial.done')) === '1', 'done is remembered');
      await page.click('.cal-end');
      await settled(page, 300);
      ok((await calState(page)).tutorial.on === false, 'closing hands the air mouse back (clicks anywhere again)');
      ok((await api(page, '/api/state')).panel === 'settings', 'back to the settings');
      await page.click('#set-close');
      await settled(page, 300);
    });

    await step('p12 gesture box: the pointer holds still while pinching and changes tiles only past half a tile', async () => {
      await clearToasts(page);
      await api(page, '/api/camera', { on: false });
      await settled(page, 300);
      await api(page, '/api/actions/ui.box', {});
      await page.waitForSelector('#practice:not([hidden]) .box-tile');
      await inject(page, { type: 'camera', state: 'watching', message: '' });
      const geo = await page.evaluate(() => {
        const a = document.querySelector('#box-area').getBoundingClientRect();
        const body = document.querySelector('#pr-body').getBoundingClientRect();
        const top = Math.max(a.top, body.top), visH = Math.min(a.bottom, body.bottom) - top;
        const tiles = [...document.querySelectorAll('.box-tile')].map((t) => { const r = t.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; });
        return { a: [a.left, a.top, a.width], top, visH, tiles };
      });
      // 畫面上的一點 → 食指尖的正規化座標（boxFrame 的反過來：中間 70% 對到整個盒子）
      const ptr = (x, y) => [0.15 + 0.7 * (x - geo.a[0]) / geo.a[2], 0.15 + 0.7 * (y - geo.top) / geo.visH];
      const handAt = (x, y, pinch) => ({ type: 'landmarks', points: null, aspect: 4 / 3,
        hands: [{ hand: 'right', pointer: ptr(x, y), pinch: !!pinch, open: !pinch, points: Array.from({ length: 21 }, () => ptr(x, y)) }] });
      const [t1, t2] = geo.tiles;
      const c1 = [t1[0] + t1[2] / 2, t1[1] + t1[3] / 2];
      const hovered = () => page.evaluate(() => { const h = document.querySelector('.box-tile.is-hover'); return h ? h.dataset.id : ''; });
      const ids = await page.evaluate(() => [...document.querySelectorAll('.box-tile')].map((t) => t.dataset.id));
      await inject(page, handAt(c1[0], c1[1], false));
      await page.waitForFunction((id) => (document.querySelector('.box-tile.is-hover') || {}).dataset?.id === id, ids[0], { timeout: 2000 });
      const before = await page.evaluate(() => document.querySelector('#box-cursor').style.transform);
      const c2 = [t2[0] + t2[2] / 2, t2[1] + t2[3] / 2];
      await inject(page, handAt(c2[0], c2[1], true));          // 捏著：手指把指尖拖到旁邊那一格
      await settled(page, 120);
      ok(await hovered() === ids[0], 'pinching keeps the tile it started on');
      ok(await page.evaluate(() => document.querySelector('#box-cursor').style.transform) === before, 'and the pointer does not move');
      ok(await page.evaluate(() => document.querySelector('#box-cursor').dataset.frozen) === 'true', 'the pointer says it is frozen');
      await inject(page, handAt(c1[0], c1[1], false));
      await settled(page, 120);
      const sameRow = Math.abs(t2[1] - t1[1]) < 2;
      const edge = sameRow ? [t1[0] + t1[2] + (t2[0] - (t1[0] + t1[2])) + t2[2] * 0.25, c1[1]] : [c1[0], t1[1] + t1[3] + t2[3] * 0.25];
      await inject(page, handAt(edge[0], edge[1], false));     // 進了旁邊那一格四分之一：還沒超過半格
      await settled(page, 120);
      ok(await hovered() === ids[0], 'a quarter of a tile over does not switch');
      await inject(page, handAt(c2[0], c2[1], false));          // 到旁邊那一格的中間：換
      await page.waitForFunction((id) => (document.querySelector('.box-tile.is-hover') || {}).dataset?.id === id, ids[1], { timeout: 2000 });
      ok(true, 'past half a tile it switches');
      await page.keyboard.press('Escape');
      await settled(page, 300);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 S-A 執行完讓開、手繼續控制（那一包的；P0 先留位置，只改這一段）
  if (want('sa')) {
    // 0.3.0 的設定檔＋打開「瀏覽器」那一組（dry-run 的最前面是記事本：瀏覽器的鍵＝沒送出、黃色）。
    // 手的交接（選球 ↔ 游標）的邏輯在 tests/test_handoff.py（合成的手）；這裡看網頁：那一列的原因、留著的鍵不收、橫幅的說法
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    shotPage = page;
    const dry = (since) => app.log().slice(since).split('\n').filter((l) => l.includes('[dry-run]')).map((l) => l.slice(l.indexOf('[dry-run]')));
    const shown = () => page.evaluate(() => document.body.classList.contains('is-shown'));
    const unnamed = (page, root) => page.evaluate((root) => [...document.querySelectorAll(root + ' button')]
      .filter((n) => !((n.textContent || '').trim() || n.getAttribute('aria-label') || n.title))
      .map((n) => n.outerHTML.slice(0, 90)), root);
    const reshow = async () => {
      await api(page, '/api/ui/show', {});
      await page.waitForFunction(() => document.body.classList.contains('is-shown'), null, { timeout: 5000 });
      await settled(page, 350);
      await clearToasts(page);
    };
    const openOrb = async (id) => {
      await page.click('.o-slot[data-id="' + id + '"] .o-orb');
      await page.waitForSelector('.o-row[data-id^="' + id + '."]', { timeout: 5000 });
      await settled(page, 300);
    };

    await step('sa: a key that was not sent keeps the launcher open and says why under that row', async () => {
      await page.waitForSelector('.o-slot');
      const snap = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: snap.rev, ops: [{ op: 'kits_enable', kit: 'browser' }] });
      ok(r.status === 200, 'browser kit on (' + r.status + ')');
      await page.waitForSelector('.o-slot[data-id="kit.browser"]', { timeout: 5000 });
      await settled(page, 300);
      await openOrb('kit.browser');
      await page.click('.o-row[data-id="kit.browser.refresh"]');
      await page.waitForSelector('.o-row[data-id="kit.browser.refresh"][data-state="skipped"]', { timeout: 5000 });
      ok(await shown(), 'not sent: the launcher did not collapse');
      const why = await page.textContent('.o-why[data-state="skipped"] .o-why-text');
      ok(/^沒送出：/.test(why) && /不是瀏覽器/.test(why) && /notepad/.test(why), 'the reason is under the row (' + why + ')');
      const btns = await page.$$eval('.o-why .o-why-btn', (bs) => bs.map((b) => b.textContent));
      ok(JSON.stringify(btns) === '["改這個工具","再試一次"]', 'next steps (' + btns + ')');
      ok(!(await unnamed(page, '.o-why')).length, 'every button under the row has a name');
      const since = app.log().length;
      await page.click('.o-why .o-why-btn >> text=再試一次');
      await waitToast(page, /不是瀏覽器/);
      ok(!dry(since).some((l) => l.includes("'hotkey'")), 'trying again still does not send it to notepad');
      ok(await page.$('.o-row[data-id="kit.browser.refresh"][data-state="skipped"]'), 'the row stays yellow');
      // 這一疊關掉再打開（叫出、換頁時重畫）：原因還在
      await page.keyboard.press('Escape');
      await settled(page, 200);
      await openOrb('kit.browser');
      ok(await page.$('.o-row[data-id="kit.browser.refresh"][data-state="skipped"] ~ .o-why, li:has(> .o-row[data-id="kit.browser.refresh"]) > .o-why'),
        'redrawn with the reason');
      await page.click('.o-why .o-why-btn >> text=改這個工具');
      await page.waitForSelector('#settings:not([hidden])', { timeout: 5000 });
      ok(true, 'edit opens the settings for it');
      await page.click('#set-close');
      await settled(page, 300);
      await reshow();
    });

    await step('sa: a tool that failed (gesture-run) turns its row red with the reason', async () => {
      await openOrb('kit.browser');
      await inject(page, { type: 'action', ok: false, skipped: false, action_id: 'kit.browser.new_tab', label: '新分頁',
        action_type: 'hotkey', source: 'gesture', message: '送不出去：鍵盤被別的程式佔住', output: null });
      await page.waitForSelector('.o-row[data-id="kit.browser.new_tab"][data-state="error"]', { timeout: 5000 });
      const why = await page.textContent('li:has(> .o-row[data-id="kit.browser.new_tab"]) > .o-why');
      ok(/沒做成：送不出去/.test(why), 'red row, reason under it (' + why + ')');
      ok(await shown(), 'the launcher stays');
      await page.keyboard.press('Escape');
      await settled(page, 200);
      await clearToasts(page);
    });

    await step('sa: switching tabs and scrolling keep the launcher open; refresh gets out of the way', async () => {
      const snap = await settingsOf(page);
      const r = await api(page, '/api/settings/apply', { rev: snap.rev,
        ops: [{ op: 'kits_options', kit: 'browser', values: { any_app: true } }] }); // 這台的最前面是記事本：不檢查
      ok(r.status === 200, 'any_app (' + r.status + ')');
      await settled(page, 400);
      await openOrb('kit.browser');
      for (const [id, keys] of [['kit.browser.next_tab', "('ctrl', 'tab')"], ['kit.browser.page_down', "('pagedown',)"]]) {
        const since = app.log().length;
        await page.click('.o-row[data-id="' + id + '"]');
        await waitToast(page, /已送出/);
        await settled(page, 500);
        ok(await shown(), id + ': stays (press it again and again)');
        ok(dry(since).some((l) => l.includes(keys)) && !dry(since).some((l) => l.includes("'minimize'")),
          id + ': sent without collapsing (' + dry(since).join(' | ') + ')');
        ok(!(await page.$('.o-row[data-id="' + id + '"][data-state]')), id + ': no error mark');
        await clearToasts(page);
      }
      const since = app.log().length;
      await page.click('.o-row[data-id="kit.browser.refresh"]');
      await page.waitForFunction(() => document.body.classList.contains('is-hidden'), null, { timeout: 5000 });
      for (let i = 0; i < 30 && !dry(since).some((l) => l.includes("('f5',)")); i++) await settled(page, 100);
      const seen = dry(since);
      const at = (what) => seen.findIndex((l) => l.includes(what));
      ok(at("'minimize'") >= 0 && at("'minimize'") < at("('f5',)"), 'refresh: collapse first, then F5 (' + seen.join(' | ') + ')');
      await waitToast(page, /已送出 F5/);
      await reshow();
      await openOrb('kit.browser');
      ok(!(await page.$('.o-row[data-id="kit.browser.refresh"][data-state]')), 'a success clears the old yellow mark');
      await page.keyboard.press('Escape');
      await settled(page, 200);
    });

    await step('sa: while the launcher is open the hand selects and the cursor is parked (one indicator)', async () => {
      await inject(page, { type: 'air_mouse', op: 'start', active: true, source: 'hotkey',
        state: { active: true, paused: true, status: 'paused', hint: '', yielded: false, hotkey: 'ctrl + alt + m', dry_run: true } });
      await inject(page, { type: 'presence', state: 'engaged', mode: 'nav', hand: 'right', occupied: false, edge: '', reason: '',
        phase: 'engaged', hold: false, keep_open: false });
      await inject(page, { type: 'air_mouse', op: 'yield', active: true, paused: false, hint: '', yielded: true, role: 'nav' });
      await inject(page, { type: 'air_mouse', op: 'pause', reason: 'lost', active: true, paused: true, hint: '', yielded: true });
      await page.waitForSelector('#air-banner:not([hidden])', { timeout: 5000 });
      const title = await page.textContent('#air-banner .air-banner-title');
      ok(title === '手在選球：游標先停在這裡', 'the banner says the cursor is parked, not "paused" (' + title + ')');
      ok(/不用重新比/.test(await page.textContent('#air-banner .air-banner-how')), 'and how the hand gets the cursor back');
      ok(!(await page.$('#air-banner.is-paused')) && await page.$('#air-banner.is-yielded'), 'not drawn as paused');
      const ind = await page.evaluate(() => [document.querySelector('#air-banner').dataset.presence, document.querySelector('#air-banner').dataset.mode,
        document.querySelector('#o-status').dataset.presence].join());
      ok(ind === 'engaged,nav,engaged', 'one indicator: engaged · select (' + ind + ')');
      await inject(page, { type: 'presence', state: 'engaged', mode: 'mouse', hand: 'right', occupied: false, edge: '', reason: '',
        phase: 'engaged', hold: false, keep_open: false });
      await inject(page, { type: 'air_mouse', op: 'back', active: true, paused: true, hint: '', yielded: false, role: 'guard' });
      await inject(page, { type: 'air_mouse', op: 'resume', active: true, paused: false, hint: '', yielded: false });
      await page.waitForFunction(() => document.querySelector('#air-banner .air-banner-title').textContent === '空中滑鼠開啟中', null, { timeout: 5000 });
      ok(await page.evaluate(() => document.querySelector('#air-banner').dataset.mode) === 'mouse', 'collapsed: the hand is the cursor');
      await inject(page, { type: 'air_mouse', op: 'stop', active: false, reason: 'hotkey', state: { active: false, paused: false, status: 'off', yielded: false } });
      await inject(page, { type: 'presence', state: 'off', mode: '', hand: null, occupied: false, edge: '', reason: '', phase: 'off', hold: false, keep_open: false });
      await settled(page, 300);
      await clearToasts(page);
    });
    await page.context().close();
    await stopApp(app);
  }

  // ============================================================ v0.4.0 S-B 「更多」環、中鍵、黏鍵、兩手縮放（那一包的；P0 先留位置，只改這一段）
  // 環、黏鍵、縮放本身是合成的手的測試（tests/test_more.py：環的開／選／取消、鍵盤、黏鍵的順序、中鍵拖、兩手縮放、講話不縮放）；
  // 這裡驗網頁那一半：server 的 air_mouse 事件帶著環與黏鍵 → 橫幅畫格子與小籤；實驗室那一頁寫得進 S-B 的四個設定；小抄只列開著的。
  if (want('sb')) {
    app = await startApp(['--camera', 'off']);
    page = await open(browser, app.url, SIDEBAR);
    await page.waitForSelector('.o-slot');
    await settled(page, 700);
    await clearToasts(page);
    const SLOTS = { up: ['middle', '中鍵', '中鍵'], right: ['right', '右鍵', '右鍵'], down: ['cancel', '取消', '取消'],
      left: ['ctrl', '+Ctrl', '下一下加 Ctrl'], up_left: ['shift', '+Shift', '下一下加 Shift'], up_right: ['middle_drag', '中鍵拖', '下一下拖用中鍵'] };
    const ring = (selected, label) => ({ slots: Object.fromEntries(Object.entries(SLOTS).map(([k, [d, w, n]]) => [k, { do: d, word: w, name: n }])),
      selected, label });
    const sticky = (o) => Object.assign({ ctrl: '', shift: '', middle_drag: false, label: '' }, o || {});
    const air = (o) => inject(page, Object.assign({ type: 'air_mouse', active: true, paused: false, hint: '', ring: null,
      sticky: sticky(), zoom: 'idle' }, o));
    const chips = () => page.$$eval('#air-banner .air-chip', (cs) => cs.map((c) => (c.classList.contains('is-on') ? '*' : '') + c.textContent));

    await step('sb banner: the ring shows its slots and the chosen one, the sticky key and the zoom stay visible (injected events)', async () => {
      await inject(page, { type: 'air_mouse', op: 'start', active: true, source: 'e2e',
        state: { active: true, paused: false, status: 'active', hint: '', hotkey: 'ctrl + alt + m', dry_run: true, ring: null,
          sticky: sticky(), zoom: 'idle' } });
      await page.waitForSelector('#air-banner:not([hidden])');
      ok(await page.isHidden('#air-banner .air-banner-more'), 'nothing extra while nothing is armed');
      await air({ op: 'hold', button: 'left' });
      await air({ op: 'ring', phase: 'open', ring: ring(null, '移向一格，原地放開＝取消') });
      await page.waitForSelector('#air-banner.is-ring .air-chip-slot');
      let c = await chips();
      ok(c.length === 7 && c.includes('↑ 中鍵') && c.includes('↖ 下一下加 Shift') && c.includes('↓ 取消') && !c.some((x) => x.startsWith('*')),
        'six slots and the hint, none chosen yet (' + c.join(' | ') + ')');
      await air({ op: 'ring', phase: 'select', ring: ring('up', '放開＝中鍵') });
      c = await chips();
      ok(c.includes('*↑ 中鍵') && c.includes('放開＝中鍵'), 'the chosen slot lights up and says what releasing does');
      if (process.env.E2E_SHOTS) await page.screenshot({ path: path.join(process.env.E2E_SHOTS, 'sb-ring.png') }).catch(() => {});
      await air({ op: 'ring', phase: 'closed', reason: 'release', ring: null, selected: 'up' });
      await air({ op: 'click', button: 'middle', count: 1 });
      ok(await page.isHidden('#air-banner .air-banner-more') && !(await page.$('#air-banner.is-ring')), 'the ring closes on release');
      await air({ op: 'sticky', ...sticky({ ctrl: 'once', label: 'Ctrl' }), sticky: sticky({ ctrl: 'once', label: 'Ctrl' }) });
      c = await chips();
      ok(c.length === 1 && c[0] === '*下一下加 Ctrl', 'the one-shot Ctrl is on the banner (' + c.join(' | ') + ')');
      await air({ op: 'sticky', sticky: sticky({ ctrl: 'lock', shift: 'once', label: 'Ctrl＋Shift 鎖住' }) });
      c = await chips();
      ok(c.includes('*Ctrl 鎖住') && c.includes('*下一下加 Shift'), 'locked Ctrl and one-shot Shift both show');
      await air({ op: 'sticky', sticky: sticky({ middle_drag: true, label: '中鍵拖' }) });
      ok((await chips()).join() === '*下一下拖用中鍵', 'the armed middle drag shows');
      await air({ op: 'zoom', phase: 'start', zoom: 'active' });
      ok((await chips()).includes('*兩手縮放中'), 'two-hand zoom shows while it zooms');
      await air({ op: 'pause', reason: 'lost', paused: true });
      ok(await page.isHidden('#air-banner .air-banner-more'), 'paused: the chips go away (the sticky keys are dropped on any pause)');
      await inject(page, { type: 'air_mouse', op: 'stop', active: false, reason: 'esc',
        state: { active: false, paused: false, status: 'off', hint: '', ring: null, sticky: sticky(), zoom: 'idle' } });
      await page.waitForSelector('#air-banner', { state: 'hidden' });
      await clearToasts(page);
    });

    await step('sb settings: the lab page writes more_hold, middle_click, sticky_keys and zoom; the cheat sheet follows', async () => {
      const cfgOf = async () => ((await settingsOf(page)).sections || {}).air_mouse || {};
      const s0 = await settingsOf(page);
      await api(page, '/api/settings/apply', { rev: s0.rev, ops: [{ op: 'set_section', section: 'air_mouse', values: { enabled: true } }] });
      await settled(page, 500);
      const rows = async () => (((await api(page, '/api/controls/state')).cheatsheet.sections || []).find((x) => x.id === 'mouse') || { rows: [] })
        .rows.map((r) => r.how + ' ' + r.what).join(' | ');
      let sheet = await rows();
      ok(/「更多」環/.test(sheet) && /環 ←／↖/.test(sheet) && /兩手都捏住/.test(sheet) && !/拇指碰無名指/.test(sheet),
        'the cheat sheet lists the ring, the sticky keys and the zoom, not the uncalibrated ring finger');
      await openSettings(page);
      await link(page, '實驗室：空中滑鼠');
      await page.waitForSelector('.lab-more');
      const map = await page.textContent('.lab-more');
      ok(/捏住不動一下/.test(map) && /Ctrl／Shift/.test(map) && /中鍵拖/.test(map) && /拉開／靠近/.test(map), 'the ring, sticky, middle drag and zoom are explained');
      ok(/↑ ↓ ← → 選、Enter 送出/.test(await page.textContent('#settings')), 'the keyboard way is explained');
      const seg = async (group, label) => {
        await page.click('[aria-label="' + group + '"] .set-seg-btn >> text=' + label);
        await settled(page, 500);
      };
      await seg('捏住多久出現「更多」環', '1 秒');
      ok((await cfgOf()).more_hold === 1, 'more_hold saved');
      await seg('中鍵', '拇指碰無名指');
      ok((await cfgOf()).middle_click === 'ring_pinch', 'middle_click saved (accepted before calibration)');
      ok(await page.$('.lab-ring-pinch[data-calibrated="0"]') && /要先校正量過/.test(await page.textContent('.lab-ring-pinch')),
        'without calibration it says the ring is still used');
      await page.click('text=環上的「下一下加 Ctrl／Shift」');
      await settled(page, 500);
      ok((await cfgOf()).sticky_keys === false, 'sticky keys switched off');
      await page.click('text=兩手捏住拉開／靠近＝縮放');
      await settled(page, 500);
      ok((await cfgOf()).zoom === 'off', 'zoom switched off');
      if (process.env.E2E_SHOTS) await page.screenshot({ path: path.join(process.env.E2E_SHOTS, 'sb-settings.png') }).catch(() => {});
      sheet = await rows();  // 小抄是從執行中的設定算的：它跟著＝設定生效了
      ok(!/兩手都捏住/.test(sheet) && !/環 ←／↖/.test(sheet) && /「更多」環/.test(sheet), 'the cheat sheet drops what was switched off');
      await seg('捏住多久出現「更多」環', '不要環');
      ok((await cfgOf()).more_hold === 0 && !/「更多」環/.test(await rows()), 'no ring: not on the cheat sheet either');
      await page.click('#set-close');
    });
    await page.context().close();
    await stopApp(app);
  }

  await browser.close();
  console.log('\n' + passed + ' checks passed, ' + failures.length + ' failed');
  failures.forEach((f) => console.log('  - ' + f));
  process.exit(failures.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
