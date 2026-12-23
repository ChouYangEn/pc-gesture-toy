// 新增一個工具的精靈（P8）：做什麼 → 名字 → 推薦的手勢 → 試一次（≤ 30 秒、≤ 4 步；docs/plans/v040-experience.md 第 2 節、
// settings-redesign.md 第 9 節「把一個快捷鍵變成手勢」）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：make(core) 回傳的物件可以有
//   applyState(st)、onEvent(ev)、frame(now)、onKey(e)（回 true＝這一下是我的）、settings(h)、stackHead(menu, el)、stackFoot(menu, el)；
//   自己的畫面放在 core.layer()（#parts-layer）。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
//
// 入口（全部通到同一條精靈 open(opts)）：
//   一疊最下面「＋ 新增到這裡」（stackFoot；內建工具組的球＝接在它的 extra 後面）、設定首頁最上面（homeTop）、一顆球的設定頁（menuTop）、
//   「操作與按鍵」最上面「＋ 把一個快捷鍵變成手勢」（controlsTools）、小抄的「新增捷徑」（sheetFoot）、打字搜尋沒找到（searchEmpty）、
//   側邊欄上貼上（Ctrl+V）網址或路徑、把網址或檔案拖進來；別包：core.parts.call('openWizard', {dest, kind, text, action})。
// 給別包的掛載點（P9「我的東西」從這裡接，契約 2.4）：
//   wizardPick(kind, done)：選檔案、資料夾、程式那一下；回 true＝這一下是我的（之後叫 done({path, source?, label?})，取消就不叫）；
//   wizardFile(ctx)：第 2 步、草稿是檔案（type = "open"）時：ctx = {box, draft, set(patch), note(text)}——box 放自己的選項
//     （例如「複製一份到我的東西」）、set({path, source, label}) 改草稿；
//   wizardSave(ctx)：存檔之前（可以回 Promise）：ctx = {draft, ops, id}；丟例外＝不存（訊息給人看）。
//
// 資料：GET /api/wizard/start（範本、內建的工具、能不能寫）、POST /api/wizard/plan（名字、id、一樣的動作、推薦的手勢：
// gesture_toy/wizard.py、registry.recommend）。存檔＝一批 ops，先問 /api/controls/check（衝突的規則在 controls.py），
// 再 /api/settings/apply（版本、先備份、同一個驗證器）。完成之後「復原」＝反過來的那一批 ops。
// 開著的時候這一包說自己是「設定」（panel()：手勢只顯示、不執行、外殼不自動收）；試一次那一步是「練習場」（全部手勢都評估、只回報）。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'wizard',
  make(core) {
    const { el, api, toast, ICON, S } = core;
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
    const TYPE_ICON = { url: 'globe', open: 'folder', command: 'terminal', hotkey: 'keyboard' };
    const ICONS = ['globe', 'folder', 'terminal', 'keyboard', 'star', 'bolt', 'book', 'note', 'music', 'video', 'mail', 'chat',
      'calendar', 'code', 'game', 'coffee', 'cloud', 'link', 'camera', 'mic', 'heart', 'home'];
    const COLORS = ['#22d3ee', '#8b5cf6', '#f472b6', '#fbbf24', '#a3e635', '#34d399', '#fb7185', '#60a5fa'];
    const AFTER_WORD = { collapse: '收起啟動器', stay: '留著', hide: '整個藏起來' };
    const HANDS = [['any', '兩手'], ['left', '左手'], ['right', '右手']];
    const MODES = [['capture', '顯示輸出'], ['detach', '開了就不管'], ['console', '開一個主控台']];
    const BROWSERS = [['default', '系統預設'], ['chrome', 'Chrome'], ['edge', 'Edge'], ['firefox', 'Firefox']];
    const TRY_SECONDS = 10;
    const MISS_SAY = { too_slow: '太慢了：快一點滑完', too_short: '距離不夠：再滑遠一點', diagonal: '斜掉了：直直地滑',
      exited_early: '手太早出畫面：從畫面中間開始滑', too_early: '還沒準備好就滑了：先張開手掌停住、圈變綠再滑',
      closed: '準備的時候手掌要張開停住' };
    const BLOCKERS = ['has-modal', 'has-settings', 'has-practice', 'has-ctl-sheet', 'has-ctl-search'];

    let info = null;       // GET /api/wizard/start
    let infoAt = 0;
    let W = null;          // 開著的那一次（見 open()）
    let undoBar = null;    // 存好之後的「復原」
    let h = null;          // 設定畫面的小零件（settings(h)）
    let profiles = null;   // 瀏覽器帳號（GET /api/settings/profiles）

    // ================================================================ 小零件
    const icon = (name, cls) => { const s = el('span', cls || 'wiz-ico'); s.innerHTML = ICON(name); s.setAttribute('aria-hidden', 'true'); return s; };
    function button(label, cls, onClick, ico, aria) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (ico) b.append(icon(ico));
      if (label) b.append(document.createTextNode(label));
      if (aria) b.setAttribute('aria-label', aria);
      b.addEventListener('click', (e) => { if (W) W.clicks += 1; onClick(e); });
      return b;
    }
    function seg(options, value, onChange, name) {
      const g = el('div', 'set-seg wiz-seg');
      g.setAttribute('role', 'radiogroup');
      if (name) g.setAttribute('aria-label', name);
      options.forEach(([v, label]) => {
        const b = el('button', 'set-seg-btn');
        b.type = 'button';
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', v === value ? 'true' : 'false');
        b.textContent = label;
        b.addEventListener('click', () => {
          g.querySelectorAll('.set-seg-btn').forEach((x) => x.setAttribute('aria-checked', 'false'));
          b.setAttribute('aria-checked', 'true');
          onChange(v);
        });
        g.append(b);
      });
      return g;
    }
    function select(options, value, label) {
      const s = el('select', 'set-input');
      options.forEach(([v, text]) => { const o = el('option', '', text); o.value = v; s.append(o); });
      s.value = value;
      s.setAttribute('aria-label', label);
      return s;
    }
    function row(label, control, help) {
      const r = el('div', 'wiz-field');
      const l = el('label', 'wiz-label', label);
      if (/^(INPUT|SELECT)$/.test(control.tagName || '')) {
        control.id = 'wiz-f-' + Math.random().toString(36).slice(2, 8);
        l.htmlFor = control.id;
      }
      r.append(l, control);
      if (help) r.append(el('small', 'wiz-help', help));
      return r;
    }
    function note(text, tone) {
      const n = el('p', 'wiz-note' + (tone ? ' is-' + tone : ''));
      n.append(icon(tone === 'warn' ? 'lock' : 'spark'), el('span', '', text));
      return n;
    }
    const keyText = (k) => KEY_TEXT[k] || (k.length === 1 ? k.toUpperCase() : k.charAt(0).toUpperCase() + k.slice(1));
    const ordered = (keys) => MODS.filter((m) => keys.includes(m)).concat(keys.filter((k) => !MODS.includes(k)));
    const keysText = (keys) => ordered(keys).map(keyText).join('+');
    function caps(keys) {
      const d = el('span', 'wiz-keys');
      ordered(keys).forEach((k, i) => { if (i) d.append('+'); d.append(el('kbd', '', keyText(k))); });
      return d;
    }
    const typing = (t) => !!t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ''));
    // 鏡頭真的在看（「啟動中」還沒有手可以看：試一次那一步先給「模擬一次」）
    const camOn = () => !['off', 'error', 'unavailable', 'starting'].includes((S.camera || {}).state || 'off');
    const hasMain = (keys) => keys.some((x) => !MODS.includes(x));

    // 一段字是網址、路徑、還是別的（2.2 第 1 步：輸入框自己判斷；路徑裡可以有空白）
    function classify(text) {
      const t = String(text || '').trim().replace(/^["']|["']$/g, '');
      if (!t || /[\r\n\t]/.test(t)) return null;
      if (/^[a-z][a-z0-9+.-]*:\/\/\S+$/i.test(t)) return { type: 'url', url: t };
      if (/^www\.[^\s/]+\.[a-z]{2,}(\/\S*)?$/i.test(t)) return { type: 'url', url: 'https://' + t };
      if (/^[a-z]:[\\/]/i.test(t) || /^\\\\[^\\\s]/.test(t) || /^~[\\/]/.test(t) || /^%[a-z_]+%/i.test(t)
        || /^\/(?!\/)\S/.test(t)) return { type: 'open', path: t };
      return null;
    }

    function loadInfo(force) {
      if (info && !force && Date.now() - infoAt < 4000) return Promise.resolve(info);
      return api('/api/wizard/start').then((st) => { info = st; infoAt = Date.now(); return st; });
    }

    // ================================================================ 打開、關掉
    // opts：{dest: {kind: 'menu'|'kit'|'launcher'|'none', id, label}, kind: 'hotkey'|'builtin'|'media'|'command',
    //        text（貼上、拖進來、搜尋框的字）, action（已經有的動作：直接到第 3 步）, from（哪個入口）, clicks（入口那一下）}
    async function open(opts) {
      opts = opts || {};
      if (W) close(true);
      dropUndo();
      const back = document.activeElement;
      const wrap = el('div', 'wiz-wrap');
      const card = el('section', 'wiz');
      card.setAttribute('role', 'dialog');
      card.setAttribute('aria-modal', 'true');
      card.setAttribute('aria-labelledby', 'wiz-title');
      wrap.append(card);
      wrap.addEventListener('mousedown', (e) => { if (e.target === wrap) close(); });
      core.layer().append(wrap);
      document.body.classList.add('has-wizard');
      W = {
        root: wrap, card, back, step: 1, sub: '', from: opts.from || '', dest: opts.dest || { kind: 'none', id: '', label: '' },
        draft: null, existing: '', template: null, plan: null, hand: 'any', pick: null, label: '', icon: '', color: '',
        after: 'auto', text: opts.text || '', busy: false, error: '', problems: [], showAll: false, allTemplates: false,
        tryState: null, tryTimer: 0, visited: new Set([1]), clicks: opts.clicks || 0, inputs: opts.inputs || 0, t0: performance.now(),
        keys: [], argv: ['', ''], mode: 'capture', same: null, recorder: null,
      };
      core.syncPanel();
      render();
      try { await loadInfo(true); } catch (e) { if (W) W.error = '讀不到精靈的資料：' + e.message; }
      if (!W) return;
      if (opts.action) { useExisting(opts.action); return; }
      if (opts.kind === 'hotkey' || opts.kind === 'builtin' || opts.kind === 'media' || opts.kind === 'command') {
        W.sub = opts.kind === 'hotkey' ? 'keys' : opts.kind;
      }
      render();
      if (opts.text && classify(opts.text) && !opts.kind) takeText(opts.text);
      else focusFirst(W.sub === 'keys' ? '.wiz-rec' : null);
    }
    function close(silent) {
      if (!W) return;
      const { root, back } = W;
      finishTry();
      stopTry();
      if (W.recorder) api('/api/gestures/record/cancel', {}).catch(() => {});
      W = null;
      root.remove();
      document.body.classList.remove('has-wizard');
      core.syncPanel();
      if (!silent && back && back.isConnected && back.focus) back.focus({ preventScroll: true });
    }

    // ================================================================ 畫面
    function render() {
      if (!W) return;
      const card = W.card;
      const old = card.querySelector('.wiz-body');
      const keepScroll = old ? old.scrollTop : 0;
      card.textContent = '';
      card.dataset.step = String(W.step);
      const head = el('header', 'wiz-head');
      const backBtn = el('button', 'wiz-x');
      backBtn.type = 'button';
      backBtn.innerHTML = ICON('back');
      backBtn.setAttribute('aria-label', '上一步');
      backBtn.hidden = !(W.step > 1 || W.sub || W.same);
      backBtn.addEventListener('click', () => { W.clicks += 1; goBack(); });
      const title = el('h2', 'wiz-title', titleText());
      title.id = 'wiz-title';
      const dots = el('ol', 'wiz-dots');
      dots.setAttribute('aria-label', '第 ' + W.step + '／4 步');
      for (let i = 1; i <= 4; i++) {
        const d = el('li', i === W.step ? 'is-now' : W.visited.has(i) ? 'is-done' : '');
        d.setAttribute('aria-hidden', 'true');
        dots.append(d);
      }
      const x = el('button', 'wiz-x');
      x.type = 'button';
      x.innerHTML = ICON('x');
      x.setAttribute('aria-label', '關掉精靈');
      x.addEventListener('click', () => close());
      head.append(backBtn, title, dots, x);
      const body = el('div', 'wiz-body');
      const foot = el('footer', 'wiz-foot');
      card.append(head, body, foot);
      if (info && !info.writable) body.append(note('現在不能改設定：' + (info.reason || '設定檔是唯讀的'), 'warn'));
      if (W.error) body.append(note(W.error, 'warn'));
      if (W.problems.length) {
        const ul = el('ul', 'wiz-problems');
        ul.setAttribute('role', 'alert');
        W.problems.forEach((p) => ul.append(el('li', '', p)));
        body.append(ul);
      }
      ({ 1: step1, 2: step2, 3: step3, 4: step4 })[W.step](body, foot);
      body.scrollTop = keepScroll;
      foot.hidden = !foot.childNodes.length;
    }
    function titleText() {
      if (W.step === 1) {
        if (W.same) return '已經有了';
        return { keys: '按一組快捷鍵', builtin: '內建的工具', media: '媒體', command: '一個指令', variants: '哪一個軟體' }[W.sub] || '新增一個工具';
      }
      return { 2: '叫什麼、長怎樣', 3: '挑一個手勢', 4: '試一次' }[W.step];
    }
    function focusFirst(sel) {
      setTimeout(() => {
        if (!W) return;
        const n = W.card.querySelector(sel || '.wiz-body input, .wiz-body button:not(:disabled), .wiz-foot button');
        if (n) n.focus({ preventScroll: true });
      }, 30);
    }
    function goBack() {
      if (!W) return;
      W.error = '';
      W.problems = [];
      if (W.recorder) { api('/api/gestures/record/cancel', {}).catch(() => {}); W.recorder = null; }
      if (W.step === 1) { W.sub = ''; W.same = null; render(); focusFirst(); return; }
      finishTry();
      stopTry();
      if (W.step === 3 && (W.existing || W.template)) { W.step = W.existing || !W.draft ? 1 : 2; W.sub = ''; }
      else W.step -= 1;
      core.syncPanel();
      render();
      focusFirst();
    }
    function toStep(n) {
      if (!W) return;
      W.step = n;
      W.visited.add(n);
      W.error = '';
      W.problems = [];
      W.same = null;
      if (n === 4) startTry(); else { finishTry(); stopTry(); }
      core.syncPanel();
      render();
      focusFirst(n === 3 ? '.wiz-pick, .wiz-used button, .wiz-row button' : n === 4 ? '.wiz-foot .btn-primary' : n === 2 ? '.wiz-foot .btn-primary' : null);
    }

    // ---------------------------------------------------------------- 第 1 步：它要做什麼
    function step1(body, foot) {
      if (W.same) return sameBox(body);
      if (W.sub === 'keys') return subKeys(body, foot);
      if (W.sub === 'builtin' || W.sub === 'media') return subBuiltin(body);
      if (W.sub === 'command') return subCommand(body, foot);
      if (W.sub === 'variants') return subVariants(body);
      body.append(el('p', 'wiz-q', '要它做什麼？'));
      const input = el('input', 'set-input wiz-input');
      input.type = 'text';
      input.placeholder = '貼上網址、或把檔案拖進來';
      input.autocomplete = 'off';
      input.spellcheck = false;
      input.setAttribute('aria-label', '網址、檔案或資料夾的位置');
      input.value = W.text;
      const hint = el('p', 'wiz-hint');
      hint.setAttribute('role', 'status');
      const found = el('div', 'wiz-chips wiz-found');
      const say = () => {
        W.text = input.value;
        const d = classify(input.value);
        hint.textContent = !input.value.trim() ? '' : d ? (d.type === 'url' ? '網址 → 開這個網站（按 Enter）' : '路徑 → 開這個檔案或資料夾（按 Enter）')
          : '不是網址或路徑：下面挑一種，或從「常用的」選';
        hint.classList.toggle('is-ok', !!d);
        matches(input.value);
      };
      function matches(q) {
        found.textContent = '';
        const t = String(q || '').trim();
        if (!t || classify(t) || !info) return;
        const hits = [];
        info.templates.forEach((tp) => { if (tp.label.includes(t)) hits.push(['tpl', tp]); });
        info.builtins.forEach((k) => k.items.forEach((it) => { if (it.label.includes(t)) hits.push(['item', it]); }));
        hits.slice(0, 6).forEach(([kind, x]) => found.append(button(x.label, 'btn-small wiz-chip',
          () => (kind === 'tpl' ? useTemplate(x) : useExisting(x.id)), kind === 'tpl' ? x.icon : 'bolt')));
      }
      input.addEventListener('input', say);
      input.addEventListener('paste', (e) => {
        const text = (e.clipboardData && e.clipboardData.getData('text')) || '';
        if (!classify(text)) return;
        e.preventDefault();
        input.value = text.trim();
        W.inputs += 1;
        takeText(input.value);  // 貼了網址或路徑：直接到下一步（A8：4 次點擊＋1 次貼上）
      });
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.isComposing && classify(input.value)) { e.preventDefault(); W.inputs += 1; takeText(input.value); }
      });
      input.addEventListener('dragover', (e) => e.preventDefault());
      input.addEventListener('drop', (e) => { e.preventDefault(); e.stopPropagation(); dropped(e.dataTransfer); });
      body.append(input, hint, found);
      say();

      const writable = !info || info.writable;
      const kinds = el('div', 'wiz-kinds');
      const kind = (label, ico, fn) => { const b = button(label, 'wiz-kind', fn, ico); b.disabled = !writable; kinds.append(b); return b; };
      kind('按一組快捷鍵', 'keyboard', () => { W.sub = 'keys'; render(); focusFirst('.wiz-rec'); });
      kind('選檔案或資料夾', 'folder', () => pickFile('file'));
      kind('選一個程式', 'play', () => pickFile('program'));
      if (!info || info.foreground) kind('加我剛剛在用的程式', 'desktop', () => foreground());
      kind('內建的工具', 'toolbox', () => { W.sub = 'builtin'; render(); focusFirst('.wiz-item'); });
      kind('媒體', 'music', () => { W.sub = 'media'; render(); focusFirst('.wiz-item'); });
      kind('其他（指令）', 'terminal', () => { W.sub = 'command'; render(); focusFirst('.wiz-argv input'); });
      body.append(el('p', 'wiz-or', '或是：'), kinds);

      if (info) {
        const quick = el('div', 'wiz-quick');
        quick.append(el('span', 'wiz-label', '常用的'));
        const list = el('div', 'wiz-chips');
        info.templates.filter((t) => t.quick || W.allTemplates).forEach((t) => list.append(templateChip(t, writable)));
        if (!W.allTemplates) list.append(button('更多…', 'btn-small btn-ghost', () => { W.allTemplates = true; render(); }, null, '更多常用的快捷鍵'));
        quick.append(list);
        body.append(quick);
      }
      setTimeout(() => { if (W && W.step === 1 && !W.sub && input.isConnected && !W.card.contains(document.activeElement)) input.focus({ preventScroll: true }); }, 30);
    }
    function templateChip(t, writable) {
      const b = button(t.label, 'btn-small wiz-chip', () => useTemplate(t), t.icon,
        t.label + (t.shown ? '（' + t.shown + '）' : '') + (t.use ? '：用「' + t.use_label + '」' : ''));
      b.dataset.template = t.id;
      b.disabled = writable === false;
      return b;
    }

    function takeText(text) {
      const d = classify(text);
      if (!d || !W) return;
      W.text = text;
      useDraft(d);
    }
    function dropped(dt) {
      if (!dt || !W) return;
      const files = [...(dt.files || [])];
      if (files.length) {
        const f = files[0];
        const full = f.pywebviewFullPath || f.path || '';  // 原生視窗（WebView2）拖放會附完整路徑（要在 Windows 驗）
        if (full) {
          W.text = full;
          useDraft({ type: 'open', path: full });
          if (files.length > 1) toast('info', '一次加一個：先加「' + f.name + '」，其他的之後再拖一次');
          return;
        }
        W.error = '拿不到「' + f.name + '」的完整位置：按「選檔案或資料夾」選它一次';
        render();
        return;
      }
      const uri = (dt.getData('text/uri-list') || '').split(/\r?\n/).find((l) => l && !l.startsWith('#')) || dt.getData('text/plain') || '';
      if (classify(uri)) takeText(uri.trim());
    }
    async function pickFile(kind) {
      W.error = '';
      const done = (patch) => { if (W && patch && patch.path) useDraft(Object.assign({ type: 'open' }, patch)); };
      if (core.parts.claim('wizardPick', kind, done)) return;  // P9：用自己的選檔（一次性的票、複製進「我的東西」）
      try {
        const r = await api('/api/settings/browse', { kind });
        if (r.path) done({ path: r.path });
      } catch (e) {
        if (!W) return;
        W.error = e.status === 501 ? '這裡沒有選檔視窗：把位置貼進上面的框（例如 C:\\work\\report.docx）' : '開不了選檔視窗：' + e.message;
        render();
      }
    }
    async function foreground() {
      try {
        const r = await api('/api/wizard/foreground');
        if (!W) return;
        if (!r.ok) { W.error = r.message; render(); return; }
        useDraft({ type: 'open', path: r.path, label: r.name });
      } catch (e) { if (W) { W.error = '讀不到：' + e.message; render(); } }
    }

    // 一個新動作的草稿 → 問 server 名字、id、一樣的動作、推薦的手勢 → 第 2 步（已經有一樣的就先問；範本直接第 3 步）
    async function useDraft(d, template) {
      if (!W) return;
      W.draft = Object.assign({}, d);
      W.template = template || null;
      W.existing = '';
      W.pick = null;
      W.error = '';
      W.label = '';
      let plan;
      try { plan = await askPlan(); } catch (e) { if (W) { W.error = e.message; render(); } return; }
      if (!W) return;
      W.label = W.draft.label || plan.label;
      W.icon = '';
      W.color = '';
      W.after = 'auto';
      if (plan.same) { W.same = plan.same; W.step = 1; W.sub = ''; render(); focusFirst('.wiz-same .btn-primary'); return; }
      toStep(template ? 3 : 2);  // 範本：名字自動取好（「複製（Ctrl+C）」），直接挑手勢；要改名按 ‹
    }
    function useExisting(id) {
      if (!W) return;
      W.existing = id;
      W.pick = null;
      W.error = '';
      askPlan().then(() => toStep(3)).catch((e) => { if (W) { W.error = e.message; render(); } });
    }
    function useTemplate(t) {
      if (t.variants && !t.use) { W.template = t; W.sub = 'variants'; render(); focusFirst('.wiz-item'); return; }
      if (t.use) { W.template = t; W.draft = null; useExisting(t.use); return; }
      useDraft({ type: 'hotkey', keys: t.keys, template: t.id }, t);
    }
    function sameBox(body) {
      const box = el('div', 'wiz-same');
      box.setAttribute('role', 'alert');
      box.append(el('b', '', '已經有「' + W.same.label + '」了'),
        el('small', '', W.same.builtin ? '內建的就是這一個：直接用它，不建第二個？' : '要給它加手勢嗎？'));
      const r = el('div', 'wiz-row');
      r.append(button('給它加手勢', 'btn-small btn-primary', () => { const id = W.same.id; W.same = null; useExisting(id); }, 'hand'),
        button('還是新增一個', 'btn-small', () => { W.same = null; toStep(W.template ? 3 : 2); }));
      box.append(r);
      body.append(box);
    }
    async function askPlan() {
      const action = W.existing || Object.assign({}, W.draft, W.label ? { label: W.label } : {});
      const plan = await api('/api/wizard/plan', { action, hand: W.hand });
      if (W) W.plan = plan;
      return plan;
    }

    // 第 1 步的子畫面：錄快捷鍵（Win 的組合瀏覽器錄不到：用打的或挑範本）
    function subKeys(body, foot) {
      body.append(el('p', 'wiz-q', '按下要送的那一組鍵'));
      const rec = el('button', 'wiz-rec');
      rec.type = 'button';
      rec.setAttribute('aria-label', '錄一組快捷鍵：按這裡再按下組合鍵');
      const next = button('下一步', 'btn-primary', () => useDraft({ type: 'hotkey', keys: W.keys.slice() }), 'chevron');
      const show = () => {
        rec.textContent = '';
        if (W.keys.length) rec.append(caps(W.keys)); else rec.append(el('span', 'wiz-rec-wait', '按下組合鍵…（例如 Ctrl+Shift+M）'));
        next.disabled = !hasMain(W.keys);
      };
      rec.addEventListener('keydown', (e) => {
        if (e.key === 'Tab' || e.key === 'Escape') return;
        e.preventDefault();
        e.stopPropagation();
        const k = keyOf(e);
        if (!k) return;
        const keys = MODS.filter((m) => (m === 'ctrl' && e.ctrlKey) || (m === 'alt' && e.altKey) || (m === 'shift' && e.shiftKey) || (m === 'win' && e.metaKey));
        if (!keys.includes(k)) keys.push(k);
        W.keys = keys;
        show();
      });
      show();
      body.append(rec);
      const typed = el('input', 'set-input');
      typed.placeholder = '或打出來：ctrl+alt+k、win+shift+s';
      typed.spellcheck = false;
      typed.autocomplete = 'off';
      typed.addEventListener('input', () => { W.keys = typed.value.toLowerCase().split('+').map((x) => x.trim()).filter(Boolean); show(); });
      body.append(row('用打的（Win 的組合錄不到）', typed));
      if (info) {
        const list = el('div', 'wiz-chips');
        info.templates.filter((t) => t.keys.length || t.variants).forEach((t) => list.append(templateChip(t, info.writable)));
        body.append(el('p', 'wiz-or', '或挑常用的：'), list);
      }
      foot.append(next);
    }
    function keyOf(e) {
      if (e.key === 'Control') return 'ctrl';
      if (e.key === 'Alt') return 'alt';
      if (e.key === 'Shift') return 'shift';
      if (e.key === 'Meta' || e.key === 'OS') return 'win';
      if (CODE_KEY[e.code]) return CODE_KEY[e.code];
      let m = /^Key([A-Z])$/.exec(e.code);
      if (m) return m[1].toLowerCase();
      m = /^(?:Digit|Numpad)([0-9])$/.exec(e.code);
      if (m) return m[1];
      m = /^F([0-9]{1,2})$/.exec(e.code);
      return m ? 'f' + m[1] : '';
    }
    function subVariants(body) {
      const t = W.template;
      body.append(el('p', 'wiz-q', '「' + t.label + '」各家軟體的鍵不一樣：你用哪一個？'));
      const list = el('div', 'wiz-items');
      (t.variants || []).forEach((v) => {
        const b = button('', 'wiz-item', () => (v.use ? useExisting(v.use)
          : useDraft({ type: 'hotkey', keys: v.keys, template: t.id, label: t.label + '（' + v.label + '）' }, t)), null, v.label + '：' + v.shown);
        b.append(el('b', '', v.label), el('small', '', v.shown));
        list.append(b);
      });
      body.append(list);
    }
    function subBuiltin(body) {
      const media = W.sub === 'media';
      body.append(el('p', 'wiz-q', media ? '控制正在播的音樂、影片（不用切過去）' : '從做好的工具組挑一項，直接給它一個手勢（沒開的組也可以）'));
      const groups = ((info && info.builtins) || []).filter((k) => !media || k.kit === 'media' || k.kit === 'sound' || !k.kit);
      groups.forEach((k) => {
        const sec = el('section', 'wiz-group');
        sec.append(el('h3', 'wiz-sec', k.name + (k.enabled ? '' : '（沒開）')));
        const list = el('div', 'wiz-items');
        k.items.forEach((it) => {
          const b = button('', 'wiz-item', () => useExisting(it.id), null, it.label + (it.detail ? '：' + it.detail : ''));
          b.dataset.id = it.id;
          b.append(core.iconNode(it, 'wiz-item-icon'), el('b', '', it.label), el('small', '', it.hint || it.detail || ''));
          if (it.danger) b.append(el('em', 'wiz-tag is-warn', '有後果'));
          list.append(b);
        });
        sec.append(list);
        body.append(sec);
      });
      if (!groups.length) body.append(note('沒有內建的工具組'));
    }
    function subCommand(body, foot) {
      body.append(el('p', 'wiz-q', '執行一個程式或指令（一格一個參數，不經過 shell）'));
      const go = button('下一步', 'btn-primary', () => useDraft({ type: 'command', argv: W.argv.map((x) => x.trim()).filter(Boolean), mode: W.mode }), 'chevron');
      go.disabled = !W.argv[0].trim();
      const box = el('div', 'wiz-argv');
      W.argv.forEach((v, i) => {
        const r = el('div', 'wiz-argv-row');
        const inp = el('input', 'set-input');
        inp.value = v;
        inp.spellcheck = false;
        inp.autocomplete = 'off';
        inp.placeholder = i === 0 ? '程式，例如 git、notepad.exe' : '參數，例如 status';
        inp.setAttribute('aria-label', i === 0 ? '程式' : '第 ' + i + ' 個參數');
        inp.addEventListener('input', () => { W.argv[i] = inp.value; go.disabled = !W.argv[0].trim(); });
        r.append(inp);
        if (i > 0) r.append(button('', 'btn-small btn-ghost', () => { W.argv.splice(i, 1); render(); }, 'minus', '拿掉第 ' + i + ' 個參數'));
        box.append(r);
      });
      box.append(button('再一格參數', 'btn-small btn-ghost', () => { W.argv.push(''); render(); focusFirst('.wiz-argv-row:last-of-type input'); }, 'plus'));
      const mode = select(MODES, W.mode, '執行的時候');
      mode.addEventListener('change', () => { W.mode = mode.value; });
      body.append(box, row('執行的時候', mode),
        el('small', 'wiz-help', '更多欄位（工作資料夾、逾時、編碼、子選單）：設定 → 那一顆球 →「新增項目」的完整表單。'));
      foot.append(go);
    }

    // ---------------------------------------------------------------- 第 2 步：叫什麼、長怎樣（全部有預設，可以直接按下一步）
    function step2(body, foot) {
      const d = W.draft;
      const top = el('div', 'wiz-name');
      const orb = el('button', 'wiz-orb');
      orb.type = 'button';
      orb.setAttribute('aria-label', '換圖示');
      orb.style.setProperty('--c', W.color || '#7c5cff');
      orb.append(core.iconNode({ icon: W.icon || TYPE_ICON[d.type] || 'bolt', type: d.type }, 'wiz-orb-icon'));
      const nextIcon = () => { const i = ICONS.indexOf(W.icon || TYPE_ICON[d.type]); W.icon = ICONS[(i + 1) % ICONS.length]; render(); };
      orb.addEventListener('click', nextIcon);
      const name = el('input', 'set-input wiz-name-input');
      name.value = W.label;
      name.maxLength = 40;
      name.spellcheck = false;
      name.setAttribute('aria-label', '名字');
      name.addEventListener('input', () => { W.label = name.value; });
      name.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); toGestures(); } });
      top.append(orb, name);
      body.append(top);
      const look = el('div', 'wiz-look');
      look.append(button('換圖示', 'btn-small btn-ghost', nextIcon, 'spark'));
      COLORS.forEach((c) => {
        const s = el('button', 'wiz-swatch' + (W.color === c ? ' is-on' : ''));
        s.type = 'button';
        s.style.setProperty('--c', c);
        s.setAttribute('aria-label', '顏色 ' + c);
        s.setAttribute('aria-pressed', String(W.color === c));
        s.addEventListener('click', () => { W.color = W.color === c ? '' : c; render(); });
        look.append(s);
      });
      body.append(look, el('p', 'wiz-what', whatText()));
      if (W.plan && W.plan.note) body.append(note(W.plan.note, 'warn'));
      if (d.type === 'url') {
        const b = select(BROWSERS, d.browser || 'default', '用哪個瀏覽器');
        b.addEventListener('change', () => { d.browser = b.value; if (b.value === 'default') { d.profile = ''; d.private = false; } render(); });
        body.append(row('用哪個瀏覽器', b));
        if (d.browser && d.browser !== 'default') {
          const list = ((profiles && profiles[d.browser] && profiles[d.browser].profiles) || []).map((p) => [p.profile, p.name || p.profile]);
          const pr = select([['', '平常的那一個']].concat(list), d.profile || '', '帳號');
          pr.addEventListener('change', () => { d.profile = pr.value; });
          body.append(row('帳號', pr), seg([['no', '一般視窗'], ['yes', '無痕']], d.private ? 'yes' : 'no', (v) => { d.private = v === 'yes'; }, '無痕'));
          if (!profiles) api('/api/settings/profiles').then((r) => { profiles = r.browsers || {}; if (W && W.step === 2) render(); }).catch(() => { profiles = {}; });
        }
      }
      if (d.type === 'open') {
        const box = el('div', 'wiz-file');
        box.append(el('small', 'wiz-path', d.path));
        body.append(box);
        core.parts.call('wizardFile', {  // P9：「複製一份到我的東西」
          box, draft: d, note: (t) => box.append(note(t)),
          set: (patch) => { Object.assign(d, patch || {}); if (patch && patch.label) W.label = patch.label; },
        });
      }
      const dest = select(destOptions(), destKey(W.dest), '放在哪裡');
      dest.addEventListener('change', () => { W.dest = destOf(dest.value); only.disabled = W.dest.kind === 'none'; });
      body.append(row('放在哪裡', dest));
      const after = select([['auto', '照類型（' + (AFTER_WORD[W.plan && W.plan.after_run] || '收起啟動器') + '）'],
        ['collapse', '收起啟動器'], ['stay', '留著']], W.after, '執行之後');
      after.addEventListener('change', () => { W.after = after.value; });
      body.append(row('執行之後', after));
      const only = button('只要放進球，不要手勢', 'btn-small btn-ghost', () => save({ noGesture: true }));
      only.disabled = W.dest.kind === 'none';
      foot.append(button('下一步：挑手勢', 'btn-primary', () => toGestures(), 'chevron'), only);
    }
    function whatText() {
      const d = W.draft;
      if (!d) return '';
      if (d.type === 'url') return '開 ' + d.url;
      if (d.type === 'open') return '開 ' + d.path;
      if (d.type === 'command') return '執行 ' + d.argv.join(' ');
      if (d.type === 'hotkey') return '送 ' + keysText(d.keys);
      return '';
    }
    // 放在哪裡：你的球、內建工具組的球（接在它的 extra 後面）、首頁新的一顆、不放進球（只給手勢）
    function destOptions() {
      const cfg = S.config || {};
      const acts = cfg.actions || {};
      const out = [['none:', '不放進球，只給手勢'], ['launcher:', '首頁（新的一顆球）']];
      (cfg.launcher || []).forEach((id) => {
        const a = acts[id];
        if (!a || a.type !== 'menu') return;
        if (/^kit\.[a-z0-9_-]+$/.test(id)) out.push(['kit:' + id, a.label + '（內建工具組）']);
        else if (!/^(ui|media|kit|sound|mouse)\./.test(id)) out.push(['menu:' + id, a.label]);
      });
      const key = destKey(W.dest);
      if (!out.some(([k]) => k === key)) out.push([key, W.dest.label || W.dest.id]);
      return out;
    }
    const destKey = (d) => (d.kind || 'none') + ':' + (d.kind === 'none' || d.kind === 'launcher' ? '' : d.id || '');
    function destOf(key) {
      const i = key.indexOf(':');
      const id = key.slice(i + 1);
      const a = ((S.config || {}).actions || {})[id];
      return { kind: key.slice(0, i), id, label: a ? a.label : '' };
    }
    async function toGestures() {
      if (!W || W.busy) return;
      W.label = (W.label || '').trim() || W.plan.label;
      W.busy = true;
      try {  // 先過一次驗證器（只算不寫）：網址打錯、名字太長，在這一步就說
        const res = await api('/api/controls/check', { ops: [{ op: 'put_action', action: asAction() }] });
        if (!W) return;
        W.busy = false;
        if (!res.ok) { W.problems = res.problems; render(); return; }
      } catch (e) {
        if (!W) return;
        W.busy = false;
        W.error = '檢查不了：' + e.message;
      }
      toStep(3);
    }
    function asAction() {
      const d = W.draft;
      const a = { id: W.plan.id, type: d.type, label: (W.label || W.plan.label).trim(), icon: W.icon || TYPE_ICON[d.type] };
      if (W.color) a.color = W.color;
      if (W.after !== 'auto') a.after_run = W.after;
      if (d.type === 'url') {
        a.url = d.url;
        if (d.browser && d.browser !== 'default') { a.browser = d.browser; if (d.profile) a.profile = d.profile; if (d.private) a.private = true; }
      } else if (d.type === 'open') { a.path = d.path; if (d.source) a.source = d.source; }
      else if (d.type === 'command') { a.argv = d.argv; if (d.mode && d.mode !== 'capture') a.mode = d.mode; }
      else if (d.type === 'hotkey') a.keys = d.keys;
      return a;
    }
    const nameNow = () => (W.existing ? W.plan.label : (W.label || W.plan.label));
    function verb() {
      const t = W.existing ? W.plan.type : (W.draft || {}).type;
      return t === 'hotkey' ? '送' : t === 'url' || t === 'open' ? '開' : '做';
    }

    // ---------------------------------------------------------------- 第 3 步：挑一個手勢
    function step3(body, foot) {
      const p = W.plan;
      if (!p) { body.append(el('p', 'wiz-help', '讀取中…')); return; }
      body.append(el('p', 'wiz-q', '比哪個手勢來' + verb() + '「' + nameNow() + '」？'));
      if (p.careful) body.append(note(p.careful + '：只列要先準備（或要停久一點）的手勢，比錯一次也不會就送出去', 'warn'));
      if (p.recommended.length) {
        body.append(el('h3', 'wiz-sec', '推薦（好比、不容易誤觸、還沒用掉）'));
        const grid = el('div', 'wiz-picks');
        p.recommended.forEach((g) => grid.append(pickCard(g)));
        body.append(grid);
      } else body.append(note('推薦的手勢都用完了：從「看全部手勢」挑一個（手指組合也在裡面），或錄一個你自己的'));
      if (p.used.length) {
        body.append(el('h3', 'wiz-sec', '已經在用的'));
        const list = el('div', 'wiz-used');
        p.used.forEach((u) => {
          const r = el('div', 'wiz-used-row');
          r.append(el('span', 'wiz-glyph', u.glyph), el('span', 'wiz-used-text', u.name + ' → ' + u.label));
          const b = button('換過來', 'btn-small', () => choose(Object.assign({}, u, { swap: { key: u.bound_key, action: u.action, label: u.label } })),
            null, '把「' + u.name + '」從「' + u.label + '」換過來');
          b.disabled = !u.allowed;
          r.append(b);
          if (!u.allowed && u.why) r.append(el('small', 'wiz-why', u.why));
          list.append(r);
        });
        body.append(list);
      }
      const more = el('div', 'wiz-row');
      more.append(button(p.record.label, 'btn-small', () => startRecord(), 'plus', p.record.label + '：' + p.record.sub),
        button(W.showAll ? '收起全部手勢' : '看全部手勢', 'btn-small btn-ghost', () => { W.showAll = !W.showAll; render(); }, 'hand'));
      body.append(more);
      if (W.recorder) body.append(recorderBox());
      body.append(row('哪隻手', seg(HANDS, W.hand, (v) => {
        W.hand = v;
        askPlan().then(() => render()).catch((e) => toast('err', e.message));
      }, '哪隻手')));
      if (W.showAll) {
        const list = el('div', 'wiz-all');
        p.others.forEach((g) => {
          const b = button('', 'wiz-other' + (g.allowed ? '' : ' is-blocked') + (g.level === 'warn' ? ' is-warn' : ''), () => choose(g), null,
            g.name + (g.why ? '：' + g.why : ''));
          b.dataset.gesture = g.gesture;
          b.append(el('span', 'wiz-glyph', g.glyph), el('b', '', g.name));
          if (g.why) b.append(el('small', '', g.why));
          b.disabled = !g.allowed;
          list.append(b);
        });
        body.append(list);
      }
      if (!W.existing) foot.append(button('先不要手勢，直接存', 'btn-small btn-ghost', () => save({ noGesture: true })));
    }
    function pickCard(g) {
      const b = button('', 'wiz-pick', () => choose(g), null, g.name + '：' + g.reason);
      b.dataset.gesture = g.gesture;
      b.append(el('span', 'wiz-pick-glyph', g.glyph), el('b', '', g.name));
      if (g.tag) b.append(el('em', 'wiz-tag', g.tag));
      b.append(el('small', '', g.reason));
      return b;
    }
    function choose(g) {
      if (!W) return;
      W.pick = g;
      toStep(4);
    }

    // 錄一個自己的（靜態姿勢、5 次；完整的錄製在設定 → 手勢 →「錄一個自己的」）
    function startRecord() {
      if (!camOn()) { W.error = '錄自己的手勢要看得到你的手：先開鏡頭（按狀態球裡的開關）'; render(); return; }
      const name = nameNow().slice(0, 20);
      api('/api/gestures/record/start', { kind: 'pose', name, samples: 5, start: 'still' })
        .then(() => { if (W) { W.recorder = { sample: 0, total: 5, message: '把手放到鏡頭前，比一個手型停住', can_finish: false }; render(); } })
        .catch((e) => { if (W) { W.error = '還不能開始錄：' + e.message; render(); } });
    }
    function recorderBox() {
      const r = W.recorder;
      const box = el('div', 'wiz-recbox');
      box.setAttribute('role', 'status');
      box.append(el('b', '', '錄 ' + (r.sample || 0) + '／' + (r.total || 5) + ' 次'), el('small', '', r.message || ''));
      const row2 = el('div', 'wiz-row');
      const fin = button('完成', 'btn-small btn-primary', () => finishRecord(), 'check');
      fin.disabled = !r.can_finish;
      row2.append(fin, button('不錄了', 'btn-small btn-ghost', () => { api('/api/gestures/record/cancel', {}).catch(() => {}); W.recorder = null; render(); }));
      box.append(row2);
      return box;
    }
    function finishRecord() {
      api('/api/gestures/record/finish', {}).then((r) => {
        if (!W) return;
        W.recorder = null;
        choose({ gesture: r.id, key: W.hand === 'any' ? r.id : W.hand + '.' + r.id, name: r.name || '自己錄的', glyph: r.glyph || '⭐',
          reason: '你自己錄的', how: '' });
      }).catch((e) => { if (W) { W.error = (e.data && e.data.error) || e.message; render(); } });
    }

    // ---------------------------------------------------------------- 第 4 步：試一次（10 秒；不會真的執行）
    function step4(body, foot) {
      const g = W.pick;
      body.append(el('p', 'wiz-q', '對鏡頭比 ' + g.glyph + ' ' + g.name + (g.clutch ? '（先張開手掌停住，再滑）' : '，停一下')));
      if (g.how) body.append(el('small', 'wiz-help', g.how));
      if (g.params && g.params.hold) body.append(note('有後果的動作：「' + g.name + '」會調成要停 ' + window.GTNum(g.params.hold) + ' 秒才觸發'));
      if (g.swap) body.append(note('「' + g.name + '」本來是「' + g.swap.label + '」：存了就換過來'));
      const t = W.tryState || {};
      if (camOn()) {
        const stage = el('div', 'wiz-stage');
        const cv = el('canvas', 'wiz-canvas');
        cv.setAttribute('aria-label', '你的手（只有骨架，沒有影像）');
        cv.setAttribute('role', 'img');
        stage.append(cv);
        const meter = el('div', 'wiz-meter');
        meter.setAttribute('role', 'progressbar');
        meter.setAttribute('aria-label', '停住的進度');
        meter.append(el('span', 'wiz-meter-fill'));
        body.append(stage, meter, el('p', 'wiz-live', ''));
      } else if (!t.seen && (S.camera || {}).state === 'starting') {
        body.append(note('鏡頭正在開…開好了就可以比；也可以先模擬一次'));
      } else if (!t.seen) {
        body.append(note('鏡頭沒開：開鏡頭試（建議），或先模擬一次看流程；不想試也可以直接完成，之後再試'));
        const r = el('div', 'wiz-row');
        r.append(button('開鏡頭試', 'btn-small', () => core.toggleCamera(), 'camera'));
        body.append(r);
      }
      const status = el('p', 'wiz-result');
      status.setAttribute('role', 'status');
      if (t.seen) {
        status.classList.add('is-ok');
        status.append(icon('check'), el('span', '', '看到了！會' + verb() + '「' + nameNow() + '」（這次沒有真的' + verb() + '）' + (t.sim ? '・模擬' : '')));
      } else if (t.timeout) {
        status.classList.add('is-miss');
        status.append(icon('x'), el('span', '', TRY_SECONDS + ' 秒內沒比成' + (t.miss ? '：' + t.miss : '') + (t.pose ? '（剛剛看到的是「' + t.pose + '」）' : '')));
      }
      body.append(status);
      const r2 = el('div', 'wiz-row');
      r2.append(button('模擬一次', 'btn-small btn-ghost', () => simulate(), 'target', '模擬比一次「' + g.name + '」（不會真的' + verb() + '）'));
      if (t.timeout && !t.seen) {
        const alt = alternative();
        if (alt) r2.append(button('換成 ' + alt.glyph + ' ' + alt.name + ' 試試', 'btn-small wiz-alt', () => choose(alt)));
        r2.append(button('換一個手勢', 'btn-small btn-ghost', () => toStep(3)));
      }
      body.append(r2);
      foot.append(button('完成', 'btn-primary', () => save({}), 'check'),
        button('存好並真的' + verb() + '一次', 'btn-small', () => save({ run: true })));
    }
    function alternative() {
      return ((W.plan && W.plan.recommended) || []).find((g) => g.gesture !== W.pick.gesture) || null;
    }
    function startTry() {
      finishTry();
      stopTry();
      W.tryState = { t0: performance.now(), seen: false, timeout: false, miss: '', pose: '', sim: false, reported: false,
        live: camOn(), gesture: W.pick.gesture };
      if (W.tryState.live) W.tryTimer = setTimeout(tryTimeout, TRY_SECONDS * 1000);
    }
    // 離開這一次試（換手勢、上一步、完成、關掉）：鏡頭開著、真的比了（看到手、10 秒到了）卻沒比成＝記一次「試了沒成」
    function finishTry() {
      const t = W && W.tryState;
      if (t && t.live && !t.seen && !t.reported && (t.timeout || t.attempted)) report(false);
    }
    function stopTry() {
      if (W && W.tryTimer) { clearTimeout(W.tryTimer); W.tryTimer = 0; }
    }
    function tryTimeout() {
      if (!W || W.step !== 4 || !W.tryState || W.tryState.seen) return;
      W.tryState.timeout = true;  // 還是繼續看：之後比成了照樣算
      render();
    }
    // 一次試：成了沒有 → usage.json 記次數（推薦時「做得成的」排前面）；模擬的、自己錄的不算
    function report(ok) {
      const t = W && W.tryState;
      if (!t || t.reported || (ok && t.sim) || /^custom\./.test(t.gesture)) return;
      t.reported = true;
      api('/api/wizard/tried', { gesture: t.gesture, ok }).catch(() => {});
    }
    function simulate() {
      W.tryState.sim = true;
      const key = W.pick.key;
      // 先確定 server 知道現在是「練習場」（只回報、不執行），再模擬：換過來的手勢還綁著舊的動作也不會真的做
      Promise.resolve(core.syncPanel()).then(() => api('/api/gestures/' + encodeURIComponent(key) + '/simulate', {}))
        .catch((e) => toast('err', e.message));
    }
    function sawGesture(ev) {
      if (!W || W.step !== 4 || !W.pick || !W.tryState || ev.gesture !== W.pick.gesture) return;
      if (W.hand !== 'any' && ev.hand && ev.hand !== W.hand) return;
      const t = W.tryState;
      if (ev.source !== 'simulate') t.sim = false;
      t.seen = true;
      t.timeout = false;
      stopTry();
      if (ev.source !== 'simulate') report(true);
      render();
    }

    // ================================================================ 存：一批 ops（先問 /api/controls/check），完成後可以復原
    // 新動作＝put_action＋放進球（你的球 set_items、內建工具組的球 kits_extra、首頁 set_launcher）＋set_bindings（＋調鈍的參數）；
    // 已經有的動作（內建的、一樣的）只綁手勢（你的球也可以放進去）。復原＝反過來的那一批。
    function buildOps(snap, opts) {
      const ops = [];
      const undo = [];
      const g = opts.noGesture ? null : W.pick;
      const acts = snap.actions || [];
      let id = W.existing;
      if (!id) {
        id = W.plan.id;
        if (acts.some((a) => a.id === id)) throw new Error('「' + id + '」剛剛被別的地方建了：關掉精靈再開一次');
        ops.push({ op: 'put_action', action: asAction() });
      }
      const d = W.dest;
      if (d.kind === 'menu') {
        const m = acts.find((a) => a.id === d.id && a.type === 'menu');
        if (m && !(m.items || []).includes(id)) {
          ops.push({ op: 'set_items', id: d.id, items: (m.items || []).concat([id]) });
          if (W.existing) undo.push({ op: 'set_items', id: d.id, items: (m.items || []).slice() });
        }
      } else if (d.kind === 'kit' && !W.existing) {
        ops.push({ op: 'kits_extra', kit: d.id.slice(4), add: id });
        undo.push({ op: 'kits_extra', kit: d.id.slice(4), remove: id });
      } else if (d.kind === 'launcher' && !(snap.launcher || []).includes(id)) {
        ops.push({ op: 'set_launcher', items: (snap.launcher || []).concat([id]) });
        if (W.existing) undo.push({ op: 'set_launcher', items: (snap.launcher || []).slice() });
      }
      if (!W.existing) undo.push({ op: 'delete_action', id });
      if (g) {
        const bound = snap.bindings || {};
        const binds = { [g.key]: id };
        const back = { [g.key]: bound[g.key] || null };
        if (g.swap && g.swap.key && g.swap.key !== g.key) {  // 換過來：原本的那一個（另一隻手、或不分手的）也拿掉
          binds[g.swap.key] = null;
          back[g.swap.key] = bound[g.swap.key] || null;
        }
        ops.push({ op: 'set_bindings', bindings: binds });
        undo.push({ op: 'set_bindings', bindings: back });
        if (g.params) {
          ops.push({ op: 'set_gesture_params', gesture: g.gesture, values: g.params });
          const was = (snap.params || {})[g.gesture] || {};
          const restore = {};
          Object.keys(g.params).forEach((k) => { restore[k] = was[k] === undefined ? null : was[k]; });
          undo.push({ op: 'set_gesture_params', gesture: g.gesture, values: restore });
        }
      }
      return { ops, undo, id };
    }
    async function save(opts) {
      if (!W || W.busy) return;
      W.busy = true;
      W.error = '';
      W.problems = [];
      W.card.querySelectorAll('.wiz-foot .btn').forEach((b) => { b.disabled = true; });
      try {
        await saveOnce(opts, 0);
      } catch (e) {
        if (W) { W.error = e.message; W.busy = false; render(); }
      }
    }
    async function saveOnce(opts, tries) {
      const snap = await api('/api/settings');
      if (!snap.writable) throw new Error('現在不能改設定：' + (snap.reason || '設定檔是唯讀的'));
      const { ops, undo, id } = buildOps(snap, opts);
      for (const p of core.parts.list()) {  // P9 之類：存之前接手（例如真的把檔案複製進「我的東西」）
        if (typeof p.wizardSave === 'function') await p.wizardSave({ draft: W.draft, ops, id });
      }
      const res = await api('/api/controls/check', { ops });
      if (!W) return;
      if (!res.ok) { W.problems = res.problems; W.busy = false; render(); return; }
      const g = opts.noGesture ? null : W.pick;
      // 人按「換過來」就是要換：那一條不再問一次；其他撞到的（P10 的規則）說出來、人確定才存
      const shown = res.conflicts.filter((c) => c.level !== 'info' && !(g && g.swap && !g.basic && c.code === 'replace'));
      if (shown.length && !await confirmConflicts(shown)) { if (W) { W.busy = false; render(); } return; }
      try {
        await api('/api/settings/apply', { rev: snap.rev, ops });
      } catch (e) {
        if (e.status === 409 && tries < 1) return saveOnce(opts, tries + 1);  // 別的地方剛存過：用新的版本再來一次
        throw e;
      }
      if (!W) return;
      const text = g ? '好了：比 ' + g.glyph + ' ' + g.name + ' ' + verb() + '「' + nameNow() + '」' : '好了：「' + nameNow() + '」放進去了';
      // 給端到端測試量 A8（幾步、幾次點擊、幾次輸入、花了多久）
      window.__wizardLast = { id, ms: Math.round(performance.now() - W.t0), steps: [...W.visited].sort(), clicks: W.clicks,
        inputs: W.inputs, gesture: g ? g.key : '', from: W.from };
      close(true);
      showUndo(text, undo);
      if (opts.run) core.run(id);
    }
    function confirmConflicts(list) {
      return new Promise((resolve) => {
        const ul = el('ul', 'wiz-problems');
        list.forEach((c) => ul.append(el('li', 'is-' + c.level, c.text)));
        core.modal({
          title: '存之前先看一下', icon: 'lock', tone: 'warn', body: [ul], onClose: () => resolve(false),
          actions: [{ label: list.some((c) => c.level === 'block') ? '換過去' : '還是要存', primary: true, onClick: (m) => { m.close(true); resolve(true); } },
            { label: '取消', onClick: (m) => { m.close(true); resolve(false); } }],
        });
      });
    }
    function showUndo(text, undo) {
      dropUndo();
      const bar = el('div', 'wiz-undo');
      bar.setAttribute('role', 'status');
      bar.append(icon('check'), el('span', '', text));
      const b = el('button', 'btn btn-small wiz-undo-btn');
      b.type = 'button';
      b.textContent = '復原';
      b.addEventListener('click', async () => {
        dropUndo();
        try {
          const snap = await api('/api/settings');
          await api('/api/settings/apply', { rev: snap.rev, ops: undo });
          toast('ok', '復原了');
        } catch (e) { toast('err', '復原不了：' + e.message); }
      });
      const x = el('button', 'wiz-x');
      x.type = 'button';
      x.innerHTML = ICON('x');
      x.setAttribute('aria-label', '關掉這個提示');
      x.addEventListener('click', dropUndo);
      bar.append(b, x);
      core.layer().append(bar);
      undoBar = { el: bar, timer: setTimeout(dropUndo, 10000) };
    }
    function dropUndo() {
      if (!undoBar) return;
      clearTimeout(undoBar.timer);
      undoBar.el.remove();
      undoBar = null;
    }

    // ================================================================ 鍵盤、事件、每一格
    function trapTab(e) {
      const f = [...W.card.querySelectorAll('button, input, select, [tabindex]:not([tabindex="-1"])')]
        .filter((n) => !n.disabled && !n.hidden && n.offsetParent !== null);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i === f.length - 1 || i === -1)) { e.preventDefault(); f[0].focus(); }
    }
    function onKey(e) {
      if (!W) return false;
      if (document.body.classList.contains('has-modal')) return false;  // 對話框（存之前的確認）在上面：交給它
      if (e.key === 'Escape') {
        e.preventDefault();
        if (W.recorder) { api('/api/gestures/record/cancel', {}).catch(() => {}); W.recorder = null; render(); return true; }
        if (W.sub || W.same || W.step > 1) goBack(); else close();
        return true;
      }
      if (e.key === 'Tab') { trapTab(e); return true; }
      return true;  // 精靈開著：其他鍵都不給啟動器（數字不執行、C 不開鏡頭、打字不開搜尋）；輸入框照常打字
    }
    function onEvent(ev) {
      if (ev.type === 'gesture') sawGesture(ev);
      else if (ev.type === 'miss' && W && W.tryState && !W.tryState.seen) {
        if (MISS_SAY[ev.reason]) { W.tryState.miss = MISS_SAY[ev.reason]; liveText(); }
      } else if (ev.type === 'camera' && W && W.step === 4) {
        startTry();
        render();
      } else if (ev.type === 'recording' && W && W.recorder) {
        if (ev.state === 'cancelled') { W.recorder = null; W.error = ev.message || '錄製取消了'; render(); return; }
        if (ev.state === 'saved') return;
        Object.assign(W.recorder, { sample: ev.sample, total: ev.total || 5, message: ev.message || '', can_finish: !!ev.can_finish });
        const box = W.card.querySelector('.wiz-recbox');
        if (box) box.replaceWith(recorderBox());
      } else if (ev.type === 'config') {
        info = null;
        if (W && W.step === 3 && !W.busy) askPlan().then(() => { if (W && W.step === 3) render(); }).catch(() => {});
      }
    }
    function liveText() {
      const live = W && W.card.querySelector('.wiz-live');
      if (!live) return;
      const t = W.tryState || {};
      live.textContent = t.seen ? '' : [t.pose ? '現在看到：' + t.pose : '把手舉到鏡頭前', t.miss].filter(Boolean).join(' · ');
    }
    function frame() {
      if (!W || W.step !== 4) return;
      const cv = W.card.querySelector('.wiz-canvas');
      if (cv && camOn()) core.drawStage(cv, { labels: false });
      const fill = W.card.querySelector('.wiz-meter-fill');
      if (!fill || !W.tryState || W.tryState.seen) return;
      const gid = W.pick.gesture;
      let p = 0;
      let pose = '';
      ((((S.det || {}).lib) || {}).hands || []).forEach((x) => {
        if (!x.present || (W.hand !== 'any' && x.hand !== W.hand)) return;
        if (x.hold && x.hold.name === gid) p = Math.max(p, x.hold.progress || 0);
        if (W.pick.clutch && x.clutch) p = Math.max(p, x.clutch.state === 'armed' ? 1 : x.clutch.progress || 0);
        if (x.pose && !pose) pose = core.gestureMeta(x.pose).text;
      });
      fill.style.transform = 'scaleX(' + Math.min(1, p).toFixed(3) + ')';
      if (pose) W.tryState.attempted = true;
      if (pose !== W.tryState.pose) { W.tryState.pose = pose; liveText(); }
    }

    // ================================================================ 入口
    // 一疊最下面：你的球、內建工具組的球（kit.<組>）才有；GestureToy 自己的（ui.*、media.*）沒有
    function stackFoot(menu, foot) {
      if (!menu || !/^(kit\.[a-z0-9_-]+|(?!(ui|media|kit|sound|mouse)\.)[a-z0-9][a-z0-9_.-]*)$/.test(menu.id)) return;
      const b = el('button', 'wiz-addrow');
      b.type = 'button';
      b.append(icon('plus'), el('span', '', '新增到這裡'));
      b.setAttribute('aria-label', '新增一個工具到「' + menu.label + '」');
      b.addEventListener('click', () => open({ from: 'stack', clicks: 1,
        dest: { kind: menu.id.startsWith('kit.') ? 'kit' : 'menu', id: menu.id, label: menu.label } }));
      foot.append(b);
    }
    function settings(helpers) {
      h = helpers;
      return {
        homeTop(body) {
          const b = el('button', 'set-card wiz-entry');
          b.type = 'button';
          b.append(icon('plus', 'wiz-entry-ico'), el('b', '', '新增一個工具'), el('small', '', '貼網址、按快捷鍵、選檔案 → 給它一個手勢（4 步）'));
          b.disabled = h.readonly();
          b.addEventListener('click', () => open({ from: 'settings', clicks: 1, dest: { kind: 'none', id: '', label: '' } }));
          body.append(b);
        },
        menuTop(menu, body) {
          if (!menu || !menu.id) return;
          const b = el('button', 'btn btn-small wiz-menu-add');
          b.type = 'button';
          b.append(icon('plus'), document.createTextNode('新增到這裡（精靈）'));
          b.disabled = h.readonly();
          b.addEventListener('click', () => open({ from: 'settings', clicks: 1,
            dest: { kind: menu.id.startsWith('kit.') ? 'kit' : 'menu', id: menu.id, label: menu.label || '' } }));
          body.append(b);
        },
      };
    }
    function controlsTools(tools) {
      const b = el('button', 'btn btn-small btn-primary wiz-ctl-add');
      b.type = 'button';
      b.append(icon('plus'), document.createTextNode('把一個快捷鍵變成手勢'));
      b.addEventListener('click', () => open({ from: 'controls', kind: 'hotkey', clicks: 1, dest: { kind: 'none', id: '', label: '' } }));
      tools.prepend(b);
    }
    function sheetFoot(foot, closeSheet) {
      const b = el('button', 'btn btn-small wiz-sheet-add');
      b.type = 'button';
      b.append(icon('plus'), document.createTextNode('新增捷徑'));
      b.addEventListener('click', () => {
        if (typeof closeSheet === 'function') closeSheet();
        open({ from: 'sheet', clicks: 1, dest: { kind: 'none', id: '', label: '' } });
      });
      foot.prepend(b);
    }
    function searchEmpty(q, hits) {
      if (!q) return;
      hits.push({ kind: 'add', id: 'wizard', label: '＋ 新增「' + q + '」…', sub: '新增一個工具', icon: 'plus', color: '#22d3ee',
        run: () => open({ from: 'search', text: q, dest: { kind: 'none', id: '', label: '' } }) });
    }
    // 側邊欄有焦點時貼上網址或路徑、把網址或檔案拖進來（2.1）：只把字填進精靈，人按了才存
    function quiet() {
      return !W && S.visible && !!S.config && !BLOCKERS.some((c) => document.body.classList.contains(c));
    }
    document.addEventListener('paste', (e) => {
      if (typing(e.target)) return;
      const text = (e.clipboardData && e.clipboardData.getData('text')) || '';
      if (!classify(text)) return;
      if (W) { if (W.step === 1 && !W.sub) { e.preventDefault(); W.inputs += 1; takeText(text.trim()); } return; }
      if (!quiet()) return;
      e.preventDefault();
      open({ from: 'paste', text: text.trim(), inputs: 1 });
    });
    const dragKind = (e) => { const t = [...((e.dataTransfer && e.dataTransfer.types) || [])]; return t.includes('Files') || t.includes('text/uri-list'); };
    document.addEventListener('dragover', (e) => { if ((W || quiet()) && dragKind(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
    document.addEventListener('drop', (e) => {
      if (!dragKind(e) || !(W || quiet())) return;
      e.preventDefault();
      const dt = e.dataTransfer;
      if (W) { if (W.step === 1) dropped(dt); return; }
      const files = [...(dt.files || [])];  // DataTransfer 只在這一下有效：先拿出來
      const uri = dt.getData('text/uri-list') || dt.getData('text/plain') || '';
      open({ from: 'drop', inputs: 1 }).then(() => {
        if (!W) return;
        dropped({ files, getData: (k) => (k === 'text/uri-list' ? uri : k === 'text/plain' ? uri : '') });
      });
    });

    return {
      onKey, onEvent, frame, settings, stackFoot, controlsTools, sheetFoot, searchEmpty,
      applyState() { info = null; },
      // app.js 的 currentPanel()：開著＝「設定」（手勢只顯示、不執行、外殼不自動收）；試一次＝「練習場」（全部手勢都評估、只回報）
      panel() { return !W ? '' : W.step === 4 ? 'practice' : 'settings'; },
      openWizard: open,
      isOpen: () => !!W,
    };
  },
});
