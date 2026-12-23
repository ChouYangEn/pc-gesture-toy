// 設定畫面：讓每一顆球、每一個選項都變成你的。原生 JS，沒有框架。
//
//   window.GTSettings(core) → { open({view, edit, focus}), close(), isOpen(), onKey(e) }
//
// 跟 server 講話只有 /api/settings*（讀、寫、匯入匯出、備份、圖示、選檔）與 /api/gestures*（手勢目錄、錄自訂手勢）。
// 寫入一律是「一串修改」（ops）＋讀到的版本（rev）；server 用跟讀檔同一個驗證器檢查，不合格就整批不寫，
// 把問題列表回來，這裡原樣顯示。這個畫面**不執行任何東西**：「存檔並試跑」＝先存，再用 id 跑（POST /api/actions/{id}）。
//
// 設定檔來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。動畫是 CSS，prefers-reduced-motion 時不播。
'use strict';
(function () {
  const TYPES = [
    ['hotkey', '快捷鍵', 'keyboard'], ['command', 'CLI／程式', 'terminal'], ['url', '網址', 'globe'],
    ['open', '開啟', 'folder'], ['media', '媒體', 'music'], ['menu', '選單', 'stack'],
  ];
  const TYPE_NAME = { hotkey: '快捷鍵', command: 'CLI／程式', url: '網址', open: '開啟', menu: '選單', ui: 'GestureToy' };
  const MEDIA_KEYS = [
    ['playpause', '播放／暫停', 'play-pause'], ['prevtrack', '上一首', 'prev'], ['nexttrack', '下一首', 'next'],
    ['mediastop', '停止', 'stop'], ['volumeup', '大聲一點', 'volume-up'], ['volumedown', '小聲一點', 'volume-down'],
    ['mute', '靜音', 'mute'],
  ];
  const SWATCHES = ['#7c5cff', '#22d3ee', '#34d399', '#a3e635', '#fbbf24', '#fb923c', '#f472b6', '#e879f9', '#60a5fa', '#94a3b8'];
  const BROWSERS = [['default', '系統預設'], ['chrome', 'Chrome'], ['edge', 'Edge'], ['firefox', 'Firefox']];
  const MODES = [['capture', '顯示輸出', '跑完把輸出顯示在旁邊（git status 這種）'],
    ['detach', '開了就不管', '開一個程式（VS Code、記事本）'], ['console', '新主控台', '開一個新的黑色視窗']];
  // KeyboardEvent.code → 設定檔的按鍵名稱（platform/keys.py）
  const CODE_KEY = {
    Space: 'space', Enter: 'enter', Escape: 'esc', Tab: 'tab', Backspace: 'backspace', Delete: 'delete', Insert: 'insert',
    Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', ArrowLeft: 'left', ArrowRight: 'right',
    ArrowUp: 'up', ArrowDown: 'down', PrintScreen: 'printscreen', MediaPlayPause: 'playpause',
    MediaTrackNext: 'nexttrack', MediaTrackPrevious: 'prevtrack', MediaStop: 'mediastop', AudioVolumeMute: 'mute',
    AudioVolumeUp: 'volumeup', AudioVolumeDown: 'volumedown', Comma: 'comma', Period: 'period', Slash: 'slash',
    Minus: 'minus', Equal: 'equal', Semicolon: 'semicolon', Quote: 'quote', BracketLeft: 'bracketleft',
    BracketRight: 'bracketright', Backslash: 'backslash', Backquote: 'backquote',
  };

  window.GTSettings = function (core) {
    const { $, ICON, api, toast } = core;
    const el = core.el;
    const root = $('#settings');
    const body = $('#set-body');
    const foot = $('#set-foot');
    const title = $('#set-title');
    const backBtn = $('#set-back');

    let snap = null;          // GET /api/settings
    let byId = {};            // id → 設定檔裡的那一張表（原樣）
    let stack = [];           // [{view, …}]，最後一個是現在的畫面
    let gestures = null;      // GET /api/gestures（目錄、綁定、參數、錄製狀態）；null＝要重新讀
    let profiles = null;      // GET /api/settings/profiles
    let recording = null;     // 正在錄快捷鍵：{onKeys}
    let openNow = false;
    // 別的檔案加的設定頁：給它這裡的小零件（h），它回 {views, links, frame, onEvent}。
    //   0.3.0 的：lab.js（用手操作工具列、實驗室）→ perf.js → packs.js 一個包一個（window.GTSettingsExtra）；
    //   v0.4.0 的每一包：app.js 的 parts 的 settings(h)，多三個掛載點——homeTop(el)（設定首頁最上面）、
    //   menuTop(menu, el)（一顆球的設定頁、球的名字下面）、editExtra(v, el)（編輯一個動作、「進階」上面；改 v.draft）。
    let extra = null;
    function extras() {
      if (!extra) {
        const h = {
          core, el, btn, section, field, input, segmented, toggle, note, save, go, setTitle, body, foot,
          snap: () => snap, readonly: () => readonly(), current: () => stack[stack.length - 1] || {}, render: () => render(),
          reload: () => load(), // 別的端點寫了設定檔（擴充組的「加入這組」）：重讀 snapshot，版本才對得上
        };
        const all = [(window.GTSettingsExtra && window.GTSettingsExtra(h)) || {}];
        (core.parts ? core.parts.list() : []).forEach((p) => {
          if (typeof p.settings !== 'function') return;
          try { all.push(p.settings(h) || {}); } catch (e) { console.error('part ' + p.name + ' settings', e); }
        });
        const each = (name, args) => all.forEach((x) => {
          if (typeof x[name] !== 'function') return;
          try { x[name](...args); } catch (e) { console.error('settings ' + name, e); }
        });
        extra = {
          views: Object.assign({}, ...all.map((x) => x.views || {})),
          links: [].concat(...all.map((x) => x.links || [])),
          onEvent: (ev) => each('onEvent', [ev]),
          frame: (v) => each('frame', [v]),
          hook: (name, ...args) => each(name, args),
        };
      }
      return extra;
    }

    // ---------------------------------------------------------------- 小零件
    function btn(label, cls, onClick, icon, aria) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (icon) b.insertAdjacentHTML('afterbegin', ICON(icon));
      if (label) b.append(document.createTextNode(label));
      if (aria) b.setAttribute('aria-label', aria);
      if (aria && !label) b.title = aria;
      b.addEventListener('click', onClick);
      return b;
    }
    function iconBtn(icon, aria, onClick, cls) {
      const b = el('button', 'set-icon-btn ' + (cls || ''));
      b.type = 'button';
      b.innerHTML = ICON(icon);
      b.setAttribute('aria-label', aria);
      b.title = aria;
      b.addEventListener('click', (e) => { e.stopPropagation(); onClick(e); });
      return b;
    }
    function section(text, extra) {
      const h = el('h3', 'set-section', text);
      if (extra) h.append(extra);
      return h;
    }
    function field(label, input, help, id) {
      const wrap = el('div', 'set-field');
      const l = el('label', 'set-label', label);
      const fid = id || ('f-' + Math.random().toString(36).slice(2, 8));
      if (input.tagName && /^(INPUT|SELECT|TEXTAREA)$/.test(input.tagName)) { input.id = fid; l.htmlFor = fid; }
      wrap.append(l, input);
      if (help !== undefined && help !== null) wrap.append(el('small', 'set-help', help));
      return wrap;
    }
    function input(value, placeholder, type) {
      const i = el('input', 'set-input');
      i.type = type || 'text';
      i.value = value === undefined || value === null ? '' : String(value);
      if (placeholder) i.placeholder = placeholder;
      i.spellcheck = false;
      i.autocomplete = 'off';
      return i;
    }
    function select(options, value) {
      const s = el('select', 'set-input');
      options.forEach(([v, label, group]) => {
        const o = el('option', '', label);
        o.value = v;
        if (group) {
          let g = [...s.children].find((c) => c.tagName === 'OPTGROUP' && c.label === group);
          if (!g) { g = el('optgroup'); g.label = group; s.append(g); }
          g.append(o);
        } else s.append(o);
      });
      s.value = value;
      return s;
    }
    // 分段按鈕（像 iOS 的 segmented control）：一組 radio
    function segmented(options, value, onChange, name) {
      const g = el('div', 'set-seg');
      g.setAttribute('role', 'radiogroup');
      if (name) g.setAttribute('aria-label', name);
      options.forEach(([v, label, icon]) => {
        const b = el('button', 'set-seg-btn');
        b.type = 'button';
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', v === value ? 'true' : 'false');
        if (icon) b.innerHTML = ICON(icon);
        b.append(document.createTextNode(label));
        b.addEventListener('click', () => {
          g.querySelectorAll('.set-seg-btn').forEach((x) => x.setAttribute('aria-checked', 'false'));
          b.setAttribute('aria-checked', 'true');
          onChange(v);
        });
        g.append(b);
      });
      return g;
    }
    function toggle(label, on, onChange, help) {
      const row = el('label', 'set-toggle');
      const box = el('input');
      box.type = 'checkbox';
      box.checked = !!on;
      box.addEventListener('change', () => onChange(box.checked));
      const track = el('span', 'o-switch');
      track.append(el('span', 'o-switch-knob'));
      const t = el('span', 'set-toggle-text');
      t.append(el('b', '', label));
      if (help) t.append(el('small', '', help));
      row.append(box, track, t);
      return row;
    }
    function orbOf(a, cls) {
      const o = el('span', 'set-orb ' + (cls || ''));
      o.style.setProperty('--c', (a && a.color) || '#7c5cff');
      o.append(core.iconNode({ icon: (a && a.icon) || '', type: a && a.type }, 'set-orb-icon'));
      return o;
    }
    function typeOf(a) {
      if (!a) return '';
      if (a.type === 'hotkey' && (a.keys || []).length === 1 && MEDIA_KEYS.some((m) => m[0] === a.keys[0])) return 'media';
      return a.type;
    }
    function subOf(a) {
      if (!a) return '';
      if (a.type === 'menu') return '選單 · ' + (a.items || []).length + ' 項';
      if (a.type === 'hotkey') return (typeOf(a) === 'media' ? '媒體鍵 · ' : '快捷鍵 · ') + (a.keys || []).join(' + ');
      if (a.type === 'command') return 'CLI · ' + (a.argv || []).join(' ');
      if (a.type === 'url') {
        const extra = a.browser && a.browser !== 'default' ? '（' + a.browser + (a.profile ? ' · ' + a.profile : '') + (a.private ? ' · 無痕' : '') + '）' : '';
        return '網址 · ' + (a.url || '') + extra;
      }
      if (a.type === 'open') return '開啟 · ' + (a.path || '');
      return TYPE_NAME[a.type] || a.type;
    }
    function labelOf(id) {
      if (byId[id]) return byId[id].label;
      const b = (snap.builtin || []).find((x) => x.id === id);
      return b ? b.label : id;
    }
    // 名字 → id：英數的名字照著取（git-status），中文的名字用類型（url-2、menu-3）
    function slug(text, type) {
      const base = String(text || '').toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);
      const id = base.length >= 2 && /^[a-z0-9]/.test(base) ? base : (type || 'item');
      if (!byId[id] && !id.startsWith('ui.')) return id;
      for (let i = 2; ; i++) { const c = id + '-' + i; if (!byId[c]) return c; }
    }
    function parentsOf(id) {
      const out = [];
      if ((snap.launcher || []).includes(id)) out.push('launcher');
      Object.values(byId).forEach((a) => { if (a.type === 'menu' && (a.items || []).includes(id)) out.push(a.id); });
      return out;
    }
    function readonly() { return !snap || !snap.writable; }

    // ---------------------------------------------------------------- 讀與寫
    function setSnap(s) {
      snap = s;
      byId = {};
      (s.actions || []).forEach((a) => { byId[a.id] = a; });
    }
    function load() {
      return api('/api/settings').then(setSnap);
    }
    // 寫：成功→新的 snapshot、重畫現在的畫面；失敗→把 server 的問題列在 errBox（或 toast）
    function save(ops, okText, errBox) {
      if (readonly()) { toast('err', snap.reason || '現在不能改設定'); return Promise.resolve(false); }
      return fetch('/api/settings/apply', {
        method: 'POST',
        headers: { 'X-GestureToy-Token': core.token, 'Content-Type': 'application/json' },
        body: JSON.stringify({ rev: snap.rev, ops }),
      }).then((r) => r.json().then((d) => ({ r, d }))).then(({ r, d }) => {
        if (r.ok) {
          setSnap(d.settings);
          if (okText) toast('ok', okText);
          if (errBox) showProblems(errBox, []);
          return true;
        }
        const problems = d.problems && d.problems.length ? d.problems : [d.error || d.detail || r.statusText];
        if (r.status === 409) {
          toast('err', d.error || '設定檔在別的地方被改過了，已重新讀取');
          return load().then(() => { render(); return false; });
        }
        if (errBox) showProblems(errBox, problems, d.error);
        else toast('err', (d.error || '沒有存檔') + '：' + problems.map(plainProblem).join('；'));
        return false;
      }).catch((e) => { toast('err', '存不了：' + e.message); return false; });
    }
    // server 的驗證錯誤寫的是設定檔的鍵（「[gestures].arm_window：…」「[gestures.params]：motion.swipe_left.distance = 99：…」）：
    // 畫面上換成跟參數頁一樣的中文名字（PARAMS），手勢用它的名字；認不得的照原樣
    function plainProblem(p) {
      return String(p)
        .replace(/^\[gestures\.params\]：([\w.-]+)\.(\w+) = ([^：]*)：/, (m, gid, k, v) =>
          '「' + core.gestureMeta(gid).text + '」的「' + paramName(k) + '」＝' + v + '：')
        .replace(/^\[gestures\.params\]：([\w.-]+)：/, (m, gid) => '「' + core.gestureMeta(gid).text + '」：')
        .replace(/^\[gestures\]\.(\w+)：/, (m, k) => '手勢的「' + paramName(k) + '」：');
    }
    function showProblems(box, problems, head) {
      box.textContent = '';
      box.hidden = !problems.length;
      if (!problems.length) return;
      box.append(el('b', '', head || '沒有存檔，因為：'));
      const ul = el('ul');
      problems.forEach((p) => ul.append(el('li', '', plainProblem(p))));
      box.append(ul);
      box.scrollIntoView({ block: 'nearest', behavior: core.reduceMotion.matches ? 'auto' : 'smooth' });
    }

    // ---------------------------------------------------------------- 換畫面
    function go(view, dir) {
      if (dir === 'back') stack.pop(); else if (dir === 'replace') { stack.pop(); stack.push(view); } else stack.push(view);
      render(dir === 'back' ? 'back' : 'fwd');
    }
    function back() {
      if (recording) { stopRecording(); return; }
      if (stack.length > 1) go(null, 'back'); else close();
    }
    function render(dir) {
      const v = stack[stack.length - 1];
      if (!v || !snap) return;
      body.textContent = '';
      foot.textContent = '';
      foot.hidden = true;
      backBtn.hidden = stack.length <= 1;
      root.dataset.view = v.view;
      const views = { home: viewHome, menu: viewMenu, edit: viewEdit, icons: viewIcons, bindings: viewGestures,
        gestures: viewGestures, gesture: viewGesture, record: viewRecord,
        data: viewData, importPreview: viewImport, loose: viewLoose, shell: viewShell, ...(extras().views || {}) };
      (views[v.view] || viewHome)(v);
      body.classList.remove('slide-fwd', 'slide-back');
      if (dir) { void body.offsetWidth; body.classList.add(dir === 'back' ? 'slide-back' : 'slide-fwd'); }
      body.scrollTop = v.scroll || 0;
    }
    function setTitle(t) { title.textContent = t; }

    // ---------------------------------------------------------------- 首頁：右邊的球
    function viewHome() {
      setTitle('設定');
      if (readonly()) body.append(note(snap.reason, 'warn'));
      const intro = el('div', 'set-card set-intro');
      intro.append(el('b', '', '每一顆球、每一個選項都是你的'),
        el('small', '', '改完按「儲存」馬上生效。每次存檔前會先備份；設定檔在 ' + snap.path + '。'));
      body.append(intro);
      extras().hook('homeTop', body); // v0.4.0：例如「0.4.0 有做好的工具組：[看看]」（P5）

      body.append(section('右邊的球', el('span', 'set-count', snap.launcher.length + ' 顆')));
      const list = el('ol', 'set-list');
      snap.launcher.forEach((id, i) => list.append(itemRow(id, i, snap.launcher, (ids) => save([{ op: 'set_launcher', items: ids }], '已重新排列'))));
      sortable(list, (ids) => save([{ op: 'set_launcher', items: ids }], '已重新排列').then(render));
      body.append(list);
      const add = btn('新增一顆球', 'btn-primary set-add', () => newOrb(), 'plus');
      add.disabled = readonly();
      body.append(add);

      body.append(section('更多'));
      const more = el('div', 'set-list set-links');
      more.append(
        linkRow('hand', '手勢', '基本手勢、手指組合滑動、自己錄的：綁動作、分左右手、門檻', () => go({ view: 'gestures' })),
        linkRow('sidebar', '浮動與收起', '貼在右邊、滑鼠碰邊緣展開、系統匣', () => go({ view: 'shell' })),
        linkRow('download', '匯入／匯出、備份', '分享一整組、還原到之前的樣子', () => go({ view: 'data' })),
      );
      (extras().links || []).forEach((l) => more.append(linkRow(l.icon, l.label, l.sub, () => go({ view: l.view }))));
      const loose = looseIds();
      if (loose.length) more.append(linkRow('box', '沒有放在任何球裡的', loose.length + ' 個動作（手勢可以綁它們）', () => go({ view: 'loose' })));
      body.append(more);
    }
    function note(text, tone) {
      const n = el('div', 'set-note' + (tone ? ' tone-' + tone : ''));
      n.innerHTML = ICON(tone === 'warn' ? 'lock' : 'spark');
      n.append(el('span', '', text));
      return n;
    }
    function linkRow(icon, label, sub, onClick) {
      const b = el('button', 'set-item set-link');
      b.type = 'button';
      const o = el('span', 'set-orb is-plain');
      o.innerHTML = ICON(icon);
      const t = el('span', 'set-item-text');
      t.append(el('b', '', label), el('small', '', sub));
      const chev = el('span', 'set-chev');
      chev.innerHTML = ICON('chevron');
      b.append(o, t, chev);
      b.addEventListener('click', onClick);
      return b;
    }
    // 一列：拖拉把手、球、名字、上下移、（選單）往下一層
    function itemRow(id, i, ids, commit, extra) {
      const a = byId[id] || { id, label: labelOf(id), type: 'ui', icon: 'grid' };
      const li = el('li', 'set-item');
      li.dataset.id = id;
      const handle = el('span', 'set-handle');
      handle.innerHTML = ICON('drag');
      handle.setAttribute('aria-hidden', 'true');
      const main = el('button', 'set-item-main');
      main.type = 'button';
      const t = el('span', 'set-item-text');
      t.append(el('b', '', a.label || id), el('small', '', subOf(a)));
      main.append(orbOf(a), t);
      main.addEventListener('click', () => openItem(id));
      main.addEventListener('contextmenu', (e) => { e.preventDefault(); go({ view: 'edit', id }); });
      const tools = el('span', 'set-item-tools');
      const up = iconBtn('chevron-up', '往上移', () => commit(move(ids, i, -1)));
      const down = iconBtn('chevron-down', '往下移', () => commit(move(ids, i, 1)));
      up.disabled = i === 0 || readonly();
      down.disabled = i === ids.length - 1 || readonly();
      tools.append(up, down);
      if (extra) tools.append(extra);
      li.append(handle, main, tools);
      return li;
    }
    function move(ids, i, d) {
      const out = ids.slice();
      const j = i + d;
      [out[i], out[j]] = [out[j], out[i]];
      return out;
    }
    function openItem(id) {
      const a = byId[id];
      if (a && a.type === 'menu') go({ view: 'menu', id }); else if (a) go({ view: 'edit', id });
    }
    function newOrb() {
      const m = core.modal({
        title: '新增一顆球', icon: 'plus',
        body: [el('p', 'modal-text', '一顆球可以是一組選項（點了往左展開），也可以是一個動作（點了直接執行）。')],
        actions: [
          { label: '取消' },
          { label: '一個動作', onClick: () => { m.close(); go({ view: 'edit', id: null, parent: 'launcher', type: 'url' }); } },
          { label: '一組選項', primary: true, onClick: () => { m.close(); go({ view: 'edit', id: null, parent: 'launcher', type: 'menu' }); } },
        ],
      });
    }
    function looseIds() {
      const used = new Set(snap.launcher);
      Object.values(byId).forEach((a) => { if (a.type === 'menu') (a.items || []).forEach((x) => used.add(x)); });
      return Object.keys(byId).filter((id) => !used.has(id));
    }

    // ---------------------------------------------------------------- 一顆球（選單）裡面
    function viewMenu(v) {
      const m = byId[v.id];
      if (!m) { go(null, 'back'); return; }
      setTitle(m.label);
      const head = el('div', 'set-card set-menu-head');
      head.style.setProperty('--c', m.color || '#7c5cff');
      const t = el('div', 'set-item-text');
      t.append(el('b', '', m.label), el('small', '', [m.hint, (m.items || []).length + ' 項', '點一列改它'].filter(Boolean).join(' · ')));
      const edit = btn('外觀', 'btn-small', () => go({ view: 'edit', id: m.id }), 'pencil');
      head.append(orbOf(m, 'is-big'), t, edit);
      body.append(head);
      extras().hook('menuTop', m, body); // v0.4.0：內建工具組的四顆鍵（P5）等
      const items = m.items || [];
      const commit = (ids) => save([{ op: 'set_items', id: m.id, items: ids }], '已重新排列').then(() => render());
      if (!items.length) body.append(note('這顆球還沒有東西。按下面的「新增項目」放一個進來。'));
      const list = el('ol', 'set-list');
      items.forEach((id, i) => list.append(itemRow(id, i, items, commit, iconBtn('box', '移到另一顆球、拿掉、刪除…', () => itemMenu(m, id)))));
      sortable(list, commit);
      body.append(list);
      const add = btn('新增項目', 'btn-primary set-add', () => go({ view: 'edit', id: null, parent: m.id, type: 'url' }), 'plus');
      add.disabled = readonly() || items.length >= snap.limits.items;
      body.append(add);
    }
    function menuTargets(except) {
      return [['launcher', '右邊（當成一顆球）']].concat(Object.values(byId).filter((a) => a.type === 'menu' && a.id !== except)
        .map((a) => [a.id, a.label]));
    }
    function itemMenu(menu, id) {
      const a = byId[id] || { label: labelOf(id) };
      const sel = select(menuTargets(menu.id).filter(([t]) => t !== id), menu.id);
      const m = core.modal({
        title: a.label, icon: 'box',
        body: [field('移到', sel, '同一個東西可以放在好幾顆球裡；這裡是「搬過去」。')],
        actions: [
          { label: '從這顆球拿掉', onClick: () => { m.close(); save([{ op: 'set_items', id: menu.id, items: menu.items.filter((x) => x !== id) }], '拿掉了（動作還在，可以在「沒有放在任何球裡的」找到）').then(() => render()); } },
          { label: '刪除', danger: true, onClick: () => { m.close(); confirmDelete(id); } },
          { label: '搬過去', primary: true, onClick: () => {
            m.close();
            const to = sel.value;
            if (to === menu.id) return;
            const ops = [{ op: 'set_items', id: menu.id, items: menu.items.filter((x) => x !== id) }];
            if (to === 'launcher') ops.push({ op: 'set_launcher', items: snap.launcher.filter((x) => x !== id).concat([id]) });
            else ops.push({ op: 'set_items', id: to, items: (byId[to].items || []).filter((x) => x !== id).concat([id]) });
            save(ops, '搬到「' + (to === 'launcher' ? '右邊' : byId[to].label) + '」了').then(() => render());
          } },
        ],
      });
    }
    function confirmDelete(id, after) {
      const a = byId[id];
      const used = parentsOf(id).map((p) => (p === 'launcher' ? '右邊' : byId[p].label));
      const bound = Object.entries(snap.bindings).filter(([, v]) => v === id).map(([g]) => g);
      const lines = [el('p', 'modal-text', '「' + a.label + '」會從設定檔刪掉' + (used.length ? '，也會從 ' + used.join('、') + ' 拿掉' : '') + '。')];
      if (bound.length) lines.push(el('p', 'modal-note', '手勢 ' + bound.join('、') + ' 綁著它，會變成沒有綁定。'));
      if (a.type === 'menu' && (a.items || []).length) lines.push(el('p', 'modal-note', '裡面的 ' + a.items.length + ' 個項目不會刪，只是不在這顆球裡了。'));
      lines.push(el('p', 'modal-note', '存檔前會先備份，改變主意可以在「匯入／匯出、備份」還原。'));
      const m = core.modal({
        title: '刪除「' + a.label + '」？', icon: 'trash', tone: 'err', body: lines,
        actions: [{ label: '取消' }, { label: '刪除', danger: true, onClick: () => {
          m.close();
          save([{ op: 'delete_action', id }], '刪掉了').then((ok) => { if (ok) { if (after) after(); else render(); } });
        } }],
      });
    }
    function viewLoose() {
      setTitle('沒有放在任何球裡的');
      body.append(note('這些動作還在設定檔裡，但不在右邊、也不在任何選單裡。可以把它們放進一顆球，或讓手勢直接綁它們。'));
      const list = el('ol', 'set-list');
      looseIds().forEach((id, i, ids) => list.append(itemRow(id, i, ids, () => {}, iconBtn('box', '放進一顆球', () => {
        const sel = select(menuTargets(id), 'launcher');
        const m = core.modal({ title: '放進…', icon: 'box', body: [field('放進', sel)], actions: [{ label: '取消' }, {
          label: '放進去', primary: true, onClick: () => {
            m.close();
            const to = sel.value;
            const op = to === 'launcher' ? { op: 'set_launcher', items: snap.launcher.concat([id]) }
              : { op: 'set_items', id: to, items: (byId[to].items || []).concat([id]) };
            save([op], '放好了').then(() => render());
          } }] });
      }))));
      list.querySelectorAll('.set-item-tools .set-icon-btn:not(:last-child)').forEach((b) => { b.hidden = true; });
      list.querySelectorAll('.set-handle').forEach((h) => { h.hidden = true; });
      body.append(list);
    }

    // ---------------------------------------------------------------- 拖拉排序（指標事件；鍵盤用上下移的按鈕）
    function sortable(list, onDrop) {
      list.addEventListener('pointerdown', (e) => {
        const h = e.target.closest('.set-handle');
        if (!h || readonly() || e.button !== 0) return;
        const item = h.closest('.set-item');
        e.preventDefault();
        h.setPointerCapture(e.pointerId);
        const before = [...list.children].map((c) => c.dataset.id);
        let startY = e.clientY;
        item.classList.add('is-dragging');
        list.classList.add('is-sorting');
        const onMove = (ev) => {
          const dy = ev.clientY - startY;
          item.style.transform = 'translateY(' + dy + 'px)';
          const r = item.getBoundingClientRect();
          const mid = r.top + r.height / 2;
          const prev = item.previousElementSibling;
          const next = item.nextElementSibling;
          if (prev && mid < prev.getBoundingClientRect().top + prev.offsetHeight / 2) {
            const top = item.offsetTop;
            list.insertBefore(item, prev);
            startY += item.offsetTop - top;
            item.style.transform = 'translateY(' + (ev.clientY - startY) + 'px)';
          } else if (next && mid > next.getBoundingClientRect().top + next.offsetHeight / 2) {
            const top = item.offsetTop;
            list.insertBefore(next, item);
            startY += item.offsetTop - top;
            item.style.transform = 'translateY(' + (ev.clientY - startY) + 'px)';
          }
        };
        const onUp = () => {
          h.removeEventListener('pointermove', onMove);
          h.removeEventListener('pointerup', onUp);
          h.removeEventListener('pointercancel', onUp);
          item.classList.remove('is-dragging');
          list.classList.remove('is-sorting');
          item.style.transform = '';
          const after = [...list.children].map((c) => c.dataset.id);
          if (after.join('\n') !== before.join('\n')) onDrop(after);
        };
        h.addEventListener('pointermove', onMove);
        h.addEventListener('pointerup', onUp);
        h.addEventListener('pointercancel', onUp);
      });
    }

    // ---------------------------------------------------------------- 編輯一個項目
    function viewEdit(v) {
      const existing = v.id ? byId[v.id] : null;
      if (v.id && !existing) { go(null, 'back'); return; }
      // 草稿：第一次進來時從設定檔複製；換到圖示頁再回來時保留
      if (!v.draft) {
        v.draft = existing ? JSON.parse(JSON.stringify(existing)) : {
          id: '', type: v.type === 'media' ? 'hotkey' : (v.type || 'url'), label: '', icon: '', color: SWATCHES[(Object.keys(byId).length) % SWATCHES.length],
          items: [], argv: [], keys: [], url: 'https://', mode: 'detach',
        };
        v.kind = existing ? typeOf(existing) : (v.type || 'url');
        v.mediaMode = v.kind === 'media' ? 'keys' : 'keys';
        if (!existing && v.kind === 'media') { v.draft.keys = ['playpause']; v.draft.icon = 'play-pause'; v.draft.label = '播放／暫停'; }
      }
      const d = v.draft;
      setTitle(existing ? '編輯「' + existing.label + '」' : (v.parent === 'launcher' ? '新的一顆球' : '新的項目'));
      const errBox = el('div', 'set-errors');
      errBox.hidden = true;

      // 預覽：跟右邊那一疊長得一樣的一列
      const previewWrap = el('div', 'set-preview-wrap');
      const preview = el('div', 'set-preview');
      previewWrap.append(preview);
      const pOrb = orbOf(d);
      const pText = el('span', 'set-item-text');
      const pLabel = el('b', '', d.label || '（還沒取名字）');
      const pSub = el('small', '', subOf(asAction(v)));
      pText.append(pLabel, pSub);
      preview.append(pOrb, pText);
      const refresh = () => {
        const a = asAction(v);
        preview.firstChild.replaceWith(orbOf(a));
        pLabel.textContent = a.label || '（還沒取名字）';
        pSub.textContent = subOf(a);
      };
      body.append(previewWrap);

      // ---- 基本
      body.append(section('名字與外觀'));
      const name = input(d.label, '例如：工作信箱');
      name.maxLength = 40;
      name.addEventListener('input', () => { d.label = name.value; refresh(); });
      body.append(field('名稱', name));
      const look = el('div', 'set-look');
      const iconPick = el('button', 'set-icon-pick');
      iconPick.type = 'button';
      iconPick.append(orbOf(d), el('span', '', '換圖示'));
      iconPick.addEventListener('click', () => { v.scroll = body.scrollTop; go({ view: 'icons', target: v }); });
      const sw = el('div', 'set-swatches');
      sw.setAttribute('role', 'radiogroup');
      sw.setAttribute('aria-label', '顏色');
      const custom = el('input', 'set-color');
      custom.type = 'color';
      custom.value = /^#[0-9a-f]{6}$/i.test(d.color || '') ? d.color : '#7c5cff';
      custom.setAttribute('aria-label', '自己選顏色');
      const paint = () => sw.querySelectorAll('.set-swatch').forEach((b) => b.setAttribute('aria-checked', b.dataset.c === (d.color || '').toLowerCase() ? 'true' : 'false'));
      SWATCHES.forEach((c) => {
        const b = el('button', 'set-swatch');
        b.type = 'button';
        b.dataset.c = c;
        b.style.setProperty('--c', c);
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-label', c);
        b.addEventListener('click', () => { d.color = c; custom.value = c; paint(); refresh(); iconPick.firstChild.replaceWith(orbOf(d)); });
        sw.append(b);
      });
      custom.addEventListener('input', () => { d.color = custom.value; paint(); refresh(); iconPick.firstChild.replaceWith(orbOf(d)); });
      sw.append(custom);
      paint();
      look.append(iconPick, sw);
      body.append(look);

      // ---- 類型
      body.append(section('做什麼'));
      const typeBox = el('div', 'set-type-form');
      const kinds = existing && existing.type === 'menu' ? TYPES.filter((x) => x[0] === 'menu')
        : TYPES.filter((x) => x[0] !== 'menu' || !existing);
      const typeSeg = segmented(kinds.map(([k, label, icon]) => [k, label, icon]), v.kind, (k) => {
        v.kind = k;
        if (k === 'media') { d.type = 'hotkey'; if (!(d.keys || []).length) d.keys = ['playpause']; }
        else d.type = k;
        drawType();
        refresh();
      }, '類型');
      typeSeg.classList.add('is-grid');
      body.append(typeSeg, typeBox);
      function drawType() {
        typeBox.textContent = '';
        const draw = { hotkey: formHotkey, command: formCommand, url: formUrl, open: formOpen, media: formMedia, menu: formMenu }[v.kind];
        draw(typeBox, v, refresh);
      }
      drawType();

      // ---- 進階
      const adv = el('details', 'set-adv');
      adv.append(el('summary', '', '進階：說明、分類、id'));
      const hint = input(d.hint, '滑鼠停在上面時的說明');
      hint.addEventListener('input', () => { d.hint = hint.value; });
      const cat = input(d.category, '例如：工作');
      cat.addEventListener('input', () => { d.category = cat.value; });
      const idIn = input(d.id, existing ? '' : '不填就照名字自動取');
      idIn.addEventListener('input', () => { d.id = idIn.value.trim(); });
      adv.append(field('說明', hint), field('分類', cat),
        field('id', idIn, '小寫英數與 - _ .；手勢綁定與選單用它找這個動作。改了會一起改所有用到它的地方。'));
      extras().hook('editExtra', v, body); // v0.4.0：執行之後（P5）、不要記下我用過這個（P11）…（改 v.draft）
      body.append(adv, errBox);

      // ---- 底下的按鈕
      foot.hidden = false;
      if (existing) foot.append(btn('刪除', 'btn-danger', () => confirmDelete(existing.id, () => go(null, 'back')), 'trash'));
      foot.append(el('span', 'set-foot-gap'));
      foot.append(btn('取消', 'btn-ghost', () => back()));
      if (v.kind !== 'menu') foot.append(btn('存檔並試跑', '', () => commitEdit(v, errBox, true), 'play'));
      foot.append(btn('儲存', 'btn-primary', () => commitEdit(v, errBox, false), 'check'));
      foot.querySelectorAll('button').forEach((b) => { if (readonly() && !/取消/.test(b.textContent)) b.disabled = true; });
      if (v.focus) {
        const target = body.querySelector('[data-focus="' + v.focus + '"]');
        if (target) setTimeout(() => { target.focus(); target.select && target.select(); }, 60);
        v.focus = null;
      } else if (!existing) setTimeout(() => name.focus(), 60);
    }
    // v0.4.0 每個動作都可以有的欄位（config.COMMON_FIELDS）：草稿裡有就帶著（設定檔手寫的也不會因為在這裡改了名字就不見）
    const ACTION_EXTRA = ['after_run', 'no_history', 'locked'];
    // 草稿 → 要送給 server 的動作（只放這個類型用得到的欄位）
    function asAction(v) {
      const d = v.draft;
      const kind = v.kind;
      const a = { id: d.id, label: (d.label || '').trim(), icon: d.icon || '', color: d.color || '', hint: d.hint || '', category: d.category || '' };
      ACTION_EXTRA.forEach((k) => { if (d[k] !== undefined) a[k] = d[k]; });
      if (kind === 'menu') return Object.assign(a, { type: 'menu', items: d.items || [] });
      if (kind === 'hotkey') return Object.assign(a, { type: 'hotkey', keys: d.keys || [], hide_first: !!d.hide_first });
      if (kind === 'media' && v.mediaMode === 'keys') return Object.assign(a, { type: 'hotkey', keys: d.keys || [] });
      if (kind === 'command') {
        return Object.assign(a, { type: 'command', argv: (d.argv || []).filter((x, i) => i === 0 || x !== ''), cwd: d.cwd || '',
          mode: d.mode || 'capture', timeout: d.mode === 'capture' ? Number(d.timeout || 15) : undefined,
          encoding: d.encoding || 'utf-8' });
      }
      if (kind === 'url' || (kind === 'media' && v.mediaMode === 'url')) {
        const b = d.browser || 'default';
        return Object.assign(a, { type: 'url', url: (d.url || '').trim(), browser: b,
          profile: b === 'default' ? '' : d.profile || '', private: b === 'default' ? false : !!d.private });
      }
      return Object.assign(a, { type: 'open', path: (d.path || '').trim(), source: d.source || undefined });
    }
    function commitEdit(v, errBox, andRun) {
      const existing = v.id ? byId[v.id] : null;
      const a = asAction(v);
      if (!a.label) { showProblems(errBox, ['名稱不能是空的']); return; }
      if (!a.id) a.id = existing ? existing.id : slug(a.label, a.type);
      const ops = [{ op: 'put_action', action: a }];
      if (existing && existing.id !== a.id) ops[0].rename_from = existing.id;
      if (!existing) {
        if (v.parent === 'launcher') ops.push({ op: 'set_launcher', items: snap.launcher.concat([a.id]) });
        else if (v.parent && byId[v.parent]) ops.push({ op: 'set_items', id: v.parent, items: (byId[v.parent].items || []).concat([a.id]) });
      }
      save(ops, existing ? '已儲存「' + a.label + '」' : '已新增「' + a.label + '」', errBox).then((ok) => {
        if (!ok) return;
        if (andRun) {
          core.run(a.id);
          v.id = a.id;
          v.draft = null;
          go(v, 'replace');
          return;
        }
        if (!existing && a.type === 'menu') { go({ view: 'menu', id: a.id }, 'replace'); return; }
        go(null, 'back');
      });
    }

    // ---- 各類型的表單
    function formHotkey(box, v, refresh) {
      const d = v.draft;
      const chips = el('div', 'set-keys');
      const draw = () => {
        chips.textContent = '';
        if (!(d.keys || []).length) chips.append(el('span', 'set-help', '還沒有按鍵'));
        (d.keys || []).forEach((k, i) => { if (i) chips.append('+'); chips.append(el('kbd', '', k)); });
      };
      draw();
      const manual = input((d.keys || []).join(' + '), 'ctrl + win + right');
      manual.dataset.focus = 'keys';
      manual.addEventListener('input', () => {
        d.keys = manual.value.split(/[+\s,]+/).map((x) => x.trim().toLowerCase()).filter(Boolean);
        draw();
        refresh();
      });
      const rec = btn('按下組合鍵', 'btn-small set-rec', () => {
        if (recording) { stopRecording(); return; }
        rec.classList.add('is-recording');
        rec.lastChild.textContent = '現在按…（Esc 取消）';
        recording = {
          onKeys(keys) {
            d.keys = keys;
            manual.value = keys.join(' + ');
            draw();
            refresh();
          },
          done() { rec.classList.remove('is-recording'); rec.lastChild.textContent = '按下組合鍵'; },
        };
      }, 'keyboard');
      const row = el('div', 'set-row');
      row.append(chips, rec);
      box.append(field('按鍵', row), field('或直接打', manual,
        '用 + 隔開：ctrl alt shift win、a–z、0–9、f1–f24、left right up down、enter esc tab space…（Win 鍵的組合瀏覽器錄不到，用打的）'));
      box.append(toggle('先收起選單再送', d.hide_first, (on) => { d.hide_first = on; },
        '從選單按的時候，先把 GestureToy 收起來，快捷鍵才會送到你原本的視窗（截圖、工作檢視這種）'));
    }
    function stopRecording() {
      if (!recording) return;
      const r = recording;
      recording = null;
      r.done();
    }
    function onRecordKey(e) {
      e.preventDefault();
      e.stopPropagation();
      if (e.key === 'Escape' && !e.ctrlKey && !e.altKey && !e.shiftKey) { stopRecording(); return; }
      const mods = [];
      if (e.ctrlKey) mods.push('ctrl');
      if (e.altKey) mods.push('alt');
      if (e.shiftKey) mods.push('shift');
      if (e.metaKey) mods.push('win');
      let main = CODE_KEY[e.code];
      if (!main && /^Key[A-Z]$/.test(e.code)) main = e.code.slice(3).toLowerCase();
      if (!main && /^Digit\d$/.test(e.code)) main = e.code.slice(5);
      if (!main && /^F\d{1,2}$/.test(e.code)) main = e.code.toLowerCase();
      if (!main) return; // 只按了修飾鍵：等主鍵
      recording.onKeys(mods.concat([main]));
      stopRecording();
    }
    function formCommand(box, v, refresh) {
      const d = v.draft;
      if (!d.argv || !d.argv.length) d.argv = [''];
      const prog = input(d.argv[0], 'git、code、C:/tools/app.exe');
      prog.dataset.focus = 'program';
      prog.addEventListener('input', () => { d.argv[0] = prog.value; refresh(); });
      const progRow = el('div', 'set-row');
      progRow.append(prog, browseBtn('program', (p) => { prog.value = p; d.argv[0] = p; refresh(); }));
      box.append(field('程式', progRow, 'PATH 裡找得到的名字（git、code、npm）或完整路徑'));
      // 參數：一格一個，絕不拼成一串交給 shell
      const args = el('ol', 'set-args');
      const drawArgs = () => {
        args.textContent = '';
        d.argv.slice(1).forEach((val, k) => {
          const i = k + 1;
          const li = el('li', 'set-arg');
          const inp = input(val, '一個參數');
          inp.setAttribute('aria-label', '第 ' + i + ' 個參數');
          inp.addEventListener('input', () => { d.argv[i] = inp.value; refresh(); });
          const up = iconBtn('chevron-up', '往上移', () => { if (i > 1) { [d.argv[i - 1], d.argv[i]] = [d.argv[i], d.argv[i - 1]]; drawArgs(); refresh(); } });
          up.disabled = i === 1;
          const rm = iconBtn('x', '拿掉這個參數', () => { d.argv.splice(i, 1); drawArgs(); refresh(); });
          li.append(el('span', 'set-arg-n', String(i)), inp, up, rm);
          args.append(li);
        });
      };
      drawArgs();
      const addArg = btn('加一個參數', 'btn-small', () => { d.argv.push(''); drawArgs(); args.lastChild.querySelector('input').focus(); }, 'plus');
      const argWrap = el('div', 'set-field');
      argWrap.append(el('span', 'set-label', '參數（一格一個）'), args, addArg,
        el('small', 'set-help', '不會經過 shell：&&、|、> 都不會作用。真的需要的話，程式寫 cmd、第一個參數寫 /c。'));
      box.append(argWrap);
      const cwd = input(d.cwd, 'C:/work/sandbox-app（可以不填）');
      cwd.addEventListener('input', () => { d.cwd = cwd.value; });
      const cwdRow = el('div', 'set-row');
      cwdRow.append(cwd, browseBtn('folder', (p) => { cwd.value = p; d.cwd = p; }));
      box.append(field('在哪個資料夾跑', cwdRow));
      const timeout = input(d.timeout || 15, '', 'number');
      timeout.min = '1';
      timeout.max = '600';
      timeout.addEventListener('input', () => { d.timeout = Number(timeout.value); });
      const timeoutField = field('最多跑幾秒', timeout);
      const enc = select([['utf-8', 'UTF-8（大部分的工具）'], ['cp950', 'cp950（舊的中文 Windows 工具）']], d.encoding || 'utf-8');
      enc.addEventListener('change', () => { d.encoding = enc.value; });
      const encField = field('輸出的編碼', enc);
      const modeHelp = el('small', 'set-help', '');
      const syncMode = () => {
        const m = MODES.find((x) => x[0] === (d.mode || 'capture'));
        modeHelp.textContent = m ? m[2] : '';
        timeoutField.hidden = encField.hidden = d.mode !== 'capture';
      };
      const modeWrap = el('div', 'set-field');
      modeWrap.append(el('span', 'set-label', '怎麼跑'), segmented(MODES.map(([k, l]) => [k, l]), d.mode || 'capture', (k) => { d.mode = k; syncMode(); refresh(); }, '怎麼跑'), modeHelp);
      box.append(modeWrap, timeoutField, encField);
      syncMode();
    }
    function browseBtn(kind, onPath) {
      return btn('瀏覽…', 'btn-small', () => {
        api('/api/settings/browse', { kind }).then((r) => { if (r.path) onPath(r.path); })
          .catch((e) => toast('err', e.message));
      }, 'folder');
    }
    function formUrl(box, v, refresh) {
      const d = v.draft;
      const url = input(d.url, 'https://…', 'url');
      url.dataset.focus = 'url';
      url.addEventListener('input', () => { d.url = url.value; refresh(); });
      box.append(field('網址', url, '影片、播放清單、網頁都可以；ms-settings: 這種也行（那就不要選瀏覽器）'));
      const browser = select(BROWSERS, d.browser || 'default');
      const prof = select([['', '（不指定）']], d.profile || '');
      const profField = field('用哪個帳號', prof, '');
      const privWrap = el('div', 'set-field');
      const privHelp = el('small', 'set-help', '');
      const syncPriv = () => {
        privHelp.textContent = d.private
          ? '無痕：不帶登入、不留紀錄。選了帳號的話，會用那個帳號的書籤與擴充功能，但不會帶著它的登入（瀏覽器的規則）。'
          : '有痕：照平常一樣，帶著那個帳號的登入與紀錄。';
      };
      privWrap.append(el('span', 'set-label', '視窗'), segmented([['normal', '有痕（帶登入）'], ['private', '無痕']], d.private ? 'private' : 'normal',
        (k) => { d.private = k === 'private'; syncPriv(); refresh(); }, '視窗'), privHelp);
      syncPriv();
      const sync = () => {
        const b = d.browser || 'default';
        const named = b !== 'default';
        profField.hidden = privWrap.hidden = !named;
        prof.textContent = '';
        prof.append(Object.assign(el('option', '', '（不指定：上次用的那個）'), { value: '' }));
        if (!named) return;
        const help = profField.querySelector('.set-help');
        const info = profiles && profiles[b];
        if (!info) { help.textContent = '讀取帳號中…'; loadProfiles().then(sync); return; }
        (info.profiles || []).forEach((p) => {
          const o = el('option', '', p.name && p.name !== p.profile ? p.name + '（' + p.profile + '）' : p.profile);
          o.value = p.profile;
          prof.append(o);
        });
        if (d.profile && ![...prof.options].some((o) => o.value === d.profile)) {
          prof.append(Object.assign(el('option', '', d.profile + '（這台電腦上找不到）'), { value: d.profile }));
        }
        prof.value = d.profile || '';
        help.textContent = info.found ? '存的是資料夾名（' + (b === 'firefox' ? '設定檔名稱' : 'Default、Profile 1…') + '），不是信箱'
          : (info.problem || '找不到') + '：可以先不指定';
      };
      browser.addEventListener('change', () => { d.browser = browser.value; if (browser.value === 'default') { d.profile = ''; d.private = false; } sync(); refresh(); });
      prof.addEventListener('change', () => { d.profile = prof.value; refresh(); });
      box.append(field('用哪個瀏覽器', browser), profField, privWrap);
      sync();
    }
    function loadProfiles() {
      return api('/api/settings/profiles').then((r) => { profiles = r.browsers; }).catch(() => { profiles = {}; });
    }
    function formOpen(box, v, refresh) {
      const d = v.draft;
      const path = input(d.path, 'C:/work、~、%USERPROFILE%/Downloads、C:/Tools/app.exe');
      path.dataset.focus = 'path';
      path.addEventListener('input', () => { d.path = path.value; refresh(); });
      const row = el('div', 'set-row');
      row.append(path, browseBtn('file', (p) => { path.value = p; d.path = p; refresh(); }), browseBtn('folder', (p) => { path.value = p; d.path = p; refresh(); }));
      row.lastChild.lastChild.textContent = '資料夾…';
      box.append(field('檔案、資料夾或程式', row, '用 Windows 預設的方式打開（資料夾＝檔案總管、.mp3＝音樂播放器）'));
    }
    function formMedia(box, v, refresh) {
      const d = v.draft;
      const sub = el('div', 'set-media-form');
      box.append(segmented([['keys', '媒體鍵'], ['url', '我的音樂（網址）'], ['file', '我的音樂（檔案）']], v.mediaMode, (k) => {
        v.mediaMode = k;
        if (k === 'url' && (!d.url || d.url === 'https://')) d.url = 'https://';
        if (!d.icon || MEDIA_KEYS.some((m) => m[2] === d.icon)) d.icon = k === 'keys' ? d.icon || 'play-pause' : 'music';
        draw();
        refresh();
      }, '媒體'), sub);
      function draw() {
        sub.textContent = '';
        if (v.mediaMode === 'keys') {
          const grid = el('div', 'set-media-keys');
          MEDIA_KEYS.forEach(([k, label, icon]) => {
            const b = el('button', 'set-media-key');
            b.type = 'button';
            b.setAttribute('aria-pressed', (d.keys || [])[0] === k ? 'true' : 'false');
            b.innerHTML = ICON(icon);
            b.append(el('span', '', label));
            b.addEventListener('click', () => {
              d.keys = [k];
              const was = MEDIA_KEYS.find((m) => m[1] === d.label);
              if (!d.label || was) d.label = label;
              if (!d.icon || MEDIA_KEYS.some((m) => m[2] === d.icon)) d.icon = icon;
              draw();
              refresh();
              const nameIn = body.querySelector('.set-field input');
              if (nameIn) nameIn.value = d.label;
            });
            grid.append(b);
          });
          sub.append(el('p', 'set-help', '控制正在播的音樂或影片（Spotify、YouTube、播放器都吃這幾個鍵）。不需要的可以在球裡刪掉。'), grid);
        } else if (v.mediaMode === 'url') {
          formUrl(sub, v, refresh);
        } else {
          formOpen(sub, v, refresh);
          const extra = browseBtn('audio', (p) => { d.path = p; sub.querySelector('input').value = p; refresh(); });
          extra.lastChild.textContent = '選音樂檔…';
          sub.querySelector('.set-row').append(extra);
        }
      }
      draw();
    }
    function formMenu(box, v) {
      const n = (v.draft.items || []).length;
      box.append(note(v.id ? '裡面有 ' + n + ' 項。存檔後回到上一頁，可以排序、新增、搬移裡面的東西。'
        : '先存檔，再把東西放進來。'));
    }

    // ---------------------------------------------------------------- 圖示
    function viewIcons(v) {
      setTitle('挑一個圖示');
      const target = v.target;
      const d = target.draft;
      const pick = (icon) => { d.icon = icon; go(null, 'back'); };
      const search = input('', '搜尋：music、folder、git…', 'search');
      body.append(field('內建圖示', search));
      const grid = el('div', 'set-icon-grid');
      const names = window.GTIcons.names();
      const drawGrid = () => {
        grid.textContent = '';
        const q = search.value.trim().toLowerCase();
        names.filter((n) => !q || n.includes(q)).forEach((n) => {
          const b = el('button', 'set-icon-cell');
          b.type = 'button';
          b.innerHTML = ICON(n);
          b.title = n;
          b.setAttribute('aria-label', n);
          b.setAttribute('aria-pressed', d.icon === n ? 'true' : 'false');
          b.style.setProperty('--c', d.color || '#7c5cff');
          b.addEventListener('click', () => pick(n));
          grid.append(b);
        });
        if (!grid.children.length) grid.append(el('p', 'set-help', '沒有叫這個的圖示；可以用 emoji。'));
      };
      search.addEventListener('input', drawGrid);
      drawGrid();
      body.append(grid);

      body.append(section('emoji 或一兩個字'));
      const emoji = input(d.icon && !window.GTIcons.has(d.icon) && !d.icon.startsWith('img:') ? d.icon : '', '🎧、☕、工');
      emoji.maxLength = 8;
      const row = el('div', 'set-row');
      row.append(emoji, btn('用這個', 'btn-small', () => { if (emoji.value.trim()) pick(emoji.value.trim()); }));
      body.append(row);

      body.append(section('我的圖片', el('span', 'set-count', 'PNG、JPG、SVG、ICO，最大 256 KB')));
      const mine = el('div', 'set-icon-grid');
      (snap.icons || []).forEach((icon) => {
        const b = el('button', 'set-icon-cell is-img');
        b.type = 'button';
        b.setAttribute('aria-label', '我的圖片');
        b.setAttribute('aria-pressed', d.icon === icon ? 'true' : 'false');
        b.append(core.iconImg(icon));
        b.addEventListener('click', () => pick(icon));
        mine.append(b);
      });
      const file = el('input');
      file.type = 'file';
      file.accept = '.png,.jpg,.jpeg,.svg,.ico,.webp,image/png,image/jpeg,image/svg+xml,image/x-icon,image/webp';
      file.hidden = true;
      file.addEventListener('change', () => {
        const f = file.files && file.files[0];
        if (!f) return;
        if (f.size > 256 * 1024) { toast('err', '圖太大了（最多 256 KB）'); return; }
        const reader = new FileReader();
        reader.onload = () => {
          api('/api/settings/icons', { data: String(reader.result) }).then((r) => {
            snap.icons = r.icons;
            pick(r.icon);
          }).catch((e) => toast('err', '上傳失敗：' + e.message));
        };
        reader.readAsDataURL(f);
      });
      const up = btn('上傳圖片…', 'btn-small', () => file.click(), 'upload');
      body.append(mine, up, file);
      body.append(section('不要圖示'));
      body.append(btn('用預設的', 'btn-small', () => pick(''), 'bolt'));
      setTimeout(() => search.focus(), 60);
    }

    // ---------------------------------------------------------------- 手勢：內建＋自己錄的（GET /api/gestures）
    // 一列一個手勢（照分類）→ 點進去：綁哪個動作（分左右手）、試試、參數（門檻）、自己錄的改名／刪除。
    // 手指組合（15 種組合 × 上左右）不一列一列列：用選擇器（fingers.js）挑一個，就地綁定；小表看哪些綁了。
    // 錄新的手勢是一步一步的（viewRecord）：要開著鏡頭，錄的時候手勢不會觸發任何動作。
    const CAT_COLOR = { static: '#8b5cf6', motion: '#22d3ee', fingers: '#a3e635', two: '#f472b6', custom: '#fbbf24' };
    const F = window.GTFingers;
    let fpick = { mask: '1100', dir: 'up' };   // 手指組合的選擇器現在選哪一個（換畫面回來還在）
    const RISK_TONE = { low: 'ok', medium: 'warn', high: 'err' };
    // 參數的白話：[名字, 單位, 一句說明]。手勢庫加新參數要在這裡補一行（tests/test_web.py 比對）
    const PARAMS = {
      hold: ['停住幾秒', '秒', '比好姿勢要停多久才算'],
      cooldown: ['觸發後冷卻（秒）', '秒', '觸發一次後，多久內不再觸發'],
      distance: ['快的一下至少滑多遠（手掌）', '個手掌', '很快的一下，走這麼遠就觸發'],
      time: ['要在幾秒內做完', '秒', '超過就不算'],
      min_distance: ['最短距離（畫面高）', '倍畫面高', '手離鏡頭遠時，至少也要走這麼多'],
      stroke_distance: ['整段滑動至少多遠（手掌）', '個手掌', '從起步到慢下來，一共要走多遠'],
      stroke_time: ['整段滑動最多幾秒', '秒', '慢慢飄過去的不算'],
      stroke_speed: ['整段滑動至少多快（手掌／秒）', '個手掌／秒', '整段的平均速度'],
      exit_ratio: ['滑出畫面走幾成就算（倍）', '倍', '手滑出畫面邊緣時，走了整段距離的幾倍就算'],
      up_scale: ['往上滑的距離打折（倍）', '倍', '往上比較難滑遠，距離乘上這個數'],
      axis_ratio: ['方向要多直（倍）', '倍', '主方向要比另一個方向大幾倍'],
      blur_ratio: ['模糊時走幾成就算（倍）', '倍', '手太快看不清時，走了距離的幾倍就算'],
      ratio: ['變大／變小幾倍', '倍', '手在畫面上的大小要變這麼多'],
      max_shift: ['最多橫移（手掌）', '個手掌', '推拉時左右上下不能偏超過這麼多'],
      min_turn: ['至少轉幾度', '度', '畫圈要轉過的角度'],
      min_radius: ['圈最小（手掌）', '個手掌', '太小的圈不算'],
      roundness: ['要多圓（0～1）', '', '越接近 1 越要求圓'],
      min_time: ['最快幾秒', '秒', '比這更快的不算'],
      max_time: ['最慢幾秒', '秒', '比這更慢的不算'],
      amplitude: ['揮多大（手掌）', '個手掌', '每一下左右至少揮這麼遠'],
      reversals: ['來回幾次', '次', '要換方向幾次'],
      window: ['在幾秒內', '秒', '來回要在這段時間內做完'],
      confirm: ['確認（秒）', '秒', '姿勢維持這麼久才開始'],
      release: ['放開多久算結束（秒）', '秒', '短暫看不到不算放開'],
      min_cutoff: ['指標防抖強度', '', '越小越穩、越慢'],
      beta: ['指標跟手速度', '', '越大，快速移動時越跟手'],
      min_change: ['至少多幾個手掌', '個手掌', '兩手距離至少要變這麼多'],
      swipe_distance: ['快的一下至少滑多遠（手掌）', '個手掌', '很快的一下，走這麼遠就觸發'],
      swipe_time: ['快的一下要在幾秒內', '秒', '超過就改看整段滑動'],
      arm_window: ['準備好後幾秒內要滑', '秒', '超過就要重新準備'],
      // [gestures] 其他的數字（設定檔才調得到；存檔被擋時錯誤訊息用這些名字）
      sensitivity: ['滑動靈敏度', '', 'easy｜normal｜strict'],
      arm_hold: ['張開手掌停幾秒準備好', '秒', '停這麼久才算準備好'],
      both_hold: ['雙手張開停幾秒', '秒', '暫停手勢的開關'],
      still_tolerance: ['停住時最多晃多少（手掌）', '個手掌', '晃超過就重新算'],
      min_swipe_distance: ['滑動最短距離（畫面高）', '倍畫面高', '手離鏡頭遠時，至少也要走這麼多'],
      lost_grace: ['手不見多久還算同一筆（秒）', '秒', '掉幾格不中斷'],
      smoothing: ['手的位置平滑', '', '越大越穩、越慢'],
      require_thumb: ['準備時大拇指也要張開', '', ''],
      pinch_on: ['捏住的門檻', '', '拇指到食指的距離小於這個（手掌）算捏住'],
      pinch_off: ['放開的門檻', '', '大於這個（手掌）算放開'],
      pointer_smoothing: ['食指指標平滑', '', '越大越穩、越慢'],
    };
    const paramName = (k) => (PARAMS[k] ? PARAMS[k][0] : k);
    const MAIN_PARAMS = ['hold', 'cooldown', 'distance', 'time', 'amplitude', 'reversals', 'min_turn', 'ratio', 'window'];
    let gfilter = 'all';

    function loadGestures() { return api('/api/gestures').then((g) => { gestures = g; return g; }); }
    function gestureById(id) { return ((gestures || {}).gestures || []).find((g) => g.id === id) || null; }
    function handName(h) { return h === 'left' ? '左手' : '右手'; }
    function bindingParts(id) {
      const b = snap.bindings || {};
      const out = [];
      if (b[id]) out.push('→ ' + labelOf(b[id]));
      ['left', 'right'].forEach((h) => { if (b[h + '.' + id]) out.push(handName(h) + ' → ' + labelOf(b[h + '.' + id])); });
      return out;
    }
    function boundIds() { return new Set(Object.keys(snap.bindings || {}).map((k) => k.replace(/^(left|right)\./, ''))); }
    function actionOptions(empty) {
      return [['', empty || '（不綁）']]
        .concat((snap.builtin || []).map((b) => [b.id, b.label, 'GestureToy']))
        .concat(snap.launcher.filter((id) => byId[id]).map((id) => [id, byId[id].label, '右邊的球']))
        .concat(Object.values(byId).filter((a) => !snap.launcher.includes(a.id)).map((a) => [a.id, a.label + '（' + (TYPE_NAME[a.type] || a.type) + '）', '其他動作']));
    }
    function gestureOrb(g, big) {
      const o = el('span', 'set-orb set-gorb' + (big ? ' is-big' : ''));
      o.style.setProperty('--c', CAT_COLOR[g.category] || '#8b5cf6');
      o.append(el('span', 'set-orb-icon is-emoji', g.glyph || '✋'));
      return o;
    }
    function tag(text, tone) { return el('span', 'set-tag' + (tone ? ' tone-' + tone : ''), text); }
    // [camera] num_hands = 1（P13，比較慢的電腦）：鏡頭只看一隻手，雙手手勢比不出來——說出來，綁了的不要默默沒反應
    const ONE_HAND_TAG = '只看一隻手：不會觸發';
    function oneHand() { return ((S().config || {}).camera || {}).num_hands === 1; }
    function oneHandText(bound) {
      return '鏡頭設成只看一隻手（[camera] num_hands = 1，比較省）：雙手手勢不會觸發'
        + (bound.length ? '——綁了動作、現在不會有反應的：' + bound.join('、') : '')
        + '。暫停手勢用狀態球裡的開關繼續、空中滑鼠用 Esc 或快捷鍵停。要用雙手手勢：設定檔改成 num_hands = 2。';
    }
    function practiceThis(id) { close(); core.openPanel('practice', { target: id }); }
    function simulateGesture(key) {
      api('/api/gestures/' + encodeURIComponent(key) + '/simulate', {})
        .then((r) => toast(r.action ? 'ok' : 'info', r.action ? '試了：' + labelOf(r.action) : '這個手勢還沒綁動作'))
        .catch((e) => toast('err', e.message));
    }

    function viewGestures() {
      setTitle('手勢');
      if (!gestures) {
        body.append(note('讀取中…'));
        loadGestures().then(() => render()).catch((e) => toast('err', e.message));
        return;
      }
      const all = gestures.gestures || [];
      const bound = boundIds();
      const nCount = (cat) => all.filter((g) => g.category === cat).length;
      const nFingers = F.MASKS.length * F.DIRS.length;
      const intro = el('div', 'set-card set-intro');
      intro.append(el('b', '', all.length + ' 個手勢可以綁：基本 ' + (nCount('static') + nCount('motion') + nCount('two'))
        + ' 個、手指組合 ' + nCount('fingers') + ' 個' + (nCount('custom') ? '、你錄的 ' + nCount('custom') + ' 個' : '，再加上你自己錄的')),
        el('small', '', '只有綁了動作的手勢會被偵測（綁得少、誤觸少）。點一個手勢：綁動作、分左右手、調門檻、試試。'));
      const acts = el('div', 'set-row');
      const rec = btn('錄一個自己的手勢', 'btn-small btn-primary', () => go({ view: 'record' }), 'plus');
      rec.disabled = readonly();
      acts.append(rec, btn('練習場', 'btn-small', () => practiceThis(null), 'target'));
      intro.append(acts);
      body.append(intro, sensitivityCard());
      (gestures.custom_errors || []).forEach((e) => body.append(note('讀不了的自訂手勢（跳過了）：' + e, 'warn')));
      if (oneHand()) body.append(note(oneHandText(all.filter((g) => g.two_hands && bound.has(g.id)).map((g) => g.name)), 'warn'));
      const dangling = Object.keys(snap.bindings || {}).filter((k) => /(^|\.)custom\./.test(k) && !gestureById(k.replace(/^(left|right)\./, '')));
      if (dangling.length) {
        const n = note('設定檔綁了找不到的自訂手勢：' + dangling.join('、') + '（檔案被刪了？）', 'warn');
        const fix = btn('拿掉這些綁定', 'btn-small', () => {
          const b = {};
          dangling.forEach((k) => { b[k] = null; });
          save([{ op: 'set_bindings', bindings: b }], '拿掉了').then(() => render());
        });
        fix.disabled = readonly();
        const r = el('div', 'set-row');
        r.append(fix);
        n.append(r);
        body.append(n);
      }
      const filters = [['all', '全部 ' + all.length], ['bound', '已綁 ' + bound.size]]
        .concat((gestures.categories || []).map((c) => [c.id, c.label + ' ' + (c.id === 'fingers' ? nFingers : nCount(c.id))]));
      const seg = segmented(filters, gfilter, (k) => { gfilter = k; drawList(); }, '顯示哪些手勢');
      seg.classList.add('set-filter');
      body.append(seg);
      const wrap = el('div', 'set-glist');
      body.append(wrap);
      function drawList() {
        wrap.textContent = '';
        let shown = 0;
        (gestures.categories || []).forEach((c) => {
          if (c.id === 'fingers' && (gfilter === 'all' || gfilter === 'fingers')) {
            // 手指組合：「全部」只放一張摘要（點了打開選擇器）；選「手指組合」＝選擇器＋小表
            const n = all.filter((g) => g.category === 'fingers').length;
            if (!n) return;
            shown += n;
            wrap.append(section(c.label, el('span', 'set-count', nFingers + ' 種')));
            wrap.append(gfilter === 'fingers' ? fingerPanel() : fingerSummary(all, () => { gfilter = 'fingers'; render(); }));
            return;
          }
          const list = all.filter((g) => g.category === c.id && (gfilter === 'all' || gfilter === c.id || (gfilter === 'bound' && bound.has(g.id))));
          if (!list.length) {
            if (c.id === 'custom' && (gfilter === 'all' || gfilter === 'custom')) {
              wrap.append(section(c.label));
              wrap.append(note('還沒有自己錄的手勢。按上面的「錄一個自己的手勢」：比 5 次、存起來，就能跟內建的一樣綁動作。'));
            }
            return;
          }
          shown += list.length;
          wrap.append(section(c.label, el('span', 'set-count', list.length + ' 個')));
          const ul = el('ol', 'set-list');
          list.forEach((g) => ul.append(gestureRow(g, bound.has(g.id))));
          wrap.append(ul);
        });
        if (!shown && gfilter === 'bound') wrap.append(note('還沒有綁任何手勢。點一個手勢，選它要做的事。'));
      }
      drawList();
    }
    // 手指組合的摘要（「全部」裡）：一段說明＋小表（哪些綁了；點一格＝打開選擇器、選那一格）
    function fingerSummary(all, open) {
      const card = el('div', 'set-card fx-card');
      const idx = F.index(all);
      const b = snap.bindings || {};
      const n = F.MASKS.reduce((k, m) => k + F.DIRS.filter(([d]) => {
        const g = idx.resolve(m, d);
        return g && g.category === 'fingers' && F.bindingMark(b, g.id).mark;
      }).length, 0);
      card.append(el('b', 'fx-title', '食指、中指、無名指、小指任選＋往上／左／右滑'),
        el('small', 'set-help', '伸出幾根手指、停住一下、快速滑：每一種組合可以綁不同的事，也可以只綁左手或右手。'
          + (n ? '現在綁了 ' + n + ' 個。' : '還沒綁任何一個。')));
      card.append(F.matrix(el, idx, b, fpick, (p) => { fpick = p; open(); }));
      const r = el('div', 'set-row');
      r.append(btn('選一個手指組合來綁', 'btn-small btn-primary', open, 'hand'));
      card.append(r);
      return card;
    }

    // 滑動的靈敏度（[gestures] sensitivity）：三組數字。選一組時，設定檔裡另外寫的滑動數字一起拿掉（不然選了也沒用）。
    // 「約幾成」是比較像真人的滑動量出來的（python -m gesture_toy.gestures.swipelab；docs/gestures.md「滑動為什麼難」）。
    const LEVELS = [['easy', '容易', '真人的滑動約 9 成滑得成（預設）'], ['normal', '一般', '約 7 成滑得成'],
      ['strict', '嚴格', '舊版的規則：約 4 成，最不會誤觸']];
    function sensitivityCard() {
      const g = (S().config || {}).gestures || {};
      const presets = g.presets || {};
      const file = ((snap.sections || {}).gestures) || {};
      const cur = file.sensitivity || g.sensitivity || 'easy';
      const card = el('div', 'set-card set-sens');
      card.append(el('b', '', '滑動的靈敏度'));
      const desc = el('small', 'set-help', '');
      const describe = (k) => {
        const p = presets[k] || {};
        const lv = LEVELS.find((x) => x[0] === k) || LEVELS[0];
        desc.textContent = lv[2] + '。一筆滑 ' + core.num(p.stroke_distance) + ' 個手掌（約 ' + Math.round(p.stroke_distance * 9) + ' 公分）、'
          + core.num(p.stroke_time) + ' 秒內滑完就算' + (p.up_scale < 1 ? '；往上的距離打 ' + Math.round(p.up_scale * 100) + ' 折' : '')
          + (p.exit_ratio < 1 ? '；滑出畫面邊緣也算' : '') + '。準備好後 ' + core.num(p.arm_window) + ' 秒內滑。';
      };
      const seg = segmented(LEVELS.map(([k, label]) => [k, label]), cur, (k) => {
        const values = { sensitivity: k };
        Object.keys(presets[k] || {}).forEach((key) => { if (key in file) values[key] = null; });
        describe(k);
        save([{ op: 'set_section', section: 'gestures', values }], '滑動的靈敏度：' + (LEVELS.find((x) => x[0] === k) || [])[1])
          .then((ok) => { if (ok) render(); });
      }, '滑動的靈敏度');
      seg.classList.add('set-sens-seg');
      if (readonly()) seg.querySelectorAll('button').forEach((b) => { b.disabled = true; });
      describe(cur);
      card.append(seg, desc);
      const own = Object.keys(presets[cur] || {}).filter((key) => key in file);
      if (own.length) {
        card.append(note('你的設定檔另外寫了 ' + own.map(paramName).join('、') + '（蓋過這一組）。重新選一次就會拿掉、改用這一組的數字。', 'warn'));
      }
      const r = el('div', 'set-row');
      r.append(btn('到練習場試滑', 'btn-small', () => practiceThis('motion.swipe_up'), 'target'));
      card.append(r);
      return card;
    }

    // 手指組合的選擇器：四根手指的開關＋方向 → 一個手勢；就地綁定（分左右手）、誤觸風險、小表
    function fingerPanel() {
      const box = el('div', 'fx-panel');
      function draw() {
        box.textContent = '';
        const idx = F.index((gestures || {}).gestures);  // 每次重讀：剛綁好的「正在偵測」要對
        const card = el('div', 'set-card fx-card');
        card.append(F.picker(el, fpick, (p) => { fpick = p; draw(); }));
        const g = fpick.mask === '0000' ? null : idx.resolve(fpick.mask, fpick.dir);
        if (!g) {
          card.append(note(fpick.mask === '0000' ? '至少伸出一根手指（四根都收起來是握拳）。' : '沒有這個組合。'));
          box.append(card);
          box.append(F.matrix(el, idx, snap.bindings, fpick, (p) => { fpick = p; draw(); }));
          return;
        }
        const head = el('div', 'fx-head');
        const t = el('div', 'set-item-text');
        t.append(el('b', '', F.label(fpick.mask, fpick.dir)));
        const sub = el('small', '');
        if (g.category === 'fingers') {
          sub.append(el('code', 'set-code', g.id));
        } else {
          sub.append(document.createTextNode('就是原本的「' + g.name + '」 '), el('code', 'set-code', g.id));
        }
        t.append(sub);
        const tags = el('div', 'set-tags');
        tags.append(tag('誤觸風險：' + g.risk_label, RISK_TONE[g.risk]), tag(g.evaluated ? '正在偵測' : '沒在偵測（沒綁）', g.evaluated ? 'ok' : ''));
        t.append(tags);
        head.append(gestureOrb(g, true), t);
        card.append(head);
        if (g.category !== 'fingers') card.append(el('small', 'set-help set-fact', fpick.mask === '1111'
          ? '四指全開＝張開手掌：要先張開手掌停住 ' + core.num(((S().config || {}).gestures || {}).arm_hold || 0.5) + ' 秒準備好，再滑（大拇指也要張開）。'
          : '食指＋中指左右滑就是「V 手勢左右滑」：大拇指要收起來，比 V 停一下再滑。'));
        if (g.risk_note) card.append(note(g.risk_note, g.risk === 'low' ? '' : 'warn'));
        bindingControls(g, () => draw()).forEach((n) => card.append(n));
        const r = el('div', 'set-row');
        r.append(btn('更多：停多久、冷卻、試試', 'btn-small', () => {
          stack[stack.length - 1].scroll = body.scrollTop;
          go({ view: 'gesture', id: g.id });
        }, 'gear'), btn('到練習場練這個', 'btn-small', () => practiceThis(g.id), 'target'));
        card.append(r);
        box.append(card);
        box.append(section('哪些綁了', el('span', 'set-count', '點一格＝選它')));
        box.append(F.matrix(el, idx, snap.bindings, fpick, (p) => { fpick = p; draw(); }));
        const legend = el('small', 'set-help set-fact', '● 哪隻手都可以　左／右＝只綁那隻手　淡的格子＝原本就有的手勢（四指全開＝準備好後滑動、食指＋中指左右＝V 手勢）');
        box.append(legend);
      }
      draw();
      return box;
    }

    function gestureRow(g, isBound) {
      const li = el('li', 'set-item set-gesture' + (isBound ? ' is-bound' : ''));
      li.dataset.id = g.id;
      const main = el('button', 'set-item-main');
      main.type = 'button';
      const t = el('span', 'set-item-text');
      const parts = bindingParts(g.id);
      const sub = parts.length ? parts.join(' · ') : (!g.bindable ? '連續的手勢：給縮放、拖曳用，不能綁' : g.how);
      t.append(el('b', '', g.name), el('small', '', sub));
      main.append(gestureOrb(g), t);
      if (oneHand() && g.two_hands) main.append(tag(ONE_HAND_TAG, 'warn'));
      if (g.risk !== 'low') main.append(tag('誤觸：' + g.risk_label, RISK_TONE[g.risk]));
      const chev = el('span', 'set-chev');
      chev.innerHTML = ICON('chevron');
      main.append(chev);
      main.addEventListener('click', () => go({ view: 'gesture', id: g.id }));
      li.append(main);
      return li;
    }

    // 綁定：揮手這種誤觸風險高、又不用先準備的，綁之前先問一次（手指組合的「高」是很難比穩，要先停住再滑，不問）
    // after：存好、重讀目錄之後要做什麼（預設整個畫面重畫）
    function bindGesture(g, key, value, sel, after) {
      const label = (key.startsWith('left.') ? '左手' : key.startsWith('right.') ? '右手' : '') + g.name;
      const doIt = () => save([{ op: 'set_bindings', bindings: { [key]: value || null } }],
        value ? label + ' → ' + labelOf(value) : label + '：不綁了').then(() => loadGestures()).then(() => (after ? after() : render()));
      if (value && g.risk === 'high' && !g.clutch && g.category !== 'fingers') {
        const m = core.modal({
          title: '「' + g.name + '」很容易誤觸', icon: 'shield', tone: 'warn',
          body: [el('p', 'modal-text', g.risk_note || '誤觸風險高。'),
            el('p', 'modal-note', '它不用先張開手掌準備：任何時候比到都會觸發。只綁不怕被誤觸的動作（叫出選單、暫停手勢），不要綁關機、刪除這類的。')],
          actions: [{ label: '取消', onClick: () => { m.close(); if (sel) sel.value = (snap.bindings || {})[key] || ''; } },
            { label: '還是要綁', primary: true, onClick: () => { m.close(); doIt(); } }],
        });
        return;
      }
      doIt();
    }

    function viewGesture(v) {
      if (!gestures) {
        body.append(note('讀取中…'));
        loadGestures().then(() => render()).catch((e) => toast('err', e.message));
        return;
      }
      const g = gestureById(v.id);
      if (!g) { go(null, 'back'); return; }
      setTitle(g.name);
      const head = el('div', 'set-card set-menu-head set-ghead');
      const t = el('div', 'set-item-text');
      const meta = [g.category_label, g.two_hands ? '兩隻手' : '一隻手', g.clutch ? '要先準備' : '', g.fires ? '' : '連續'].filter(Boolean).join(' · ');
      t.append(el('b', '', g.name), el('small', '', meta));
      const tags = el('div', 'set-tags');
      const gone = oneHand() && g.two_hands;
      tags.append(tag('誤觸風險：' + g.risk_label, RISK_TONE[g.risk]),
        gone ? tag(ONE_HAND_TAG, 'warn') : tag(g.evaluated ? '正在偵測' : '沒在偵測（沒綁）', g.evaluated ? 'ok' : ''));
      t.append(tags);
      head.append(gestureOrb(g, true), t);
      body.append(head);
      body.append(el('p', 'set-how', g.how));
      if (gone) body.append(note('鏡頭設成只看一隻手（[camera] num_hands = 1）：這個雙手手勢比不出來，綁了動作也不會有反應。要用它：設定檔改成 num_hands = 2。', 'warn'));
      const facts = [];
      const arm = (S().config || {}).gestures || { arm_hold: 0.5, arm_window: 2.5 };
      if (g.clutch) facts.push('為什麼要先準備（張開手掌停住 ' + core.num(arm.arm_hold) + ' 秒）：抓頭、拿杯子這種動作才不會誤觸；準備好後 ' + core.num(arm.arm_window) + ' 秒內做才算。');
      if (g.gate && !g.clutch) facts.push('要先比「' + core.gestureMeta(g.gate).text + '」。');
      if (g.category === 'fingers') {
        facts.push('停住就是開關：這幾根手指比好、停 ' + core.num(g.effective.hold !== undefined ? g.effective.hold : g.params.hold) + ' 秒，再從那裡快速滑出去（不必先張開手掌）。大拇指不管。');
        facts.push('滑多遠、多快跟準備好後的滑動用同一組數字、同一個裁判（上面「手勢」頁的滑動靈敏度；設定檔 [gestures] 的 sensitivity 與 swipe_*、stroke_*）；這裡只調停多久、冷卻。');
      }
      if (g.uses) facts.push('建議用途：' + g.uses);
      facts.forEach((f) => body.append(el('small', 'set-help set-fact', f)));
      if (g.risk_note) body.append(note((g.risk === 'high' ? '誤觸風險高：' : g.risk === 'medium' ? '要注意：' : '') + g.risk_note, g.risk === 'low' ? '' : 'warn'));

      body.append(section('綁哪個動作'));
      if (!g.bindable) {
        body.append(note('這是連續的手勢：只送位置、比例，沒有「觸發」的那一下，所以不能綁動作。在練習場看得到它的數值。'));
      } else {
        bindingControls(g).forEach((n) => body.append(n));
      }
      const tryRow = el('div', 'set-row');
      if (g.bindable) tryRow.append(btn('試試（不用開鏡頭）', 'btn-small', () => simulateGesture(g.id), 'spark'));
      tryRow.append(btn('到練習場練這個', 'btn-small', () => practiceThis(g.id), 'target'));
      body.append(tryRow);

      const keys = Object.keys(g.limits || {});
      if (keys.length) {
        body.append(section('參數', el('span', 'set-count', '空白＝用預設')));
        const mine = (snap.params || {})[g.id] || {};
        const inputs = {};
        const errBox = el('div', 'set-errors');
        errBox.hidden = true;
        const mk = (k) => {
          const [lo, hi] = g.limits[k];
          const i = input(core.num(mine[k]), core.num(g.effective[k] !== undefined ? g.effective[k] : g.params[k]), 'number');
          i.min = String(lo);
          i.max = String(hi);
          i.step = hi - lo >= 20 ? '1' : '0.05';
          i.disabled = readonly();
          inputs[k] = i;
          const eff = g.effective[k];
          const [, unit, hint] = PARAMS[k] || [k, '', ''];
          const u = unit ? ' ' + unit : '';
          const help = (hint ? hint + '。' : '') + '預設 ' + core.num(g.params[k]) + u
            + (eff !== undefined && core.num(eff) !== core.num(g.params[k]) && mine[k] === undefined ? '（設定檔的 [gestures] 改成 ' + core.num(eff) + u + '）' : '')
            + ' · ' + core.num(lo) + '～' + core.num(hi);
          return field(paramName(k), i, help);
        };
        const main = keys.filter((k) => MAIN_PARAMS.includes(k));
        const rest = keys.filter((k) => !MAIN_PARAMS.includes(k));
        const grid = el('div', 'set-row-2 set-params');
        main.forEach((k) => grid.append(mk(k)));
        body.append(grid);
        if (rest.length) {
          const adv = el('details', 'set-adv');
          adv.append(el('summary', '', '進階（' + rest.length + '）'));
          const g2 = el('div', 'set-row-2 set-params');
          rest.forEach((k) => g2.append(mk(k)));
          adv.append(g2);
          body.append(adv);
        }
        const saveParams = (reset) => {
          const values = {};
          keys.forEach((k) => {
            const raw = reset ? '' : String(inputs[k].value).trim();
            if (raw === '' && mine[k] === undefined) return;
            if (!reset && raw !== '' && raw === core.num(mine[k])) return;   // 沒動過：框裡是四捨五入後的字，不寫回去
            values[k] = raw === '' ? null : Number(raw);
          });
          if (!Object.keys(values).length) { toast('info', reset ? '本來就是預設' : '沒有改什麼'); return; }
          save([{ op: 'set_gesture_params', gesture: g.id, values }], reset ? '回到預設了' : '參數存好了', errBox)
            .then((ok) => { if (ok) loadGestures().then(() => render()); });
        };
        const r = el('div', 'set-row');
        const sb = btn('儲存參數', 'btn-small btn-primary', () => saveParams(false), 'check');
        const rb = btn('回到預設', 'btn-small btn-ghost', () => saveParams(true), 'refresh');
        sb.disabled = rb.disabled = readonly();
        r.append(sb, rb);
        body.append(r, errBox);
      }

      if (g.custom) {
        body.append(section('你錄的手勢'));
        const when = g.custom.created ? new Date(g.custom.created).toLocaleDateString('zh-TW') : '';
        body.append(el('small', 'set-help set-fact', (g.custom.kind === 'pose' ? '靜態姿勢' : '動作') + ' · 錄了 ' + g.custom.samples + ' 次' + (when ? ' · ' + when : '')
          + ' · 存在 ' + (gestures.custom_folder || 'gestures') + '（只有從 21 個點算出來的數字，沒有影像）'));
        const name = input(g.name, '名字');
        name.maxLength = 24;
        const rn = btn('改名', 'btn-small', () => {
          api('/api/gestures/custom/' + encodeURIComponent(g.id.slice(7)) + '/rename', { name: name.value })
            .then(() => { toast('ok', '改好了'); return loadGestures(); }).then(() => render()).catch((e) => toast('err', e.message));
        }, 'pencil');
        const row = el('div', 'set-row');
        row.append(name, rn);
        body.append(field('名字', row));
        const del = btn('刪除這個手勢', 'btn-small btn-danger', () => deleteCustom(g), 'trash');
        del.disabled = readonly();
        body.append(del);
      }
      const foot2 = el('small', 'set-help set-fact');
      foot2.append(document.createTextNode('設定檔裡寫 '));
      foot2.append(el('code', 'set-code', g.id));
      if ((g.aliases || []).length) foot2.append(document.createTextNode('（也認得：' + g.aliases.join('、') + '）'));
      if (!g.two_hands && g.bindable) foot2.append(document.createTextNode('；只綁一隻手：前面加 left. 或 right.'));
      body.append(foot2);
    }
    // 一個手勢的綁定：哪隻手都可以＋「分左右手」（手勢頁、手指組合的選擇器共用）
    function bindingControls(g, after) {
      const out = [];
      const sel = select(actionOptions(), (snap.bindings || {})[g.id] || '');
      sel.disabled = readonly();
      sel.setAttribute('aria-label', g.name + ' 綁到');
      sel.addEventListener('change', () => bindGesture(g, g.id, sel.value, sel, after));
      out.push(field(g.two_hands ? '兩隻手一起比' : '哪隻手都可以', sel,
        g.two_hands ? '雙手手勢不分左右手。' : '左手、右手要做不同的事：打開下面的「分左右手」。'));
      if (!g.two_hands) {
        const split = ['left', 'right'].some((h) => (snap.bindings || {})[h + '.' + g.id]);
        const det = el('details', 'set-hands set-hands-wide');
        det.open = split;
        det.append(el('summary', '', '分左右手'));
        const row = el('div', 'set-row-2');
        ['left', 'right'].forEach((h) => {
          const key = h + '.' + g.id;
          const hs = select(actionOptions('（跟上面一樣）'), (snap.bindings || {})[key] || '');
          hs.disabled = readonly();
          hs.setAttribute('aria-label', g.name + ' ' + handName(h) + '綁到');
          hs.addEventListener('change', () => bindGesture(g, key, hs.value, hs, after));
          row.append(field(handName(h), hs));
        });
        det.append(row);
        out.push(det);
      }
      return out;
    }

    function deleteCustom(g) {
      const keys = Object.keys(snap.bindings || {}).filter((k) => k.replace(/^(left|right)\./, '') === g.id);
      const lines = [el('p', 'modal-text', '「' + g.name + '」的檔案會刪掉，之後不會再認得這個手勢。')];
      if (keys.length) lines.push(el('p', 'modal-note', '它綁著 ' + keys.map((k) => labelOf(snap.bindings[k])).join('、') + '：綁定會一起拿掉。'));
      const m = core.modal({
        title: '刪除「' + g.name + '」？', icon: 'trash', tone: 'err', body: lines,
        actions: [{ label: '取消' }, { label: '刪除', danger: true, onClick: () => {
          m.close();
          api('/api/gestures/custom/' + encodeURIComponent(g.id.slice(7)) + '/delete', {}).then(() => {
            const ops = [];
            if (keys.length) { const b = {}; keys.forEach((k) => { b[k] = null; }); ops.push({ op: 'set_bindings', bindings: b }); }
            const p = (snap.params || {})[g.id];
            if (p) { const vals = {}; Object.keys(p).forEach((k) => { vals[k] = null; }); ops.push({ op: 'set_gesture_params', gesture: g.id, values: vals }); }
            return ops.length && !readonly() ? save(ops) : true;
          }).then(() => loadGestures()).then(() => { toast('ok', '刪掉了'); go(null, 'back'); })
            .catch((e) => toast('err', '刪不了：' + e.message));
        } }],
      });
    }

    // ---------------------------------------------------------------- 錄一個自己的手勢（一步一步）
    // 表單（靜態姿勢／動作、名字、幾次）→ 錄（鏡頭看你的手：停住…第 3/5 次 OK…）→ 完成（存檔）或被拒絕（跟哪個太像）。
    // 狀態在 server（引擎的 recorder），這裡只畫：每一格的 detector 事件帶著 lib.recording。
    function S() { return core.S; }
    function liveRec() { return ((S().det || {}).lib || {}).recording || null; }
    function camWatching() { return (S().camera || {}).state === 'watching'; }
    function viewRecord(v) {
      setTitle('錄一個自己的手勢');
      if (!v.stage) v.stage = liveRec() || (gestures && gestures.recording) ? 'live' : 'form';
      if (v.stage === 'saved') { recordSaved(v); return; }
      if (v.stage === 'live') { recordLive(v); return; }
      recordForm(v);
    }
    function recordForm(v) {
      if (!v.form) v.form = { kind: 'pose', name: '', samples: 5, start: 'still' };
      const f = v.form;
      body.append(note('比 5 次同一個手勢，GestureToy 從你的手學會它；之後就能跟內建的一樣綁動作。只存從 21 個點算出來的數字，不存影像。'));
      if (!camWatching()) {
        const n = note('鏡頭沒開：錄自訂手勢要看得到你的手。打開鏡頭再錄；不想開鏡頭的話，可以先到練習場用「模擬一次」看內建手勢怎麼比。', 'warn');
        const r = el('div', 'set-row');
        r.append(btn('開鏡頭', 'btn-small btn-primary', () => core.toggleCamera(), 'camera'), btn('練習場（模擬）', 'btn-small', () => practiceThis(null), 'target'));
        n.append(r);
        body.append(n);
      }
      body.append(section('要錄什麼'));
      const kinds = segmented([['pose', '靜態姿勢', 'hand'], ['motion', '一個動作', 'refresh']], f.kind, (k) => { f.kind = k; render(); }, '要錄什麼');
      body.append(kinds);
      body.append(el('small', 'set-help set-fact', f.kind === 'pose'
        ? '手比一個形狀停住（例如爪子、食指＋中指＋大拇指）。每次停住 0.4 秒後自動錄 1 秒；每一次換個角度或距離。'
        : '一個有形狀的動作（打勾、Z、三角形）：先停住，做完再停住。直線就是內建的滑動，會被拒絕。'));
      const name = input(f.name, '例如：爪子、打勾');
      name.maxLength = 24;
      name.addEventListener('input', () => { f.name = name.value; });
      body.append(field('名字', name, '畫面上、紀錄裡顯示的名字（之後可以改）。'));
      body.append(field('錄幾次', segmented([[3, '3 次'], [5, '5 次（建議）'], [8, '8 次']], f.samples, (k) => { f.samples = k; }, '錄幾次'),
        '次數多、角度多，之後換個姿勢坐也認得；至少 3 次才能完成。'));
      if (f.kind === 'motion') {
        body.append(field('怎麼開始', segmented([['still', '手先停住'], ['clutch', '先張開手掌準備']], f.start, (k) => { f.start = k; }, '怎麼開始'),
          '「先張開手掌準備」比較不會誤觸（跟內建的滑動一樣），但要多一個步驟。'));
      }
      const errBox = el('div', 'set-errors');
      errBox.hidden = true;
      const go1 = btn('開始錄', 'btn-primary set-add', () => {
        api('/api/gestures/record/start', { kind: f.kind, name: f.name, samples: f.samples, start: f.kind === 'motion' ? f.start : 'still' })
          .then(() => { v.stage = 'live'; v.conflict = null; render(); })
          .catch((e) => showProblems(errBox, [e.message], '還不能開始：'));
      }, 'camera');
      go1.disabled = readonly() || !camWatching();
      body.append(go1, errBox);
    }
    function recordLive(v) {
      const rec = liveRec() || (gestures && gestures.recording) || { sample: 0, total: 5, message: '把手放到鏡頭前', log: [], progress: 0 };
      const card = el('div', 'set-card set-rec');
      const stage = el('div', 'set-rec-stage');
      const cv = el('canvas', 'set-rec-canvas');
      cv.id = 'set-rec-canvas';
      const ring = el('div', 'set-rec-ring');
      ring.id = 'set-rec-ring';
      const count = el('b', 'set-rec-count');
      count.id = 'set-rec-count';
      ring.append(count, el('small', '', '次'));
      stage.append(cv, ring);
      const msg = el('div', 'set-rec-msg');
      msg.id = 'set-rec-msg';
      msg.setAttribute('role', 'status');
      const dots = el('div', 'pr-dots set-rec-dots');
      dots.id = 'set-rec-dots';
      const head = el('div', 'set-rec-head');
      const hn = el('b', '', rec.name ? '「' + rec.name + '」' : '');
      hn.id = 'set-rec-name';
      const hk = el('small', '', rec.kind === 'motion' ? '動作' : rec.kind ? '靜態姿勢' : '');
      hk.id = 'set-rec-kind';
      head.append(hn, hk);
      card.append(head, stage, msg, dots);
      body.append(card);
      if (v.conflict) {
        const box = el('div', 'set-errors set-conflict');
        box.append(el('b', '', v.conflict.error || '跟別的手勢太像'));
        const ul = el('ul');
        (v.conflict.conflicts || []).forEach((c) => ul.append(el('li', '', c.reason)));
        box.append(ul, el('small', 'set-help', '換一個明顯不一樣的手型（或動作的形狀）。可以丟掉最後一次重錄，或整個重來。'));
        body.append(box);
      }
      body.append(section('最近'));
      const log = el('ol', 'set-rec-log');
      log.id = 'set-rec-log';
      body.append(log);
      if (!camWatching()) body.append(note('鏡頭沒開：錄不了。打開鏡頭就會接著錄。', 'warn'));
      foot.hidden = false;
      const discard = btn('丟掉上一次', 'btn-small btn-ghost', () => api('/api/gestures/record/discard', {}).then(() => { v.conflict = null; render(); }).catch((e) => toast('err', e.message)), 'x');
      discard.id = 'set-rec-discard';
      const cancel = btn('取消', 'btn-small btn-ghost', () => api('/api/gestures/record/cancel', {}).then(() => { v.stage = 'form'; v.conflict = null; render(); }).catch((e) => toast('err', e.message)));
      const finish = btn('完成', 'btn-primary', () => {
        api('/api/gestures/record/finish', {}).then((g) => {
          v.stage = 'saved';
          v.gesture = g;
          v.conflict = null;
          return loadGestures();
        }).then(() => render()).catch((e) => {
          if (e.data && e.data.conflicts) { v.conflict = e.data; render(); } else toast('err', e.message);
        });
      }, 'check');
      finish.id = 'set-rec-finish';
      foot.append(discard, cancel, el('span', 'set-foot-gap'), finish);
      updateRecording(rec);
    }
    function updateRecording(rec) {
      rec = rec || liveRec();
      const msg = $('#set-rec-msg');
      if (!rec || !msg) return;
      msg.textContent = rec.message || '';
      msg.dataset.state = rec.state || '';
      if (rec.name) $('#set-rec-name').textContent = '「' + rec.name + '」';
      if (rec.kind) $('#set-rec-kind').textContent = rec.kind === 'motion' ? '動作' : '靜態姿勢';
      $('#set-rec-count').textContent = rec.sample + '/' + rec.total;
      $('#set-rec-ring').style.setProperty('--p', String(Math.min(1, (rec.sample + (rec.progress || 0)) / Math.max(1, rec.total))));
      const dots = $('#set-rec-dots');
      if (dots.childElementCount !== rec.total) {
        dots.textContent = '';
        for (let i = 0; i < rec.total; i++) dots.append(el('span', 'pr-dot'));
      }
      [...dots.children].forEach((d, i) => d.classList.toggle('is-on', i < rec.sample));
      const log = $('#set-rec-log');
      const lines = (rec.log || []).slice().reverse();
      if (log.dataset.sig !== lines.join('\n')) {
        log.dataset.sig = lines.join('\n');
        log.textContent = '';
        lines.forEach((l) => log.append(el('li', /OK/.test(l) ? 'is-ok' : /重來|太|不穩|不在|動/.test(l) ? 'is-warn' : '', l)));
      }
      const fin = $('#set-rec-finish');
      if (fin) fin.disabled = !rec.can_finish;
      const dis = $('#set-rec-discard');
      if (dis) dis.disabled = !rec.sample;
    }
    function recordSaved(v) {
      const g = gestureById(v.gesture.id) || v.gesture;
      const card = el('div', 'set-card set-rec-done');
      const ic = el('span', 'pr-done-icon');
      ic.innerHTML = ICON('check');
      card.append(ic, el('b', '', '錄好了「' + g.name + '」'), el('small', 'set-help', '存在 ' + ((gestures || {}).custom_folder || 'gestures') + '。綁一個動作它就會開始被偵測。'));
      const r = el('div', 'set-row');
      r.append(btn('綁一個動作', 'btn-small btn-primary', () => go({ view: 'gesture', id: g.id }, 'replace'), 'bolt'),
        btn('到練習場試試', 'btn-small', () => practiceThis(g.id), 'target'));
      card.append(r);
      body.append(card);
    }

    // ---------------------------------------------------------------- 匯入／匯出、備份
    function download(name, text) {
      const blob = new Blob([text], { type: 'application/toml;charset=utf-8' });
      const a = el('a');
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.append(a);
      a.click();
      setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }
    function viewData() {
      setTitle('匯入／匯出、備份');
      body.append(section('匯出'));
      const exAll = btn('匯出全部（.toml）', '', () => api('/api/settings/export').then((r) => { download(r.filename, r.text); toast('ok', '已匯出 ' + r.filename); }).catch((e) => toast('err', e.message)), 'download');
      const orbSel = select(snap.launcher.filter((id) => byId[id]).map((id) => [id, byId[id].label]), snap.launcher[0]);
      const exOrb = btn('匯出這顆球', '', () => api('/api/settings/export?orb=' + encodeURIComponent(orbSel.value)).then((r) => { download(r.filename, r.text); toast('ok', '已匯出 ' + r.filename); }).catch((e) => toast('err', e.message)), 'download');
      const row = el('div', 'set-row');
      row.append(orbSel, exOrb);
      body.append(exAll, field('一顆球（連同它裡面的所有東西）', row, '可以傳給別人，或在另一台電腦匯入。自己上傳的圖片不會跟著走。'));

      body.append(section('匯入'));
      const ta = el('textarea', 'set-input set-textarea');
      ta.placeholder = '把匯出的 .toml（或 JSON）貼在這裡，或選一個檔案';
      ta.spellcheck = false;
      const file = el('input');
      file.type = 'file';
      file.accept = '.toml,.json,text/plain,application/json';
      file.hidden = true;
      file.addEventListener('change', () => {
        const f = file.files && file.files[0];
        if (!f) return;
        f.text().then((t) => { ta.value = t; preview(); });
      });
      const preview = () => {
        if (!ta.value.trim()) { toast('err', '先貼上內容或選一個檔案'); return; }
        api('/api/settings/import/preview', { text: ta.value }).then((r) => go({ view: 'importPreview', text: ta.value, report: r }))
          .catch((e) => toast('err', '看不懂：' + e.message));
      };
      const r2 = el('div', 'set-row');
      r2.append(btn('選檔案…', 'btn-small', () => file.click(), 'upload'), btn('預覽', 'btn-small btn-primary', preview, 'eye'));
      body.append(ta, file, r2);

      body.append(section('備份', el('span', 'set-count', '每次存檔前自動備份，留最近 10 份')));
      if (!(snap.backups || []).length) body.append(note('還沒有備份：第一次從這裡存檔時就會有。'));
      const ul = el('ol', 'set-list');
      (snap.backups || []).forEach((b) => {
        const li = el('li', 'set-item');
        const t = el('span', 'set-item-text');
        const when = new Date(b.time);
        t.append(el('b', '', when.toLocaleString('zh-TW', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })),
          el('small', '', (b.size / 1024).toFixed(1) + ' KB · ' + b.name));
        const o = el('span', 'set-orb is-plain');
        o.innerHTML = ICON('clock');
        const rb = btn('還原', 'btn-small', () => {
          const m = core.modal({ title: '還原到這一份？', icon: 'refresh', body: [el('p', 'modal-text', '現在的設定會先備份，所以還原之後也還能再回來。')],
            actions: [{ label: '取消' }, { label: '還原', primary: true, onClick: () => {
              m.close();
              api('/api/settings/backups/restore', { name: b.name, rev: snap.rev }).then((r) => { setSnap(r.settings); toast('ok', '已還原'); render(); })
                .catch((e) => toast('err', '還原失敗：' + e.message));
            } }] });
        });
        rb.disabled = readonly();
        li.append(o, t, rb);
        ul.append(li);
      });
      body.append(ul);
      body.append(section('設定檔在哪裡'));
      const loc = el('div', 'set-card set-path');
      loc.append(el('code', '', snap.path), el('small', '', '備份在旁邊的 backups，自己的圖示在 icons。也可以用記事本直接改，存檔幾秒內就會套用。'));
      body.append(loc);
    }
    function viewImport(v) {
      setTitle('匯入預覽');
      const r = v.report;
      const chips = el('div', 'set-chips');
      [['新增', r.added.length, 'ok'], ['取代', r.replaced.length, 'warn'], ['首頁多', r.launcher_added.length, 'ok'],
        ['手勢', r.bindings.length, ''], ['設定', r.settings.length, '']].forEach(([l, n, tone]) => {
        if (!n) return;
        const c = el('span', 'set-chip' + (tone ? ' tone-' + tone : ''), l + ' ' + n);
        chips.append(c);
      });
      if (r.empty) chips.append(el('span', 'set-chip', '沒有任何變更'));
      body.append(chips);
      if (!r.ok) {
        const box = el('div', 'set-errors');
        showProblems(box, r.problems, '套用之後設定會有問題，所以不能匯入：');
        body.append(box);
      }
      const list = (head, rows) => {
        if (!rows.length) return;
        body.append(section(head));
        const ul = el('ol', 'set-list');
        rows.forEach((row) => {
          const li = el('li', 'set-item is-static');
          const t = el('span', 'set-item-text');
          t.append(el('b', '', row[0]), el('small', '', row[1]));
          li.append(orbOf(row[2] || {}), t);
          ul.append(li);
        });
        body.append(ul);
      };
      list('會新增', r.added.map((a) => [a.label || a.id, (TYPE_NAME[a.type] || a.type) + ' · ' + a.id, a]));
      list('會取代（同一個 id）', r.replaced.map((a) => [a.label || a.id, '改了：' + a.changes.join('、'), byId[a.id]]));
      list('右邊會多出', r.launcher_added.map((id) => {
        const a = r.added.find((x) => x.id === id) || byId[id] || { id };
        return [a.label || id, '一顆新的球 · ' + id, a];
      }));
      list('手勢', r.bindings.map((b) => [b.gesture, (b.from || '（沒綁）') + ' → ' + b.to, { icon: 'hand' }]));
      list('其他設定', r.settings.map((s) => [s.key, JSON.stringify(s.from) + ' → ' + JSON.stringify(s.to), { icon: 'gear' }]));
      if (r.missing_icons && r.missing_icons.length) body.append(note('有 ' + r.missing_icons.length + ' 個自己上傳的圖示不在包裡，會先用預設圖示。'));
      foot.hidden = false;
      foot.append(el('span', 'set-foot-gap'), btn('取消', 'btn-ghost', () => back()));
      const applyBtn = btn('套用', 'btn-primary', () => {
        api('/api/settings/import/apply', { text: v.text, rev: snap.rev }).then((res) => {
          setSnap(res.settings);
          toast('ok', '匯入了（之前的設定已備份）');
          stack = [{ view: 'home' }];
          render('back');
        }).catch((e) => toast('err', '匯入失敗：' + e.message));
      }, 'check');
      applyBtn.disabled = !r.ok || r.empty || readonly();
      foot.append(applyBtn);
    }

    // ---------------------------------------------------------------- 浮動與收起（[app] 的外殼設定）
    function viewShell() {
      setTitle('浮動與收起');
      const app = (snap.sections || {}).app || {};
      const errBox = el('div', 'set-errors');
      errBox.hidden = true;
      const put = (values, msg) => save([{ op: 'set_section', section: 'app', values }], msg, errBox).then(() => render());
      body.append(note('收起來的時候縮成右邊的一條光；滑鼠碰到螢幕右邊停一下就展開，離開就收回去。也可以整個藏到系統匣。'));
      body.append(section('收起的時候'));
      body.append(segmented([['edge', '縮成右邊一條'], ['tray', '藏到系統匣'], ['minimize', '縮到工作列']], app.dock || 'edge',
        (k) => put({ dock: k }, '已改成：' + { edge: '縮成右邊一條', tray: '藏到系統匣', minimize: '縮到工作列' }[k]), '收起的時候'));
      body.append(section('滑鼠碰右邊'));
      const dwell = input(app.edge_dwell !== undefined ? app.edge_dwell : 0.25, '', 'number');
      dwell.step = '0.05';
      dwell.min = '0';
      dwell.max = '3';
      const delay = input(app.collapse_delay !== undefined ? app.collapse_delay : 0.8, '', 'number');
      delay.step = '0.1';
      delay.min = '0.1';
      delay.max = '10';
      const r = el('div', 'set-row set-row-2');
      r.append(field('停多久才展開（秒）', dwell), field('離開多久才收起（秒）', delay));
      body.append(r, btn('儲存', 'btn-small btn-primary', () => put({ edge_dwell: Number(dwell.value), collapse_delay: Number(delay.value) }, '已儲存'), 'check'));
      body.append(toggle('滑鼠碰右邊就展開', app.edge_reveal !== false, (on) => put({ edge_reveal: on }, on ? '滑鼠碰右邊會展開' : '只用快捷鍵或手勢叫出來')));
      body.append(toggle('系統匣圖示', app.tray !== false, (on) => put({ tray: on }, on ? '系統匣有圖示了（重新啟動後生效）' : '不放系統匣圖示（重新啟動後生效）')));
      body.append(section('視窗'));
      body.append(segmented([['auto', '自動'], ['webview', '原生視窗'], ['browser', '瀏覽器視窗']], app.shell || 'auto',
        (k) => put({ shell: k }, '重新啟動後生效'), '視窗'));
      body.append(el('small', 'set-help', '原生視窗（WebView2）可以永遠在最上層、縮成一條、放系統匣；瀏覽器視窗是以前的 Edge／Chrome app 視窗。自動＝Windows 上有 WebView2 就用原生視窗。'));
      body.append(errBox);
    }

    // ---------------------------------------------------------------- 開關
    function open(opts) {
      if (opts && typeof opts === 'string') opts = { view: opts };
      opts = opts || {};
      openNow = true;
      root.hidden = false;
      document.body.classList.add('has-settings');
      root.classList.remove('is-leaving');
      void root.offsetWidth;
      root.classList.add('is-in');
      core.syncPanel();
      return load().then(() => {
        stack = [{ view: 'home' }];
        if (opts.edit && byId[opts.edit]) {
          const parent = parentsOf(opts.edit).find((p) => p !== 'launcher');
          if (parent) stack.push({ view: 'menu', id: parent });
          stack.push({ view: 'edit', id: opts.edit, focus: opts.focus || null });
        } else if (opts.view) stack.push({ view: opts.view });
        render();
        setTimeout(() => { const f = body.querySelector('button, input, select'); if (f && !opts.edit) f.focus({ preventScroll: true }); }, 80);
      }).catch((e) => { toast('err', '讀不到設定：' + e.message); close(); });
    }
    function close() {
      if (!openNow) return;
      openNow = false;
      stopRecording();
      root.classList.remove('is-in');
      root.classList.add('is-leaving');
      document.body.classList.remove('has-settings');
      core.syncPanel();
      setTimeout(() => { if (!openNow) { root.hidden = true; root.classList.remove('is-leaving'); } }, core.reduceMotion.matches ? 0 : 260);
    }

    backBtn.addEventListener('click', back);
    $('#set-close').addEventListener('click', close);

    return {
      open, close,
      isOpen: () => openNow,
      onKey(e) {
        if (recording) { onRecordKey(e); return; }
        if (e.key === 'Escape') {
          const t = e.target;
          if (t && t.tagName === 'SELECT') return;
          e.preventDefault();
          back();
        }
      },
      // 設定被別人改了（記事本、另一個視窗）：開著的話重新讀（手勢的目錄也重讀：綁定改了，正在偵測的就不一樣了）
      refresh() {
        if (!openNow || body.querySelector('.set-preview')) return;
        const v = stack[stack.length - 1] || {};
        const reload = ['gestures', 'gesture', 'record', 'bindings'].includes(v.view) ? loadGestures().catch(() => {}) : Promise.resolve();
        const keep = body.scrollTop;  // 重畫時留在原地（例如在手指組合的選擇器裡綁了一個，不要跳回最上面）
        Promise.all([load(), reload]).then(() => { v.scroll = keep; render(); }).catch(() => {});
      },
      // 錄自訂手勢的畫面跟著鏡頭的每一格更新（detector 事件帶著 lib.recording）
      onEvent(ev) {
        if (!openNow) return;
        extras().onEvent(ev);
        const v = stack[stack.length - 1];
        if (!v || v.view !== 'record') return;
        if (ev.type === 'detector' && v.stage === 'live') {
          const rec = (ev.lib || {}).recording;
          if (rec) updateRecording(rec);
        } else if (ev.type === 'recording' && ev.state === 'cancelled' && v.stage === 'live') {
          v.stage = 'form';
          toast('info', ev.message || '錄製取消了');
          render();
        } else if (ev.type === 'camera' && v.stage !== 'saved') {
          render();
        }
      },
      frame() {
        if (!openNow) return;
        extras().frame(stack[stack.length - 1] || {});
        const cv = $('#set-rec-canvas');
        if (cv) core.drawHand(cv, 200, '#fbbf24', 2.6); // 跟著手走、放大：錄的時候看得清楚手指
      },
    };
  };
})();
