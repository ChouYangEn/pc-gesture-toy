// GestureToy 前端的核心：原生 JS，沒有框架、沒有 build。
// 跟 server 講話只有兩條路：fetch /api/*（帶 token header）、EventSource /api/events（帶 token query）。
// 設定檔來的字一律用 textContent 放進畫面（不用 innerHTML），innerHTML 只放 icons.js 自己寫死的 SVG。
//
// 畫面長什麼樣是「layout」的事：orbs.js（右邊一排球，預設）與 grid.js（舊的方塊格），
// 由設定檔 [app] layout 決定。這支只管：token、API、事件、鏡頭狀態、動態紀錄、toast、輸出抽屜、
// 顯示／收起、鍵盤的共用鍵，然後把畫面的事交給 layout。
//
// v0.4.0 的每一包（parts，docs/plans/v040-contract.md「網頁的掛載點」）從自己的檔案接進來，不改這支：
//   (window.GTParts = window.GTParts || []).push({ name, make(core) { return { …可選的方法 } } });
//   applyState(st)、onEvent(ev)（每一個事件都會收到，自己挑 type）、frame(now)、onKey(e)（回 true＝這一下是我的）、
//   settings(h)（設定畫面：{links, views, homeTop, menuTop, editExtra, onEvent, frame}，settings.js 叫）、
//   stackHead(menu, el)／stackFoot(menu, el)／railEnd(el)（orbs.js 畫一疊、一排球的時候叫）、
//   panel()（疊在最上面的大畫面：'settings'｜'practice'｜''，currentPanel() 先問它；開關時叫 core.syncPanel()）；
//   claim 的兩個（回 true＝這一包接手）：feedList(ol, n)（orbs.js 畫「最近」之前）、quietAction(ev)（動作做完、說一聲之前）。
//   自己的畫面放在 core.layer()（#parts-layer：疊在設定、練習場上面，toast、對話框下面）。
'use strict';
// 畫面上顯示的數字：最多兩位小數、去掉尾巴的 0（0.9774999999999999 → 0.98）。只管顯示，不改存的值。
window.GTNum = function (v) {
  if (v === undefined || v === null || v === '') return '';
  const n = Number(v);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : String(v);
};
(function () {
  const $ = (sel, el) => (el || document).querySelector(sel);
  const ICON = (name, cls) => window.GTIcons.svg(name, cls) || '';

  // ---------------------------------------------------------------- token
  const TOKEN_KEY = 'gesturetoy.token';
  const params = new URLSearchParams(location.search);
  if (params.has('token')) {
    sessionStorage.setItem(TOKEN_KEY, params.get('token'));
    history.replaceState(null, '', location.pathname); // 網址列不留 token
  }
  const token = sessionStorage.getItem(TOKEN_KEY) || '';

  const TYPE_LABEL = { hotkey: '快捷鍵', command: '指令', url: '網址', open: '開啟', menu: '選單', ui: 'GestureToy', media: '媒體' };
  // 手勢的名字與圖示：正式名稱＝手勢庫目錄的 id（motion.swipe_up、pose.thumbs_up、custom.<id>），
  // 名字從 server 來（/api/state 的 gesture_meta）；這裡只是還沒連上時的備用
  const GESTURE_META = {
    'motion.swipe_up': { icon: 'arrow-up', text: '向上滑' },
    'motion.swipe_down': { icon: 'arrow-down', text: '向下滑' },
    'motion.swipe_left': { icon: 'arrow-left', text: '向左滑' },
    'motion.swipe_right': { icon: 'arrow-right', text: '向右滑' },
    'two.both_open': { icon: 'hands', text: '雙手張開停住' },
  };
  const OLD_NAMES = { swipe_up: 'motion.swipe_up', swipe_down: 'motion.swipe_down', swipe_left: 'motion.swipe_left',
    swipe_right: 'motion.swipe_right', both_palms: 'two.both_open' };
  const HAND_COLOR = { left: '#22d3ee', right: '#f472b6' };
  const HAND_NAME = { left: '左手', right: '右手' };
  const CAM_LABEL = {
    off: '鏡頭關閉', starting: '鏡頭啟動中', watching: '偵測中', idle: '偵測中',
    arming: '停住…', armed: '準備好', cooldown: '觸發！', fired: '觸發！',
    error: '鏡頭錯誤', unavailable: '鏡頭套件未安裝', locked: '暫停手勢中',
  };
  const CONNECTIONS = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11],
    [11, 12], [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20]];

  const S = {
    state: null,
    config: null,
    visible: true,
    connected: false,
    camera: { state: 'off', message: '' },
    det: { state: 'idle' },
    detAt: 0,
    flashUntil: 0,
    feed: [],
    points: null,
    rev: 0,             // 骨架換了幾次（每筆 landmarks、鏡頭關掉、canvas 換大小）：畫骨架的地方沒換就不重畫
    hands: [],          // 每隻手：{hand: left|right, points, pointer, pinch, open}（只有座標）
    locked: false,      // 暫停手勢（雙手張開停住；ui.lock）
    aspect: 4 / 3,
    lastOutput: null,   // 最後一次指令輸出（抽屜關掉之後還叫得回來）
    replayUntil: 0,
    presence: null,     // v0.4.0：手的狀態（presence 事件、/api/state 的 presence；P1 送、P4 畫）
    system: null,       // v0.4.0：工作階段、全螢幕（system 事件；P3）
  };
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // ---------------------------------------------------------------- API
  async function api(path, body) {
    const opts = { method: body === undefined ? 'GET' : 'POST', headers: { 'X-GestureToy-Token': token } };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(path, opts);
    wake();  // 回來的東西多半會改畫面
    if (r.status === 403) {
      showLock('token 不對或過期了（GestureToy 重新啟動過？）');
      throw new Error('forbidden');
    }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const err = new Error(data.detail || data.error || r.statusText);
      err.status = r.status;
      err.data = data; // 例如錄自訂手勢被拒絕時的 conflicts
      throw err;
    }
    return data;
  }

  function showLock(reason) {
    if (reason) $('#lock-reason').textContent = reason;
    $('#lock').hidden = false;
  }

  // ---------------------------------------------------------------- 共用的小零件
  // 自己上傳的圖示（img:<雜湊>.png）：帶 token 去拿，變成 blob: 網址給 <img>。
  // 不用 <img src="/api/icons/…">：那樣 token 得放進網址；而且直接打開那個網址的話，沒有 token 一律 403。
  const imgCache = new Map(); // 名字 → Promise<blob 網址>
  function iconUrl(icon) {
    const name = icon.slice(4);
    if (!imgCache.has(name)) {
      imgCache.set(name, fetch('/api/icons/' + encodeURIComponent(name), { headers: { 'X-GestureToy-Token': token } })
        .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(r.status))))
        .then((b) => URL.createObjectURL(b))
        .catch((e) => { imgCache.delete(name); throw e; }));
    }
    return imgCache.get(name);
  }
  function iconImg(icon, cls) {
    const img = document.createElement('img');
    img.className = cls || 'icon-img';
    img.alt = '';
    img.decoding = 'async';
    iconUrl(icon).then((u) => { img.src = u; }).catch(() => { img.replaceWith(Object.assign(document.createElement('span'), { innerHTML: ICON('bolt') })); });
    return img;
  }

  function iconNode(a, cls) {
    const span = document.createElement('span');
    span.className = cls;
    const name = a.icon || (a.type === 'menu' ? 'stack' : 'bolt');
    if (name.startsWith('img:')) { span.append(iconImg(name)); span.classList.add('is-img'); }
    else if (window.GTIcons.has(name)) span.innerHTML = ICON(name);
    else if (/^[a-z0-9-]+$/.test(name)) span.innerHTML = ICON('bolt');
    else { span.textContent = name; span.classList.add('is-emoji'); } // emoji 或其他文字
    return span;
  }

  function keycaps(list, cls) {
    const d = document.createElement('span');
    d.className = cls || 'keys';
    (list || []).forEach((k, i) => {
      if (i) d.append('+');
      const kb = document.createElement('kbd');
      kb.textContent = k;
      d.append(kb);
    });
    return d;
  }

  // 一行說明：快捷鍵＝鍵帽、選單＝幾項、網址＝網域（或 hint）、其他＝hint 或指令
  function detailNode(a, cls) {
    let d;
    if (a.type === 'hotkey' && a.keycaps) {
      d = keycaps(a.keycaps, cls);
    } else {
      d = document.createElement('span');
      d.className = cls;
      if (a.type === 'menu') {
        d.textContent = (a.items || []).length + ' 項 ›';
      } else if (a.type === 'url') {
        let host = a.detail;
        try { const u = new URL(a.detail); host = u.host || a.detail; } catch (e) { /* ms-settings: 之類 */ }
        d.textContent = a.hint || (a.browser ? a.browser.text + ' · ' + host : host);
      } else {
        d.textContent = a.hint || a.detail;
        if (!a.hint) d.classList.add('mono');
      }
    }
    d.title = a.detail || '';
    return d;
  }

  const timeFmt = new Intl.DateTimeFormat('zh-TW', { hour: '2-digit', minute: '2-digit', hour12: false });
  const dateFmt = new Intl.DateTimeFormat('zh-TW', { month: 'long', day: 'numeric', weekday: 'long' });
  function tickClock() {
    const now = new Date();
    document.querySelectorAll('[data-clock]').forEach((el) => { el.textContent = timeFmt.format(now); });
    document.querySelectorAll('[data-date]').forEach((el) => { el.textContent = dateFmt.format(now); });
  }

  // ---------------------------------------------------------------- 鏡頭狀態
  function camOn() { return !['off', 'error', 'unavailable'].includes(S.camera.state); }
  function camSupported() { const st = S.state || {}; return !!(st.camera_supported || st.fake_camera); }

  function setCamera(c) {
    // P13（[camera] retry）：「關＋原因」是在等安靜的重試；直接變成偵測中＝自己接上了（視訊會議結束、睡眠回來），說一聲
    const back = S.camera.state === 'off' && !!S.camera.message && c.state === 'watching';
    S.camera = c;
    document.body.dataset.cam = ['off', 'error', 'unavailable'].includes(c.state) ? 'off' : 'on';
    if (!camOn()) { S.points = null; S.rev += 1; }
    if (c.state === 'error' && c.message) toast('err', '鏡頭：' + c.message);
    if (back) toast('ok', '鏡頭開好了');
    renderStatus();
  }

  function visualState() {
    const c = S.camera.state;
    if (!camOn()) return c === 'off' && !camSupported() ? 'unavailable' : c;
    if (c === 'starting') return 'starting';
    if (S.locked) return 'locked';
    if (performance.now() < S.flashUntil) return 'fired';
    // 「觸發！」只在真的有手勢觸發時亮（flashUntil）；偵測器自己的冷卻（例如沒綁的滑動）只是回到偵測中
    return S.det.state === 'idle' || S.det.state === 'cooldown' ? 'watching' : S.det.state;
  }

  // 一個手勢的名字、圖示、emoji（名字從 server 的目錄來；舊名字 swipe_up 也認得）
  function gestureMeta(id) {
    const gid = OLD_NAMES[id] || id;
    const m = ((S.state || {}).gesture_meta || {})[gid];
    const base = GESTURE_META[gid] || {};
    const icon = (m && m.icon) || base.icon || 'spark';
    return { id: gid, icon: window.GTIcons.has(icon) ? icon : 'spark', text: (m && m.name) || base.text || gid,
      glyph: (m && m.glyph) || '', hands: (m && m.hands) || 1, fires: !m || m.fires !== false };
  }
  // 手勢庫現在看到的姿勢（給狀態球的小字）：有手的那一隻，右手優先
  function poseNow() {
    const hands = (((S.det || {}).lib || {}).hands || []).filter((h) => h.present && h.pose);
    const h = hands.find((x) => x.hand === 'right') || hands[0];
    return h ? gestureMeta(h.pose).text : '';
  }

  // 給 layout 的一份狀態：哪一種、標題、小字、進度（0–1，準備的圈）
  function status() {
    const vs = visualState();
    let label = CAM_LABEL[vs] || vs;
    if (vs === 'armed' && S.det.remaining !== undefined) {
      const left = Math.max(0, S.det.remaining - (performance.now() - S.detAt) / 1000);
      label = '準備好 ' + left.toFixed(1) + 's';
    }
    let sub = '';
    if (vs === 'off') sub = S.camera.message || '滑鼠鍵盤照樣能用'; // 有原因＝開不到、在等重試（P13）
    else if (vs === 'unavailable') sub = ((S.state || {}).camera_install || {}).available ? '還沒安裝 · 按 C 一鍵安裝' : '不能用 · 按 C 看原因';
    else if (vs === 'watching') sub = S.points ? (poseNow() ? '看到：' + poseNow() : '張開手掌停住') : '把手舉到鏡頭前';
    else if (vs === 'arming') sub = '別動…';
    else if (vs === 'armed') sub = '現在滑！';
    else if (vs === 'locked') sub = unlockHow(); // 只看一隻手（num_hands = 1）時不能叫人雙手張開（P4：nav.js 的 GTIndicator.pauseHow）
    else if (vs === 'starting') sub = S.camera.message || '';
    else if (vs === 'error') sub = S.camera.message || '看訊息';
    if ((S.state || {}).fake_camera && camOn()) sub = sub + '（模擬）';
    const g = (S.config || {}).gestures || { arm_hold: 0.5, arm_window: 2.5 };
    const dt = (performance.now() - S.detAt) / 1000;
    let p = 0;
    if (vs === 'arming') p = Math.min(1, (S.det.progress || 0) + dt / g.arm_hold);
    else if (vs === 'armed') p = Math.max(0, ((S.det.remaining || 0) - dt) / (S.det.window || g.arm_window));
    else if (vs === 'fired') p = 1;
    return { vs, label, sub, progress: p, on: camOn(), supported: camSupported(),
      privacy: camOn() && !(S.state || {}).fake_camera, hand: !!S.points && vs !== 'fired' };
  }

  // 暫停手勢怎麼繼續：一句話只在 nav.js 的 GTIndicator.pauseHow（狀態球、[hotkeys] 的 ui.lock、兩隻手時才說雙手張開）
  function unlockHow() {
    if (window.GTIndicator) return window.GTIndicator.pauseHow(S.config, true);
    return '雙手張開停住 ' + window.GTNum(((S.config || {}).gestures || {}).both_hold || 1) + ' 秒解開';
  }

  function renderStatus() {
    if (layout) layout.status(status());
  }

  // 整個畫面（練習場、錄自訂手勢）：兩隻手的骨架等比例放進 canvas、置中，標「左手／右手」。只有座標，沒有影像。
  // canvas 在畫面上多大：問一次、之後由 ResizeObserver 告訴我們（每一格都 getBoundingClientRect 會逼瀏覽器在寫完 DOM 之後
  // 馬上重排版面：練習場量到每秒 32 次，tools/page_perf.cjs）
  const canvasSize = new WeakMap();
  const canvasWatch = window.ResizeObserver ? new ResizeObserver((entries) => entries.forEach((e) => {
    canvasSize.set(e.target, { width: e.contentRect.width, height: e.contentRect.height });
    S.rev += 1;  // 大小變了：canvas 會被清掉，骨架要重畫
    wake();
  })) : null;
  function fitCanvas(cv) {
    const dpr = window.devicePixelRatio || 1;
    let r = canvasSize.get(cv);
    if (!r || !r.width) {
      const b = cv.getBoundingClientRect();
      r = { width: b.width, height: b.height };
      if (canvasWatch && !canvasSize.has(cv)) canvasWatch.observe(cv);
      canvasSize.set(cv, r);
    }
    const w = Math.max(1, Math.round(r.width * dpr));
    const h = Math.max(1, Math.round(r.height * dpr));
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w: r.width, h: r.height };
  }
  // 骨架的光：底下先畫一筆粗的、半透明的（canvas 的 shadowBlur 每一筆都要做一次高斯模糊，沒有 GPU 時很貴）
  function strokeBones(ctx, P, color, width) {
    const bones = () => { ctx.beginPath(); CONNECTIONS.forEach(([a, b]) => { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); }); ctx.stroke(); };
    ctx.lineCap = 'round';
    ctx.strokeStyle = color;
    ctx.globalAlpha = 0.22;
    ctx.lineWidth = width * 2.6;
    bones();
    ctx.globalAlpha = 1;
    ctx.lineWidth = width;
    bones();
  }
  let bodyFont = '';
  function drawStage(cv, opts) {
    opts = opts || {};
    const { ctx, w, h } = fitCanvas(cv);
    ctx.clearRect(0, 0, w, h);
    const aspect = S.aspect || 4 / 3;
    let fw = w, fh = w / aspect;
    if (fh > h) { fh = h; fw = h * aspect; }
    const ox = (w - fw) / 2, oy = (h - fh) / 2;
    const map = ([x, y]) => [ox + x * fw, oy + y * fh];
    ctx.strokeStyle = 'rgba(255,255,255,.08)';
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 6]);
    ctx.strokeRect(ox + 0.5, oy + 0.5, fw - 1, fh - 1);
    ctx.setLineDash([]);
    const k = Math.max(0.6, Math.min(1, fh / 360));
    (S.hands || []).forEach((hd) => {
      const color = opts.color || HAND_COLOR[hd.hand] || '#a3e635';
      const P = hd.points.map(map);
      strokeBones(ctx, P, color, 3 * k);
      ctx.fillStyle = '#fff';
      P.forEach(([x, y], i) => { ctx.beginPath(); ctx.arc(x, y, ([4, 8, 12, 16, 20].includes(i) ? 4 : 2.6) * k, 0, Math.PI * 2); ctx.fill(); });
      if (hd.pinch) {
        const x = (P[4][0] + P[8][0]) / 2, y = (P[4][1] + P[8][1]) / 2;
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2.5 * k;
        ctx.beginPath(); ctx.arc(x, y, 13 * k, 0, Math.PI * 2); ctx.stroke();
      }
      if (opts.labels !== false) {
        if (!bodyFont) bodyFont = getComputedStyle(document.body).fontFamily;  // 問一次（每一格問＝每一格重算樣式）
        ctx.font = '700 ' + Math.round(13 * k) + 'px ' + bodyFont;
        ctx.fillStyle = color;
        ctx.textAlign = 'center';
        ctx.fillText(HAND_NAME[hd.hand] || '', P[0][0], P[0][1] + 24 * k);
      }
    });
    return { w, h };
  }

  function toggleCamera() {
    if (!camSupported()) { offerCameraInstall(); return; }
    const on = !camOn();
    api('/api/camera', { on }).then((r) => setCamera(r.camera)).catch((e) => toast('err', e.message));
  }

  // 手的骨架（只有 21 個點，沒有影像）。每一個 canvas 各自記鏡頭跟到哪、尾巴。
  const views = new WeakMap();
  function drawHand(cv, size, color, zoom) {
    const dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(size * dpr)) { cv.width = Math.round(size * dpr); cv.height = Math.round(size * dpr); }
    const pts = S.points;
    const v = views.get(cv) || { view: null, trail: [], key: '' };
    views.set(cv, v);
    // 骨架沒換（S.rev：每來一筆 landmarks 加一）、顏色與大小也沒換：這一格不用重畫
    const key = [S.rev, color, size, zoom, cv.width, visualState() === 'fired'].join('|');
    if (v.key === key) return;
    v.key = key;
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);
    if (!pts || visualState() === 'fired') { v.view = null; v.trail = []; return; }
    // 鏡頭慢慢跟著手走：手看得清楚，快速滑動時又看得出它往哪邊衝
    const palmN = [0, 5, 9, 13, 17].reduce((acc, i) => [acc[0] + pts[i][0] / 5, acc[1] + pts[i][1] / 5], [0, 0]);
    if (!v.view) v.view = palmN.slice();
    v.view[0] += (palmN[0] - v.view[0]) * 0.32;  // 一秒畫 20 格（FRAME_MS）時跟 60 格的 0.12 一樣快
    v.view[1] += (palmN[1] - v.view[1]) * 0.32;
    const W = size * (zoom || 2.2), H = W / S.aspect;
    const map = ([x, y]) => [size / 2 + (x - v.view[0]) * W, size * 0.45 + (y - v.view[1]) * H];
    const P = pts.map(map);
    const palm = map(palmN);
    v.trail.push(palmN);
    if (v.trail.length > 6) v.trail.shift();
    const k = size / 172;
    ctx.lineCap = 'round';
    v.trail.forEach((pn, i) => {
      const p = map(pn);
      ctx.fillStyle = color;
      ctx.globalAlpha = (i / v.trail.length) * 0.4;
      ctx.beginPath(); ctx.arc(p[0], p[1], (2 + i * 0.7) * k, 0, Math.PI * 2); ctx.fill();
    });
    strokeBones(ctx, P, color, Math.max(1.2, 2.4 * k));
    ctx.fillStyle = '#fff';
    P.forEach(([x, y], i) => {
      ctx.beginPath(); ctx.arc(x, y, ([4, 8, 12, 16, 20].includes(i) ? 3 : 2) * Math.max(0.6, k), 0, Math.PI * 2); ctx.fill();
    });
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.9;
    ctx.beginPath(); ctx.arc(palm[0], palm[1], 3.5 * Math.max(0.6, k), 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 1;
  }

  // ---------------------------------------------------------------- 動態紀錄
  function pushFeed(kind, icon, text, sub, extra) {
    S.feed.unshift(Object.assign({ kind, icon, text, sub: sub || '', t: Date.now() }, extra || {}));
    S.feed = S.feed.slice(0, 6);
    if (layout) layout.feed();
  }
  function ago(t) {
    const s = Math.round((Date.now() - t) / 1000);
    if (s < 5) return '剛剛';
    if (s < 60) return s + ' 秒前';
    if (s < 3600) return Math.floor(s / 60) + ' 分前';
    return Math.floor(s / 3600) + ' 小時前';
  }
  // prefix 'feed' → li.feed-item > .feed-icon、.feed-text、.feed-time
  function feedItem(f, prefix) {
    const li = document.createElement('li');
    li.className = prefix + '-item';
    li.dataset.kind = f.kind;
    const ic = document.createElement('span');
    ic.className = prefix + '-icon';
    ic.innerHTML = ICON(f.icon);
    const tx = document.createElement('span');
    tx.className = prefix + '-text';
    tx.textContent = f.text;
    if (f.sub) {
      const sm = document.createElement('small');
      sm.textContent = f.sub;
      tx.append(sm);
    }
    const tm = document.createElement('span');
    tm.className = prefix + '-time';
    tm.textContent = ago(f.t);
    li.append(ic, tx, tm);
    return li;
  }

  // ---------------------------------------------------------------- toast／抽屜
  // 字一定完整顯示（會換行，不截斷）：指令、路徑被切掉就沒用了。字越多停越久，點一下就收掉。
  // kind：ok｜err｜info｜skip（沒送出：黃色，不是錯誤；契約 4.3）
  // opts.ms＝停多久；opts.closable＝有 ✕、點擊穿過提示本身（只有 ✕ 吃點擊，不擋底下的按鈕）
  function toast(kind, text, opts) {
    const o = opts || {};
    const el = document.createElement('div');
    el.className = 'toast ' + kind;
    el.setAttribute('role', kind === 'err' ? 'alert' : 'status');
    el.innerHTML = ICON(kind === 'err' ? 'x' : kind === 'ok' ? 'check' : 'spark');
    const span = document.createElement('span');
    span.textContent = text;
    el.append(span);
    $('#toasts').append(el);
    while ($('#toasts').children.length > 3) $('#toasts').firstElementChild.remove();
    const leave = () => { el.classList.add('leaving'); setTimeout(() => el.remove(), 400); };
    if (o.closable) {
      el.classList.add('is-pass');
      const x = document.createElement('button');
      x.type = 'button';
      x.className = 'toast-x';
      x.setAttribute('aria-label', '關掉這個提示');
      x.textContent = '✕';
      x.addEventListener('click', leave);
      el.append(x);
    } else {
      el.addEventListener('click', leave);
    }
    const long = kind === 'err' || kind === 'skip'; // 要讀原因的：停久一點
    setTimeout(leave, o.ms || Math.min(14000, (long ? 4200 : 2200) + String(text).length * (long ? 70 : 30)));
  }

  // ---------------------------------------------------------------- 對話框
  // 一個時間只有一個。opts：{title, icon, tone, body: [node…], actions: [{label, primary, danger, onClick}], onClose, wide}
  // 鍵盤：Tab 只在框裡轉、Esc 關（closable 不是 false 的話）。關掉之後焦點回到打開前的地方。
  let modalNow = null;
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function modal(opts) {
    if (modalNow) modalNow.close(true);
    const layer = $('#modal-layer');
    const back = document.activeElement;
    const box = el('div', 'modal' + (opts.wide ? ' is-wide' : '') + (opts.tone ? ' tone-' + opts.tone : ''));
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    const head = el('div', 'modal-head');
    if (opts.icon) { const ic = el('span', 'modal-icon'); ic.innerHTML = ICON(opts.icon); head.append(ic); }
    const h = el('h2', 'modal-title', opts.title || '');
    h.id = 'modal-title';
    box.setAttribute('aria-labelledby', 'modal-title');
    head.append(h);
    const body = el('div', 'modal-body');
    const acts = el('div', 'modal-actions');
    box.append(head, body, acts);
    layer.textContent = '';
    layer.append(box);
    layer.hidden = false;
    document.body.classList.add('has-modal');
    const m = {
      box, body,
      setTitle(t) { h.textContent = t; },
      setIcon(name, tone) {
        const ic = head.querySelector('.modal-icon');
        if (ic) ic.innerHTML = ICON(name);
        box.className = 'modal' + (opts.wide ? ' is-wide' : '') + (tone ? ' tone-' + tone : '');
      },
      setBody(nodes) { body.textContent = ''; (nodes || []).forEach((n) => body.append(n)); },
      setActions(list) {
        acts.textContent = '';
        (list || []).forEach((a) => {
          const b = el('button', 'btn' + (a.primary ? ' btn-primary' : '') + (a.danger ? ' btn-danger' : ''), a.label);
          b.type = 'button';
          b.addEventListener('click', () => a.onClick ? a.onClick(m) : m.close());
          acts.append(b);
        });
        const first = acts.querySelector('.btn-primary') || acts.querySelector('.btn');
        if (first) setTimeout(() => first.focus({ preventScroll: true }), 30);
      },
      close(silent) {
        if (modalNow !== m) return;
        modalNow = null;
        layer.hidden = true;
        layer.textContent = '';
        document.body.classList.remove('has-modal');
        if (back && back.focus) back.focus({ preventScroll: true });
        if (!silent && opts.onClose) opts.onClose();
      },
      closable: opts.closable !== false,
    };
    m.setBody(opts.body);
    m.setActions(opts.actions || [{ label: '好', primary: true }]);
    modalNow = m;
    return m;
  }
  function onModalKey(e) {
    if (!modalNow) return false;
    if (e.key === 'Escape') { e.preventDefault(); if (modalNow.closable) modalNow.close(); return true; }
    if (e.key === 'Tab') {
      const f = [...modalNow.box.querySelectorAll('button, input, select, textarea, [tabindex]:not([tabindex="-1"])')]
        .filter((n) => !n.disabled && n.offsetParent !== null);
      if (!f.length) return true;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
    return true; // 對話框開著：其他鍵都不給版面
  }

  // ---------------------------------------------------------------- 一鍵安裝鏡頭套件
  // 沒裝鏡頭套件時按鏡頭開關：問一次「要不要幫你裝」→ 進度 → 不用重開直接開鏡頭。失敗就說真正的原因與手動指令。
  let install = null; // {m, steps, log}
  const INSTALL_STEPS = [['pip', '下載並安裝 MediaPipe 和 OpenCV'], ['model', '下載手部模型'], ['starting', '打開鏡頭']];
  function para(text, cls) { return el('p', cls || 'modal-text', text); }
  function codeLine(text) {
    const wrap = el('div', 'modal-code');
    const c = el('code', '', text);
    const b = el('button', 'btn btn-small', '複製');
    b.type = 'button';
    b.addEventListener('click', () => {
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject())
        .then(() => { b.textContent = '已複製'; }).catch(() => { b.textContent = '請手動選取'; });
    });
    wrap.append(c, b);
    return wrap;
  }
  function offerCameraInstall() {
    const ci = (S.state || {}).camera_install || {};
    if (ci.running) { showInstallProgress(); return; }
    if (!ci.available) {
      modal({
        title: '鏡頭現在不能用', icon: 'camera', tone: 'warn',
        body: [para((S.state || {}).camera_unsupported_reason || ci.reason || '鏡頭套件未安裝'),
          ...(ci.reason && ci.reason !== (S.state || {}).camera_unsupported_reason ? [para(ci.reason, 'modal-note')] : [])],
      });
      return;
    }
    modal({
      title: '開鏡頭之前，要先裝一點東西', icon: 'camera',
      body: [
        para('鏡頭需要另外安裝 MediaPipe 和 OpenCV（約 ' + ci.estimate_mb + ' MB），再下載一次手部模型（約 ' + ci.model_mb + ' MB）。要現在幫你裝嗎？'),
        para('只裝進 GestureToy 自己的 .venv，不動系統的 Python；裝完不用重開，鏡頭直接打開。影像一樣只在記憶體裡、不存檔、不上傳。', 'modal-note'),
      ],
      actions: [
        { label: '先不要' },
        { label: '幫我裝', primary: true, onClick: () => startCameraInstall() },
      ],
    });
  }
  function startCameraInstall() {
    showInstallProgress();
    api('/api/camera/install', {}).catch((e) => onCameraInstall({ phase: 'failed', message: e.message, tail: [],
      manual: ((S.state || {}).camera_install || {}).manual || '' }));
  }
  function showInstallProgress() {
    const m = modal({ title: '正在安裝鏡頭套件', icon: 'camera', tone: 'busy', closable: true,
      onClose: () => { install = null; }, body: [], actions: [{ label: '在背景繼續' }] });
    const steps = el('ol', 'steps');
    INSTALL_STEPS.forEach(([k, label], i) => {
      const li = el('li', 'step');
      li.dataset.step = k;
      const n = el('span', 'step-dot', String(i + 1));
      const t = el('span', 'step-text');
      t.append(el('b', '', label), el('small', 'step-sub', ''));
      li.append(n, t);
      steps.append(li);
    });
    const bar = el('div', 'bar is-indeterminate');
    bar.append(el('span', 'bar-fill'));
    const log = el('pre', 'modal-log');
    log.setAttribute('aria-live', 'polite');
    m.setBody([steps, bar, log]);
    install = { m, steps, bar, log, lines: [] };
    const st = (S.state || {}).camera_install || {};
    if (st.running) markStep('pip', '');
  }
  function markStep(phase, sub, failed) {
    if (!install) return;
    const order = INSTALL_STEPS.map((x) => x[0]);
    const at = order.indexOf(phase);
    install.steps.querySelectorAll('.step').forEach((li, i) => {
      li.classList.toggle('is-done', at > i || phase === 'done');
      li.classList.toggle('is-active', at === i && !failed);
      li.classList.toggle('is-failed', at === i && !!failed);
      if (at === i && sub !== undefined) li.querySelector('.step-sub').textContent = sub;
    });
  }
  function onCameraInstall(ev) {
    if (S.state) S.state.camera_install = Object.assign({}, S.state.camera_install, { running: !['done', 'failed'].includes(ev.phase) });
    if (ev.phase === 'done') {
      api('/api/state').then((st) => { S.state.camera_supported = st.camera_supported; S.state.camera_install = st.camera_install; renderStatus(); }).catch(() => {});
    }
    if (!install) {
      if (ev.phase === 'done') toast('ok', '鏡頭套件裝好了，鏡頭已打開');
      else if (ev.phase === 'failed') toast('err', '鏡頭套件沒裝成功：' + (ev.message || '') + '。手動：' + (ev.manual || ''));
      return;
    }
    const m = install.m;
    if (ev.line) {
      install.lines.push(ev.line);
      install.lines = install.lines.slice(-6);
      install.log.textContent = install.lines.join('\n');
    }
    if (ev.phase === 'pip') {
      markStep('pip', ev.step || '');
      install.bar.className = 'bar is-indeterminate';
    } else if (ev.phase === 'model') {
      markStep('model', (ev.pct || 0) + '%');
      install.bar.className = 'bar';
      install.bar.firstChild.style.width = (ev.pct || 0) + '%';
    } else if (ev.phase === 'starting') {
      markStep('starting', ev.step || '');
      install.bar.className = 'bar is-indeterminate';
    } else if (ev.phase === 'done') {
      markStep('done');
      m.setTitle('鏡頭開好了');
      m.setIcon('check', 'ok');
      install.bar.className = 'bar is-full';
      install.log.hidden = true;
      m.body.append(para('張開手掌、對著鏡頭停住 ' + window.GTNum(((S.config || {}).gestures || {}).arm_hold || 0.5) + ' 秒試試看：狀態球的圈會跑滿、變綠。', 'modal-note'));
      m.setActions([{ label: '好', primary: true }]);
    } else if (ev.phase === 'failed') {
      const order = INSTALL_STEPS.map((x) => x[0]);
      const cur = install.steps.querySelector('.step.is-active');
      markStep(cur ? cur.dataset.step : order[0], ev.message || '', true);
      m.setTitle('沒裝成功');
      m.setIcon('x', 'err');
      install.bar.className = 'bar is-failed';
      const nodes = [para('原因：' + (ev.message || '不明'))];
      if (ev.tail && ev.tail.length) { install.log.textContent = ev.tail.join('\n'); }
      nodes.push(para('可以在 GestureToy 的資料夾裡開一個終端機，自己執行：', 'modal-note'), codeLine(ev.manual || ''));
      nodes.forEach((n) => m.body.append(n));
      m.setActions([{ label: '關閉', primary: true }]);
    }
  }
  function openDrawer(title, code, output) {
    S.lastOutput = { title, code, output };
    $('#drawer-title').textContent = title;
    const chip = $('#drawer-code');
    chip.textContent = code === null || code === undefined ? '—' : 'exit ' + code;
    chip.classList.toggle('bad', code !== 0);
    $('#drawer-output').textContent = output || '（沒有輸出）';
    $('#drawer').classList.add('open');
    $('#drawer').setAttribute('aria-hidden', 'false');
    if (layout && layout.drawer) layout.drawer(true);
  }
  function closeDrawer() {
    $('#drawer').classList.remove('open');
    $('#drawer').setAttribute('aria-hidden', 'true');
    if (layout && layout.drawer) layout.drawer(false);
  }
  function reopenDrawer() {
    if (S.lastOutput) openDrawer(S.lastOutput.title, S.lastOutput.code, S.lastOutput.output);
  }
  const drawerOpen = () => $('#drawer').classList.contains('open');

  // ---------------------------------------------------------------- 執行
  async function run(id) {
    const a = S.config.actions[id];
    if (!a) return null;
    if (layout && layout.actionStart) layout.actionStart(id);
    try {
      const res = await api('/api/actions/' + encodeURIComponent(id), {});
      if (layout && layout.actionDone) layout.actionDone(id, !!res.ok, res); // res：沒做成、沒送出的那一列寫原因（S-A）
      if (!S.connected) onAction(res); // SSE 斷了才自己顯示，不然等 SSE 的 action 事件
      return res;
    } catch (e) {
      if (layout && layout.actionDone) layout.actionDone(id, false);
      toast('err', a.label + '：' + e.message);
      return null;
    }
  }
  function simulate(gesture) {
    api('/api/gestures/' + gesture + '/simulate', {}).catch((e) => toast('err', e.message));
  }

  // ---------------------------------------------------------------- 開著哪個大畫面（告訴 server）
  // 設定、練習場、手勢盒開著（而且看得到）時 server 不讓手勢執行、外殼不自動收起。兩個畫面只透過這裡講：
  // 一個接一個送（不會「關設定」「開練習場」兩個請求順序顛倒），送的是送出那一刻真的開著的那個；
  // 重新連上時 server 記的跟這裡不一樣（頁面重新載入過）就更正，不然手勢會一直以為練習場開著。
  let panelSent = null;
  let panelChain = Promise.resolve();
  function currentPanel() {
    const own = partPanel(); // v0.4.0：疊在最上面的一包（精靈）說自己是哪一種（'settings'＝只顯示、'practice'＝試一次）
    if (own) return own;
    if (settings && settings.isOpen()) return 'settings';
    if (practice && practice.isOpen()) return practice.mode ? practice.mode() : 'practice';
    return 'none';
  }
  function syncPanel(force) {
    panelChain = panelChain.then(() => {
      const p = currentPanel();
      if (!force && p === panelSent) return null;
      return api('/api/ui/panel', { panel: p }).then(() => { panelSent = p; }, () => { panelSent = null; });
    });
    return panelChain;
  }

  // ---------------------------------------------------------------- 顯示／收起
  // 視窗被縮小（或被別的視窗蓋住）時瀏覽器不畫畫面：等看得到了才播「升起來」，不然動畫在看不到的時候就播完了
  let pendingShow = null;
  function setVisible(v, opts) {
    opts = opts || {};
    const was = S.visible;
    S.visible = v;
    document.body.classList.toggle('is-shown', v);
    document.body.classList.toggle('is-hidden', !v);
    if (!layout) return;
    if (v) {
      if (document.hidden) { pendingShow = { menu: opts.menu, animate: true }; return; }
      layout.show({ menu: opts.menu, animate: !was || !!opts.animate });
    } else {
      pendingShow = null;
      layout.hide();
    }
  }
  // 原生視窗收成右邊的一條光（[app] dock = "edge"）：整頁只剩那一條，點它就展開
  function setStrip(on) {
    document.body.classList.toggle('is-strip', !!on);
    if (on) { S.visible = false; document.body.classList.remove('is-shown'); document.body.classList.add('is-hidden'); }
  }
  function hide() {
    if (!S.visible) return;
    setVisible(false);
    // 先讓球沉下去，再請 server 把視窗縮小
    setTimeout(() => api('/api/ui/hide', {}).catch(() => {}), reduceMotion.matches ? 0 : 320);
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !layout || !S.config) return;
    if (pendingShow) { const o = pendingShow; pendingShow = null; layout.show(o); return; }
    if (!S.visible) setVisible(true, { animate: true }); // 自己從工作列點回來：一樣叫出來
  });

  // ---------------------------------------------------------------- 事件
  // 剛連上時 server 會補送最後一次的手勢與動作（讓紀錄不是空的）：那些只進紀錄，不再跳一次
  const replaying = () => performance.now() < S.replayUntil;

  function onGesture(ev) {
    const gm = gestureMeta(ev.gesture);
    const meta = { icon: gm.icon, text: ev.name || gm.text };
    if (practice) practice.onEvent(ev);
    if (ev.practice) return; // 練習場：只是練習，不進紀錄
    if (ev.hand && !replaying()) meta.text = (ev.hand === 'left' ? '左手' : '右手') + meta.text;
    if (ev.locked && !replaying()) { pushFeed('gesture', 'lock', meta.text + '（暫停手勢中，沒有執行）'); flashStrip(ev.why); return; }
    // 觸發了、綁的動作沒執行（設定開著、這隻手正在操作工具列）：紀錄寫原因（server 的 log 也有一行）
    if (ev.suppressed && ev.action && !replaying()) {
      pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || ev.action), '沒有執行：' + (ev.why || ev.suppressed));
      flashStrip(ev.why);
      // 設定畫面蓋住了紀錄：用一行提示說（幾秒一次就好）
      if (ev.suppressed === 'settings' && performance.now() > (S.heldToastUntil || 0)) {
        S.heldToastUntil = performance.now() + 4000;
        toast('info', meta.text + '：' + (ev.why || '設定開著：手勢只顯示、不執行'));
      }
      return;
    }
    if (replaying()) {
      if (!S.feed.length) pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || '沒有綁定'));
      return;
    }
    S.flashUntil = performance.now() + 1200; // 收成一條時「認到了」的那一下亮光是 nav.js 的（P4：is-fired）
    const src = ev.source === 'simulate' ? '（模擬）' : ev.blur ? '（模糊補判）' : '';
    pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || '沒有綁定'), src,
      { pendingAction: ev.action || null });
    if (layout && layout.gesture) layout.gesture(ev, meta);
    renderStatus();
  }

  // 收成一條時看不到紀錄：手勢看到了、卻沒執行（暫停手勢中、這隻手正在操作工具列…），那一條閃黃光，滑鼠停上去看得到原因
  function flashStrip(why) {
    const s = $('#edge-strip');
    if (!s || !document.body.classList.contains('is-strip')) return;
    s.title = why ? 'GestureToy · ' + why : 'GestureToy';
    s.classList.remove('is-refused');
    void s.offsetWidth;
    s.classList.add('is-refused');
    setTimeout(() => s.classList.remove('is-refused'), 1300);
  }

  function onAction(ev) {
    // 選單／顯示收起本身就看得到；沒做成的（例如上一次還在執行）照樣要說
    if ((ev.action_type === 'menu' || ev.action_type === 'ui') && ev.ok) return;
    // 有後果的項目從啟動器按了第一下（計畫 1.9，hooks.AskAgain：confirm＝幾秒內再按）：「再按一次確認」＋倒數寫在那一列上，
    // 不跳提示——球那一排的提示在最下面，會蓋住最下面那一列（偏偏就是要再按的那一列）。版面畫不了（看不到那一列）才退回提示
    if (ev.confirm > 0 && !replaying() && layout && layout.confirm && layout.confirm(ev.action_id, ev.confirm)) return;
    if (claimParts('quietAction', ev)) return; // v0.4.0（P11，log.js）：「不要記下我用過這個」——提示不說名字、不進紀錄
    const ok = !!ev.ok;
    const skip = !ok && !!ev.skipped; // 沒送出（契約 4.3）：故意不送，不是錯誤——黃色的「沒送出：原因」
    const kind = ok ? 'ok' : skip ? 'skipped' : 'err';
    const icon = ok ? 'check' : skip ? 'spark' : 'x';
    if (replaying()) {
      if (!S.feed.some((f) => f.text === ev.label)) pushFeed(kind, icon, ev.label, ev.message || '');
      return;
    }
    const src = { gesture: '手勢', hotkey: '快捷鍵', simulate: '模擬', ui: '' }[ev.source] || '';
    // 手勢觸發的：結果併進那一筆手勢紀錄，不另起一行
    const g = ok && S.feed.find((f) => f.pendingAction === ev.action_id);
    if (g) {
      g.pendingAction = null;
      g.sub = [g.sub, ev.message].filter(Boolean).join(' · ');
      if (layout) layout.feed();
    } else {
      pushFeed(kind, icon, ev.label, [src, skip ? '沒送出' : '', ev.message].filter(Boolean).join(' · '));
    }
    if (ev.source !== 'ui' && layout && layout.actionDone) layout.actionDone(ev.action_id, ok, ev);
    if (ev.output !== null && ev.output !== undefined && ev.action_type === 'command') {
      openDrawer(ev.label, ev.exit_code, ev.output);
    } else if (skip) {
      toast('skip', ev.label + ' · ' + (ev.confirm > 0 ? ev.message : '沒送出：' + (ev.message || '這次沒有送出')));
    } else {
      toast(ok ? 'ok' : 'err', ev.label + (ev.message ? ' · ' + ev.message : ''));
    }
  }

  function applyConfig(cfg) {
    S.config = cfg;
    if (S.state) S.state.config = cfg;
    document.body.dataset.effects = cfg.effects === 'full' ? 'full' : 'light';  // 效能優先是預設；會一直動的裝飾只在 full（app.css）
    useLayout(cfg.layout || 'orbs');
    layout.render(false);
  }

  function applyState(st) {
    S.state = st;
    document.querySelectorAll('[data-dry]').forEach((el) => { el.hidden = !st.platform.dry_run; });
    S.det = st.detector || { state: 'idle' };
    S.detAt = performance.now();
    applyConfig(st.config);
    setCamera(st.camera);
    if (st.shell && st.shell.mode === 'strip') setStrip(true);
    S.locked = !!st.locked;
    if (st.panel && st.panel !== currentPanel()) { panelSent = st.panel; syncPanel(); }
    if (nav) nav.applyState(st);
    if (st.presence) S.presence = st.presence;
    if (st.system) S.system = st.system;
    callParts('applyState', st);
    if (window.GTMedia) window.GTMedia.start(core); // 媒體球的「正在播放」：拿一次，之後跟著 media 事件
    if (st.hotkey_error) toast('err', st.hotkey_error);
    if (st.notice && !sessionStorage.getItem('gesturetoy.notice')) {
      sessionStorage.setItem('gesturetoy.notice', '1');
      setTimeout(() => toast('info', st.notice, { closable: true, ms: 8000 }), 900);
    }
  }

  function handle(ev) {
    // 縮成一條光時骨架沒有地方畫：它來了不用醒（別的事件照樣醒）
    if (ev.type !== 'landmarks' || !document.body.classList.contains('is-strip')) wake();
    switch (ev.type) {
      case 'hello': S.replayUntil = performance.now() + 600; applyState(ev.state); break;
      case 'camera':
        setCamera({ state: ev.state, message: ev.message });
        if (settings && settings.onEvent) settings.onEvent(ev);
        break;
      case 'detector':
        S.det = ev; S.detAt = performance.now();
        if (practice) practice.onEvent(ev);
        if (settings && settings.onEvent) settings.onEvent(ev);
        break;
      case 'recording': if (settings && settings.onEvent) settings.onEvent(ev); break;
      case 'landmarks': S.points = ev.points; S.hands = ev.hands || []; if (ev.aspect) S.aspect = ev.aspect; S.rev += 1; break;
      case 'pinch': case 'miss': if (practice) practice.onEvent(ev); break;
      case 'lock':
        S.locked = !!ev.locked;
        toast(S.locked ? 'info' : 'ok', S.locked ? '暫停手勢：手勢不會做任何事（' + unlockHow() + '）' : '手勢繼續了');
        pushFeed('info', 'lock', S.locked ? '暫停手勢' : '手勢繼續了');
        renderStatus();
        if (layout && layout.render) { layout.render(); }
        break;
      case 'gesture': onGesture(ev); break;
      case 'action': onAction(ev); break;
      case 'nav': if (nav) nav.onEvent(ev); break; // 用手操作工具列（nav.js）
      case 'air_mouse': // 實驗室的空中滑鼠（nav.js 畫那一條；設定的實驗室頁跟著更新）
        if (nav) nav.onEvent(ev);
        if (settings && settings.onEvent) settings.onEvent(ev);
        break;
      case 'camera_install': onCameraInstall(ev); break;
      case 'media': if (window.GTMedia) window.GTMedia.onEvent(ev, core); break; // 媒體控制（media.js）
      case 'ui':
        if (ev.op === 'show') {
          const was = S.visible;
          setStrip(false);
          setVisible(true, { menu: ev.menu });
          // 已經開著又叫一次（例如上滑）：畫面本來不會變，球閃一下、紀錄說一聲，才知道有收到
          if (ev.already && was && !ev.menu && !replaying()) {
            if (layout && layout.nudge) layout.nudge();
            pushFeed('info', 'spark', '選單已經開著', ev.source === 'gesture' ? '手勢' : '');
          }
        }
        else if (ev.op === 'hide') setVisible(false);
        else if (ev.op === 'strip') setStrip(true);
        else if (ev.op === 'settings') openSettings();
        else if (ev.op === 'panel') openPanel(ev.panel);
        break;
      case 'config':
        $('#banner').hidden = true;
        applyConfig(ev.config);
        if (settings) settings.refresh();
        if (practice && practice.isOpen()) practice.refresh();
        pushFeed('info', 'spark', '設定已重新載入');
        break;
      case 'packs': applyConfig(ev.config); break; // 擴充組的程式開了／關了：球的說明、「開它」標亮（不是設定改了）
      // v0.4.0：手的狀態（P1）、工作階段（P3）——狀態球、那條光、橫幅（nav.js、layout，P4）都從這裡拿
      case 'presence':
        S.presence = ev;
        if (nav) nav.onEvent(ev);
        if (layout && layout.onEvent) layout.onEvent(ev);
        break;
      case 'system':
        S.system = ev;
        if (nav) nav.onEvent(ev);
        if (layout && layout.onEvent) layout.onEvent(ev);
        break;
      case 'config_error': {
        const ul = $('#banner-list');
        ul.textContent = '';
        ev.problems.slice(0, 6).forEach((p) => { const li = document.createElement('li'); li.textContent = p; ul.append(li); });
        $('#banner').hidden = false;
        break;
      }
      default: break;
    }
    callParts('onEvent', ev); // v0.4.0 的每一包：每一個事件都給（自己挑 type）
  }

  function setConn(ok) {
    S.connected = ok;
    document.querySelectorAll('[data-conn]').forEach((el) => {
      el.dataset.ok = ok ? 'true' : 'false';
      const label = el.querySelector('[data-conn-label]');
      if (label) label.textContent = ok ? '已連線' : '重新連線中';
    });
  }

  function connect() {
    const es = new EventSource('/api/events?token=' + encodeURIComponent(token));
    es.onopen = () => setConn(true);
    es.onmessage = (m) => {
      try {
        const ev = JSON.parse(m.data);
        if (window.GTPerf) window.GTPerf.event(ev); // 效能頁：事件延遲、叫出來到畫好（perf.js）
        handle(ev);
      } catch (e) { console.error(e); }
    };
    es.onerror = () => {
      setConn(false);
      if (es.readyState === EventSource.CLOSED) {
        // 拿到非 200（例如 GestureToy 重開、token 換了）就不會自己重連：問一下是不是 token 的問題
        api('/api/state').then(() => setTimeout(connect, 1500)).catch(() => setTimeout(connect, 4000));
      }
    };
  }

  // ---------------------------------------------------------------- 鍵盤
  function onKey(e) {
    if (onModalKey(e)) return;
    if (claimParts('onKey', e)) return; // v0.4.0 的每一包（精靈、導覽、小抄…開著的時候先拿鍵）
    // 抽屜疊在設定、練習場上面（在那裡試跑的指令）：Esc 先關它，不要退回上一頁
    if (e.key === 'Escape' && drawerOpen() && ((settings && settings.isOpen()) || (practice && practice.isOpen()))) {
      e.preventDefault();
      closeDrawer();
      return;
    }
    if (settings && settings.isOpen()) { settings.onKey(e); return; }
    if (practice && practice.isOpen()) { practice.onKey(e); return; }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (!S.config || !layout) return;
    if (!S.visible) {
      if ([' ', 'Enter', 'ArrowUp'].includes(e.key)) { e.preventDefault(); setVisible(true); }
      return;
    }
    if (e.key === 'Escape' && drawerOpen()) { e.preventDefault(); closeDrawer(); return; }
    if (e.key === 'c' || e.key === 'C') { toggleCamera(); return; }
    if (e.key === ',') { e.preventDefault(); openSettings(); return; }
    layout.onKey(e);
  }

  // ---------------------------------------------------------------- layout
  let layout = null;
  let layoutName = '';
  function useLayout(name) {
    const make = (window.GTLayouts || {})[name] || (window.GTLayouts || {}).grid;
    if (layoutName === name && layout) return;
    if (layout && layout.unmount) layout.unmount();
    layoutName = name;
    document.body.dataset.layout = name;
    layout = make(core);
    layout.mount();
    layout.feed();
    renderStatus();
  }

  // 畫面的節拍（效能優先）：有事才畫、最多一秒 20 格；沒事（沒有手、沒有疊層、剛才沒有事件也沒人碰）半秒才看一次——
  // 以前不管有沒有事都一秒 60 格地重畫骨架、重寫狀態（tools/page_perf.cjs；tests/test_web_lean.py 守著）。
  const FRAME_MS = 50;     // 最多 20 fps（骨架本來一秒最多來 15 次）
  const AWAKE_MS = 2000;   // 有事之後照 20 fps 畫這麼久（轉場、倒數）
  const IDLE_MS = 500;     // 沒事時多久看一次（保險：漏叫 wake() 的地方最慢半秒跟上）
  let awakeUntil = 0;
  let idleTimer = 0;
  let lastFrame = -1e9;
  function wake() {
    awakeUntil = performance.now() + AWAKE_MS;
    if (idleTimer) { clearTimeout(idleTimer); idleTimer = 0; requestAnimationFrame(frame); }
  }
  function busy(now) {
    return now < awakeUntil || (!!S.points && !document.body.classList.contains('is-strip')) || currentPanel() !== 'none' || $('#parts-layer').childElementCount > 0;
  }
  function render(now) {
    const covered = !!practice && practice.isOpen();  // 練習場、手勢盒蓋住整個畫面：底下的啟動器不用跟著畫
    if (layout && !covered) {
      if (S.camera.state !== 'off') renderStatus();
      if (layout.frame) layout.frame(now);
    }
    if (practice) practice.frame(now);
    if (settings && settings.frame) settings.frame(now);
    if (nav) nav.frame(now);
    callParts('frame', now);
  }
  function frame(now) {
    if (now - lastFrame >= FRAME_MS - 12) { lastFrame = now; render(now); }
    // 兩格之間睡覺（不是每個螢幕更新都醒來看一眼）：忙＝差不多 50 ms 後的那一個螢幕更新，沒事＝半秒後
    if (busy(now)) setTimeout(() => requestAnimationFrame(frame), FRAME_MS - 12);
    else idleTimer = setTimeout(() => { idleTimer = 0; requestAnimationFrame(frame); }, IDLE_MS);
  }

  // ---------------------------------------------------------------- 設定畫面（settings.js）
  let settings = null;
  function openSettings(opts) {
    if (!settings && window.GTSettings) settings = window.GTSettings(core);
    if (settings) settings.open(opts || {});
  }
  // ---------------------------------------------------------------- 練習場、手勢盒（practice.js）
  let practice = null;
  function openPanel(name, opts) {
    if (!practice && window.GTPractice) practice = window.GTPractice(core);
    if (!practice) return;
    if (settings && settings.isOpen()) settings.close();
    practice.open(name, opts);
  }

  // ---------------------------------------------------------------- 用手操作工具列、空中滑鼠的畫面（nav.js）
  let nav = null;

  // 設定畫面存檔後：server 會推 config 事件（畫面重畫），這裡只是把新的狀態補上
  function settingsSaved(cfg) { if (cfg) applyConfig(cfg); }

  // ---------------------------------------------------------------- v0.4.0 的每一包（parts；檔頭的說明）
  const parts = [];
  function startParts() {
    (window.GTParts || []).forEach((p) => {
      try {
        const inst = p.make(core);
        if (inst) parts.push(Object.assign({ name: p.name }, inst));
      } catch (e) { console.error('part ' + p.name + ' failed to start', e); }
    });
  }
  function partPanel() {
    for (const p of parts) {
      if (typeof p.panel !== 'function') continue;
      try { const v = p.panel(); if (v) return v; } catch (e) { console.error('part ' + p.name + ' panel', e); }
    }
    return '';
  }
  // 一包壞掉不能拖垮別包：記在主控台（端到端測試會抓到），照常往下
  function callParts(hook, ...args) {
    parts.forEach((p) => {
      if (typeof p[hook] !== 'function') return;
      try { p[hook](...args); } catch (e) { console.error('part ' + p.name + ' ' + hook, e); }
    });
  }
  function claimParts(hook, ...args) {
    return parts.some((p) => {
      if (typeof p[hook] !== 'function') return false;
      try { return p[hook](...args) === true; } catch (e) { console.error('part ' + p.name + ' ' + hook, e); return false; }
    });
  }

  const core = {
    num: window.GTNum,
    S, $, ICON, api, toast, run, simulate, hide, toggleCamera, setVisible,
    iconNode, detailNode, keycaps, feedItem, drawHand, status, camOn,
    openDrawer, closeDrawer, reopenDrawer, drawerOpen, modal, el, offerCameraInstall,
    openSettings, settingsSaved, iconImg, token, openPanel, syncPanel,
    TYPE_LABEL, GESTURE_META, HAND_COLOR, HAND_NAME, gestureMeta, drawStage, fitCanvas, reduceMotion, wake,
    layout: () => layout,
    parts: { call: callParts, claim: claimParts, list: () => parts.slice() },  // v0.4.0 的掛載點
    layer: () => $('#parts-layer'),
  };

  // ---------------------------------------------------------------- 開始
  function boot() {
    tickClock();
    setInterval(tickClock, 1000);
    setInterval(() => { if (layout) layout.feed(); }, 5000);
    if (!token) { showLock(); return; }
    $('#drawer-close').addEventListener('click', closeDrawer);
    $('#edge-strip').addEventListener('click', () => api('/api/ui/show', {}).catch(() => {}));
    $('#banner-close').addEventListener('click', () => { $('#banner').hidden = true; });
    document.addEventListener('keydown', onKey);
    ['keydown', 'pointerdown', 'pointermove', 'wheel', 'input', 'focusin'].forEach((type) =>
      document.addEventListener(type, wake, { capture: true, passive: true }));
    document.addEventListener('visibilitychange', wake);
    if (window.GTNav) nav = window.GTNav(core);
    startParts();
    api('/api/state').then((st) => {
      applyState(st);
      document.body.classList.remove('is-booting');
      // [app] start_view = "status"（預設）：一打開就看得到鏡頭狀態、手勢、「鏡頭開啟中」
      layout.show({ animate: true, status: st.config.start_view === 'status' });
      connect();
    }).catch((e) => { if (e.message !== 'forbidden') toast('err', '連不上 GestureToy：' + e.message); });
    requestAnimationFrame(frame);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
