// 設定畫面的「擴充組」（settings.js 用 window.GTSettingsExtra 掛進來；這裡包住 lab.js 的那一份，兩邊的頁都在）。
//
//   一組＝一顆現成的球（內建的 config/packs/<id>.toml，或你匯入的 .toml）。預設的設定裡沒有。
//   「加入這組」＝POST /api/settings/packs/<id>/add {rev}：只加你還沒有的 id，你改過的不蓋（server 的 settings.add_pack）。
//   「匯入擴充組」：在這個網頁裡讀你選的 .toml，把**內容**送給 server 預覽（同一個驗證器）、再按「加入這組」才寫。
//   「讀按鍵檔」：一組的 [pack.env_map] 寫了哪幾個 key，網頁就**只把那幾個 key 的行**送給 server（其他行不離開這個網頁），
//   server 換成按鍵、寫進那幾項的 keys。建議的手勢預設不綁：一個一個按「綁上」（set_bindings，那個手勢空著才給按）。
//
// 設定檔來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。這裡不執行任何東西。
'use strict';
(function () {
  const KEY_LINE = /^([A-Z][A-Z0-9_]{0,63})\s*=/;
  const KEYS_MAX = 64 * 1024; // 比這大的檔不像按鍵檔：不讀
  const PACK_MAX = 64 * 1024; // 跟 server 的 packs.PACK_MAX 一樣

  const base = window.GTSettingsExtra;
  window.GTSettingsExtra = function (h) {
    const inner = (base && base(h)) || {};
    const { core, el, btn, section, note, setTitle, body, foot } = h;
    const { api, toast, ICON } = core;

    function orb(a) {
      const o = el('span', 'set-orb');
      o.style.setProperty('--c', a.color || '#7c5cff');
      o.append(core.iconNode({ icon: a.icon || '', type: a.type }, 'set-orb-icon'));
      return o;
    }
    function penBtn(aria, onClick) {
      const b = el('button', 'set-icon-btn');
      b.type = 'button';
      b.innerHTML = ICON('pencil');
      b.setAttribute('aria-label', aria);
      b.title = aria;
      b.addEventListener('click', onClick);
      return b;
    }
    function tag(text, tone) { return el('span', 'set-tag' + (tone ? ' tone-' + tone : ''), text); }
    function row(a, title, sub, tools) {
      const li = el('li', 'set-item is-static');
      const t = el('span', 'set-item-text');
      t.append(el('b', '', title));
      if (sub) t.append(typeof sub === 'string' ? el('small', '', sub) : sub);
      li.append(orb(a), t);
      (tools || []).filter(Boolean).forEach((x) => li.append(x));
      return li;
    }
    function refetch(v) { v.data = null; v.scroll = body.scrollTop; h.render(); } // 留在原地（綁完一個不要跳回最上面）
    // 寫完（加入、讀按鍵檔、選程式、綁手勢、匯入）：設定畫面的 snapshot 重讀（版本才對得上），這一頁重抓
    function afterWrite(v) { return h.reload().then(() => refetch(v)).catch(() => refetch(v)); }
    function problemsOf(e) { return e.data && e.data.problems && e.data.problems.length ? '：' + e.data.problems.join('；') : ''; }

    // 人選一個檔，在這個網頁裡讀成文字（不送路徑；太大的不讀）
    function pickText(accept, max, onText) {
      const file = el('input');
      file.type = 'file';
      if (accept) file.accept = accept;
      file.hidden = true;
      file.addEventListener('change', () => {
        const f = file.files && file.files[0];
        file.remove();
        if (!f) return;
        if (f.size > max) { toast('err', '這個檔太大了（最多 ' + Math.round(max / 1024) + ' KB）'); return; }
        f.text().then(onText).catch((e) => toast('err', '讀不了：' + e.message));
      });
      file.addEventListener('cancel', () => file.remove());
      document.body.append(file); // 掛在頁面上、不在 #set-body（設定畫面重畫會清掉那裡）；選完或取消就拿掉
      file.click();
    }

    function summary(name, r) {
      const parts = [];
      if (r.added.length) parts.push('加了 ' + r.added.length + ' 項');
      if (r.keys.length) parts.push('更新了 ' + r.keys.length + ' 個快速鍵');
      if (r.keys_file && r.keys_file.read.length && !r.keys.length && !r.added.length) parts.push('按鍵本來就一樣');
      return parts.length ? name + '：' + parts.join('、') + (r.changed ? '（之前的設定已備份）' : '') : name + '：都加好了，沒有要改的';
    }

    function add(v, p, keysText) {
      if (h.readonly()) { toast('err', (h.snap() || {}).reason || '現在不能改設定'); return; }
      const payload = { rev: h.snap().rev };
      if (keysText !== undefined) payload.keys_text = keysText;
      api('/api/settings/packs/' + encodeURIComponent(p.id) + '/add', payload).then((res) => {
        v.report = Object.assign({ pack: p.id }, res.report);
        toast('ok', summary(p.name, res.report));
        return afterWrite(v);
      }).catch((e) => {
        if (e.status === 409) { toast('err', e.message); afterWrite(v); return; }
        toast('err', '沒有加：' + e.message + problemsOf(e));
      });
    }

    function readKeys(v, p) {
      const wanted = new Set(p.env_keys);
      pickText('', KEYS_MAX, (text) => {
        // 只留這一組對照表裡那幾個 key 的行：其他行（別的設定、任何東西）不離開這個網頁
        const lines = text.split(/\r?\n/).map((s) => s.trim()).filter((s) => {
          const m = s.match(KEY_LINE);
          return !!m && wanted.has(m[1]);
        });
        if (!lines.length) { toast('err', '這個檔裡沒有 ' + p.env_keys.join('、') + ' 任何一個'); return; }
        add(v, p, lines.join('\n'));
      });
    }

    function pickExe(v, p) {
      const raw = ((h.snap() || {}).actions || []).find((a) => a.id === p.launch);
      if (!raw) { toast('err', '先「加入這組」'); return; }
      api('/api/settings/browse', { kind: 'program' }).then((r) => {
        if (!r.path) return;
        h.save([{ op: 'put_action', action: Object.assign({}, raw, { path: r.path }) }], '找到了：' + r.path).then((ok) => { if (ok) refetch(v); });
      }).catch((e) => {
        toast('err', (e.status === 501 ? '這裡沒有原生的選檔視窗：在項目裡直接輸入路徑' : '開不了選檔視窗：' + e.message));
        if (e.status === 501) h.go({ view: 'edit', id: p.launch });
      });
    }

    function bind(v, s) {
      const b = {};
      b[s.gesture] = s.action;
      h.save([{ op: 'set_bindings', bindings: b }], '綁好了：' + s.name + ' → ' + s.label).then((ok) => { if (ok) refetch(v); });
    }

    function forget(v, p) {
      const m = core.modal({
        title: '從清單拿掉「' + p.name + '」？', icon: 'trash',
        body: [el('p', 'modal-text', '只拿掉這一組的說明（偵測、讀按鍵檔、建議的手勢）。已經加進你設定的球與項目不動，要刪請到那顆球裡刪。')],
        actions: [{ label: '取消' }, { label: '拿掉', primary: true, onClick: () => {
          m.close();
          api('/api/settings/packs/' + encodeURIComponent(p.id) + '/forget', {}).then(() => { toast('ok', '拿掉了：' + p.name); refetch(v); })
            .catch((e) => toast('err', '拿不掉：' + e.message));
        } }],
      });
    }

    function importPack() {
      pickText('.toml,text/plain', PACK_MAX, (text) => {
        api('/api/settings/packs/import/preview', { text }).then((r) => h.go({ view: 'packImport', text, preview: r }))
          .catch((e) => toast('err', '不能匯入：' + e.message + problemsOf(e)));
      });
    }

    function chipRow(defs, unchanged) {
      const chips = el('div', 'set-chips');
      defs.forEach(([l, n, tone]) => {
        if (n) chips.append(el('span', 'set-chip' + (tone ? ' tone-' + tone : ''), l + ' ' + n));
      });
      if (unchanged) chips.append(el('span', 'set-chip', unchanged));
      return chips;
    }

    function reportCard(r) {
      const box = el('div', 'set-card set-pack-report');
      box.append(chipRow([['新增', r.added.length, 'ok'], ['保留你的', r.kept.length, ''], ['更新按鍵', r.keys.length, 'ok'],
        ['首頁多', r.launcher_added.length, 'ok']], r.changed ? '' : '設定沒有變'));
      const lines = [];
      r.keys.forEach((k) => lines.push(k.label + '：' + (k.from || []).join('+') + ' → ' + k.to.join('+')));
      const kf = r.keys_file;
      if (kf) {
        if (kf.read.length) lines.push('從檔案讀到：' + kf.read.join('、'));
        if (kf.missing.length) lines.push('檔案裡沒有（那幾項不動）：' + kf.missing.join('、'));
        if (kf.empty.length) lines.push('檔案裡是空的（那個程式通常不註冊它）：' + kf.empty.join('、'));
        kf.problems.forEach((x) => lines.push('看不懂：' + x));
      }
      if (lines.length) {
        const ul = el('ul', 'set-pack-lines');
        lines.forEach((x) => ul.append(el('li', '', x)));
        box.append(ul);
      }
      return box;
    }

    function itemList(p, editable) {
      const list = el('ol', 'set-list');
      p.items.forEach((it) => {
        let sub;
        if (it.type === 'hotkey') {
          sub = el('small', '');
          sub.append(core.keycaps(it.keys, 'keys'));
          if (it.env) sub.append(' · ' + it.env);
        } else if (it.type === 'open') sub = it.path;
        else if (it.type === 'menu') sub = '這組的球';
        let tool = null;
        if (editable) {
          tool = it.have ? penBtn('編輯「' + it.label + '」', () => h.go({ view: it.type === 'menu' ? 'menu' : 'edit', id: it.id }))
            : tag('還沒加', 'warn');
        } else if (it.have) tool = tag('你已經有了（不蓋）');
        list.append(row(it, it.label, sub, [tool]));
      });
      return list;
    }

    function drawPack(v, p) {
      const head = el('div', 'set-card set-intro');
      const tags = el('div', 'set-tags');
      tags.append(p.builtin ? tag('內建') : tag('你匯入的'));
      tags.append(p.installed ? tag(p.missing.length ? '加了，少 ' + p.missing.length + ' 項' : '已加入', p.missing.length ? 'warn' : 'ok')
        : tag('還沒加入'));
      if (p.installed && p.detects && p.running !== null && p.running !== undefined) {
        tags.append(p.running ? tag('執行中', 'ok') : tag('沒看到它的視窗', 'warn'));
      }
      head.append(el('b', '', p.name));
      if (p.summary) head.append(el('small', '', p.summary));
      head.append(tags);
      body.append(head);
      if (v.report && v.report.pack === p.id) body.append(reportCard(v.report));

      const actions = el('div', 'set-row');
      const addBtn = btn(!p.installed ? '加入這組' : (p.missing.length ? '補回少的 ' + p.missing.length + ' 項' : '再加一次（不會重複）'),
        !p.installed || p.missing.length ? 'btn-primary' : '', () => { v.report = null; add(v, p); }, 'plus');
      addBtn.disabled = h.readonly();
      actions.append(addBtn);
      if (p.env_keys.length) {
        const keysBtn = btn('讀它的按鍵檔' + (p.keys_file ? '（' + p.keys_file + '）' : '') + '…', '', () => readKeys(v, p), 'upload');
        keysBtn.disabled = h.readonly();
        actions.append(keysBtn);
      }
      if (p.installed && p.launch) {
        const exe = btn('選它的程式…', '', () => pickExe(v, p), 'folder');
        exe.disabled = h.readonly();
        actions.append(exe);
      }
      if (!p.builtin) actions.append(btn('從清單拿掉', 'btn-ghost', () => forget(v, p), 'trash'));
      body.append(actions);
      if (p.env_keys.length) {
        body.append(el('small', 'set-help', '快速鍵要跟那個程式自己的設定一樣。讀按鍵檔時只看 ' + p.env_keys.join('、')
          + ' 這幾行，其他行不會離開這個畫面；存下來的只有按鍵。也可以逐項按筆改。'));
      }
      (p.conflicts || []).forEach((c) => body.append(note(c, 'warn')));

      body.append(section('項目', el('span', 'set-count', p.items.length + ' 項')));
      body.append(itemList(p, true));

      if (p.suggested.length) {
        body.append(section('建議的手勢', el('span', 'set-count', '預設不綁')));
        const sl = el('ol', 'set-list');
        p.suggested.forEach((s) => {
          let tool;
          if (s.bound === s.action) tool = tag('綁好了', 'ok');
          else if (s.bound) tool = tag('已經綁了「' + (s.bound_label || s.bound) + '」');
          else if (!s.can_bind) tool = tag('先加入這組');
          else {
            tool = btn('綁上', 'btn-small', () => bind(v, s), 'hand');
            tool.disabled = h.readonly();
          }
          sl.append(row({ icon: 'hand', color: '#22d3ee' }, s.name, '→ ' + s.label, [tool]));
        });
        body.append(sl);
        body.append(el('small', 'set-help', '想換別的手勢：設定 → 手勢，綁到這一組的項目就好。'));
      }
      if (p.docs) body.append(note('說明：' + p.docs));
    }

    function viewPacks(v) {
      setTitle('擴充組');
      if (!v.data) {
        body.append(note('讀取中…'));
        api('/api/settings/packs').then((r) => { if (h.current() === v) { v.data = r; h.render(); } })
          .catch((e) => toast('err', '讀不到擴充組：' + e.message));
        return;
      }
      body.append(note('現成的一組球：一組常用按鍵，或另一個程式的「開它＋它的快速鍵」。預設的設定裡沒有它們；'
        + '按「加入這組」才會加進你的設定，你已經有的項目（同一個 id）不會被蓋掉。'));
      const imp = btn('匯入擴充組（.toml）…', '', () => importPack(), 'download');
      imp.disabled = h.readonly();
      body.append(imp, el('small', 'set-help', '別人給你的、或你自己寫的一組（寫法在 docs/packs.md）。先看預覽再決定要不要加；'
        + '匯入的會存在你的設定旁邊的 packs 資料夾。'));
      if (!v.data.packs.length) { body.append(note('還沒有任何擴充組。')); return; }
      v.data.packs.forEach((p) => {
        body.append(section(p.name));
        drawPack(v, p);
      });
    }

    function viewImport(v) {
      setTitle('匯入擴充組');
      const p = v.preview.pack;
      const r = v.preview.report;
      const head = el('div', 'set-card set-intro');
      head.append(el('b', '', p.name));
      if (p.summary) head.append(el('small', '', p.summary));
      const tags = el('div', 'set-tags');
      if (v.preview.replaces) tags.append(tag('換掉你之前匯入的同一組', 'warn'));
      if (p.env_keys.length) tags.append(tag('可以讀按鍵檔：' + p.env_keys.join('、')));
      if (p.detects) tags.append(tag('會偵測它開著沒'));
      head.append(tags);
      body.append(head);
      body.append(chipRow([['會新增', r.added.length, 'ok'], ['保留你的', r.kept.length, ''], ['首頁多', r.launcher_added.length, 'ok']],
        r.changed ? '' : '你的設定不會變'));
      if (!r.ok) {
        const box = el('div', 'set-errors');
        box.append(el('b', '', '加進來之後設定會有問題，所以不能匯入：'));
        const ul = el('ul');
        r.problems.forEach((x) => ul.append(el('li', '', x)));
        box.append(ul);
        body.append(box);
      }
      (p.conflicts || []).forEach((c) => body.append(note(c, 'warn')));
      body.append(section('項目', el('span', 'set-count', p.items.length + ' 項')));
      body.append(itemList(p, false));
      if (p.suggested.length) {
        body.append(el('small', 'set-help', '這一組建議了 ' + p.suggested.length + ' 個手勢（預設不綁；加完在「擴充組」那一頁一個一個按「綁上」）。'));
      }
      foot.hidden = false;
      foot.append(el('span', 'set-foot-gap'), btn('取消', 'btn-ghost', () => h.go(null, 'back')));
      const ok = btn('加入這組', 'btn-primary', () => {
        api('/api/settings/packs/import/apply', { text: v.text, rev: h.snap().rev }).then((res) => {
          toast('ok', summary(p.name, res.report));
          return h.reload().then(() => {
            h.go(null, 'back');
            const list = h.current();
            if (list.view === 'packs') { list.report = Object.assign({ pack: res.pack }, res.report); refetch(list); }
          });
        }).catch((e) => toast('err', '沒有匯入：' + e.message + problemsOf(e)));
      }, 'check');
      ok.disabled = !r.ok || h.readonly();
      foot.append(ok);
    }

    return {
      views: Object.assign({}, inner.views || {}, { packs: viewPacks, packImport: viewImport }),
      links: (inner.links || []).concat([
        { icon: 'box', label: '擴充組', sub: '現成的一組球（選配）：常用按鍵、另一個程式的快速鍵；也可以匯入', view: 'packs' },
      ]),
      frame: inner.frame ? (v) => inner.frame(v) : undefined,
      onEvent: inner.onEvent ? (ev) => inner.onEvent(ev) : undefined,
    };
  };
})();
