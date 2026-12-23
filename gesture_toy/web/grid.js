// 舊的版面：上面一排狀態（手勢說明、狀態球、動態），下面一格一格的方塊。[app] layout = "grid"。
// 跟 app.js 的約定見 orbs.js 開頭。
'use strict';
(function () {
  window.GTLayouts = window.GTLayouts || {};

  window.GTLayouts.grid = function (core) {
    const { S, $, ICON } = core;
    let stack = [];   // 子選單路徑（menu 的 id）
    let focus = 0;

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
      if (!animate) wrap.querySelectorAll('.tile').forEach((t) => { t.style.animation = 'none'; });
      focus = Math.min(focus, Math.max(0, items.length - 1));
      setFocus(focus, false);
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

    // ---- 左邊：手勢說明
    function renderLegend() {
      const cfg = S.config;
      const list = $('#legend-list');
      list.textContent = '';
      const binding = {};
      (cfg.bindings || []).forEach((b) => { binding[b.gesture] = b; });
      const rows = [{ icon: 'hand', title: '張開手掌停 ' + cfg.gestures.arm_hold + ' 秒', sub: '武裝；之後 ' + cfg.gestures.arm_window + ' 秒內的滑動才算', gesture: null }];
      ['swipe_up', 'swipe_left', 'swipe_right', 'swipe_down'].forEach((g) => {
        if (!binding[g]) return;
        rows.push({ icon: core.GESTURE_META[g].icon, title: core.GESTURE_META[g].text, sub: binding[g].label, gesture: g });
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

    function onCamToggle() { core.toggleCamera(); }

    function onGear() { core.openSettings(); }

    return {
      mount() { $('#cam-toggle').addEventListener('click', onCamToggle); $('#grid-gear').addEventListener('click', onGear); },
      unmount() { $('#cam-toggle').removeEventListener('click', onCamToggle); $('#grid-gear').removeEventListener('click', onGear); },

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
          case 'ArrowRight': e.preventDefault(); setFocus((focus + 1) % n); break;
          case 'ArrowLeft': e.preventDefault(); setFocus((focus - 1 + n) % n); break;
          case 'ArrowDown': e.preventDefault(); setFocus(Math.min(n - 1, focus + cols)); break;
          case 'ArrowUp': e.preventDefault(); setFocus(Math.max(0, focus - cols)); break;
          case 'Enter':
          case ' ': {
            e.preventDefault();
            const t = tiles()[focus];
            if (t) activate(t.dataset.id);
            break;
          }
          case 'Escape':
            e.preventDefault();
            if (stack.length) { stack.pop(); focus = 0; renderTiles(true); setFocus(0); } else core.hide();
            break;
          case 'Backspace':
            if (stack.length) { e.preventDefault(); stack.pop(); focus = 0; renderTiles(true); setFocus(0); }
            break;
          default:
            if (/^[0-9]$/.test(e.key)) {
              const idx = e.key === '0' ? 9 : Number(e.key) - 1;
              const t = tiles()[idx];
              if (t) { setFocus(idx); activate(t.dataset.id); }
            }
        }
      },

      status(st) {
        const pill = $('#cam-pill');
        pill.dataset.state = st.vs;
        $('#cam-label').textContent = st.label;
        const sw = $('#cam-toggle');
        sw.setAttribute('aria-checked', st.on ? 'true' : 'false');
        sw.disabled = !st.supported;
        sw.title = sw.disabled ? ((S.state || {}).camera_unsupported_reason || '鏡頭套件未安裝') : '開／關鏡頭（C）';
        const orb = $('#orb');
        orb.dataset.state = st.vs;
        orb.classList.toggle('has-hand', st.hand);
        $('#orb-privacy').hidden = !st.privacy;
        $('#orb-state').textContent = st.label;
        $('#orb-sub').textContent = st.sub;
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
      actionDone(id, ok) {
        const t = tileOf(id);
        if (!t) return;
        t.classList.remove('is-running');
        t.classList.toggle('failed', !ok);
        t.classList.remove('fired'); void t.offsetWidth; t.classList.add('fired');
      },
    };
  };
})();
