// 舊的版面：上面一排狀態（手勢說明、狀態球、動態），下面一格一格的方塊。[app] layout = "grid"。
// 跟 app.js 的約定見 orbs.js 開頭。首頁最後一格是內建的「收起」（跟 orbs.js 的 hideOrb 一樣：不在設定檔裡、不佔數字鍵）：
// ↓／→ 到底、End、用手捏著拉到最後，再 Enter／快速捏一下就收起來。用手操作（nav.js）跟鍵盤同一套：上下＝前後一格。
'use strict';
(function () {
  window.GTLayouts = window.GTLayouts || {};

  window.GTLayouts.grid = function (core) {
    const { S, $, ICON } = core;
    let stack = [];   // 子選單路徑（menu 的 id）
    let focus = 0;
    let ind = window.GTIndicator ? window.GTIndicator.current : { state: 'off', word: '', mode: '', edge: '', locked: false };
    let lastSt = null;
    let sayUntil = 0;
    const HIDE_LABEL = '收起';
    const LAST_KEY = 'gesturetoy.lastOrb';  // 上次用的（首頁的那一格；orbs.js 同一個 key）
    function rememberTop(id) { try { if (id) localStorage.setItem(LAST_KEY, id); } catch (e) { /* 不能存就算了 */ } }
    function lastTop() { try { return localStorage.getItem(LAST_KEY) || ''; } catch (e) { return ''; } }
    const isHideTile = (t) => !!t && t.dataset.hide === 'true';
    const IND_ = () => window.GTIndicator || { camWaiting: () => false, pauseHow: () => '' };
    // 鏡頭「關＋原因」＝在等安靜的重試（P13）：「等鏡頭」，不是關
    const visState = (st) => (st.vs === 'off' && IND_().camWaiting(S.camera) ? 'waiting' : st.vs);
    // 大圓球就是這個版面的狀態球：點一下＝暫停／繼續手勢（鏡頭開著或已經暫停；orbs.js 一樣）
    function onOrbClick() { if (core.camOn() || S.locked) core.run('ui.lock'); }

    function currentIds() {
      const top = stack.length ? S.config.actions[stack[stack.length - 1]] : null;
      return top ? top.items : S.config.launcher;
    }
    const currentItems = () => currentIds().map((id) => S.config.actions[id]).filter(Boolean);
    const tiles = () => Array.from(document.querySelectorAll('#tiles .tile'));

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
        top.append(core.iconNode(a, 'tile-icon'));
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
        typ.textContent = core.TYPE_LABEL[a.type] || a.type;
        foot.append(typ);

        b.append(top, label, core.detailNode(a, 'tile-detail'), foot);
        b.addEventListener('click', () => activate(a.id));
        b.addEventListener('mouseenter', () => setFocus(i, false));
        wrap.append(b);
      });
      if (!stack.length) wrap.append(hideTile(items.length));
      if (!animate) wrap.querySelectorAll('.tile').forEach((t) => { t.style.animation = 'none'; });
      focus = Math.min(focus, Math.max(0, tiles().length - 1));
      setFocus(focus, false);
      renderCrumbs();
    }

    // 首頁最後一格「收起」：內建、沒有數字、不能編輯（v0.3.0 只有球那一排有）
    function hideTile(i) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'tile tile-hide';
      b.dataset.hide = 'true';
      b.style.setProperty('--i', String(i));
      b.title = HIDE_LABEL + '（Esc）';
      const top = document.createElement('span');
      top.className = 'tile-top';
      const ic = document.createElement('span');
      ic.className = 'tile-icon';
      ic.innerHTML = ICON('arrow-down');
      top.append(ic);
      const label = document.createElement('span');
      label.className = 'tile-label';
      label.textContent = HIDE_LABEL;
      const detail = document.createElement('span');
      detail.className = 'tile-detail';
      detail.textContent = '收到背景（Esc）';
      b.append(top, label, detail);
      b.addEventListener('click', () => core.hide());
      b.addEventListener('mouseenter', () => setFocus(i, false));
      return b;
    }

    function renderCrumbs() {
      const nav = $('#crumbs');
      nav.textContent = '';
      const home = document.createElement('button');
      home.type = 'button';
      home.className = 'crumb';
      home.innerHTML = ICON('home');
      home.append('首頁');
      home.addEventListener('click', () => { stack = []; focus = 0; renderTiles(true); });
      if (!stack.length) home.setAttribute('aria-current', 'page');
      nav.append(home);
      stack.forEach((id, idx) => {
        const sep = document.createElement('span');
        sep.className = 'crumb-sep';
        sep.innerHTML = ICON('chevron');
        const c = document.createElement('button');
        c.type = 'button';
        c.className = 'crumb';
        c.textContent = (S.config.actions[id] || {}).label || id;
        if (idx === stack.length - 1) c.setAttribute('aria-current', 'page');
        else c.addEventListener('click', () => { stack = stack.slice(0, idx + 1); renderTiles(true); });
        nav.append(sep, c);
      });
    }

    function setFocus(i, scroll) {
      const ts = tiles();
      if (!ts.length) return;
      focus = Math.max(0, Math.min(i, ts.length - 1));
      ts.forEach((t, k) => t.classList.toggle('is-focus', k === focus));
      if (scroll !== false) ts[focus].focus({ preventScroll: false });
    }

    function columns() {
      const ts = tiles();
      if (ts.length < 2) return 1;
      const top = ts[0].offsetTop;
      let n = 0;
      for (const t of ts) { if (t.offsetTop === top) n++; else break; }
      return Math.max(1, n);
    }

    function activate(id) {
      const a = S.config.actions[id];
      if (!a) return;
      if (a.type !== 'menu') rememberTop(stack.length ? stack[0] : id);
      if (a.type === 'menu') { // 子選單在前端處理，不用問 server
        stack.push(id);
        focus = 0;
        renderTiles(true);
        setFocus(0);
        return;
      }
      core.run(id);
    }

    function tileOf(id) { return tiles().find((t) => t.dataset.id === id); }
    function press(t) { if (!t) return; if (isHideTile(t)) core.hide(); else activate(t.dataset.id); }
    function back() { if (!stack.length) return false; stack.pop(); focus = 0; renderTiles(true); setFocus(0); return true; }
    // 到頭或尾還繼續往那邊：停在那裡、彈一下（nav.css 的 .nav-end）
    function bump(dir) { if (window.GTIndicator) window.GTIndicator.bump(tiles()[focus], dir); }
    function step(to, dir) {
      const n = tiles().length;
      const next = Math.max(0, Math.min(n - 1, to));
      if (next === focus && to !== focus) bump(dir);
      setFocus(next);
    }

    // ---- 左邊：手勢說明
    function renderLegend() {
      const cfg = S.config;
      const list = $('#legend-list');
      list.textContent = '';
      const binding = {};
      (cfg.bindings || []).forEach((b) => { binding[b.gesture] = b; });
      const rows = [{ icon: 'hand', title: '張開手掌停 ' + cfg.gestures.arm_hold + ' 秒', sub: '準備好；之後 ' + cfg.gestures.arm_window + ' 秒內的滑動才算', gesture: null }];
      Object.keys(binding).filter((g) => !/^(left|right)\./.test(g)).slice(0, 6).forEach((g) => {
        const meta = core.gestureMeta(g);
        rows.push({ icon: meta.icon, title: meta.text, sub: binding[g].label, gesture: g });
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
        sm.textContent = r.gesture ? '→ ' + r.sub : r.sub;
        tx.append(b, sm);
        li.append(gl, tx);
        if (r.gesture) {
          const t = document.createElement('button');
          t.type = 'button';
          t.className = 'try';
          t.textContent = '試試';
          t.title = '不開鏡頭也能試這個手勢的綁定';
          t.addEventListener('click', () => core.simulate(r.gesture));
          li.append(t);
        } else {
          li.append(document.createElement('span'));
        }
        list.append(li);
      });
      const keys = $('#legend-keys');
      keys.textContent = '';
      if (cfg.summon_hotkey && cfg.summon_hotkey.length) {
        keys.append(core.keycaps(cfg.summon_hotkey), ' 隨時叫出／收起');
      }
    }

    function shock() {
      const s = $('#shock');
      s.classList.remove('go'); void s.offsetWidth; s.classList.add('go');
    }

    // 大圓球的字：一個指示（暫停中／接手中）優先；沒滑成的那一行字留 1.5 秒
    function paintOrb() {
      const st = lastSt;
      if (!st) return;
      const waiting = visState(st) === 'waiting';
      const label = ind.system ? ind.say : ind.state === 'paused' ? '暫停中' : ind.state === 'engaged' ? '接手中：' + ind.word : waiting ? '等鏡頭' : st.label;
      if ($('#orb-state').textContent !== label) $('#orb-state').textContent = label;
      if (performance.now() < sayUntil) return;
      const sub = ind.system ? '好了就自己繼續' : ind.state === 'paused' ? (ind.locked ? IND_().pauseHow(S.config, true).replace('點狀態球', '點這顆球') : '手回到鏡頭前就繼續')
        : waiting ? S.camera.message + ' · 會自己再試' : st.sub;
      if ($('#orb-sub').textContent !== sub) $('#orb-sub').textContent = sub;
    }
    function say(text) {
      sayUntil = performance.now() + 1500;
      $('#orb-sub').textContent = text;
      setTimeout(paintOrb, 1550);
    }

    function onCamToggle() { core.toggleCamera(); }

    function onGear() { core.openSettings(); }

    return {
      mount() {
        $('#cam-toggle').addEventListener('click', onCamToggle);
        $('#grid-gear').addEventListener('click', onGear);
        $('#orb').addEventListener('click', onOrbClick);
      },
      unmount() {
        $('#cam-toggle').removeEventListener('click', onCamToggle);
        $('#grid-gear').removeEventListener('click', onGear);
        $('#orb').removeEventListener('click', onOrbClick);
      },

      render(animate) {
        stack = stack.filter((id) => S.config.actions[id] && S.config.actions[id].type === 'menu');
        renderLegend();
        renderTiles(animate);
      },

      show(opts) {
        if (opts.menu && S.config.actions[opts.menu]) stack = [opts.menu];
        if (opts.animate || opts.menu) renderTiles(true);
        if (opts.animate) shock();
        setTimeout(() => setFocus(focus), 60);
      },
      hide() {},

      onKey(e) {
        const n = tiles().length;
        const cols = columns();
        switch (e.key) {
          // 不繞回去：到頭再按＝停在那裡（彈一下）；最後一格是「收起」
          case 'ArrowRight': e.preventDefault(); step(focus + 1, 1); break;
          case 'ArrowLeft': e.preventDefault(); step(focus - 1, -1); break;
          case 'ArrowDown': e.preventDefault(); step(Math.min(n - 1, focus + cols), 1); break;
          case 'ArrowUp': e.preventDefault(); step(Math.max(0, focus - cols), -1); break;
          case 'Home': e.preventDefault(); setFocus(0); break;
          case 'End': e.preventDefault(); setFocus(n - 1); break;
          case 'Enter':
          case ' ':
            e.preventDefault();
            press(tiles()[focus]);
            break;
          case 'Escape':
            e.preventDefault();
            if (!back()) core.hide();
            break;
          case 'Backspace':
            if (stack.length) { e.preventDefault(); back(); }
            break;
          default:
            if (/^[0-9]$/.test(e.key)) {
              const idx = e.key === '0' ? 9 : Number(e.key) - 1;
              const t = tiles()[idx];
              if (t && !isHideTile(t)) { setFocus(idx); activate(t.dataset.id); }
            }
        }
      },

      status(st) {
        const pill = $('#cam-pill');
        const vs = visState(st);
        pill.dataset.state = vs;
        $('#cam-label').textContent = vs === 'waiting' ? '等鏡頭' : st.label;
        const sw = $('#cam-toggle');
        sw.setAttribute('aria-checked', st.on ? 'true' : 'false');
        sw.disabled = !st.supported;
        sw.title = sw.disabled ? ((S.state || {}).camera_unsupported_reason || '鏡頭套件未安裝') : '開／關鏡頭（C）';
        const orb = $('#orb');
        orb.dataset.state = vs;
        orb.title = core.camOn() || S.locked ? '點一下：暫停／繼續手勢' : '';
        orb.classList.toggle('has-hand', st.hand);
        $('#orb-privacy').hidden = !st.privacy;
        lastSt = st;
        paintOrb();
        $('#orb-arc').style.strokeDashoffset = String(628.3 * (1 - st.progress));
      },

      frame() {
        const color = getComputedStyle($('#orb')).getPropertyValue('--state').trim() || '#22d3ee';
        core.drawHand($('#orb-canvas'), 172, color);
        $('#orb-arc').style.strokeDashoffset = String(628.3 * (1 - core.status().progress));
      },

      feed() {
        const ol = $('#feed-list');
        ol.textContent = '';
        if (!S.feed.length) {
          const li = document.createElement('li');
          li.className = 'feed-empty';
          li.textContent = '還沒有動作。點一個方塊、按數字鍵，或比個手勢。';
          ol.append(li);
          return;
        }
        S.feed.slice(0, 5).forEach((f) => ol.append(core.feedItem(f, 'feed')));
      },

      // ---------------------------------------------------------------- v0.4.0（P4；約定見 orbs.js 開頭）
      indicator(next) {
        ind = next || ind;
        const orb = $('#orb');
        ['presence', 'mode', 'edge'].forEach((k) => { const v = String(ind[k === 'presence' ? 'state' : k] || ''); if (orb.dataset[k] !== v) orb.dataset[k] = v; });
        orb.dataset.locked = ind.locked ? 'true' : 'false';
        paintOrb();
      },
      // [launcher] open_at：方塊格沒有「一疊」，只把焦點放過去（smart：在播的那一格 → 上次用的；status＝第一格）
      preselect(source) {
        const IND = window.GTIndicator;
        if (!IND) return null;
        if (stack.length) { stack = []; renderTiles(true); }
        const items = currentItems();
        const ids = items.map((a) => a.id);
        const media = items.filter((a) => a.type === 'menu' && (a.items || []).some((id) => /^media\./.test(id))).map((a) => a.id);
        const opts = S.config.launcher_opts || {};
        const mode = opts.open_at === 'status' ? 'top' : opts.open_at || 'smart';
        const pick = IND.pickOpenAt(mode, { ids, last: lastTop(), media, hand: false,
          playing: document.body.dataset.media === 'playing' });
        setFocus(Math.max(0, pick.index));
        if (pick.why && (IND.HAND_SOURCES.includes(source) || source === 'hotkey')) say(IND.WHY_TEXT[pick.why] + '：' + (items[pick.index] || {}).label);
        return pick;
      },
      say(text) { say(text); },
      ready() {
        const t = tiles()[focus];
        return !!S.visible && !!t && document.activeElement === t;
      },
      // 用手操作（nav.js）：跟鍵盤同一套，上下＝前後一格（不照欄數跳，捏著一格一格走）、往左＝進去、往右＝退回、activate＝Enter
      nav(op, arg) {
        if (op === 'move') step(focus + arg, arg);
        else if (op === 'page') {
          const t = tiles()[focus];
          if (arg === 'in') { if (t && !isHideTile(t) && (S.config.actions[t.dataset.id] || {}).type === 'menu') activate(t.dataset.id); }
          else back();
        } else if (op === 'activate') press(tiles()[focus]);
        else if (op === 'point') {
          const n = tiles().length;
          setFocus(Math.min(n - 1, Math.max(0, Math.floor(arg * n))));
        }
        return this.navInfo();
      },
      navInfo() {
        const ts = tiles();
        const t = ts[focus];
        const a = t && !isHideTile(t) ? S.config.actions[t.dataset.id] : null;
        return { zone: 'grid', index: focus, count: ts.length, tiles: ts.length - (stack.length ? 0 : 1),
          label: isHideTile(t) ? HIDE_LABEL : a ? a.label : '', kind: isHideTile(t) ? 'hide' : a ? a.type : '' };
      },
      navTarget() { return tiles()[focus] || null; },

      gesture(ev, meta) {
        $('#orb-glyph').innerHTML = ICON(meta.icon);
        const orb = $('#orb');
        orb.classList.remove('flash'); void orb.offsetWidth; orb.classList.add('flash');
        setTimeout(() => orb.classList.remove('flash'), 1200);
      },

      actionStart(id) {
        const t = tileOf(id);
        if (t) { t.classList.add('is-running'); t.classList.remove('failed'); }
      },
      actionDone(id, ok, res) {
        const t = tileOf(id);
        if (!t) return;
        t.classList.remove('is-running');
        t.classList.toggle('failed', !ok);
        // S-A（3.6）：沒做成＝error、沒送出＝skipped（黃色）；原因在 toast 與紀錄
        if (ok) delete t.dataset.state;
        else t.dataset.state = res && res.skipped ? 'skipped' : 'error';
        t.classList.remove('fired'); void t.offsetWidth; t.classList.add('fired');
      },
    };
  };
})();
