// 重拍 docs/screenshots/ 的圖：起幾個 dry-run 的 GestureToy（其中一個用模擬鏡頭），用 Playwright 的 Chromium 截圖。
//
//   node tools/screenshots.cjs [python 執行檔]
//
// 需要 Node 與 playwright（npm i -g playwright && npx playwright install chromium）。
// 只是開發用的工具，GestureToy 本身不需要 Node。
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

const children = [];
process.on('exit', () => children.forEach((c) => { try { c.kill(); } catch (e) { /* 已經結束 */ } }));

function startApp(port, extra) {
  return new Promise((resolve, reject) => {
    const child = spawn(PY, ['-m', 'gesture_toy', '--dry-run', '--no-browser', '--port', String(port), ...extra], {
      cwd: ROOT, env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    });
    children.push(child);
    let buf = '';
    const timer = setTimeout(() => reject(new Error('app did not start:\n' + buf)), 20000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (d) => {
      buf += d;
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+\/\?token=[\w-]+/);
      if (m) { clearTimeout(timer); setTimeout(() => resolve({ child, url: m[0] }), 600); }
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
  page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text()); });
  page.on('pageerror', (e) => console.log('pageerror:', e.message));
  await page.goto(url);
  return page;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  for (const f of fs.readdirSync(OUT)) if (f.endsWith('.jpg')) fs.unlinkSync(path.join(OUT, f));
  const browser = await chromium.launch();

  // 1) 側邊欄（鏡頭關著）：升起來的中途、收著、打開一顆、展開下一層、指令輸出、寬視窗
  let app = await startApp(8796, ['--camera', 'off']);
  let page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(330);
  await page.evaluate(() => document.getAnimations().forEach((a) => a.pause()));
  await shot(page, 'sidebar-rise.jpg');
  await page.evaluate(() => document.getAnimations().forEach((a) => a.play()));
  await page.waitForTimeout(1200);
  // 先做兩件事，讓「最近」不是空的
  await page.keyboard.press('1');
  await page.waitForTimeout(300);
  await page.keyboard.press('2');
  await page.waitForTimeout(300);
  await page.keyboard.press('Escape');
  await page.keyboard.press('5');
  await page.mouse.move(120, 520);
  await page.waitForTimeout(3200);  // 等 toast 消失
  await shot(page, 'sidebar.jpg');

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

  const wide = await open(browser, app.url, WIDE);
  await wide.waitForSelector('.o-slot');
  await wide.waitForTimeout(1600);
  await wide.keyboard.press('2');
  await wide.waitForTimeout(1200);
  await shot(wide, 'sidebar-wide.jpg');

  // 沒有 token
  const locked = await open(browser, app.url.replace(/\?token=.*/, ''), SIDEBAR);
  await locked.waitForTimeout(500);
  await shot(locked, 'no-token.jpg');
  for (const p of [page, wide, locked]) await p.context().close();  // 先關頁面，免得它們在 app 結束後一直重連
  app.child.kill();

  // 2) 模擬鏡頭：打開狀態球，等「已武裝」而且看得到手
  app = await startApp(8797, ['--fake-camera']);
  page = await open(browser, app.url, SIDEBAR);
  await page.waitForSelector('.o-slot');
  await page.waitForTimeout(1200);
  await page.click('#o-status');
  // 「已武裝」只有 0.6～1.4 秒，而這麼多模糊的玻璃，截一張就要半秒以上：
  // 先截，截完再確認還是「已武裝」（中間不可能跳走又跳回來），不是的話等下一輪
  const armed = '#o-cam[data-state="armed"].has-hand';
  for (let tries = 0; ; tries++) {
    await page.waitForSelector(armed, { timeout: 30000 });
    const buf = await page.screenshot({ type: 'jpeg', quality: 85 });
    if (await page.$(armed)) { fs.writeFileSync(path.join(OUT, 'sidebar-camera.jpg'), buf); console.log('saved sidebar-camera.jpg'); break; }
    if (tries > 8) throw new Error('沒拍到「已武裝」');
    await page.waitForSelector(armed, { state: 'detached', timeout: 30000 }).catch(() => {});
    await page.waitForFunction((sel) => !document.querySelector(sel), armed);
  }
  await page.context().close();
  app.child.kill();

  // 3) 舊的方塊格還在：[app] layout = "grid"、window = "app"
  const example = fs.readFileSync(path.join(ROOT, 'config', 'actions.example.toml'), 'utf8');
  const gridToml = path.join(os.tmpdir(), 'gesture-toy-grid.toml');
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
  fs.unlinkSync(gridToml);

  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
