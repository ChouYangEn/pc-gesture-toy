// 練習場與手勢盒：兩個「大畫面」，共用一個 #practice 疊層。原生 JS，沒有框架。
//
//   window.GTPractice(core) → { open('practice'|'box'), close(), isOpen(), onKey(e), onEvent(ev), frame() }
//
// - 練習場：畫出兩隻手的骨架（只有座標，沒有影像）、每隻手現在的狀態（張開手掌…穩住 0.3s／已解鎖／上滑 ✓）、
//   一步一步的練習（每個手勢做 3 次、計數、太慢太短的提示）。沒有鏡頭也能用「模擬」學流程。
//   練習場開著時 server 只回報、不執行任何動作（runtime.handle_gesture）。
// - 手勢盒：一顆球（[gesture_box] menu）的項目排成一格一格；食指尖是指標，停在哪一格就亮哪一格，捏一下＝執行
//   （跟用滑鼠點一樣，走 POST /api/actions/{id}）。
//
// 設定檔來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(function () {
  const HAND_NAME = { left: '左手', right: '右手' };
  const HAND_COLOR = { left: '#22d3ee', right: '#f472b6' };
  const CONNECTIONS = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11],
    [11, 12], [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20]];
  const GESTURE_TEXT = { swipe_up: '上滑', swipe_down: '下滑', swipe_left: '左揮', swipe_right: '右揮', both_palms: '雙手張開' };
  const DRILL = [
    { key: 'arm', title: '解鎖', icon: 'hand', anim: 'arm', need: 3,
      how: '張開手掌（五指打開），對著鏡頭停住 0.5 秒：圈跑滿、變綠就是解鎖了。解鎖之後 2 秒內的滑動才算數。' },
    { key: 'swipe_up', title: '上滑', icon: 'arrow-up', anim: 'up', need: 3,
      how: '先解鎖，再把手由下往上快速滑一段：大約 1.5 個手掌遠、半秒內滑完。' },
    { key: 'swipe_left', title: '左揮', icon: 'arrow-left', anim: 'left', need: 3, how: '先解鎖，再快速往左揮。' },
    { key: 'swipe_right', title: '右揮', icon: 'arrow-right', anim: 'right', need: 3, how: '先解鎖，再快速往右揮。' },
    { key: 'pinch', title: '捏一下', icon: 'pinch', anim: 'pinch', need: 3,
      how: '拇指尖碰一下食指尖再放開。這是手勢盒裡的「點」。' },
    { key: 'both_palms', title: '雙手張開停住', icon: 'hands', anim: 'both', need: 1,
      how: '兩隻手都張開、一起停住 1 秒。平常它是手勢鎖（暫停所有手勢）；在練習場裡不會真的鎖。' },
  ];
  const MISS_TIP = {
    too_slow: (d) => '太慢了：距離夠了，但要在半秒內滑完' + (d.seconds ? '（這次用了 ' + d.seconds + ' 秒）' : '') + '。',
    too_short: (d) => '再遠一點：大約 1.5 個手掌' + (d.distance ? '（這次只有需要的 ' + Math.round(d.distance * 100) + '%）' : '') + '。',
    diagonal: () => '斜掉了：直直地往上、往左或往右，不要斜著滑。',
  };

  window.GTPractice = function (core) {
    const { S, $, ICON, api, toast } = core;
    const el = core.el;
    const root = $('#practice');
    const body = $('#pr-body');
    let mode = null;
    let step = 0;
    let counts = {};
    let tip = '';
    let box = null;            // {tiles: [{a, el}], hover, hand}
    let lastPinch = 0;

    // ---------------------------------------------------------------- 共用
    function camOff() { return !core.camOn(); }
    function camNote(text) {
      const n = el('div', 'pr-cam');
      n.innerHTML = ICON('camera');
      n.append(el('span', '', text));
      const b = el('button', 'btn btn-small btn-primary', '開鏡頭');
      b.type = 'button';
      b.addEventListener('click', () => core.toggleCamera());
      n.append(b);
      return n;
    }
    function fit(cv) {
      const dpr = window.devicePixelRatio || 1;
      const r = cv.getBoundingClientRect();
      const w = Math.max(1, Math.round(r.width * dpr));
      const h = Math.max(1, Math.round(r.height * dpr));
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      const ctx = cv.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      return { ctx, w: r.width, h: r.height };
    }
    // 整個畫面（不像狀態球那樣跟著手走）：等比例放進 canvas，置中
    function frameMap(w, h) {
      const aspect = S.aspect || 4 / 3;
      let fw = w, fh = w / aspect;
      if (fh > h) { fh = h; fw = h * aspect; }
      const ox = (w - fw) / 2, oy = (h - fh) / 2;
      return { map: ([x, y]) => [ox + x * fw, oy + y * fh], fw, fh, ox, oy };
    }
    function drawHands(ctx, w, h) {
      const m = frameMap(w, h);
      ctx.strokeStyle = 'rgba(255,255,255,.08)';
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 6]);
      ctx.strokeRect(m.ox + .5, m.oy + .5, m.fw - 1, m.fh - 1);
      ctx.setLineDash([]);
      (S.hands || []).forEach((hd) => {
        const color = HAND_COLOR[hd.hand] || '#a3e635';
        const P = hd.points.map(m.map);
        ctx.lineCap = 'round';
        ctx.shadowColor = color;
        ctx.shadowBlur = 14;
        ctx.strokeStyle = color;
        ctx.lineWidth = 3;
        ctx.beginPath();
        CONNECTIONS.forEach(([a, b]) => { ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); });
        ctx.stroke();
        ctx.shadowBlur = 0;
        ctx.fillStyle = '#fff';
        P.forEach(([x, y], i) => { ctx.beginPath(); ctx.arc(x, y, [4, 8, 12, 16, 20].includes(i) ? 4 : 2.6, 0, Math.PI * 2); ctx.fill(); });
        if (hd.pinch) { // 捏住：拇指與食指之間一圈光
          const x = (P[4][0] + P[8][0]) / 2, y = (P[4][1] + P[8][1]) / 2;
          ctx.strokeStyle = '#fff';
          ctx.lineWidth = 2.5;
          ctx.beginPath(); ctx.arc(x, y, 13, 0, Math.PI * 2); ctx.stroke();
        }
        ctx.font = '700 13px ' + getComputedStyle(document.body).fontFamily;
        ctx.fillStyle = color;
        ctx.textAlign = 'center';
        ctx.fillText(HAND_NAME[hd.hand] || '', P[0][0], P[0][1] + 24);
      });
    }
    function handState(name) {
      const d = ((S.det || {}).hands || {})[name];
      const g = (S.config || {}).gestures || { arm_hold: 0.5, arm_window: 2 };
      const seen = (S.hands || []).find((x) => x.hand === name);
      if (!seen) return { text: '沒看到', tone: 'off' };
      if (seen.pinch) return { text: '捏住', tone: 'pinch' };
      if (!d) return { text: '看到了', tone: 'watching' };
      if (d.state === 'arming') return { text: '張開手掌…穩住 ' + ((d.progress || 0) * g.arm_hold).toFixed(1) + 's', tone: 'arming' };
      if (d.state === 'armed') return { text: '已解鎖 ' + (d.remaining || 0).toFixed(1) + 's：滑！', tone: 'armed' };
      if (d.state === 'cooldown') return { text: '觸發！', tone: 'fired' };
      return { text: seen.open ? '張開手掌：停住就解鎖' : '看到了', tone: 'watching' };
    }

    // ---------------------------------------------------------------- 練習場
    function renderPractice() {
      $('#pr-title').textContent = '練習場';
      root.classList.remove('is-box');
      body.textContent = '';
      const stage = el('div', 'pr-stage');
      const cv = el('canvas', 'pr-canvas');
      cv.id = 'pr-canvas';
      const chips = el('div', 'pr-chips');
      ['left', 'right'].forEach((h) => {
        const c = el('div', 'pr-chip');
        c.id = 'pr-chip-' + h;
        c.style.setProperty('--c', HAND_COLOR[h]);
        c.append(el('b', '', HAND_NAME[h]), el('span', '', ''));
        chips.append(c);
      });
      const fl = el('div', 'pr-flash');
      fl.id = 'pr-flash';
      const lock = el('div', 'pr-lock');
      lock.id = 'pr-lock';
      lock.hidden = true;
      lock.innerHTML = ICON('lock');
      lock.append(el('span', '', '手勢鎖著（雙手張開停住解開）'));
      stage.append(cv, chips, fl, lock);
      if (camOff()) stage.append(camNote('鏡頭關著：開鏡頭就看得到你的手；不開也可以用「模擬一次」先學流程。'));
      body.append(stage);

      const side = el('div', 'pr-side');
      const s = DRILL[step];
      if (!s) {
        const done = el('div', 'pr-card pr-done');
        const ic = el('span', 'pr-done-icon');
        ic.innerHTML = ICON('check');
        done.append(ic, el('b', '', '全部練完了！'), el('p', 'pr-how', '手勢綁在「設定 → 手勢綁定」，想換成別的動作就去那裡。'));
        const again = el('button', 'btn btn-primary', '再練一次');
        again.type = 'button';
        again.addEventListener('click', () => { step = 0; counts = {}; tip = ''; renderPractice(); });
        done.append(again);
        side.append(done);
      } else {
        const card = el('div', 'pr-card');
        card.dataset.anim = s.anim;
        const hint = el('div', 'pr-hint');
        hint.setAttribute('aria-hidden', 'true');
        const glyph = el('span', 'pr-hint-glyph');
        glyph.innerHTML = ICON(s.icon);
        hint.append(el('span', 'pr-hint-ring'), glyph);
        const n = counts[s.key] || 0;
        const dots = el('div', 'pr-dots');
        dots.setAttribute('aria-label', '完成 ' + n + ' / ' + s.need);
        for (let i = 0; i < s.need; i++) dots.append(el('span', 'pr-dot' + (i < n ? ' is-on' : '')));
        const head = el('div', 'pr-card-head');
        head.append(el('small', '', '第 ' + (step + 1) + ' 步，共 ' + DRILL.length + ' 步'), el('b', '', s.title), dots);
        const top = el('div', 'pr-card-top');
        top.append(hint, head);
        card.append(top, el('p', 'pr-how', s.how));
        const tipBox = el('div', 'pr-tip');
        tipBox.id = 'pr-tip';
        tipBox.setAttribute('role', 'status');
        tipBox.textContent = tip;
        tipBox.hidden = !tip;
        card.append(tipBox);
        const acts = el('div', 'pr-acts');
        const sim = el('button', 'btn btn-small');
        sim.type = 'button';
        sim.innerHTML = ICON('spark');
        sim.append('模擬一次');
        sim.addEventListener('click', () => simulate(s));
        const skip = el('button', 'btn btn-small btn-ghost', '跳過');
        skip.type = 'button';
        skip.addEventListener('click', () => { step += 1; tip = ''; renderPractice(); });
        acts.append(sim, skip);
        card.append(acts);
        side.append(card);
      }
      const list = el('ol', 'pr-steps');
      DRILL.forEach((d, i) => {
        const done = (counts[d.key] || 0) >= d.need;
        const li = el('li');
        const b = el('button', 'pr-step' + (i === step ? ' is-now' : '') + (done ? ' is-done' : ''));
        b.type = 'button';
        const ic = el('span', 'pr-step-icon');
        ic.innerHTML = ICON(done ? 'check' : d.icon);
        b.append(ic, el('span', '', d.title));
        b.addEventListener('click', () => { step = i; tip = ''; renderPractice(); });
        li.append(b);
        list.append(li);
      });
      side.append(list);
      body.append(side);
    }
    function simulate(s) {
      if (s.key === 'arm') { count('arm', null, '解鎖', true); return; }
      if (s.key === 'pinch') { count('pinch', 'right', '捏', true); return; }
      api('/api/gestures/' + s.key + '/simulate', {}).catch((e) => toast('err', e.message));
    }
    function count(key, hand, text, simulated) {
      showFlash((hand ? HAND_NAME[hand] + ' ' : '') + text + ' ✓' + (simulated ? '（模擬）' : ''), hand);
      const s = DRILL[step];
      if (!s || s.key !== key) return;
      counts[key] = (counts[key] || 0) + 1;
      tip = '';
      if (counts[key] >= s.need) step += 1;
      renderPractice();
      showFlash((hand ? HAND_NAME[hand] + ' ' : '') + text + ' ✓' + (simulated ? '（模擬）' : ''), hand);
    }
    function showFlash(text, hand) {
      const f = $('#pr-flash');
      if (!f) return;
      f.textContent = text;
      f.style.setProperty('--c', HAND_COLOR[hand] || '#a3e635');
      f.classList.remove('go'); void f.offsetWidth; f.classList.add('go');
    }

    // ---------------------------------------------------------------- 手勢盒
    function renderBox() {
      $('#pr-title').textContent = '手勢盒';
      root.classList.add('is-box');
      body.textContent = '';
      const cfg = S.config;
      const menuId = (cfg.gesture_box || {}).menu;
      const menu = cfg.actions[menuId];
      const head = el('div', 'box-head');
      const sub = el('p', 'box-sub', '用食指指、捏一下（拇指碰食指）就執行；滑鼠點也可以。');
      const menus = cfg.launcher.map((id) => cfg.actions[id]).filter((a) => a && a.type === 'menu');
      const pick = el('select', 'set-input box-pick');
      pick.setAttribute('aria-label', '盒子裡放哪一顆球');
      menus.forEach((a) => { const o = el('option', '', a.label); o.value = a.id; pick.append(o); });
      pick.value = menuId || '';
      pick.addEventListener('change', () => {
        api('/api/settings').then((snap) => api('/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_section', section: 'gesture_box', values: { menu: pick.value } }] }))
          .then(() => toast('ok', '手勢盒換成「' + cfg.actions[pick.value].label + '」')).catch((e) => toast('err', e.message));
      });
      head.append(sub, pick);
      body.append(head);
      if (S.locked) body.append(el('p', 'box-warn', '手勢鎖著：捏不會執行。雙手張開停住 1 秒解開。'));
      if (camOff()) body.append(camNote('鏡頭關著：開鏡頭就能用手指；現在用滑鼠點。'));
      const area = el('div', 'box-area');
      area.id = 'box-area';
      const grid = el('div', 'box-grid');
      const tiles = [];
      ((menu && menu.items) || []).forEach((id) => {
        const a = cfg.actions[id];
        if (!a) return;
        const t = el('button', 'box-tile');
        t.type = 'button';
        t.dataset.id = id;
        if (a.color) t.style.setProperty('--c', a.color);
        const orb = el('span', 'box-orb');
        orb.append(core.iconNode(a, 'box-icon'));
        t.append(orb, el('b', '', a.label));
        t.addEventListener('click', () => fire(t, a));
        grid.append(t);
        tiles.push({ a, el: t });
      });
      if (!tiles.length) grid.append(el('p', 'set-help', '這顆球是空的：到設定裡放幾個東西進去。'));
      const cursor = el('div', 'box-cursor');
      cursor.id = 'box-cursor';
      cursor.setAttribute('aria-hidden', 'true');
      area.append(grid, cursor);
      body.append(area);
      box = { tiles, hover: null, hand: null };
    }
    function fire(tileEl, a) {
      tileEl.classList.remove('is-fired'); void tileEl.offsetWidth; tileEl.classList.add('is-fired');
      core.run(a.id);
    }
    // 指標：用最近捏過的那隻手；沒有的話右手、再左手。畫面中間 70% 對到整個盒子（手不用伸到鏡頭邊上）
    function boxFrame() {
      if (!box) return;
      const cursor = $('#box-cursor');
      const area = $('#box-area');
      if (!cursor || !area) return;
      const hands = (S.hands || []).filter((h) => h.pointer);
      const hd = hands.find((h) => h.hand === box.hand) || hands.find((h) => h.hand === 'right') || hands[0];
      if (!hd || camOff()) { cursor.classList.remove('is-on'); setHover(null); return; }
      box.hand = hd.hand;
      const r = area.getBoundingClientRect();
      const nx = Math.min(1, Math.max(0, (hd.pointer[0] - 0.15) / 0.7));
      const ny = Math.min(1, Math.max(0, (hd.pointer[1] - 0.15) / 0.7));
      const x = nx * r.width, y = ny * r.height;
      cursor.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
      cursor.style.setProperty('--c', HAND_COLOR[hd.hand]);
      cursor.classList.add('is-on');
      cursor.classList.toggle('is-pinch', !!hd.pinch);
      const hit = document.elementFromPoint(r.left + x, r.top + y);
      const tile = hit && hit.closest ? hit.closest('.box-tile') : null;
      setHover(box.tiles.find((t) => t.el === tile) || null);
    }
    function setHover(t) {
      if (!box || box.hover === t) return;
      if (box.hover) box.hover.el.classList.remove('is-hover');
      box.hover = t;
      if (t) t.el.classList.add('is-hover');
    }

    // ---------------------------------------------------------------- 事件
    function onEvent(ev) {
      if (!mode) return;
      if (mode === 'practice') {
        if (ev.type === 'gesture') {
          count(ev.gesture, ev.hand || null, GESTURE_TEXT[ev.gesture] || ev.gesture, ev.source === 'simulate');
        } else if (ev.type === 'detector') {
          (ev.hand_events || []).forEach((h) => { if (h.kind === 'armed') count('arm', h.hand, '已解鎖', false); });
        } else if (ev.type === 'pinch' && ev.down) {
          count('pinch', ev.hand, '捏', false);
        } else if (ev.type === 'miss') {
          const f = MISS_TIP[ev.reason];
          tip = (ev.hand ? HAND_NAME[ev.hand] + '：' : '') + (f ? f(ev) : '再試一次');
          const tb = $('#pr-tip');
          if (tb) { tb.textContent = tip; tb.hidden = false; tb.classList.remove('go'); void tb.offsetWidth; tb.classList.add('go'); }
        }
      } else if (mode === 'box' && ev.type === 'pinch' && ev.down && box) {
        box.hand = ev.hand;
        const now = performance.now();
        if (now - lastPinch < 450 || S.locked) return; // 一次捏只算一下；手勢鎖著不執行
        lastPinch = now;
        boxFrame();
        if (box.hover) fire(box.hover.el, box.hover.a);
        const c = $('#box-cursor');
        if (c) { c.classList.remove('is-click'); void c.offsetWidth; c.classList.add('is-click'); }
      }
    }
    function frame() {
      if (!mode) return;
      if (mode === 'box') { boxFrame(); return; }
      const cv = $('#pr-canvas');
      if (!cv) return;
      const { ctx, w, h } = fit(cv);
      ctx.clearRect(0, 0, w, h);
      drawHands(ctx, w, h);
      ['left', 'right'].forEach((hn) => {
        const chip = $('#pr-chip-' + hn);
        if (!chip) return;
        const st = handState(hn);
        if (chip.lastChild.textContent !== st.text) chip.lastChild.textContent = st.text;
        chip.dataset.tone = st.tone;
      });
      const lock = $('#pr-lock');
      if (lock) lock.hidden = !S.locked;
    }

    // ---------------------------------------------------------------- 開關
    function open(m) {
      mode = m === 'box' ? 'box' : 'practice';
      root.hidden = false;
      root.classList.remove('is-leaving');
      void root.offsetWidth;
      root.classList.add('is-in');
      document.body.classList.add('has-practice');
      api('/api/ui/panel', { panel: mode }).catch(() => {});
      if (mode === 'practice') { step = 0; counts = {}; tip = ''; renderPractice(); } else renderBox();
      setTimeout(() => { const b = $('#pr-close'); if (b) b.focus({ preventScroll: true }); }, 60);
    }
    function close() {
      if (!mode) return;
      mode = null;
      box = null;
      root.classList.remove('is-in');
      root.classList.add('is-leaving');
      document.body.classList.remove('has-practice');
      api('/api/ui/panel', { panel: 'none' }).catch(() => {});
      setTimeout(() => { if (!mode) { root.hidden = true; root.classList.remove('is-leaving'); } }, core.reduceMotion.matches ? 0 : 240);
    }
    $('#pr-close').addEventListener('click', close);
    return {
      open, close, frame, onEvent,
      isOpen: () => !!mode,
      refresh() { if (mode === 'box') renderBox(); else if (mode === 'practice') renderPractice(); },
      onKey(e) { if (e.key === 'Escape') { e.preventDefault(); close(); } },
    };
  };
})();
