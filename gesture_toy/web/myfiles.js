// 我的東西（P9）：加一個檔案時「複製一份到 GestureToy／只連過去」、複製的進度、找不到檔案、設定的「我的東西」一頁（管理、匯出匯入連檔案一起）。
// 設計：docs/plans/v040-experience.md 第 7 節；server 那一半：gesture_toy/myfiles.py（/api/myfiles/）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：applyState、onEvent、settings(h)（一頁＋editExtra）；
// 精靈（P8，wizard.js）的三個：wizardPick(kind, done)（「選檔案」「選一個程式」改走我們的選檔：server 開系統的視窗、回一張票）、
// wizardFile(ctx)（第 2 步：複製一份還是只連過去、程式要多勾一行）、wizardSave(ctx)（存之前真的複製、把那一批 ops 的 path 換成 @files/…）。
// 這支只改自己，不改 app.js、settings.js、orbs.js、wizard.js、index.html。
//
// **路徑只從 server 來、不送回去**：選檔與拖放（原生視窗的 drop，完整路徑只在 Python 那一側拿得到）換成一張票；複製只送票（/api/myfiles/add）。
// 「只連過去」寫原本的路徑＝跟以前一樣是設定檔的寫入（精靈的 put_action）。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'myfiles',
  make(core) {
    const { el, api, toast, ICON } = core;
    let st = { picker: false, drop: false, missing: [], limits: {} };
    const picks = new Map();      // 路徑 → 選檔／拖放拿到的票（精靈第 2 步認得出「這個檔有票，可以複製」）
    const choice = new WeakMap(); // 精靈的草稿 → {info, mode: copy|link, execOk, done}（不寫進草稿：草稿會送去 /api/wizard/plan）
    let h = null;                 // 設定畫面的小零件
    let listing = null;           // GET /api/myfiles/state（設定的那一頁；設定改了就丟掉）
    let job = null;               // 正在複製：{id, el, bar, text, name}

    // ================================================================ 小零件
    const icon = (name, cls) => { const s = el('span', cls || 'mf-ico'); s.innerHTML = ICON(name); s.setAttribute('aria-hidden', 'true'); return s; };
    function button(label, cls, onClick, ico, aria) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (ico) b.append(icon(ico));
      if (label) b.append(document.createTextNode(label));
      if (aria) b.setAttribute('aria-label', aria);
      b.addEventListener('click', onClick);
      return b;
    }
    function sizeText(n) {
      n = Number(n) || 0;
      if (n < 1024) return n + ' B';
      if (n < 1048576) return Math.round(n / 1024) + ' KB';
      if (n < 1073741824) return (n / 1048576).toFixed(1).replace(/\.0$/, '') + ' MB';
      return (n / 1073741824).toFixed(2).replace(/\.00$/, '') + ' GB';
    }
    function note(text, tone) {
      const n = el('p', 'mf-note' + (tone ? ' is-' + tone : ''));
      n.append(icon(tone === 'warn' ? 'lock' : 'spark'), el('span', '', text));
      return n;
    }
    const stem = (name) => { const i = name.lastIndexOf('.'); return i > 0 ? name.slice(0, i) : name; };
    const day = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : (d.getMonth() + 1) + '/' + d.getDate(); };
    // 程式要多勾一行：複製它一定要；「只連過去」只有不是從「選一個程式」來的（選檔案、拖進來的 .js .lnk 不一定看得出來是程式）
    const needsOk = (c) => c.info.exec && (c.mode === 'copy' || !c.info.program);

    // ================================================================ 選檔：server 開系統的視窗、回一張票
    async function pick(kind) {
      try {
        const r = await api('/api/myfiles/pick', { kind });
        if (r.cancelled) return null;
        picks.set(r.path, r);
        return r;
      } catch (e) {
        toast('err', e.status === 501 ? '這裡沒有選檔視窗：把位置貼進輸入框（只連過去）' : '開不了選檔視窗：' + e.message);
        return null;
      }
    }

    // ================================================================ 精靈（P8）的三個掛載點
    function wizardPick(kind, done) {
      if (!st.picker || (kind !== 'file' && kind !== 'program')) return false;   // 沒有選檔視窗：精靈自己說
      pick(kind).then((info) => { if (info) done({ path: info.path, label: info.kind === 'file' ? stem(info.name) : info.name }); });
      return true;
    }
    function wizardFile(ctx) {
      const d = ctx.draft;
      let c = choice.get(d);
      const info = picks.get(d.path);
      if (info && (!c || c.info !== info)) {
        c = { info, mode: info.can_copy ? info.suggest : 'link', execOk: false, done: null };
        choice.set(d, c);
      }
      const box = el('div', 'mf-wiz');
      ctx.box.append(box);
      paintChoice(box, c);
    }
    function paintChoice(box, c) {
      box.textContent = '';
      if (!c) {
        box.append(note(st.picker ? '只連到原本的位置。要複製一份進 GestureToy：回上一步按「選檔案或資料夾」選它一次'
          : '只連到原本的位置：搬走就打不開了'));
        return;
      }
      const info = c.info;
      const head = el('div', 'mf-file');
      head.append(icon(info.icon, 'mf-file-ico'), el('span', 'mf-file-text', info.name + (info.kind === 'file' ? ' · ' + sizeText(info.size) : '')));
      box.append(head);
      if (info.kind === 'folder') { box.append(note('資料夾只連過去，不複製整個資料夾（太大、而且一直在變）')); return; }
      const group = el('div', 'mf-opts');
      group.setAttribute('role', 'radiogroup');
      group.setAttribute('aria-label', '複製一份還是只連過去');
      const opt = (mode, title, lines, disabled) => {
        const b = el('button', 'mf-opt');
        b.type = 'button';
        b.dataset.mode = mode;
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', c.mode === mode ? 'true' : 'false');
        b.disabled = !!disabled;
        const dot = el('span', 'mf-opt-dot');
        dot.setAttribute('aria-hidden', 'true');
        const t = el('span', 'mf-opt-text');
        t.append(el('b', '', title));
        lines.forEach((l) => t.append(el('small', l.cls || '', l.text)));
        b.append(dot, t);
        b.addEventListener('click', () => { c.mode = mode; paintChoice(box, c); const again = box.querySelector('.mf-opt[data-mode="' + mode + '"]'); if (again) again.focus(); });
        group.append(b);
      };
      const rec = (m) => (info.suggest === m ? '（建議）' : '');
      opt('copy', '複製一份到 GestureToy' + rec('copy'), info.too_big
        ? [{ text: '太大了（最多 ' + sizeText((st.limits || {}).max || 0) + '）：只能連過去' }]
        : [{ text: '原本的檔案之後搬走、刪掉，這裡還是打得開。' }, { text: '原本的檔案之後改了，這一份不會跟著變。' }], !info.can_copy);
      opt('link', '只連到原本的位置' + rec('link'), [{ text: info.path, cls: 'mf-path' }, { text: '永遠是最新的；但搬走就打不開了。' }]);
      box.append(group);
      if (info.big && c.mode === 'copy') box.append(note('這個檔 ' + sizeText(info.size) + '，複製要一點時間、也佔一樣多的空間', 'warn'));
      if (info.exec) {
        box.append(note(info.program ? '這是一個程式：按了這個工具就會執行它。加的時候不會執行。'
          : '這是一個程式或腳本（' + info.name.slice(info.name.lastIndexOf('.')) + '）：按了這個工具就會執行它。加的時候不會執行。', 'warn'));
        if (needsOk(c)) {
          const lab = el('label', 'mf-exec-ok');
          const cb = el('input');
          cb.type = 'checkbox';
          cb.checked = c.execOk;
          cb.addEventListener('change', () => { c.execOk = cb.checked; });
          lab.append(cb, el('span', '', '我知道這是一個程式，按了就會執行'));
          box.append(lab);
        }
      }
    }
    async function wizardSave(ctx) {
      const d = ctx.draft;
      const c = d && d.type === 'open' ? choice.get(d) : null;
      const op = (ctx.ops || []).find((o) => o.op === 'put_action' && o.action && o.action.id === ctx.id);
      if (!c || !op || c.info.path !== d.path) return;   // 用已經有的工具、或草稿不是這個檔：不動
      if (needsOk(c) && !c.execOk) throw new Error('這是一個程式：回上一步勾「我知道這是一個程式，按了就會執行」才加得進去');
      const a = op.action;
      if (a.icon === 'folder' && c.info.kind === 'file') a.icon = c.info.icon;   // 圖示照副檔名（沒換過圖示的才換）
      if (c.mode !== 'copy' || c.info.kind !== 'file') return;
      if (!c.done || c.done.id !== ctx.id) c.done = Object.assign({ id: ctx.id }, await copyIn(c.info, ctx.id, c.execOk));
      a.path = c.done.path;
      a.source = c.done.source;
    }
    async function copyIn(info, id, execOk) {
      showJob(id, info);
      try {
        return await api('/api/myfiles/add', { ticket: info.ticket, id, exec_ok: !!execOk });
      } catch (e) {
        if (e.data && e.data.code === 'ticket') picks.delete(info.path);
        throw new Error(e.data && e.data.code === 'cancelled' ? '取消了：沒有加進去' : '複製不了：' + e.message);
      } finally { dropJob(); }
    }

    // ================================================================ 複製的進度（大檔案）：一條、可以取消
    function showJob(id, info) {
      dropJob();
      const box = el('div', 'mf-job');
      box.setAttribute('role', 'status');
      const text = el('span', 'mf-job-text', '複製「' + info.name + '」…');
      const track = el('div', 'mf-job-track');
      const bar = el('div', 'mf-job-bar');
      track.append(bar);
      const stop = button('取消', 'btn-small mf-job-stop', () => api('/api/myfiles/cancel', { id }).catch(() => {}));
      box.append(icon('download'), text, stop, track);
      box.hidden = info.size < 1048576;   // 1 MB 以下一下就好：不閃一條
      core.layer().append(box);
      job = { id, el: box, bar, text, name: info.name };
    }
    function dropJob() { if (job) { job.el.remove(); job = null; } }

    // ================================================================ 找不到檔案：那一列標起來（按下去之前就知道）
    function markRows() {
      const miss = new Set(st.missing || []);
      document.querySelectorAll('.o-row[data-id]').forEach((r) => {
        if (miss.has(r.dataset.id)) r.setAttribute('data-mf-missing', 'true');
        else if (r.hasAttribute('data-mf-missing')) r.removeAttribute('data-mf-missing');
      });
    }
    const rows = document.getElementById('o-rows');
    if (rows && window.MutationObserver) new MutationObserver(() => { if ((st.missing || []).length) markRows(); }).observe(rows, { childList: true });

    // ================================================================ 拖放（原生視窗）：完整路徑只在 server 那一側，換成票再告訴我們
    function dropped(info) {
      picks.set(info.path, info);
      const wiz = document.querySelector('.wiz');
      // 精靈收了這一下（它自己的 drop：拿不到完整路徑先說「用選檔案」）而且還在第 1 步：換成有票的這一個
      if (!wiz || wiz.dataset.step !== '1') return;
      core.parts.call('openWizard', { from: 'drop', text: info.path, inputs: 1 });
    }

    // ================================================================ 設定 →「我的東西」
    function load() {
      return api('/api/myfiles/state').then((r) => { listing = r; return r; });
    }
    function viewMyFiles() {
      h.setTitle('我的東西');
      const body = h.body;
      if (!listing) {
        body.append(el('p', 'set-help', '讀取中…'));
        load().then(() => { if (h.current().view === 'mf') h.render(); }).catch((e) => toast('err', '讀不到：' + e.message));
        return;
      }
      const L = listing;
      const ro = h.readonly();
      const intro = el('div', 'set-card mf-intro');
      intro.append(el('b', 'mf-total', '我的檔案：' + L.total.count + ' 個、' + sizeText(L.total.bytes)),
        el('small', '', '複製進來的檔放在 ' + L.folder + '：升級、解除安裝都不會動它（解除安裝時選「刪除我的資料」才會）。'));
      const r0 = el('div', 'set-row');
      r0.append(button('打開「我的東西」資料夾', 'btn-small mf-open-root', () => reveal({}), 'folder'));
      intro.append(r0);
      body.append(intro);

      const copies = L.items.filter((i) => i.mode === 'copy');
      const links = L.items.filter((i) => i.mode === 'link');
      body.append(h.section('複製進來的', el('span', 'set-count', copies.length + ' 個')));
      if (!copies.length) body.append(el('p', 'set-help', '還沒有：新增一個工具 →「選檔案或資料夾」→「複製一份到 GestureToy」。'));
      const ol = el('ol', 'set-list mf-list');
      copies.forEach((i) => ol.append(itemRow(i, ro)));
      body.append(ol);
      if (links.length) {
        body.append(h.section('只連到原本的位置', el('span', 'set-count', links.length + ' 個')));
        const ol2 = el('ol', 'set-list mf-list');
        links.forEach((i) => ol2.append(itemRow(i, ro)));
        body.append(ol2);
      }

      body.append(h.section('整理'));
      const tidy = el('div', 'set-card mf-tidy');
      const orphan = el('div', 'set-row');
      orphan.append(el('span', 'mf-tidy-text', '沒有工具在用的：' + L.orphans.count + ' 個、' + sizeText(L.orphans.bytes)));
      const cb = button('清掉沒有工具在用的', 'btn-small mf-clean', () => api('/api/myfiles/clean', {})
        .then((r) => { toast('ok', r.moved + ' 個檔放進垃圾桶了'); refresh(); }).catch((e) => toast('err', e.message)), 'trash');
      cb.disabled = !L.orphans.count;
      orphan.append(cb);
      const trash = el('div', 'set-row');
      trash.append(el('span', 'mf-tidy-text', '垃圾桶：' + L.trash.count + ' 個、' + sizeText(L.trash.bytes) + '（' + L.trash.days + ' 天後自己清掉）'));
      const tb = button('清空', 'btn-small btn-danger mf-empty', () => confirmEmpty(), 'trash');
      tb.disabled = !L.trash.count;
      trash.append(tb);
      tidy.append(orphan, trash);
      body.append(tidy);

      body.append(h.section('匯出／匯入（連檔案一起）'));
      const io = el('div', 'set-card mf-io');
      io.append(el('small', '', '一個 .zip：設定＋複製進來的檔＋自己上傳的圖示＋自己錄的手勢。只要設定檔：設定 → 匯入／匯出、備份。'));
      const r1 = el('div', 'set-row');
      r1.append(button('匯出設定＋我的檔案（.zip，' + sizeText(L.total.bytes) + '）', 'btn-small mf-export', () => exportZip(), 'download'));
      const ib = button('匯入 .zip…', 'btn-small mf-import', () => importZip(), 'upload');
      ib.disabled = ro || !L.picker;
      r1.append(ib);
      io.append(r1);
      body.append(io);
    }
    function itemRow(i, ro) {
      const li = el('li', 'set-item mf-item' + (i.missing ? ' is-missing' : ''));
      li.dataset.id = i.id;
      const top = el('div', 'mf-item-top');
      const orb = el('span', 'set-orb is-plain');
      orb.append(icon(i.kind || 'note'));
      const t = el('span', 'mf-item-text');
      t.append(el('b', '', i.label));
      const what = [i.name];
      if (i.mode === 'copy' && !i.missing) what.push(sizeText(i.size), (day(i.copied) ? day(i.copied) + ' 複製進來的' : ''));
      t.append(el('small', 'mf-item-what', what.filter(Boolean).join(' · ')));
      top.append(orb, t);
      li.append(top);
      if (i.missing) li.append(note('找不到檔案' + (i.mode === 'copy' ? '：那一份被刪了或搬走了，換成新的版本就好' : '：原本的檔搬走了，重新選一次'), 'warn'));
      if (i.mode === 'copy') {
        li.append(el('small', 'mf-where', '放在 GestureToy 的資料夾裡：' + i.where));
        if (i.source) li.append(el('small', 'mf-where', '從 ' + i.source + ' 複製來的'));
      } else li.append(el('small', 'mf-where', i.path));
      const r = el('div', 'set-row mf-acts');
      r.append(button('打開所在資料夾', 'btn-small mf-reveal', () => reveal({ id: i.id }), 'folder'));
      const rep = button(i.mode === 'copy' ? '換成新的版本' : '重新選', 'btn-small mf-replace', () => replace(i), 'refresh');
      rep.disabled = ro || !listing.picker;
      const rm = button('移除', 'btn-small btn-danger mf-remove', () => remove(i), 'trash');
      rm.disabled = ro;
      r.append(rep, rm);
      li.append(r);
      return li;
    }
    function reveal(body) {
      api('/api/myfiles/reveal', body).then((r) => toast('ok', '打開了 ' + r.folder)).catch((e) => toast('err', e.message));
    }
    function refresh() {
      listing = null;
      return h.reload().then(load).then(() => { if (h.current().view === 'mf') h.render(); }).catch((e) => toast('err', e.message));
    }
    function confirmExec(info) {
      return new Promise((resolve) => {
        if (!info.exec) { resolve(true); return; }
        const lab = el('label', 'mf-exec-ok');
        const cb = el('input');
        cb.type = 'checkbox';
        lab.append(cb, el('span', '', '我知道這是一個程式，按了就會執行'));
        core.modal({
          title: '這是一個程式', icon: 'lock', tone: 'warn', onClose: () => resolve(false),
          body: [el('p', '', '「' + info.name + '」按了就會執行。加的時候不會執行它。'), lab],
          actions: [{ label: '取消', onClick: (m) => { m.close(true); resolve(false); } },
            { label: '加進去', primary: true, onClick: (m) => { if (!cb.checked) { cb.focus(); return; } m.close(true); resolve(true); } }],
        });
      });
    }
    async function replace(i) {
      const info = await pick('file');
      if (!info) return;
      if (info.kind !== 'file') { toast('err', '要選一個檔案'); return; }
      if (!await confirmExec(info)) return;
      try {
        if (i.mode === 'copy') {
          showJob(i.id, info);
          try { await api('/api/myfiles/replace', { id: i.id, ticket: info.ticket, rev: h.snap().rev, exec_ok: info.exec }); } finally { dropJob(); }
          toast('ok', '「' + i.label + '」換成新的版本了');
        } else {
          const raw = (h.snap().actions || []).find((a) => a.id === i.id);
          if (!raw) throw new Error('找不到這個工具');
          if (!await h.save([{ op: 'put_action', action: Object.assign({}, raw, { path: info.path }) }], '「' + i.label + '」改連到新的檔')) return;
        }
      } catch (e) { toast('err', '換不了：' + e.message); }
      refresh();
    }
    function remove(i) {
      const done = (copy) => (m) => {
        m.close(true);
        api('/api/myfiles/remove', { id: i.id, rev: h.snap().rev, delete_copy: copy })
          .then((r) => { toast('ok', '拿掉了「' + i.label + '」' + (r.trashed ? '，那一份放進垃圾桶了' : '')); refresh(); })
          .catch((e) => { toast('err', '拿不掉：' + e.message); refresh(); });
      };
      core.modal(i.mode === 'copy' ? {
        title: '拿掉「' + i.label + '」？', icon: 'trash', tone: 'warn',
        body: [el('p', '', 'GestureToy 裡的那一份也刪掉嗎？刪掉的先放進垃圾桶，' + ((listing && listing.trash.days) || 30) + ' 天內還原得回來（例如還原之前的備份）。')],
        actions: [{ label: '取消' }, { label: '留著那一份', onClick: done(false) }, { label: '刪掉', danger: true, onClick: done(true) }],
      } : {
        title: '拿掉「' + i.label + '」？', icon: 'trash', tone: 'warn',
        body: [el('p', '', '只拿掉這個工具：原本的檔案不會動。')],
        actions: [{ label: '取消' }, { label: '拿掉', danger: true, onClick: done(false) }],
      });
    }
    function confirmEmpty() {
      core.modal({
        title: '清空垃圾桶？', icon: 'trash', tone: 'warn',
        body: [el('p', '', '裡面的檔會真的刪掉，還原舊的備份也找不回來了。')],
        actions: [{ label: '取消' }, { label: '清空', danger: true, onClick: (m) => {
          m.close();
          api('/api/myfiles/trash/empty', {}).then(() => { toast('ok', '清空了'); refresh(); }).catch((e) => toast('err', e.message));
        } }],
      });
    }
    async function exportZip() {
      try {
        const r = await fetch('/api/myfiles/export', { headers: { 'X-GestureToy-Token': core.token } });
        if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.error || r.statusText); }
        const blob = await r.blob();
        const m = /filename="?([^";]+)"?/.exec(r.headers.get('content-disposition') || '');
        const a = el('a');
        a.href = URL.createObjectURL(blob);
        a.download = m ? m[1] : 'gesturetoy.zip';
        document.body.append(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
        toast('ok', '匯出了（' + sizeText(blob.size) + '）');
      } catch (e) { toast('err', '匯出不了：' + e.message); }
    }
    async function importZip() {
      const info = await pick('import');
      if (!info) return;
      let pv;
      try { pv = await api('/api/myfiles/import/preview', { ticket: info.ticket }); } catch (e) { toast('err', '匯入不了：' + e.message); return; }
      const nodes = [];
      const s = pv.settings;
      if (s) {
        const parts = [];
        if (s.added.length) parts.push('加進來 ' + s.added.length + ' 個工具');
        if (s.replaced.length) parts.push('取代 ' + s.replaced.length + ' 個同名的');
        if (s.launcher_added.length) parts.push('首頁多 ' + s.launcher_added.length + ' 顆球');
        if (s.bindings.length) parts.push(s.bindings.length + ' 個手勢綁定');
        nodes.push(el('p', 'mf-imp-sum', parts.length ? '設定：' + parts.join('、') : '設定：沒有要改的'));
      }
      if (pv.problems.length) {
        const ul = el('ul', 'mf-problems');
        pv.problems.forEach((p) => ul.append(el('li', '', p)));
        nodes.push(ul);
      }
      const picked = new Set(pv.files.filter((f) => !f.exec).map((f) => f.entry));
      const total = el('p', 'mf-imp-total');
      const sum = () => pv.files.filter((f) => picked.has(f.entry)).reduce((n, f) => n + f.size, 0);
      const big = el('label', 'mf-exec-ok mf-big-ok');
      const bigBox = el('input');
      bigBox.type = 'checkbox';
      big.append(bigBox, el('span', '', '解開來超過 ' + sizeText(pv.limits.import_soft) + '，我確定要'));
      const paintTotal = () => {
        const n = sum();
        total.textContent = '要解開的檔：' + picked.size + ' 個、' + sizeText(n);
        big.hidden = n <= pv.limits.import_soft;
      };
      if (pv.files.length) {
        const ul = el('ul', 'mf-imp-files');
        pv.files.forEach((f) => {
          const li = el('li', f.exec ? 'is-exec' : '');
          const lab = el('label', 'mf-imp-file');
          const cb = el('input');
          cb.type = 'checkbox';
          cb.checked = picked.has(f.entry);
          cb.addEventListener('change', () => { if (cb.checked) picked.add(f.entry); else picked.delete(f.entry); paintTotal(); });
          lab.append(cb, el('span', '', f.name + ' · ' + sizeText(f.size) + (f.exec ? '（程式：按了就會執行）' : '') + (f.exists ? '（會換掉現在的）' : '')));
          li.append(lab);
          ul.append(li);
        });
        nodes.push(ul, total, big);
        paintTotal();
      }
      if (pv.icons || pv.gestures) nodes.push(el('small', 'set-help', '另外：' + pv.icons + ' 個自己上傳的圖示、' + pv.gestures + ' 個自己錄的手勢（已經有的不蓋）'));
      core.modal({
        title: '匯入「' + pv.name + '」', icon: 'upload', wide: true, body: nodes,
        actions: [{ label: '取消' }, { label: '匯入', primary: true, onClick: (m) => {
          if (sum() > pv.limits.import_soft && !bigBox.checked) { bigBox.focus(); return; }
          m.close(true);
          api('/api/myfiles/import/apply', { ticket: info.ticket, rev: h.snap().rev, files: [...picked], big_ok: bigBox.checked })
            .then((r) => { toast('ok', '匯入了：' + r.report.files.length + ' 個檔'); refresh(); })
            .catch((e) => toast('err', '匯入不了：' + e.message));
        } }],
      });
    }

    // 編輯一個開檔案的工具：它的檔在哪、打開所在資料夾、到「我的東西」管理
    function editExtra(v, body) {
      const d = v.draft;
      if (!d || d.type !== 'open' || !/^@files[\\/]/i.test(d.path || '')) return;
      const box = el('div', 'set-card mf-edit');
      box.append(el('b', '', '放在 GestureToy 的資料夾裡'));
      if (d.source) box.append(el('small', 'mf-where', '從 ' + d.source + ' 複製來的'));
      const r = el('div', 'set-row');
      r.append(button('打開所在資料夾', 'btn-small', () => reveal({ id: d.id }), 'folder'),
        button('到「我的東西」管理', 'btn-small btn-ghost', () => h.go({ view: 'mf' }), 'chevron'));
      box.append(r);
      body.append(box);
    }

    return {
      applyState(s) { if (s && s.myfiles) { st = s.myfiles; markRows(); } },
      onEvent(ev) {
        if (ev.type === 'config') { listing = null; return; }
        if (ev.type !== 'myfiles') return;
        if (ev.op === 'progress' && job && ev.id === job.id) {
          const p = ev.total ? Math.min(1, ev.done / ev.total) : 0;
          job.bar.style.transform = 'scaleX(' + p.toFixed(3) + ')';
          job.text.textContent = '複製「' + job.name + '」… ' + Math.round(p * 100) + '%（' + sizeText(ev.done) + '／' + sizeText(ev.total) + '）';
        } else if (ev.op === 'missing') {
          st.missing = ev.ids || [];
          markRows();
          listing = null;
        } else if (ev.op === 'dropped') {
          dropped(ev);
        } else if (ev.op === 'error' && !ev.id) {
          toast('err', ev.message);
        }
      },
      settings(hh) {
        h = hh;
        return {
          links: [{ icon: 'folder', label: '我的東西', sub: '複製進來的檔：在哪、多大、換新的版本、拿掉；連檔案一起匯出', view: 'mf' }],
          views: { mf: viewMyFiles },
          editExtra,
        };
      },
      wizardPick, wizardFile, wizardSave,
    };
  },
});
