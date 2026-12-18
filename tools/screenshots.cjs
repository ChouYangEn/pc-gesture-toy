// 重拍 docs/screenshots/ 的圖：起一個 dry-run ＋模擬鏡頭的 GestureToy，用 Playwright 的 Chromium 截圖。
//
//   node tools/screenshots.cjs [python 執行檔]
//
// 需要 Node 與 playwright（npm i -g playwright && npx playwright install chromium）。
// 只是開發用的工具，GestureToy 本身不需要 Node。
'use strict';
const { spawn } = require('child_process');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'docs', 'screenshots');
const PY = process.argv[2] || (process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python');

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
  // JPEG：背景的大片漸層用 PNG 存一張要 2 MB，JPEG 90 只要幾百 KB、字一樣清楚
  await page.screenshot({ path: path.join(OUT, name), type: 'jpeg', quality: 90 });
  console.log('saved', name);
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 820 }, deviceScaleFactor: 2 });

  // 1) 模擬鏡頭：等到「已武裝」與「看得到手」
  let app = await startApp(8797, ['--fake-camera']);
  let page = await ctx.newPage();
  page.on('console', (m) => { if (m.type() === 'error') console.log('console:', m.text()); });
  await page.goto(app.url);
  await page.waitForSelector('.tile');
  // 截圖本身要花半秒左右，所以一看到「已武裝」就拍（模擬的手會停 1.4 秒才滑）
  await page.waitForSelector('#orb[data-state="armed"].has-hand', { timeout: 30000 });
  await shot(page, 'launcher-camera-armed.jpg');
  await page.waitForSelector('#orb.flash', { timeout: 30000 });
  await shot(page, 'gesture-fired.jpg');

  // 2) 指令輸出抽屜（dry-run 的輸出）
  await page.click('.tile[data-id="repo-status"]');
  await page.waitForSelector('#drawer.open');
  await page.waitForTimeout(600);
  await shot(page, 'command-output.jpg');
  await page.keyboard.press('Escape');
  app.child.kill();
  await page.close();

  // 3) 鏡頭關著：純滑鼠鍵盤、子選單、收起
  app = await startApp(8796, ['--camera', 'off']);
  page = await ctx.newPage();
  await page.goto(app.url);
  await page.waitForSelector('.tile');
  await page.waitForTimeout(900);
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(500);
  await shot(page, 'launcher-camera-off.jpg');
  await page.click('.tile[data-id="media"]');
  await page.waitForTimeout(900);
  await shot(page, 'submenu.jpg');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(900);
  await shot(page, 'hidden.jpg');

  // 4) 沒有 token
  const locked = await ctx.newPage();
  await locked.goto(app.url.replace(/\?token=.*/, ''));
  await locked.waitForTimeout(500);
  await shot(locked, 'no-token.jpg');
  app.child.kill();

  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
