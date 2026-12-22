// GestureToy 前端的核心：原生 JS，沒有框架、沒有 build。
// 跟 server 講話只有兩條路：fetch /api/*（帶 token header）、EventSource /api/events（帶 token query）。
// 設定檔來的字一律用 textContent 放進畫面（不用 innerHTML），innerHTML 只放 icons.js 自己寫死的 SVG。
//
// 畫面長什麼樣是「layout」的事：orbs.js（右邊一排球，預設）與 grid.js（舊的方塊格），
// 由設定檔 [app] layout 決定。這支只管：token、API、事件、鏡頭狀態、動態紀錄、toast、輸出抽屜、
// 顯示／收起、鍵盤的共用鍵，然後把畫面的事交給 layout。
'use strict';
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

  const TYPE_LABEL = { hotkey: '快捷鍵', command: '指令', url: '網址', open: '開啟', menu: '選單', ui: 'GestureToy' };
  const GESTURE_META = {
    swipe_up: { icon: 'arrow-up', text: '上滑' },
    swipe_down: { icon: 'arrow-down', text: '下滑' },
    swipe_left: { icon: 'arrow-left', text: '左揮' },
    swipe_right: { icon: 'arrow-right', text: '右揮' },
  };
  const CAM_LABEL = {
    off: '鏡頭關閉', starting: '鏡頭啟動中', watching: '偵測中', idle: '偵測中',
    arming: '停住…', armed: '已武裝', cooldown: '觸發！', fired: '觸發！',
    error: '鏡頭錯誤', unavailable: '鏡頭套件未安裝',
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
    aspect: 4 / 3,
    lastOutput: null,   // 最後一次指令輸出（抽屜關掉之後還叫得回來）
    replayUntil: 0,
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
    if (r.status === 403) {
      showLock('token 不對或過期了（GestureToy 重新啟動過？）');
      throw new Error('forbidden');
    }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || data.error || r.statusText);
    return data;
  }

  function showLock(reason) {
    if (reason) $('#lock-reason').textContent = reason;
    $('#lock').hidden = false;
  }

  // ---------------------------------------------------------------- 共用的小零件
  function iconNode(a, cls) {
    const span = document.createElement('span');
    span.className = cls;
    const name = a.icon || (a.type === 'menu' ? 'stack' : 'bolt');
    if (window.GTIcons.has(name)) span.innerHTML = ICON(name);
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
    S.camera = c;
    if (!camOn()) { S.points = null; }
    if (c.state === 'error' && c.message) toast('err', '鏡頭：' + c.message);
    renderStatus();
  }

  function visualState() {
    const c = S.camera.state;
    if (!camOn()) return c === 'off' && !camSupported() ? 'unavailable' : c;
    if (c === 'starting') return 'starting';
    if (performance.now() < S.flashUntil) return 'fired';
    return S.det.state === 'idle' ? 'watching' : S.det.state;
  }

  // 給 layout 的一份狀態：哪一種、標題、小字、進度（0–1，武裝圈）
  function status() {
    const vs = visualState();
    let label = CAM_LABEL[vs] || vs;
    if (vs === 'armed' && S.det.remaining !== undefined) {
      const left = Math.max(0, S.det.remaining - (performance.now() - S.detAt) / 1000);
      label = '已武裝 ' + left.toFixed(1) + 's';
    }
    let sub = '';
    if (vs === 'off') sub = '滑鼠鍵盤照樣能用';
    else if (vs === 'unavailable') sub = 'pip install -r requirements-camera.txt';
    else if (vs === 'watching') sub = S.points ? '張開手掌停住' : '把手舉到鏡頭前';
    else if (vs === 'arming') sub = '別動…';
    else if (vs === 'armed') sub = '現在滑！';
    else if (vs === 'starting') sub = S.camera.message || '';
    else if (vs === 'error') sub = S.camera.message || '看訊息';
    if ((S.state || {}).fake_camera && camOn()) sub = sub + '（模擬）';
    const g = (S.config || {}).gestures || { arm_hold: 0.5, arm_window: 2 };
    const dt = (performance.now() - S.detAt) / 1000;
    let p = 0;
    if (vs === 'arming') p = Math.min(1, (S.det.progress || 0) + dt / g.arm_hold);
    else if (vs === 'armed') p = Math.max(0, ((S.det.remaining || 0) - dt) / (S.det.window || g.arm_window));
    else if (vs === 'fired') p = 1;
    return { vs, label, sub, progress: p, on: camOn(), supported: camSupported(),
      privacy: camOn() && !(S.state || {}).fake_camera, hand: !!S.points && vs !== 'fired' };
  }

  function renderStatus() {
    if (layout) layout.status(status());
  }

  function toggleCamera() {
    if (!camSupported()) {
      toast('err', (S.state || {}).camera_unsupported_reason || '鏡頭套件未安裝');
      return;
    }
    const on = !camOn();
    api('/api/camera', { on }).then((r) => setCamera(r.camera)).catch((e) => toast('err', e.message));
  }

  // 手的骨架（只有 21 個點，沒有影像）。每一個 canvas 各自記鏡頭跟到哪、尾巴。
  const views = new WeakMap();
  function drawHand(cv, size, color, zoom) {
    const dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(size * dpr)) { cv.width = Math.round(size * dpr); cv.height = Math.round(size * dpr); }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);
    const pts = S.points;
    const v = views.get(cv) || { view: null, trail: [] };
    views.set(cv, v);
    if (!pts || visualState() === 'fired') { v.view = null; v.trail = []; return; }
    // 鏡頭慢慢跟著手走：手看得清楚，快速滑動時又看得出它往哪邊衝
    const palmN = [0, 5, 9, 13, 17].reduce((acc, i) => [acc[0] + pts[i][0] / 5, acc[1] + pts[i][1] / 5], [0, 0]);
    if (!v.view) v.view = palmN.slice();
    v.view[0] += (palmN[0] - v.view[0]) * 0.12;
    v.view[1] += (palmN[1] - v.view[1]) * 0.12;
    const W = size * (zoom || 2.2), H = W / S.aspect;
    const map = ([x, y]) => [size / 2 + (x - v.view[0]) * W, size * 0.45 + (y - v.view[1]) * H];
    const P = pts.map(map);
    const palm = map(palmN);
    v.trail.push(palmN);
    if (v.trail.length > 14) v.trail.shift();
    const k = size / 172;
    ctx.lineCap = 'round';
    v.trail.forEach((pn, i) => {
      const p = map(pn);
      ctx.fillStyle = color;
      ctx.globalAlpha = (i / v.trail.length) * 0.4;
      ctx.beginPath(); ctx.arc(p[0], p[1], (2 + i * 0.3) * k, 0, Math.PI * 2); ctx.fill();
    });
    ctx.globalAlpha = 1;
    ctx.shadowColor = color;
    ctx.shadowBlur = 12 * k;
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1.2, 2.4 * k);
    ctx.beginPath();
    CONNECTIONS.forEach(([a, b]) => { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); });
    ctx.stroke();
    ctx.shadowBlur = 0;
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
  function toast(kind, text) {
    const el = document.createElement('div');
    el.className = 'toast ' + kind;
    el.innerHTML = ICON(kind === 'err' ? 'x' : kind === 'ok' ? 'check' : 'spark');
    const span = document.createElement('span');
    span.textContent = text;
    el.append(span);
    $('#toasts').append(el);
    while ($('#toasts').children.length > 3) $('#toasts').firstElementChild.remove();
    setTimeout(() => { el.classList.add('leaving'); setTimeout(() => el.remove(), 400); }, kind === 'err' ? 4200 : 2200);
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
      if (layout && layout.actionDone) layout.actionDone(id, !!res.ok);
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
    const meta = GESTURE_META[ev.gesture] || { icon: 'spark', text: ev.gesture };
    if (replaying()) {
      if (!S.feed.length) pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || '沒有綁定'));
      return;
    }
    S.flashUntil = performance.now() + 1200;
    const src = ev.source === 'simulate' ? '（模擬）' : ev.blur ? '（模糊補判）' : '';
    pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || '沒有綁定'), src,
      { pendingAction: ev.action || null });
    if (layout && layout.gesture) layout.gesture(ev, meta);
    renderStatus();
  }

  function onAction(ev) {
    if (ev.action_type === 'menu' || ev.action_type === 'ui') return; // 選單／顯示收起本身就看得到
    const ok = !!ev.ok;
    if (replaying()) {
      if (!S.feed.some((f) => f.text === ev.label)) pushFeed(ok ? 'ok' : 'err', ok ? 'check' : 'x', ev.label, ev.message || '');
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
      pushFeed(ok ? 'ok' : 'err', ok ? 'check' : 'x', ev.label, [src, ev.message].filter(Boolean).join(' · '));
    }
    if (ev.source !== 'ui' && layout && layout.actionDone) layout.actionDone(ev.action_id, ok);
    if (ev.output !== null && ev.output !== undefined && ev.action_type === 'command') {
      openDrawer(ev.label, ev.exit_code, ev.output);
    } else {
      toast(ok ? 'ok' : 'err', ev.label + (ev.message ? ' · ' + ev.message : ''));
    }
  }

  function applyConfig(cfg) {
    S.config = cfg;
    if (S.state) S.state.config = cfg;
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
    if (st.hotkey_error) toast('err', st.hotkey_error);
  }

  function handle(ev) {
    switch (ev.type) {
      case 'hello': S.replayUntil = performance.now() + 600; applyState(ev.state); break;
      case 'camera': setCamera({ state: ev.state, message: ev.message }); break;
      case 'detector': S.det = ev; S.detAt = performance.now(); break;
      case 'landmarks': S.points = ev.points; if (ev.aspect) S.aspect = ev.aspect; break;
      case 'gesture': onGesture(ev); break;
      case 'action': onAction(ev); break;
      case 'ui':
        if (ev.op === 'show') setVisible(true, { menu: ev.menu });
        else if (ev.op === 'hide') setVisible(false);
        break;
      case 'config':
        $('#banner').hidden = true;
        applyConfig(ev.config);
        pushFeed('info', 'spark', '設定已重新載入');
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
    es.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch (e) { console.error(e); } };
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
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (!S.config || !layout) return;
    if (!S.visible) {
      if ([' ', 'Enter', 'ArrowUp'].includes(e.key)) { e.preventDefault(); setVisible(true); }
      return;
    }
    if (e.key === 'Escape' && drawerOpen()) { e.preventDefault(); closeDrawer(); return; }
    if (e.key === 'c' || e.key === 'C') { toggleCamera(); return; }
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

  function frame(now) {
    if (layout) {
      if (S.camera.state !== 'off') renderStatus();
      if (layout.frame) layout.frame(now);
    }
    requestAnimationFrame(frame);
  }

  const core = {
    S, $, ICON, api, toast, run, simulate, hide, toggleCamera, setVisible,
    iconNode, detailNode, keycaps, feedItem, drawHand, status, camOn,
    openDrawer, closeDrawer, reopenDrawer, drawerOpen,
    TYPE_LABEL, GESTURE_META, reduceMotion,
  };

  // ---------------------------------------------------------------- 開始
  function boot() {
    tickClock();
    setInterval(tickClock, 1000);
    setInterval(() => { if (layout) layout.feed(); }, 5000);
    if (!token) { showLock(); return; }
    $('#drawer-close').addEventListener('click', closeDrawer);
    $('#banner-close').addEventListener('click', () => { $('#banner').hidden = true; });
    document.addEventListener('keydown', onKey);
    api('/api/state').then((st) => {
      applyState(st);
      document.body.classList.remove('is-booting');
      layout.show({ animate: true });
      connect();
    }).catch((e) => { if (e.message !== 'forbidden') toast('err', '連不上 GestureToy：' + e.message); });
    requestAnimationFrame(frame);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
