// 操作與按鍵（P10）：設定裡「操作與按鍵」一頁、「現在可以做什麼」（小抄，按 ?）、打字搜尋（啟動器裡直接打字）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：make(core) 回傳 applyState、onEvent、onKey、settings；
// 小抄與搜尋框放在 core.layer()（#parts-layer）。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
//
// 資料只有一份：GET /api/controls/state（server 從設定檔算的表、小抄、衝突、全域快捷鍵註冊得怎樣；gesture_toy/controls.py）。
// 改東西＝一串設定的修改（ops），**存之前先問** POST /api/controls/check（只算不寫）：同一組鍵、同一個手勢要人按「換過去」，
// 其他撞到的說出來、人確定才存；存檔照舊是設定畫面的 h.save（/api/settings/apply：版本、備份、同一個驗證器）。
// 全域快捷鍵改了 server 馬上重新註冊；別的程式佔著那組鍵＝一句中文＋「重試」。啟動器裡的方向鍵、Enter、Esc 只列出來、不給改。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'controls',
  make(core) {
    const { el, api, toast, ICON, S } = core;
    const MODE_KEY = 'gesturetoy.controls.mode';
    const HAND_WORD = { left: '左手', right: '右手' };
    const CAT_LABEL = { static: '靜態手勢', motion: '動態手勢', fingers: '手指組合', two: '雙手', custom: '自訂' };
    // KeyboardEvent.code → 設定檔的按鍵名稱（platform/keys.py 的名字）
    const CODE_KEY = {
      Space: 'space', Enter: 'enter', Escape: 'esc', Tab: 'tab', Backspace: 'backspace', Delete: 'delete', Insert: 'insert',
      Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', ArrowLeft: 'left', ArrowRight: 'right',
      ArrowUp: 'up', ArrowDown: 'down', PrintScreen: 'printscreen', Pause: 'pause', ContextMenu: 'apps',
      MediaPlayPause: 'playpause', MediaTrackNext: 'nexttrack', MediaTrackPrevious: 'prevtrack', MediaStop: 'mediastop',
      AudioVolumeMute: 'mute', AudioVolumeUp: 'volumeup', AudioVolumeDown: 'volumedown', Comma: 'comma', Period: 'period',
      Slash: 'slash', Minus: 'minus', Equal: 'equal', Semicolon: 'semicolon', Quote: 'quote', BracketLeft: 'lbracket',
      BracketRight: 'rbracket', Backslash: 'backslash', Backquote: 'backtick',
    };
    const KEY_TEXT = { ctrl: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win', left: '←', right: '→', up: '↑', down: '↓',
      enter: 'Enter', esc: 'Esc', space: 'Space', tab: 'Tab', backspace: 'Backspace', delete: 'Del', pageup: 'PgUp',
      pagedown: 'PgDn', printscreen: 'PrtSc', playpause: 'Play/Pause', nexttrack: 'Next', prevtrack: 'Prev', mute: 'Mute',
      volumeup: 'Vol +', volumedown: 'Vol −', mediastop: 'Stop' };
    const MODS = ['ctrl', 'alt', 'shift', 'win'];
    // 設定的頁（搜尋得到）：view 是 settings.js 與各包登記的名字
    const PAGES = [
      ['controls', '操作與按鍵', '快捷鍵 熱鍵 按鍵 鍵盤 手勢 小抄 hotkey 衝突 左手 右手 敏感度'],
      ['gestures', '手勢', '綁定 錄 自訂 手指組合 參數 門檻'],
      ['shell', '浮動與收起', '收起 視窗 系統匣 碰邊 右邊'],
      ['data', '匯入／匯出、備份', '備份 還原 匯出 匯入 分享'],
      ['navigation', '用手操作工具列', '用手選 捏 食指模式 加速'],
      ['lab', '實驗室：空中滑鼠', '滑鼠 游標 點擊 拖曳 右鍵'],
      ['packs', '擴充組', '簡報 匯入 擴充'],
      ['perf', '效能', 'fps 速度 慢 報告'],
    ];

    let ctl = null;            // GET /api/controls/state
    let loading = null;        // 讀取中的 Promise
    let loadedAt = 0;          // 什麼時候讀的（再打開那一頁時太舊就重讀：註冊不了的鍵可能已經好了）
    let h = null;              // 設定畫面的小零件（settings(h)）
    let busy = false;          // 正在存（自己存的那一次 config 事件不用再重讀）
    let recording = null;      // 正在錄全域快捷鍵：{target, status}
    let sheet = null;          // 小抄開著：{root, back}
    let search = null;         // 搜尋框開著：{root, input, list, items, sel, back}
    let errorsShown = '';      // 開機時說過的「全域快捷鍵註冊不了」

    const mode = () => { try { return localStorage.getItem(MODE_KEY) === 'advanced' ? 'advanced' : 'simple'; } catch (e) { return 'simple'; } };
    const setMode = (m) => { try { localStorage.setItem(MODE_KEY, m); } catch (e) { /* 不能存就算了 */ } };
    const keyText = (k) => KEY_TEXT[k] || (k.length === 1 ? k.toUpperCase() : k.charAt(0).toUpperCase() + k.slice(1));
    const ordered = (keys) => MODS.filter((m) => keys.includes(m)).concat(keys.filter((k) => !MODS.includes(k)));
    const keysText = (keys) => ordered(keys).map(keyText).join('+');
    const icon = (name, cls) => { const s = el('span', cls || 'ctl-ico'); s.innerHTML = ICON(name); s.setAttribute('aria-hidden', 'true'); return s; };
    const blocking = () => ['has-modal', 'has-settings', 'has-practice', 'has-wizard'].some((c) => document.body.classList.contains(c));
    function typing(t) {
      return !!t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ''));
    }

    function load() {
      if (!loading) {
        loading = api('/api/controls/state').then((st) => { ctl = st; loadedAt = Date.now(); return st; })
          .finally(() => { loading = null; });
      }
      return loading;
    }

    // ================================================================ 存：先問 /check，撞到了說出來，人確定才存
    function conflictList(list) {
      const ul = el('ul', 'ctl-conflicts');
      list.forEach((c) => {
        const li = el('li', 'ctl-conflict is-' + c.level);
        li.append(icon(c.level === 'info' ? 'spark' : 'lock'), el('span', '', c.text));
        ul.append(li);
      });
      return ul;
    }
    function ask(title, list, yes, intro) {
      return new Promise((resolve) => {
        const nodes = [];
        if (intro) nodes.push(el('p', 'modal-text', intro));
        nodes.push(conflictList(list));
        core.modal({
          title, icon: 'lock', tone: 'warn', body: nodes, onClose: () => resolve(false),
          actions: [{ label: yes, primary: true, onClick: (m) => { m.close(true); resolve(true); } },
            { label: '取消', onClick: (m) => { m.close(true); resolve(false); } }],
        });
      });
    }
    async function commit(ops, okText) {
      if (!h || h.readonly()) { toast('err', (h && h.snap() && h.snap().reason) || '現在不能改設定'); return false; }
      let res;
      try { res = await api('/api/controls/check', { ops }); } catch (e) { toast('err', '檢查不了：' + e.message); return false; }
      const blocks = res.conflicts.filter((c) => c.level === 'block');
      const warns = res.conflicts.filter((c) => c.level === 'warn');
      if (!res.ok) {
        const swap = blocks.find((c) => c.swap);
        if (swap && await ask('這組鍵已經有人用了', [swap], '換過去')) return commit(swap.swap.concat(ops), okText);
        if (!swap) toast('err', '沒有存檔：' + res.problems.join('；'));
        return false;
      }
      if (blocks.length || warns.length) {
        const yes = blocks.length ? '換過去' : '還是要存';
        if (!await ask('存之前先看一下', blocks.concat(warns), yes, blocks.length ? '' : '可以存，但這些會撞到：')) return false;
      }
      busy = true;
      const page = h.current();
      if (page.view === 'controls') page.scroll = h.body.scrollTop;
      try {
        const ok = await h.save(ops, okText);
        if (ok) await refresh(true);
        return ok;
      } finally { busy = false; }
    }
    // 存完：重讀表、重畫這一頁（捲到原本的位置、焦點回到原本那一顆）；剛存的全域快捷鍵註冊不了就馬上說
    async function refresh(after) {
      const before = ctl;
      try { await load(); } catch (e) { toast('err', '讀不到操作與按鍵：' + e.message); return; }
      if (after && before) {
        const was = new Set((before.errors || []).map((e) => e.target + e.keys));
        (ctl.errors || []).filter((e) => !was.has(e.target + e.keys)).forEach((e) => toast('err', e.message, { closable: true }));
      }
      if (h && h.current().view === 'controls') {
        const v = h.current();
        v.scroll = h.body.scrollTop;
        h.render();
        refocus(v);
      }
    }
    function refocus(v) {
      if (!v.focus) return;
      const n = h.body.querySelector('[data-focus="' + CSS.escape(v.focus) + '"]');
      if (n) n.focus({ preventScroll: true });
    }

    // ================================================================ 小零件
    function button(label, cls, onClick, ico, aria) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (ico) b.append(icon(ico));
      if (label) b.append(document.createTextNode(label));
      if (aria) b.setAttribute('aria-label', aria);
      b.addEventListener('click', onClick);
      return b;
    }
    function sw(on, label, onChange, disabled) {
      const b = el('button', 'ctl-switch');
      b.type = 'button';
      b.setAttribute('role', 'switch');
      b.setAttribute('aria-checked', String(!!on));
      b.setAttribute('aria-label', label);
      b.append(el('span', 'ctl-switch-knob'));
      if (disabled) { b.disabled = true; b.title = disabled; } else b.addEventListener('click', () => onChange(!on));
      return b;
    }
    function seg(options, value, onChange, name) {
      return h.segmented(options, value, onChange, name);
    }

    // ================================================================ 「操作與按鍵」那一頁
    function viewControls(v) {
      h.setTitle('操作與按鍵');
      const body = h.body;
      if (!ctl) {
        body.append(el('p', 'set-help', '讀取中…'));
        load().then(() => { if (h.current() === v) { h.render(); } }).catch((e) => toast('err', '讀不到操作與按鍵：' + e.message));
        return;
      }
      if (Date.now() - loadedAt > 5000 && !loading) refresh(false);  // 先畫舊的，讀回來再畫一次
      const root = el('div', 'ctl-page');
      root.dataset.mode = mode();
      body.append(root);
      if (h.readonly()) root.append(h.note(h.snap().reason || '現在不能改設定', 'warn'));

      const bar = el('div', 'ctl-bar');
      const filter = el('input', 'set-input ctl-filter');
      filter.type = 'search';
      filter.placeholder = '找一個操作或鍵…';
      filter.setAttribute('aria-label', '找一個操作或鍵');
      filter.value = v.filter || '';
      filter.addEventListener('input', () => { v.filter = filter.value; applyFilter(root, filter.value); });
      const modes = seg([['simple', '簡單'], ['advanced', '進階']], mode(), (m) => { setMode(m); root.dataset.mode = m; }, '顯示多少');
      modes.classList.add('ctl-modes');
      bar.append(filter, modes);
      root.append(bar);
      const tools = el('div', 'ctl-tools');
      tools.append(button('現在可以做什麼（小抄）', 'btn-small', () => openSheet(), 'book'),
        button('打字搜尋', 'btn-small btn-ghost', () => openSearch(''), 'search'));
      core.parts.call('controlsTools', tools); // v0.4.0：「＋ 把一個快捷鍵變成手勢」（P8 精靈）
      root.append(tools);

      if ((ctl.errors || []).length) {
        const box = el('div', 'set-note tone-warn ctl-errbox');
        box.setAttribute('role', 'alert');
        box.innerHTML = ICON('lock');
        const t = el('span');
        t.append(el('b', '', '全域快捷鍵註冊不了'));
        ctl.errors.forEach((e) => t.append(el('small', 'ctl-errline', e.message)));
        box.append(t, button('重試', 'btn-small', () => retry(), 'refresh'));
        root.append(box);
      }
      if (v.undo) {
        const u = el('div', 'set-note ctl-undo');
        u.innerHTML = ICON('spark');
        u.append(el('span', '', v.undo.text), button('復原', 'btn-small', () => {
          const ops = v.undo.ops;
          v.undo = null;
          commit(ops, '復原了');
        }, 'refresh'));
        root.append(u);
      }

      root.append(h.section('基本操作', el('span', 'set-count', '⌨ 鍵　🖱 滑鼠　✋ 手')));
      ctl.ops.forEach((op) => root.append(card(v, op, 'op')));

      const mineHead = h.section('我的捷徑', el('span', 'set-count', ctl.mine.length + ' 個'));
      root.append(mineHead);
      root.append(addPicker(v));
      if (v.adding) {
        const a = ctl.actions.find((x) => x.id === v.adding);
        const already = ctl.mine.some((x) => x.id === v.adding) || ctl.ops.some((o) => o.add === v.adding);
        if (a && !already) root.append(card(v, { id: a.id, label: a.label, sub: '還沒有手勢或快捷鍵', triggers: [], add: a.id, mine: true }, 'mine'));
      }
      ctl.mine.forEach((e) => root.append(card(v, Object.assign({ mine: true }, e), 'mine')));
      if (!ctl.mine.length) root.append(el('p', 'set-help', '還沒有：給一個動作加手勢（比了就做）或全域快捷鍵（在任何程式裡按都有用）。'));

      if (ctl.unused.length) {
        const d = el('details', 'ctl-unused');
        d.open = !!v.unusedOpen;
        d.addEventListener('toggle', () => { v.unusedOpen = d.open; });
        const s = el('summary', 'set-section');
        s.append(document.createTextNode('沒在用的'), el('span', 'set-count', ctl.unused.length + ' 個（還沒有手勢或快捷鍵）'));
        d.append(s);
        ctl.unused.forEach((e) => d.append(card(v, Object.assign({ mine: true }, e), 'unused')));
        root.append(d);
      }
      root.append(el('p', 'ctl-foot', '虛線的是固定的鍵（所有清單都一樣，只列出來、不給改）。改了馬上生效；存之前會先說撞到什麼。'
        + '全域快捷鍵在任何程式裡都有用，設定都寫在 [hotkeys]。'));
      if (v.filter) applyFilter(root, v.filter);
    }

    function applyFilter(root, q) {
      const words = String(q || '').trim().toLowerCase();
      let shown = 0;
      root.querySelectorAll('.ctl-card').forEach((c) => {
        const hit = !words || c.textContent.toLowerCase().includes(words) || (c.dataset.find || '').includes(words);
        c.hidden = !hit;
        if (hit) shown++;
      });
      const d = root.querySelector('.ctl-unused');
      if (d && words) d.open = true;
      let none = root.querySelector('.ctl-none');
      if (!shown && words) {
        if (!none) { none = el('p', 'set-help ctl-none', ''); root.querySelector('.ctl-bar').after(none); }
        none.textContent = '沒有符合「' + q.trim() + '」的操作';
      } else if (none) none.remove();
    }

    // 「我的捷徑」最上面：挑一個動作來加手勢或快捷鍵
    function addPicker(v) {
      const wrap = el('div', 'ctl-add');
      const s = el('select', 'set-input');
      s.setAttribute('aria-label', '給一個動作加手勢或快捷鍵');
      const o0 = el('option', '', '＋ 給一個動作加手勢或快捷鍵…');
      o0.value = '';
      s.append(o0);
      const inMine = new Set(ctl.mine.map((x) => x.id));
      ctl.actions.filter((a) => a.type !== 'ui').forEach((a) => {
        const o = el('option', '', a.label + (inMine.has(a.id) ? '（已經有了）' : ''));
        o.value = a.id;
        s.append(o);
      });
      s.disabled = h.readonly();
      s.addEventListener('change', () => {
        if (!s.value) return;
        v.adding = s.value;
        v.open = 'mine|' + s.value + '|add';
        v.focus = v.open;
        v.scroll = h.body.scrollTop;
        h.render();
        refocus(v);
        const c = h.body.querySelector('[data-card="mine|' + CSS.escape(s.value) + '"]');
        if (c) c.scrollIntoView({ block: 'nearest', behavior: core.reduceMotion.matches ? 'auto' : 'smooth' });
      });
      wrap.append(s);
      return wrap;
    }

    function chipKey(t) {
      if (t.kind === 'gesture') return 'g:' + t.key;
      if (t.kind === 'hotkey') return 'h:' + t.target;
      if (t.toggle) return 't:' + t.toggle.section + '.' + t.toggle.key;
      return '';
    }
    function worst(list) {
      if ((list || []).some((c) => c.level === 'block' || c.level === 'warn')) return 'warn';
      return (list || []).length ? 'info' : '';
    }

    function card(v, entry, group) {
      const id = group + '|' + entry.id;
      const c = el('section', 'ctl-card' + (entry.locked ? ' is-locked' : ''));
      c.dataset.card = id;
      c.dataset.find = (entry.id + ' ' + (entry.sub || '')).toLowerCase();
      const head = el('div', 'ctl-op');
      const titleId = 'ctl-t-' + id.replace(/[^\w-]/g, '_');
      const title = el('b', '', entry.label);
      title.id = titleId;
      c.setAttribute('aria-labelledby', titleId);
      const sub = el('small', '', entry.sub || '');
      const names = el('span', 'ctl-names');
      names.append(title, sub);
      const adv = el('code', 'ctl-adv', entry.id);
      head.append(names, adv);
      if (entry.switch) {
        const s = entry.switch;
        head.append(sw(s.on, entry.label + '：' + (s.on ? '開' : '關'), (on) => commit(
          [{ op: 'set_section', section: s.section, values: { [s.key]: on } }], entry.label + (on ? '：打開了' : '：關掉了')),
        h.readonly() ? '現在不能改設定' : ''));
      } else if (entry.locked) {
        head.append(sw(true, entry.label + '：關不掉（安全）', null, '關不掉（安全）'));
      }
      c.append(head);

      const chips = el('div', 'ctl-chips');
      const detailId = 'ctl-d-' + id.replace(/[^\w-]/g, '_');
      const detail = el('div', 'ctl-detail');
      detail.id = detailId;
      detail.hidden = true;
      const notes = el('div', 'ctl-notes');
      entry.triggers.forEach((t) => chips.append(chip(v, entry, id, t, detail)));
      if (entry.add) {
        const add = el('button', 'ctl-chip is-add');
        add.type = 'button';
        add.dataset.focus = id + '|add';
        add.setAttribute('aria-expanded', 'false');
        add.setAttribute('aria-controls', detailId);
        add.append(document.createTextNode('＋ 手勢'));
        add.setAttribute('aria-label', '給「' + entry.label + '」加一個手勢');
        add.disabled = h.readonly();
        add.addEventListener('click', () => toggleDetail(v, id + '|add', add, detail, () => picker(v, entry, null, detail)));
        chips.append(add);
        if (entry.mine && !entry.triggers.some((t) => t.kind === 'hotkey')) {
          const hk = el('button', 'ctl-chip is-add is-key');
          hk.type = 'button';
          hk.dataset.focus = id + '|hk';
          hk.setAttribute('aria-expanded', 'false');
          hk.setAttribute('aria-controls', detailId);
          hk.append(document.createTextNode('＋ 全域快捷鍵'));
          hk.setAttribute('aria-label', '給「' + entry.label + '」設一個全域快捷鍵');
          hk.disabled = h.readonly();
          hk.addEventListener('click', () => toggleDetail(v, id + '|hk', hk, detail,
            () => hotkeyDetail(v, { kind: 'hotkey', target: entry.id, keys: [], shown: '', legacy: false, conflicts: [] }, detail)));
          chips.append(hk);
        }
      }
      c.append(chips);
      if (entry.hand) {
        const row = el('div', 'ctl-handrow');
        row.append(el('span', 'ctl-label', '哪隻手'));
        row.append(seg([['any', '哪隻都可以'], ['left', '左手'], ['right', '右手']], entry.hand.value, (k) => commit(
          [{ op: 'set_section', section: entry.hand.section, values: { [entry.hand.key]: k } }],
          entry.label + '：' + ({ any: '哪隻手都可以', left: '只用左手', right: '只用右手' })[k]), entry.label + '：哪隻手'));
        c.append(row);
      }
      // 撞到的（警告以上）一直看得到；提示放在點開的那一格裡
      entry.triggers.forEach((t) => (t.conflicts || []).filter((x) => x.level !== 'info').forEach((x) => {
        const n = el('p', 'ctl-note is-warn');
        n.append(el('b', '', triggerName(t) + '：'), document.createTextNode(x.text));
        notes.append(n);
      }));
      entry.triggers.filter((t) => t.error).forEach((t) => notes.append(el('p', 'ctl-note is-err', t.error)));
      if (notes.childNodes.length) c.append(notes);
      c.append(detail);
      if (entry.page) {
        const more = button('詳細設定', 'btn-small btn-ghost ctl-more', () => h.go({ view: entry.page }), 'chevron');
        c.append(more);
      }
      // 這一格本來是點開的（重畫之前）：再打開
      const key = v.open || '';
      if (key.startsWith(id + '|')) {
        const target = c.querySelector('[data-focus="' + CSS.escape(key) + '"]');
        if (target) setTimeout(() => target.click(), 0);
      }
      return c;
    }

    function triggerName(t) {
      if (t.kind === 'gesture') return t.glyph + ' ' + (t.clutch ? '準備後' : '') + t.name;
      if (t.kind === 'hotkey') return '⌨ ' + (t.shown || '全域快捷鍵');
      return t.text || '';
    }

    function chip(v, entry, id, t, detail) {
      const k = chipKey(t);
      if (t.kind === 'key' || t.fixed) {
        const s = el('span', 'ctl-chip is-fixed' + (t.kind === 'key' ? ' is-key' : ''));
        s.append(document.createTextNode((t.kind === 'key' ? '⌨ ' : t.kind === 'mouse' ? '🖱 ' : '') + t.text));
        if (t.what) s.append(el('small', '', t.what));
        s.title = t.kind === 'key' ? '固定的鍵：所有清單都一樣，只列出來、不給改' : '固定的';
        return s;
      }
      if (t.toggle) {
        const tg = t.toggle;
        const b = el('button', 'ctl-chip is-toggle' + (tg.on ? '' : ' is-off'));
        b.type = 'button';
        b.dataset.focus = id + '|' + k;
        b.setAttribute('role', 'switch');
        b.setAttribute('aria-checked', String(!!tg.on));
        b.append(document.createTextNode((t.kind === 'mouse' ? '🖱 ' : '') + t.text));
        if (t.what) b.append(el('small', '', t.what));
        b.setAttribute('aria-label', t.text + (t.what ? '＝' + t.what : '') + '：' + (tg.on ? '開' : '關'));
        if (t.note) b.title = t.note;
        b.disabled = h.readonly();
        b.addEventListener('click', () => {
          v.focus = b.dataset.focus;
          commit([{ op: 'set_section', section: tg.section, values: { [tg.key]: tg.on ? tg.off_value : tg.on_value } }],
            t.text + (tg.on ? '：關掉了' : '：打開了'));
        });
        return b;
      }
      const b = el('button', 'ctl-chip' + (t.kind === 'hotkey' ? ' is-key' : ' is-hand'));
      b.type = 'button';
      b.dataset.focus = id + '|' + k;
      b.setAttribute('aria-expanded', 'false');
      b.setAttribute('aria-controls', detail.id);
      const bad = worst(t.conflicts) === 'warn' || !!t.error;
      if (bad) b.classList.add('has-warn');
      if (t.kind === 'hotkey') {
        if (t.inactive) b.classList.add('is-off');
        b.append(document.createTextNode((bad ? '⚠ ' : '') + '⌨ ' + (t.shown || '設一個快捷鍵')));
        if (!t.shown) b.classList.add('is-add');
        b.setAttribute('aria-label', '全域快捷鍵：' + (t.shown || '還沒設') + (t.error ? '（註冊不了）' : '') + '。按一下改');
        b.addEventListener('click', () => toggleDetail(v, b.dataset.focus, b, detail, () => hotkeyDetail(v, t, detail)));
      } else {
        const hand = t.two_hands ? '' : ' · ' + (HAND_WORD[t.hand] || '兩手');
        b.append(document.createTextNode((bad ? '⚠ ' : '') + t.glyph + ' ' + (t.clutch ? '準備後' : '') + t.name + hand));
        if (t.what) b.append(el('small', '', t.what));
        if (t.missing) { b.classList.add('is-off'); b.title = '找不到這個手勢（自己錄的被刪掉了？）'; }
        b.setAttribute('aria-label', '手勢：' + (t.clutch ? '準備後' : '') + t.name + hand.replace(' · ', '，') + (t.what ? '，' + t.what : '')
          + '。按一下調整');
        b.disabled = h.readonly();
        b.addEventListener('click', () => toggleDetail(v, b.dataset.focus, b, detail, () => gestureDetail(v, entry, t, detail)));
      }
      return b;
    }

    function toggleDetail(v, key, btn, detail, fill) {
      const open = !detail.hidden && detail.dataset.key === key;
      detail.closest('.ctl-card').querySelectorAll('[aria-expanded]').forEach((x) => x.setAttribute('aria-expanded', 'false'));
      h.body.querySelectorAll('.ctl-card.is-open').forEach((x) => x.classList.remove('is-open'));
      if (open) { detail.hidden = true; v.open = ''; stopRecording(); return; }
      h.body.querySelectorAll('.ctl-detail').forEach((d) => { if (d !== detail) d.hidden = true; });
      stopRecording();
      v.open = key;
      v.focus = key;
      detail.dataset.key = key;
      detail.textContent = '';
      detail.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      detail.closest('.ctl-card').classList.add('is-open');
      fill();
    }
    function closeDetail(v, detail) {
      detail.hidden = true;
      v.open = '';
      stopRecording();
      const c = detail.closest('.ctl-card');
      c.classList.remove('is-open');
      c.querySelectorAll('[aria-expanded]').forEach((x) => x.setAttribute('aria-expanded', 'false'));
    }

    // ---------------------------------------------------------------- 一個手勢：哪隻手、多靈敏、換一個、拿掉
    function gestureDetail(v, entry, t, detail) {
      const row = (label, node) => { const r = el('div', 'ctl-row'); r.append(el('span', 'ctl-label', label), node); return r; };
      if (!t.two_hands) {
        detail.append(row('哪隻手', seg([['', '兩手'], ['left', '左手'], ['right', '右手']], t.hand || '', (hand) => {
          const next = (hand ? hand + '.' : '') + t.gesture;
          if (next === t.key) return;
          v.open = entry.id ? v.open.split('|').slice(0, 2).join('|') + '|g:' + next : '';
          v.focus = v.open;
          commit([{ op: 'set_bindings', bindings: { [t.key]: null, [next]: t.action } }],
            t.name + '：' + (HAND_WORD[hand] ? '只認' + HAND_WORD[hand] : '兩手都可以'));
        }, t.name + '：哪隻手')));
      } else {
        detail.append(row('哪隻手', el('span', 'set-help', '要兩隻手一起比')));
      }
      const se = t.sense;
      if (se) {
        const r = row('多靈敏', seg([['sharp', se.labels.sharp], ['normal', se.labels.normal], ['dull', se.labels.dull]],
          se.level, (lv) => commit([senseOp(t, lv)], t.name + '：' + se.labels[lv]), t.name + '：多靈敏'));
        detail.append(r);
        const note = se.global ? '四個滑動一起調（整體的靈敏度；手指組合滑動的距離也跟著它）'
          : se.level === 'custom' ? '現在是自己寫的數字（' + se.param + ' = ' + core.num(se.current) + '）：選一段就換成那一段'
            : '靈＝容易觸發、鈍＝要比得更久或更遠（比較不會誤觸）';
        detail.append(el('small', 'set-help ctl-indent', note));
        const advText = se.global ? '[gestures] sensitivity' : '[gestures.params]."' + t.gesture + '" = { ' + se.param + ' = '
          + core.num(se.values[se.level === 'custom' ? 'normal' : se.level]) + ' }';
        detail.append(el('code', 'ctl-adv ctl-indent', advText));
      }
      detail.append(el('code', 'ctl-adv', '[gestures.bindings] "' + t.key + '" = "' + t.action + '"'));
      const hints = (t.conflicts || []).filter((x) => x.level === 'info');  // 警告已經列在卡片下面了：這裡只補提示
      if (hints.length) detail.append(conflictList(hints));
      const acts = el('div', 'ctl-acts');
      acts.append(
        button('換一個手勢', 'btn-small', () => { detail.textContent = ''; picker(v, entry, t, detail); }, 'hand'),
        button('拿掉', 'btn-small btn-ghost', () => {
          v.undo = { text: '拿掉了「' + t.name + '」→「' + (t.what || entry.label) + '」', ops: [{ op: 'set_bindings', bindings: { [t.key]: t.action } }] };
          v.open = '';
          commit([{ op: 'set_bindings', bindings: { [t.key]: null } }], '拿掉了');
        }, 'trash'),
        button('關起來', 'btn-small btn-ghost', () => closeDetail(v, detail)),
      );
      detail.append(acts);
    }
    function senseOp(t, level) {
      const se = t.sense;
      if (se.global) return { op: 'set_section', section: 'gestures', values: { sensitivity: se.values[level] } };
      return { op: 'set_gesture_params', gesture: t.gesture, values: { [se.param]: level === 'normal' ? null : se.values[level] } };
    }

    // ---------------------------------------------------------------- 挑一個手勢（加、換）
    function picker(v, entry, replacing, detail) {
      const action = replacing ? replacing.action : entry.add;
      let hand = replacing ? (replacing.hand || '') : '';
      const head = el('div', 'ctl-pick-head');
      head.append(el('b', '', replacing ? '換成哪一個手勢' : '加一個手勢'), el('small', '', '給「' + (replacing && replacing.what ? replacing.what : entry.label) + '」'));
      detail.append(head);
      const handRow = el('div', 'ctl-row');
      handRow.append(el('span', 'ctl-label', '哪隻手'), seg([['', '兩手'], ['left', '左手'], ['right', '右手']], hand, (x) => { hand = x; },
        '新的手勢：哪隻手'));
      detail.append(handRow);
      const byId = {};
      ctl.gestures.forEach((g) => { byId[g.id] = g; });
      const pickBtn = (g) => {
        const b = el('button', 'ctl-pick' + (g.used ? ' is-used' : '') + (g.risk === 'high' ? ' is-risky' : ''));
        b.type = 'button';
        b.append(el('em', '', g.glyph || '🖐️'), el('span', '', (g.clutch ? '準備後' : '') + g.name));
        if (g.used) b.append(el('small', '', '用在「' + g.used + '」'));
        b.setAttribute('aria-label', (g.clutch ? '準備後' : '') + g.name + (g.used ? '（現在用在「' + g.used + '」）' : '')
          + (g.risk === 'high' ? '，誤觸風險高' : ''));
        b.addEventListener('click', () => {
          const key = (g.two_hands || !hand ? '' : hand + '.') + g.id;
          const ops = [];
          if (replacing && replacing.key !== key) ops.push({ op: 'set_bindings', bindings: { [replacing.key]: null } });
          ops.push({ op: 'set_bindings', bindings: { [key]: action } });
          v.open = '';
          v.adding = null;
          v.focus = v.open;
          commit(ops, '「' + g.name + '」→「' + (replacing && replacing.what ? replacing.what : entry.label) + '」');
        });
        return b;
      };
      const rec = ctl.recommended.map((id) => byId[id]).filter(Boolean);
      rec.sort((a, b) => (!!a.used) - (!!b.used));
      detail.append(el('small', 'set-help', '建議：好比、不容易誤觸（還沒用掉的在前面）'));
      const grid = el('div', 'ctl-pick-grid');
      rec.forEach((g) => grid.append(pickBtn(g)));
      detail.append(grid);
      const all = el('details', 'ctl-pick-all');
      all.append(el('summary', '', '看全部 ' + ctl.gestures.length + ' 個'));
      Object.keys(CAT_LABEL).forEach((cat) => {
        const list = ctl.gestures.filter((g) => (g.category || 'static') === cat);
        if (!list.length) return;
        all.append(el('b', 'ctl-pick-cat', CAT_LABEL[cat]));
        const gr = el('div', 'ctl-pick-grid');
        list.forEach((g) => gr.append(pickBtn(g)));
        all.append(gr);
      });
      detail.append(all);
      const acts = el('div', 'ctl-acts');
      acts.append(button('取消', 'btn-small btn-ghost', () => closeDetail(v, detail)));
      detail.append(acts);
      const first = grid.querySelector('button');
      if (first) setTimeout(() => first.focus({ preventScroll: true }), 30);
    }

    // ---------------------------------------------------------------- 一格全域快捷鍵：錄、打字、清掉、回到預設、重試
    function hotkeyDetail(v, t, detail) {
      const now = el('div', 'ctl-rec');
      now.setAttribute('aria-live', 'polite');
      const showNow = () => {
        now.textContent = '';
        if (t.shown) now.append(...keycaps(t.keys));
        else now.append(el('span', 'set-help', '還沒有全域快捷鍵'));
      };
      showNow();
      detail.append(now);
      if (t.inactive) detail.append(el('p', 'ctl-note', t.inactive));
      const hints = (t.conflicts || []).filter((x) => x.level === 'info');  // 警告、註冊不了已經列在卡片下面了
      if (hints.length) detail.append(conflictList(hints));
      const save = (keys, msg) => commit([{ op: 'controls_set_hotkey', target: t.target, keys }], msg);
      const recBtn = button('錄新的組合鍵', 'btn-small btn-primary', () => {
        if (recording) { stopRecording(); return; }
        recording = {
          target: t.target, status: now, button: recBtn,
          done(keys) { stopRecording(); save(keys, '全域快捷鍵：' + keysText(keys)); },
        };
        recBtn.textContent = '';
        recBtn.append(icon('x'), document.createTextNode('不錄了'));
        now.textContent = '';
        now.append(el('span', 'ctl-rec-live', '按下新的組合鍵…（要有 Ctrl、Alt 或 Win；Esc 取消）'));
        detail.closest('.ctl-card').classList.add('is-recording');
      }, 'keyboard');
      recBtn.classList.add('ctl-rec-btn');
      const typed = el('input', 'set-input ctl-typed');
      typed.placeholder = '或打字：ctrl+alt+k';
      typed.setAttribute('aria-label', '用打的設全域快捷鍵（Win 組合鍵錄不到時），例如 ctrl+alt+k');
      typed.spellcheck = false;
      typed.autocomplete = 'off';
      const typedGo = () => {
        const keys = typed.value.split('+').map((x) => x.trim().toLowerCase()).filter(Boolean)
          .map((x) => ({ control: 'ctrl', windows: 'win', meta: 'win', escape: 'esc', del: 'delete' }[x] || x));
        if (keys.length) save(keys, '全域快捷鍵：' + keysText(keys));
      };
      typed.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); typedGo(); } });
      const row = el('div', 'ctl-acts');
      row.append(recBtn);
      if (t.shown) row.append(button('不要快捷鍵', 'btn-small btn-ghost', () => save([], '不用全域快捷鍵了'), 'x'));
      if (t.legacy && t.source !== '預設') row.append(button('回到預設', 'btn-small btn-ghost', () => save(null, '回到預設了'), 'refresh'));
      if (t.error) row.append(button('重試', 'btn-small', () => retry(), 'refresh'));
      row.append(button('關起來', 'btn-small btn-ghost', () => closeDetail(v, detail)));
      detail.append(row);
      const tr = el('div', 'ctl-typedrow');
      tr.append(typed, button('存', 'btn-small', typedGo));
      detail.append(tr);
      const src = t.source === '[hotkeys]' ? '[hotkeys] "' + t.target + '"'
        : t.source === '預設' ? '預設（還沒寫進設定檔）' : t.source + '（舊的寫法；存的時候會搬到 [hotkeys]）';
      detail.append(el('code', 'ctl-adv', '設定檔：' + src));
      detail.append(el('small', 'set-help', '全域快捷鍵在任何程式裡都有用；Windows 一組鍵只給一個程式，被別的程式先拿走就註冊不了。'));
    }
    function keycaps(keys) {
      return ordered(keys).map((k, i) => {
        const f = document.createDocumentFragment();
        if (i) f.append('+');
        f.append(el('kbd', '', keyText(k)));
        return f;
      });
    }
    function stopRecording() {
      if (!recording) return;
      const r = recording;
      recording = null;
      if (r.button && r.button.isConnected) {
        r.button.textContent = '';
        r.button.append(icon('keyboard'), document.createTextNode('錄新的組合鍵'));
      }
      if (r.status && r.status.isConnected) { r.status.textContent = ''; r.status.append(el('span', 'set-help', '沒有改')); }
      document.querySelectorAll('.ctl-card.is-recording').forEach((c) => c.classList.remove('is-recording'));
    }
    function onRecordKey(e) {
      e.preventDefault();
      e.stopPropagation();
      const bare = !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey;
      if ((e.key === 'Escape' || e.key === 'Tab') && bare) { stopRecording(); return; }
      if (['Control', 'Alt', 'Shift', 'Meta', 'OS', 'AltGraph'].includes(e.key)) {
        const held = [e.ctrlKey && 'ctrl', e.altKey && 'alt', e.shiftKey && 'shift', e.metaKey && 'win'].filter(Boolean);
        recording.status.textContent = '';
        recording.status.append(el('span', 'ctl-rec-live', held.map(keyText).join('+') + '+…'));
        return;
      }
      const c = e.code || '';
      let k = CODE_KEY[c] || '';
      if (/^Key[A-Z]$/.test(c)) k = c.slice(3).toLowerCase();
      else if (/^Digit[0-9]$/.test(c)) k = c.slice(5);
      else if (/^Numpad[0-9]$/.test(c)) k = c.slice(6);
      else if (/^F([1-9]|1[0-9]|2[0-4])$/.test(c)) k = c.toLowerCase();
      if (!k) { recording.status.textContent = '這個鍵錄不到：換一個，或在下面用打的'; return; }
      const keys = [e.ctrlKey && 'ctrl', e.altKey && 'alt', e.shiftKey && 'shift', e.metaKey && 'win'].filter(Boolean).concat([k]);
      recording.done(keys);
    }
    function retry() {
      api('/api/controls/retry', {}).then((r) => {
        if (!r.errors.length) toast('ok', '全域快捷鍵都註冊好了');
        else toast('err', r.errors.map((e) => e.message).join('；'), { closable: true });
        return refresh(false);
      }).catch((e) => toast('err', '重試不了：' + e.message));
    }

    // ================================================================ 小抄（「現在可以做什麼」；按 ?）
    function openSheet() {
      if (sheet) return;
      const back = document.activeElement;
      const wrap = el('div', 'ctl-sheet-wrap');
      const box = el('section', 'ctl-sheet');
      box.setAttribute('role', 'dialog');
      box.setAttribute('aria-modal', 'true');
      box.setAttribute('aria-labelledby', 'ctl-sheet-title');
      const head = el('header', 'ctl-sheet-head');
      const title = el('h2', '', '現在可以做什麼');
      title.id = 'ctl-sheet-title';
      const x = button('', 'btn-small btn-ghost ctl-x', () => closeSheet(), 'x', '關掉小抄');
      head.append(title, x);
      const content = el('div', 'ctl-sheet-body');
      content.append(el('p', 'set-help', '讀取中…'));
      const foot = el('footer', 'ctl-sheet-foot');
      foot.append(
        button('練習場', 'btn-small', () => { closeSheet(); core.openPanel('practice'); }, 'target'),
        button('改這些', 'btn-small btn-primary', () => { closeSheet(); core.openSettings({ view: 'controls' }); }, 'pencil'),
      );
      core.parts.call('sheetFoot', foot, closeSheet); // v0.4.0：「新增捷徑」（P8 精靈）
      box.append(head, content, foot);
      wrap.append(box);
      wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) closeSheet(); });
      core.layer().append(wrap);
      document.body.classList.add('has-ctl-sheet');
      sheet = { root: wrap, back };
      x.focus({ preventScroll: true });
      load().then((st) => { if (sheet && sheet.root === wrap) fillSheet(content, st.cheatsheet); })
        .catch((e) => { content.textContent = ''; content.append(el('p', 'set-help', '讀不到：' + e.message)); });
    }
    function fillSheet(content, cs) {
      content.textContent = '';
      cs.sections.forEach((s) => {
        const sec = el('section', 'ctl-sheet-sec');
        sec.dataset.section = s.id;
        sec.append(el('h3', '', s.title));
        if (s.camera_off) {
          const r = el('div', 'ctl-sheet-row');
          r.append(el('span', 'ctl-sheet-how', s.camera_off), button('開鏡頭', 'btn-small', () => { core.toggleCamera(); closeSheet(); }, 'camera'));
          sec.append(r);
        }
        const dl = el('dl', 'ctl-sheet-list');
        s.rows.forEach((row) => {
          const dt = el('dt', 'ctl-sheet-how');
          if (row.keys) {
            row.keys.forEach((chord, i) => {  // 一組＝同時按（+）；好幾組＝任一個（空一格）
              if (i) dt.append(' ');
              chord.forEach((k, j) => { if (j) dt.append('+'); dt.append(el('kbd', '', k)); });
            });
            if (row.how) dt.append(document.createTextNode(' ' + row.how));
          } else dt.textContent = row.how;
          const dd = el('dd', '', row.what);
          if (row.note) { dd.append(el('small', 'ctl-sheet-err', row.note)); dt.classList.add('is-err'); }
          dl.append(dt, dd);
        });
        if (s.rows.length) sec.append(dl);
        content.append(sec);
      });
    }
    function closeSheet() {
      if (!sheet) return;
      const { root, back } = sheet;
      sheet = null;
      root.remove();
      document.body.classList.remove('has-ctl-sheet');
      if (back && back.isConnected && back.focus) back.focus({ preventScroll: true });
    }
    function trapTab(e, box) {
      const f = [...box.querySelectorAll('button, input, select, summary, [tabindex]:not([tabindex="-1"])')]
        .filter((n) => !n.disabled && n.offsetParent !== null);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i === f.length - 1 || i === -1)) { e.preventDefault(); f[0].focus(); }
    }

    // ================================================================ 打字搜尋（6.3 E：啟動器有鍵盤焦點時直接打字）
    function searchIndex() {
      const cfg = S.config || {};
      const acts = cfg.actions || {};
      const parents = {};
      Object.values(acts).forEach((a) => { if (a.type === 'menu') (a.items || []).forEach((i) => { (parents[i] = parents[i] || []).push(a.label); }); });
      const out = [];
      Object.values(acts).forEach((a) => {
        if (a.id === 'ui.show') return;
        const where = (cfg.launcher || []).includes(a.id) ? '首頁' : parents[a.id] ? '在「' + parents[a.id][0] + '」裡' : '';
        const type = (core.TYPE_LABEL || {})[a.type] || a.type;
        const label = a.id === 'ui.lock' ? '暫停全部手勢' : a.id === 'ui.toggle' || a.id === 'ui.hide' ? '收起啟動器' : a.label;
        const words = [a.label, a.hint, a.category, type, (a.keycaps || []).join('+'), (a.keywords || []).join(' '),
          a.type === 'url' || a.type === 'open' ? a.detail : '', a.id === 'ui.lock' ? '暫停手勢 鎖 lock' : ''].join(' ');
        out.push({ kind: a.type === 'menu' ? 'menu' : 'action', id: a.id, label, sub: [where, type].filter(Boolean).join(' · '),
          icon: a.icon || (a.type === 'menu' ? 'stack' : 'bolt'), color: a.color, words });
      });
      PAGES.forEach(([view, label, words]) => out.push({ kind: 'page', id: view, label, sub: '設定', icon: 'gear', words }));
      out.push({ kind: 'sheet', id: 'sheet', label: '現在可以做什麼（小抄）', sub: '說明 · ?', icon: 'book', words: '說明 幫助 怎麼用 快捷鍵 手勢 help' });
      out.push({ kind: 'camera', id: 'camera', label: '開／關鏡頭', sub: 'C', icon: 'camera', words: '鏡頭 攝影機 camera' });
      out.push({ kind: 'page', id: 'home', label: '設定', sub: '設定 · ,', icon: 'gear', words: 'settings 選項' });
      return out;
    }
    function score(item, q) {
      const label = item.label.toLowerCase();
      if (label === q) return 100;
      if (label.startsWith(q)) return 80;
      if (label.includes(q)) return 60;
      if ((item.words || '').toLowerCase().includes(q)) return 30;
      let i = 0;
      for (const ch of label) { if (ch === q[i]) i++; if (i === q.length) return 10; }
      return 0;
    }
    function openSearch(seed) {
      if (search) { search.input.focus(); return; }
      const back = document.activeElement;
      const wrap = el('div', 'ctl-search');
      wrap.setAttribute('role', 'dialog');
      wrap.setAttribute('aria-label', '搜尋全部的工具與設定');
      const boxRow = el('div', 'ctl-search-box');
      const input = el('input', 'ctl-search-input');
      input.type = 'text';
      input.id = 'ctl-search-input';
      input.placeholder = '找工具、設定…';
      input.autocomplete = 'off';
      input.spellcheck = false;
      input.setAttribute('role', 'combobox');
      input.setAttribute('aria-expanded', 'true');
      input.setAttribute('aria-controls', 'ctl-search-list');
      input.setAttribute('aria-autocomplete', 'list');
      input.setAttribute('aria-label', '搜尋全部的工具與設定');
      const x = button('', 'btn-small btn-ghost ctl-x', () => closeSearch(), 'x', '關掉搜尋');
      boxRow.append(icon('search'), input, x);
      const hint = el('small', 'ctl-search-hint', '↑ ↓ 選 · Enter 執行 · Esc 清掉');
      const list = el('ul', 'ctl-search-list');
      list.id = 'ctl-search-list';
      list.setAttribute('role', 'listbox');
      list.setAttribute('aria-label', '搜尋結果');
      wrap.append(boxRow, hint, list);
      wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) closeSearch(); });
      core.layer().append(wrap);
      document.body.classList.add('has-ctl-search');
      search = { root: wrap, input, list, items: searchIndex(), sel: 0, hits: [], back };
      input.value = seed || '';
      input.addEventListener('input', () => { search.sel = 0; renderHits(); });
      input.focus({ preventScroll: true });
      renderHits();
    }
    function renderHits() {
      const s = search;
      const q = s.input.value.trim().toLowerCase().normalize('NFKC');
      let hits;
      if (!q) hits = s.items.filter((i) => i.kind === 'menu' || (S.config.launcher || []).includes(i.id)).slice(0, 12);
      else {
        hits = s.items.map((i, n) => ({ i, n, sc: score(i, q) })).filter((x) => x.sc > 0)
          .sort((a, b) => b.sc - a.sc || a.n - b.n).slice(0, 30).map((x) => x.i);
        if (!hits.length) core.parts.call('searchEmpty', s.input.value.trim(), hits); // v0.4.0：沒找到 →「＋ 新增…」（P8 精靈）
      }
      s.hits = hits;
      s.sel = Math.min(s.sel, Math.max(0, hits.length - 1));
      s.list.textContent = '';
      hits.forEach((it, n) => {
        const li = el('li', 'ctl-hit');
        li.id = 'ctl-hit-' + n;
        li.setAttribute('role', 'option');
        li.setAttribute('aria-selected', String(n === s.sel));
        li.dataset.kind = it.kind;
        li.dataset.id = it.id;
        const orb = el('span', 'ctl-hit-orb');
        orb.style.setProperty('--c', it.color || '#7c5cff');
        orb.append(core.iconNode({ icon: it.icon, type: it.kind === 'menu' ? 'menu' : '' }, 'ctl-hit-icon'));
        const text = el('span', 'ctl-hit-text');
        text.append(marked(it.label, q), el('small', '', it.sub));
        li.append(orb, text);
        li.addEventListener('mousedown', (e) => e.preventDefault());
        li.addEventListener('click', () => { s.sel = n; runHit(); });
        s.list.append(li);
      });
      if (!hits.length) s.list.append(el('li', 'ctl-hit-none', q ? '沒有找到「' + s.input.value.trim() + '」' : ''));
      s.input.setAttribute('aria-activedescendant', hits.length ? 'ctl-hit-' + s.sel : '');
      const cur = s.list.querySelector('[aria-selected="true"]');
      if (cur) cur.scrollIntoView({ block: 'nearest' });
    }
    function marked(label, q) {
      const b = el('b');
      const i = q ? label.toLowerCase().indexOf(q) : -1;
      if (i < 0) { b.textContent = label; return b; }
      b.append(document.createTextNode(label.slice(0, i)), el('mark', '', label.slice(i, i + q.length)),
        document.createTextNode(label.slice(i + q.length)));
      return b;
    }
    function runHit() {
      const s = search;
      const it = s && s.hits[s.sel];
      if (!it) return;
      closeSearch(true);
      if (it.kind === 'menu') { const l = core.layout(); if (l && l.show) l.show({ menu: it.id }); }
      else if (it.kind === 'action') core.run(it.id);
      else if (it.kind === 'page') core.openSettings(it.id === 'home' ? {} : { view: it.id });
      else if (it.kind === 'sheet') openSheet();
      else if (it.kind === 'camera') core.toggleCamera();
      else if (typeof it.run === 'function') it.run(); // 別包放進來的（searchEmpty）
    }
    function closeSearch(keepFocus) {
      if (!search) return;
      const { root, back } = search;
      search = null;
      root.remove();
      document.body.classList.remove('has-ctl-search');
      if (!keepFocus && back && back.isConnected && back.focus) back.focus({ preventScroll: true });
    }
    function onSearchKey(e) {
      const s = search;
      if (e.isComposing) return true;  // 中文輸入法選字中：交給輸入法
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (s.hits.length) s.sel = (s.sel + (e.key === 'ArrowDown' ? 1 : -1) + s.hits.length) % s.hits.length;
        renderHits();
      } else if (e.key === 'Enter') { e.preventDefault(); runHit(); }
      else if (e.key === 'Escape') { e.preventDefault(); closeSearch(); }
      else if (e.key === 'Tab') { e.preventDefault(); s.input.focus(); }
      else if (document.activeElement !== s.input && e.key.length === 1) s.input.focus();
      return true; // 搜尋開著：每一個鍵都是打字（C 不開鏡頭、數字不執行第幾個）
    }

    // ================================================================ 掛載點
    function onKey(e) {
      if (recording && !(recording.status && recording.status.isConnected)) stopRecording(); // 那一頁已經關了
      if (recording) { onRecordKey(e); return true; }
      if (sheet) {
        if (e.key === 'Escape' || e.key === '?') { e.preventDefault(); closeSheet(); }
        else if (e.key === 'Tab') trapTab(e, sheet.root);
        return true; // 小抄開著：其他鍵都不給啟動器（Enter／空白照樣按到焦點上的按鈕）
      }
      if (search) return onSearchKey(e);
      if (e.ctrlKey || e.altKey || e.metaKey || blocking() || !S.visible || !S.config || typing(e.target)) return false;
      if (e.key === '?') { e.preventDefault(); openSheet(); return true; }
      if (e.key === '/') { e.preventDefault(); openSearch(''); return true; }
      if (e.key === 'Process') { openSearch(''); return true; } // 輸入法開著：打開搜尋框，下一個字就打得進去
      if (e.key.length === 1 && /\S/.test(e.key) && !/^[0-9cC,]$/.test(e.key)) {
        e.preventDefault();
        openSearch(e.key);
        return true;
      }
      return false;
    }
    function applyState(st) {
      // 叫出那一格註冊不了時核心已經說過（app.js 的 hotkey_error）：這裡說其他格，一樣是人話
      const errs = ((st.controls && st.controls.errors) || []).filter((e) => !(st.hotkey_error && e.target === 'ui.toggle'));
      const sig = errs.map((e) => e.target + e.keys).join();
      if (errs.length && sig !== errorsShown) {
        errorsShown = sig;
        toast('err', '全域快捷鍵註冊不了：' + errs.map((e) => e.message).join('；') + '（設定 → 操作與按鍵）', { closable: true });
      }
    }
    function onEvent(ev) {
      if (ev.type !== 'config') return;
      if (search) search.items = searchIndex();
      if (busy) return;
      ctl = null;
      if (h && h.current().view === 'controls') refresh(false);
    }

    return {
      applyState, onEvent, onKey,
      settings(helpers) {
        h = helpers;
        return {
          links: [{ icon: 'keyboard', label: '操作與按鍵', sub: '每一個操作的鍵、全域快捷鍵、手勢、哪隻手、多靈敏；小抄', view: 'controls' }],
          views: { controls: viewControls },
        };
      },
      // 給測試與別的包：打開小抄、搜尋框
      openSheet, openSearch,
    };
  },
});
