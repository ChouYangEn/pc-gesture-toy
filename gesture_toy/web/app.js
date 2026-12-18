// GestureToy 前端：原生 JS，沒有框架、沒有 build。
// 跟 server 講話只有兩條路：fetch /api/*（帶 token header）、EventSource /api/events（帶 token query）。
// 設定檔來的字一律用 textContent 放進畫面（不用 innerHTML），innerHTML 只放自己寫死的 SVG 圖示。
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
    stack: [],          // 子選單路徑（menu 的 id）
    focus: 0,
    visible: true,
    camera: { state: 'off', message: '' },
    det: { state: 'idle' },
    detAt: 0,
    flashUntil: 0,
    feed: [],
    points: null,
    aspect: 4 / 3,
    trail: [],
  };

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

  // ---------------------------------------------------------------- 時鐘
  const timeFmt = new Intl.DateTimeFormat('zh-TW', { hour: '2-digit', minute: '2-digit', hour12: false });
  function tickClock() {
    $('#orb-time').textContent = timeFmt.format(new Date());
  }

  // ---------------------------------------------------------------- 選單
  function currentIds() {
    const cfg = S.config;
    if (!cfg) return [];
    const top = S.stack.length ? cfg.actions[S.stack[S.stack.length - 1]] : null;
    return top ? top.items : cfg.launcher;
  }
  function currentItems() {
    return currentIds().map((id) => S.config.actions[id]).filter(Boolean);
  }

  function iconNode(a) {
    const span = document.createElement('span');
    span.className = 'tile-icon';
    const name = a.icon || (a.type === 'menu' ? 'stack' : 'bolt');
    if (window.GTIcons.has(name)) span.innerHTML = ICON(name);
    else if (/^[a-z0-9-]+$/.test(name)) span.innerHTML = ICON('bolt');
    else span.textContent = name; // emoji 或其他文字
    return span;
  }

  function detailNode(a) {
    const d = document.createElement('span');
    d.className = 'tile-detail';
    if (a.type === 'hotkey' && a.keycaps) {
      a.keycaps.forEach((k, i) => {
        if (i) d.append('+');
        const kb = document.createElement('kbd');
        kb.textContent = k;
        d.append(kb);
      });
    } else if (a.type === 'menu') {
      d.textContent = (a.items || []).length + ' 項 ›';
    } else if (a.type === 'url') {
      let host = a.detail;
      try { const u = new URL(a.detail); host = u.host || a.detail; } catch (e) { /* ms-settings: 之類 */ }
      d.textContent = a.hint || host;
    } else {
      d.classList.add('mono');
      d.textContent = a.hint || a.detail;
      if (a.hint) d.classList.remove('mono');
    }
    d.title = a.detail || '';
    return d;
  }

  function renderTiles(animate) {
    const wrap = $('#tiles');
    wrap.textContent = '';
    const items = currentItems();
    items.forEach((a, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'tile';
      b.dataset.id = a.id;
      b.dataset.type = a.type;
      b.style.setProperty('--i', String(i));
      if (a.color) b.style.setProperty('--c', a.color);
      b.title = a.label + (a.detail ? '\n' + a.detail : '');

      const top = document.createElement('span');
      top.className = 'tile-top';
      top.append(iconNode(a));
      if (i < 10) {
        const num = document.createElement('span');
        num.className = 'tile-num';
        num.textContent = String((i + 1) % 10);
        top.append(num);
      }
      const label = document.createElement('span');
      label.className = 'tile-label';
      label.textContent = a.label;
      const foot = document.createElement('span');
      foot.className = 'tile-foot';
      if (a.category) {
        const cat = document.createElement('span');
        cat.className = 'tag';
        cat.textContent = a.category;
        foot.append(cat);
      }
      const typ = document.createElement('span');
      typ.className = 'tag tag-type';
      typ.textContent = TYPE_LABEL[a.type] || a.type;
      foot.append(typ);

      b.append(top, label, detailNode(a), foot);
      b.addEventListener('click', () => activate(a.id, b));
      b.addEventListener('mouseenter', () => setFocus(i, false));
      wrap.append(b);
    });
    if (!animate) wrap.querySelectorAll('.tile').forEach((t) => { t.style.animation = 'none'; });
    S.focus = Math.min(S.focus, Math.max(0, items.length - 1));
    setFocus(S.focus, false);
    renderCrumbs();
  }

  function renderCrumbs() {
    const nav = $('#crumbs');
    nav.textContent = '';
    const home = document.createElement('button');
    home.type = 'button';
    home.className = 'crumb';
    home.innerHTML = ICON('home');
    home.append('首頁');
    home.addEventListener('click', () => { S.stack = []; S.focus = 0; renderTiles(true); });
    if (!S.stack.length) home.setAttribute('aria-current', 'page');
    nav.append(home);
    S.stack.forEach((id, idx) => {
      const sep = document.createElement('span');
      sep.className = 'crumb-sep';
      sep.innerHTML = ICON('chevron');
      const c = document.createElement('button');
      c.type = 'button';
      c.className = 'crumb';
      c.textContent = (S.config.actions[id] || {}).label || id;
      if (idx === S.stack.length - 1) c.setAttribute('aria-current', 'page');
      else c.addEventListener('click', () => { S.stack = S.stack.slice(0, idx + 1); renderTiles(true); });
      nav.append(sep, c);
    });
  }

  function tiles() { return Array.from(document.querySelectorAll('#tiles .tile')); }

  function setFocus(i, scroll) {
    const ts = tiles();
    if (!ts.length) return;
    S.focus = Math.max(0, Math.min(i, ts.length - 1));
    ts.forEach((t, k) => t.classList.toggle('is-focus', k === S.focus));
    if (scroll !== false) ts[S.focus].focus({ preventScroll: false });
  }

  function columns() {
    const ts = tiles();
    if (ts.length < 2) return 1;
    const top = ts[0].offsetTop;
    let n = 0;
    for (const t of ts) { if (t.offsetTop === top) n++; else break; }
    return Math.max(1, n);
  }

  async function activate(id, el) {
    const a = S.config.actions[id];
    if (!a) return;
    if (a.type === 'menu') { // 子選單在前端處理，不用問 server
      S.stack.push(id);
      S.focus = 0;
      renderTiles(true);
      setFocus(0);
      return;
    }
    const tile = el || tiles().find((t) => t.dataset.id === id);
    if (tile) { tile.classList.add('is-running'); tile.classList.remove('failed'); }
    try {
      const res = await api('/api/actions/' + encodeURIComponent(id), {});
      if (tile) {
        tile.classList.toggle('failed', !res.ok);
        tile.classList.remove('fired'); void tile.offsetWidth; tile.classList.add('fired');
      }
      if (!S.connected) onAction(res); // SSE 斷了才自己顯示，不然等 SSE 的 action 事件
    } catch (e) {
      if (tile) tile.classList.add('failed');
      toast('err', a.label + '：' + e.message);
    } finally {
      if (tile) tile.classList.remove('is-running');
    }
  }

  // ---------------------------------------------------------------- 顯示／收起
  function setVisible(v, opts) {
    opts = opts || {};
    const was = S.visible;
    S.visible = v;
    document.body.classList.toggle('is-shown', v);
    document.body.classList.toggle('is-hidden', !v);
    if (v) {
      if (opts.menu) S.stack = [opts.menu];
      if (!was || opts.menu) renderTiles(true);
      if (!was) shock();
      setTimeout(() => setFocus(S.focus), 60);
    }
  }
  function shock() {
    const s = $('#shock');
    s.classList.remove('go'); void s.offsetWidth; s.classList.add('go');
  }
  function hide() {
    setVisible(false);
    api('/api/ui/hide', {}).catch(() => {});
  }

  // ---------------------------------------------------------------- 手勢說明（左邊卡片）
  function renderLegend() {
    const cfg = S.config;
    const list = $('#legend-list');
    list.textContent = '';
    const binding = {};
    (cfg.bindings || []).forEach((b) => { binding[b.gesture] = b; });
    const rows = [{ icon: 'hand', title: '張開手掌停 ' + cfg.gestures.arm_hold + ' 秒', sub: '武裝；之後 ' + cfg.gestures.arm_window + ' 秒內的滑動才算', gesture: null }];
    ['swipe_up', 'swipe_left', 'swipe_right', 'swipe_down'].forEach((g) => {
      if (!binding[g]) return;
      rows.push({ icon: GESTURE_META[g].icon, title: GESTURE_META[g].text, sub: binding[g].label, gesture: g });
    });
    rows.forEach((r) => {
      const li = document.createElement('li');
      li.className = 'legend-item';
      const gl = document.createElement('span');
      gl.className = 'legend-glyph';
      gl.innerHTML = ICON(r.icon);
      const tx = document.createElement('span');
      tx.className = 'legend-text';
      const b = document.createElement('b');
      b.textContent = r.title;
      const sm = document.createElement('small');
      sm.textContent = '→ ' + r.sub;
      if (!r.gesture) sm.textContent = r.sub;
      tx.append(b, sm);
      li.append(gl, tx);
      if (r.gesture) {
        const t = document.createElement('button');
        t.type = 'button';
        t.className = 'try';
        t.textContent = '試試';
        t.title = '不開鏡頭也能試這個手勢的綁定';
        t.addEventListener('click', () => api('/api/gestures/' + r.gesture + '/simulate', {}).catch((e) => toast('err', e.message)));
        li.append(t);
      } else {
        li.append(document.createElement('span'));
      }
      list.append(li);
    });
    const keys = $('#legend-keys');
    keys.textContent = '';
    if (cfg.summon_hotkey && cfg.summon_hotkey.length) {
      cfg.summon_hotkey.forEach((k, i) => {
        if (i) keys.append('+');
        const kb = document.createElement('kbd');
        kb.textContent = k;
        keys.append(kb);
      });
      keys.append(' 隨時叫出／收起');
    }
  }

  // ---------------------------------------------------------------- 動態（右邊卡片）
  function pushFeed(kind, icon, text, sub, extra) {
    S.feed.unshift(Object.assign({ kind, icon, text, sub: sub || '', t: Date.now() }, extra || {}));
    S.feed = S.feed.slice(0, 5);
    renderFeed();
  }
  function ago(t) {
    const s = Math.round((Date.now() - t) / 1000);
    if (s < 5) return '剛剛';
    if (s < 60) return s + ' 秒前';
    if (s < 3600) return Math.floor(s / 60) + ' 分前';
    return Math.floor(s / 3600) + ' 小時前';
  }
  function renderFeed() {
    const ol = $('#feed-list');
    ol.textContent = '';
    if (!S.feed.length) {
      const li = document.createElement('li');
      li.className = 'feed-empty';
      li.textContent = '還沒有動作。點一個方塊、按數字鍵，或比個手勢。';
      ol.append(li);
      return;
    }
    S.feed.forEach((f) => {
      const li = document.createElement('li');
      li.className = 'feed-item';
      li.dataset.kind = f.kind;
      const ic = document.createElement('span');
      ic.className = 'feed-icon';
      ic.innerHTML = ICON(f.icon);
      const tx = document.createElement('span');
      tx.className = 'feed-text';
      tx.textContent = f.text;
      if (f.sub) {
        const sm = document.createElement('small');
        sm.textContent = f.sub;
        tx.append(sm);
      }
      const tm = document.createElement('span');
      tm.className = 'feed-time';
      tm.textContent = ago(f.t);
      li.append(ic, tx, tm);
      ol.append(li);
    });
  }

  // ---------------------------------------------------------------- toast／抽屜
  function toast(kind, text) {
    const el = document.createElement('div');
    el.className = 'toast ' + kind;
    el.innerHTML = ICON(kind === 'err' ? 'x' : kind === 'ok' ? 'check' : 'spark');
    el.append(text);
    $('#toasts').append(el);
    setTimeout(() => { el.classList.add('leaving'); setTimeout(() => el.remove(), 400); }, kind === 'err' ? 4200 : 2200);
  }
  function openDrawer(title, code, output) {
    $('#drawer-title').textContent = title;
    const chip = $('#drawer-code');
    chip.textContent = code === null || code === undefined ? '—' : 'exit ' + code;
    chip.classList.toggle('bad', code !== 0);
    $('#drawer-output').textContent = output || '（沒有輸出）';
    $('#drawer').classList.add('open');
    $('#drawer').setAttribute('aria-hidden', 'false');
  }
  function closeDrawer() {
    $('#drawer').classList.remove('open');
    $('#drawer').setAttribute('aria-hidden', 'true');
  }
  const drawerOpen = () => $('#drawer').classList.contains('open');

  // ---------------------------------------------------------------- 鏡頭／狀態球
  function camOn() { return !['off', 'error', 'unavailable'].includes(S.camera.state); }

  function setCamera(c) {
    S.camera = c;
    const sw = $('#cam-toggle');
    sw.setAttribute('aria-checked', camOn() ? 'true' : 'false');
    const st = S.state || {};
    sw.disabled = !st.camera_supported && !st.fake_camera;
    sw.title = sw.disabled ? (st.camera_unsupported_reason || '鏡頭套件未安裝') : '開／關鏡頭（C）';
    if (!camOn()) { S.points = null; S.trail = []; }
    if (c.state === 'error' && c.message) toast('err', '鏡頭：' + c.message);
    renderStatus();
  }

  function visualState() {
    const c = S.camera.state;
    if (!camOn()) return c === 'off' && !(S.state || {}).camera_supported && !(S.state || {}).fake_camera ? 'unavailable' : c;
    if (c === 'starting') return 'starting';
    if (performance.now() < S.flashUntil) return 'fired';
    return S.det.state === 'idle' ? 'watching' : S.det.state;
  }

  function renderStatus() {
    const vs = visualState();
    const pill = $('#cam-pill');
    pill.dataset.state = vs;
    let label = CAM_LABEL[vs] || vs;
    if (vs === 'armed' && S.det.remaining !== undefined) {
      const left = Math.max(0, S.det.remaining - (performance.now() - S.detAt) / 1000);
      label = '已武裝 ' + left.toFixed(1) + 's';
    }
    $('#cam-label').textContent = label;

    const orb = $('#orb');
    orb.dataset.state = vs;
    orb.classList.toggle('has-hand', !!S.points && vs !== 'fired');
    $('#orb-privacy').hidden = !camOn() || (S.state || {}).fake_camera;
    $('#orb-state').textContent = label;
    let sub = '';
    if (vs === 'off') sub = '滑鼠鍵盤照樣能用';
    else if (vs === 'unavailable') sub = 'pip install -r requirements-camera.txt';
    else if (vs === 'watching') sub = S.points ? '張開手掌停住' : '把手舉到鏡頭前';
    else if (vs === 'arming') sub = '別動…';
    else if (vs === 'armed') sub = '現在滑！';
    else if (vs === 'starting') sub = S.camera.message || '';
    else if (vs === 'error') sub = '看右上角訊息';
    if ((S.state || {}).fake_camera && camOn()) sub = sub + '（模擬）';
    $('#orb-sub').textContent = sub;
  }

  function renderArc() {
    const arc = $('#orb-arc');
    const C = 628.3;
    let p = 0;
    const g = (S.config || {}).gestures || { arm_hold: 0.5, arm_window: 2 };
    const dt = (performance.now() - S.detAt) / 1000;
    const vs = visualState();
    if (vs === 'arming') p = Math.min(1, (S.det.progress || 0) + dt / g.arm_hold);
    else if (vs === 'armed') p = Math.max(0, ((S.det.remaining || 0) - dt) / (S.det.window || g.arm_window));
    else if (vs === 'fired') p = 1;
    arc.style.strokeDashoffset = String(C * (1 - p));
  }

  function drawHand() {
    const cv = $('#orb-canvas');
    const dpr = window.devicePixelRatio || 1;
    const size = 172;
    if (cv.width !== size * dpr) { cv.width = size * dpr; cv.height = size * dpr; }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, size, size);
    const pts = S.points;
    if (!pts || visualState() === 'fired') { S.view = null; return; }
    const color = getComputedStyle($('#orb')).getPropertyValue('--state').trim() || '#22d3ee';
    // 鏡頭慢慢跟著手走（放大 2.2 倍）：手看得清楚，快速滑動時又看得出它往哪邊衝
    const palmN = [0, 5, 9, 13, 17].reduce((acc, i) => [acc[0] + pts[i][0] / 5, acc[1] + pts[i][1] / 5], [0, 0]);
    if (!S.view) S.view = palmN.slice();
    S.view[0] += (palmN[0] - S.view[0]) * 0.12;
    S.view[1] += (palmN[1] - S.view[1]) * 0.12;
    const W = size * 2.2, H = W / S.aspect;
    const map = ([x, y]) => [size / 2 + (x - S.view[0]) * W, size * 0.42 + (y - S.view[1]) * H];
    const P = pts.map(map);
    const palm = map(palmN);
    S.trail.push(palmN);
    if (S.trail.length > 14) S.trail.shift();
    ctx.lineCap = 'round';
    S.trail.forEach((pn, i) => {
      const p = map(pn);
      ctx.fillStyle = color;
      ctx.globalAlpha = (i / S.trail.length) * 0.4;
      ctx.beginPath(); ctx.arc(p[0], p[1], 2 + i * 0.3, 0, Math.PI * 2); ctx.fill();
    });
    ctx.globalAlpha = 1;
    ctx.shadowColor = color;
    ctx.shadowBlur = 12;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    CONNECTIONS.forEach(([a, b]) => { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); });
    ctx.stroke();
    ctx.shadowBlur = 0;
    ctx.fillStyle = '#fff';
    P.forEach(([x, y], i) => {
      ctx.beginPath(); ctx.arc(x, y, [4, 8, 12, 16, 20].includes(i) ? 3 : 2, 0, Math.PI * 2); ctx.fill();
    });
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.9;
    ctx.beginPath(); ctx.arc(palm[0], palm[1], 3.5, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 1;
  }

  function frame() {
    renderArc();
    if (S.camera.state !== 'off') renderStatus();
    drawHand();
    requestAnimationFrame(frame);
  }

  // ---------------------------------------------------------------- 事件
  function onGesture(ev) {
    const meta = GESTURE_META[ev.gesture] || { icon: 'spark', text: ev.gesture };
    S.flashUntil = performance.now() + 1200;
    $('#orb-glyph').innerHTML = ICON(meta.icon);
    const orb = $('#orb');
    orb.classList.remove('flash'); void orb.offsetWidth; orb.classList.add('flash');
    setTimeout(() => orb.classList.remove('flash'), 1200);
    const src = ev.source === 'simulate' ? '（模擬）' : ev.blur ? '（模糊補判）' : '';
    pushFeed('gesture', meta.icon, meta.text + ' → ' + (ev.label || '沒有綁定'), src,
      { pendingAction: ev.action || null });
    renderStatus();
  }

  function onAction(ev) {
    if (ev.action_type === 'menu' || ev.action_type === 'ui') return; // 選單／顯示收起本身就看得到
    const ok = !!ev.ok;
    const src = { gesture: '手勢', hotkey: '快捷鍵', simulate: '模擬', ui: '' }[ev.source] || '';
    // 手勢觸發的：結果併進那一筆手勢紀錄，不另起一行
    const g = ok && S.feed.find((f) => f.pendingAction === ev.action_id);
    if (g) {
      g.pendingAction = null;
      g.sub = [g.sub, ev.message].filter(Boolean).join(' · ');
      renderFeed();
    } else {
      pushFeed(ok ? 'ok' : 'err', ok ? 'check' : 'x', ev.label, [src, ev.message].filter(Boolean).join(' · '));
    }
    if (ev.output !== null && ev.output !== undefined && ev.action_type === 'command') {
      openDrawer(ev.label, ev.exit_code, ev.output);
    } else {
      toast(ok ? 'ok' : 'err', ev.label + (ev.message ? ' · ' + ev.message : ''));
    }
  }

  function applyState(st) {
    S.state = st;
    S.config = st.config;
    $('#badge-dry').hidden = !st.platform.dry_run;
    // 選單 id 不見了（設定改過）就回首頁
    S.stack = S.stack.filter((id) => S.config.actions[id] && S.config.actions[id].type === 'menu');
    renderLegend();
    renderTiles(false);
    S.det = st.detector || { state: 'idle' };
    S.detAt = performance.now();
    setCamera(st.camera);
    if (st.hotkey_error) toast('err', st.hotkey_error);
  }

  function handle(ev) {
    switch (ev.type) {
      case 'hello': applyState(ev.state); break;
      case 'camera': setCamera({ state: ev.state, message: ev.message }); break;
      case 'detector': S.det = ev; S.detAt = performance.now(); break;
      case 'landmarks': S.points = ev.points; if (ev.aspect) S.aspect = ev.aspect; if (!ev.points) S.trail = []; break;
      case 'gesture': onGesture(ev); break;
      case 'action': onAction(ev); break;
      case 'ui':
        if (ev.op === 'show') setVisible(true, { menu: ev.menu });
        else if (ev.op === 'hide') setVisible(false);
        break;
      case 'config':
        S.config = ev.config;
        if (S.state) S.state.config = ev.config;
        S.stack = S.stack.filter((id) => S.config.actions[id]);
        $('#banner').hidden = true;
        renderLegend();
        renderTiles(true);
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
    $('#conn').dataset.ok = ok ? 'true' : 'false';
    $('#conn-label').textContent = ok ? '已連線' : '重新連線中';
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
    if (!S.config) return;
    if (!S.visible) {
      if ([' ', 'Enter', 'ArrowUp'].includes(e.key)) { e.preventDefault(); setVisible(true); }
      return;
    }
    const n = tiles().length;
    const cols = columns();
    switch (e.key) {
      case 'ArrowRight': e.preventDefault(); setFocus((S.focus + 1) % n); break;
      case 'ArrowLeft': e.preventDefault(); setFocus((S.focus - 1 + n) % n); break;
      case 'ArrowDown': e.preventDefault(); setFocus(Math.min(n - 1, S.focus + cols)); break;
      case 'ArrowUp': e.preventDefault(); setFocus(Math.max(0, S.focus - cols)); break;
      case 'Enter':
      case ' ': {
        e.preventDefault();
        const t = tiles()[S.focus];
        if (t) activate(t.dataset.id, t);
        break;
      }
      case 'Escape':
        e.preventDefault();
        if (drawerOpen()) closeDrawer();
        else if (S.stack.length) { S.stack.pop(); S.focus = 0; renderTiles(true); setFocus(0); }
        else hide();
        break;
      case 'Backspace':
        if (S.stack.length) { e.preventDefault(); S.stack.pop(); S.focus = 0; renderTiles(true); setFocus(0); }
        break;
      case 'c':
      case 'C':
        if (!$('#cam-toggle').disabled) $('#cam-toggle').click();
        break;
      default:
        if (/^[0-9]$/.test(e.key)) {
          const idx = e.key === '0' ? 9 : Number(e.key) - 1;
          const t = tiles()[idx];
          if (t) { setFocus(idx); activate(t.dataset.id, t); }
        }
    }
  }

  // ---------------------------------------------------------------- 開始
  function boot() {
    tickClock();
    setInterval(tickClock, 1000);
    setInterval(renderFeed, 5000);
    renderFeed();
    if (!token) { showLock(); return; }
    $('#cam-toggle').addEventListener('click', () => {
      const on = !camOn();
      api('/api/camera', { on }).then((r) => setCamera(r.camera)).catch((e) => toast('err', e.message));
    });
    $('#drawer-close').addEventListener('click', closeDrawer);
    $('#banner-close').addEventListener('click', () => { $('#banner').hidden = true; });
    document.addEventListener('keydown', onKey);
    api('/api/state').then((st) => {
      applyState(st);
      document.body.classList.remove('is-booting');
      renderTiles(true);
      connect();
    }).catch((e) => { if (e.message !== 'forbidden') toast('err', '連不上 GestureToy：' + e.message); });
    requestAnimationFrame(frame);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
