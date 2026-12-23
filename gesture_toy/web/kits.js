// 內建工具組的畫面（**P5**）：設定的「內建工具組」兩頁（全部的組、一組）、設定首頁最上面的提示（0.4.0 有做好的工具組、
// 已經沒有的內建工具）、編輯一個動作時的「執行之後」、第一次啟動的選擇（要放哪幾組）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：applyState、onEvent、settings(h)（links、views、homeTop、
// editExtra）；給別包用的（core.parts.call）：
//   kitsChooser(box, done)  把「要放哪幾組」的勾選畫進 box（導覽第 4 張，P11）；按「開始用」寫完設定後叫 done(enabled)。
//   要接手第一次的選擇（不讓這一包自己跳出來問）：在自己的 part 實作 kitsFirstRun() { return true; }。
// 跟 server 講話：GET /api/kits/list（只讀）、GET /api/settings（拿版本）、POST /api/settings/apply 的 kits_* 修改
// （docs/kits.md「設定的修改」）。這裡不執行任何東西。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'kits',
  make(core) {
    const { el, api, toast, ICON } = core;
    const AFTER = [['auto', '自動'], ['collapse', '收起'], ['stay', '留著'], ['hide', '藏起來']];
    const AFTER_HELP = {
      auto: '照類型：開網址、開檔案、送給別的視窗的快捷鍵＝收起；媒體、顯示輸出的指令＝留著',
      collapse: '成功後收起啟動器（照「收起時」的設定縮成一條或藏到系統匣）',
      stay: '留著（常常連按的：下一首、換分頁）',
      hide: '整個藏起來，直到下次叫出（簡報、全螢幕）',
    };
    const OPTION_TEXT = {
      any_app: ['不檢查最前面是不是瀏覽器', '給用瀏覽器核心的 app 的人：這一組的鍵送給任何程式'],
      thumbnail: ['「現在在播」顯示縮圖', '關掉就只顯示程式的圖示'],
    };
    let list = null;       // GET /api/kits/list：設定改了就重抓
    let loading = null;
    let asked = false;     // 這次開頁面問過「要放哪幾組」了
    let h = null;          // 設定畫面的小零件

    function fetchList() {
      if (!loading) {
        loading = api('/api/kits/list').then((r) => { list = r; loading = null; return r; },
          (e) => { loading = null; throw e; });
      }
      return loading;
    }
    function orb(a, cls) {
      const o = el('span', 'set-orb ' + (cls || ''));
      o.style.setProperty('--c', a.color || '#7c5cff');
      o.append(core.iconNode({ icon: a.icon || '', type: a.type }, 'set-orb-icon'));
      return o;
    }
    function tag(text, tone) { return el('span', 'set-tag kit-tag' + (tone ? ' tone-' + tone : ''), text); }
    function where(n) {
      return { launcher: '首頁', menu: '選單「' + n.key + '」', bindings: '手勢 ' + n.key, hotkeys: '快捷鍵', quick: '快選環',
        gesture_box: '手勢盒', 'kits.enabled': '開著的組', 'kits.section': '這一組的設定', 'kits.item': '改過的外觀' }[n.where]
        || (n.where.indexOf('kits.') === 0 ? '工具組「' + n.key + '」' : n.where);
    }

    // ---------------------------------------------------------------- 寫設定（設定畫面裡走 h.save；外面自己拿版本）
    function write(ops, okText) {
      if (h && document.querySelector('#settings:not([hidden])')) {
        return h.save(ops, okText).then((ok) => { list = null; return ok; });
      }
      return api('/api/settings').then((s) => api('/api/settings/apply', { rev: s.rev, ops })).then(() => {
        list = null;
        if (okText) toast('ok', okText);
        return true;
      }).catch((e) => {
        toast('err', '沒有存：' + e.message + (e.data && e.data.problems ? '：' + e.data.problems.join('；') : ''));
        return false;
      });
    }

    // ---------------------------------------------------------------- 第一次啟動的選擇（1.10；導覽第 4 張也用它）
    function chooser(box, data, done) {
      box.classList.add('kit-chooser');
      box.append(el('p', 'kit-chooser-q', '這些做好的工具組要放哪幾個？（之後隨時加、隨時拿掉）'));
      const picks = [];
      data.kits.forEach((k) => {
        const row = el('label', 'kit-pick');
        const check = el('input');
        check.type = 'checkbox';
        check.checked = data.declared ? k.enabled : k.default;
        check.value = k.id;
        const t = el('span', 'kit-pick-text');
        t.append(el('b', '', k.name), el('small', '', k.summary));
        row.append(check, orb(k, 'is-small'), t);
        if (!k.home) row.append(tag('不佔一顆球'));
        box.append(row);
        picks.push(check);
      });
      return {
        selected: () => picks.filter((p) => p.checked).map((p) => p.value),
        commit: () => {
          const enabled = picks.filter((p) => p.checked).map((p) => p.value);
          return write([{ op: 'kits_choose', enabled }], '好了：放了 ' + enabled.length + ' 組').then((ok) => {
            if (ok && done) done(enabled);
            return ok;
          });
        },
      };
    }
    function firstRun() {
      fetchList().then((data) => {
        const box = el('div');
        let pick = null;
        const m = core.modal({
          title: '要放哪幾組工具？', icon: 'toolbox', body: [box],
          actions: [
            { label: '跳過（用預設的）', onClick: () => { m.close(); write([{ op: 'kits_choose' }]); } },
            { label: '開始用', primary: true, onClick: () => { m.close(); pick.commit(); } },
          ],
        });
        pick = chooser(box, data);
      }).catch((e) => console.warn('kits: 第一次的選擇讀不到工具組', e));
    }

    // ---------------------------------------------------------------- 設定：全部的組
    function loadingNote(v) {
      h.body.append(h.note('讀取中…'));
      fetchList().then(() => { if (h.current() === v) h.render(); }).catch((e) => toast('err', '讀不到工具組：' + e.message));
    }
    function viewKits(v) {
      h.setTitle('內建工具組');
      const body = h.body;
      if (!list) { loadingNote(v); return; }
      const intro = el('div', 'set-card set-intro');
      intro.append(el('b', '', '做好的工具，跟著新版本更新'),
        el('small', '', '每一組是一顆做好的球。內容不放進你的設定檔：新版本改了、加了，你自動拿到；你改過的（收起、名字、順序）永遠留著。'));
      body.append(intro);
      if (!list.declared) body.append(upgradeCard(false));
      const notes = list.notes.filter((n) => n.state !== 'off');
      if (notes.length) body.append(notesCard(notes));
      body.append(h.section('工具組', el('span', 'set-count', list.active.length + ' 組開著')));
      const ol = el('ol', 'set-list');
      list.kits.forEach((k) => {
        const li = el('li', 'set-item kit-row');
        li.dataset.kit = k.id;
        const main = el('button', 'set-item-main');
        main.type = 'button';
        const t = el('span', 'set-item-text');
        const tags = el('span', 'kit-tags');
        tags.append(k.enabled ? tag('開著', 'ok') : tag('沒開'));
        if (k.enabled && k.home && !k.in_launcher) tags.append(tag('不在首頁'));
        if (!k.home) tags.append(tag('不佔一顆球'));
        if (k.customized) tags.append(tag('改過'));
        t.append(el('b', '', k.name), el('small', '', k.summary), tags);
        main.append(orb(k), t);
        main.addEventListener('click', () => h.go({ view: 'kit', kit: k.id }));
        const chev = el('span', 'set-chev');
        chev.innerHTML = ICON('chevron');
        li.append(main, chev);
        ol.append(li);
      });
      body.append(ol);
    }

    function upgradeCard(compact) {
      const card = el('div', 'set-card kit-upgrade');
      card.append(el('b', '', '0.4.0 有做好的工具組'),
        el('small', '', '媒體、瀏覽器、視窗與桌面、截圖…一組一組加，加之前看得到有什麼。你自己的球、手勢都不會動。'));
      const row = el('div', 'set-row');
      if (compact) row.append(h.btn('看看', 'btn-primary btn-small', () => h.go({ view: 'kits' }), 'toolbox'));
      else {
        const all = h.btn('照建議加入', 'btn-primary btn-small', () => {
          const want = list.kits.filter((k) => k.default).map((k) => ({ op: 'kits_enable', kit: k.id }));
          write(want, '加好了：' + want.length + ' 組').then((ok) => { if (ok) h.render(); });
        }, 'plus');
        all.disabled = h.readonly();
        row.append(all);
      }
      const no = h.btn('不用了', 'btn-ghost btn-small', () => {
        write([{ op: 'kits_choose', enabled: [] }], '好，不加（之後在「內建工具組」隨時可以加）').then((ok) => { if (ok) h.render(); });
      });
      no.disabled = h.readonly();
      row.append(no);
      card.append(row);
      return card;
    }

    function notesCard(notes) {
      const card = el('div', 'set-card kit-notes');
      card.append(el('b', '', '有 ' + notes.length + ' 個內建工具已經沒有了或改了名'),
        el('small', '', '新版本拿掉或改名的。設定檔照樣讀得進來，只是這幾個地方現在不算數。'));
      const ul = el('ul', 'kit-note-list');
      notes.forEach((n) => {
        const li = el('li', '');
        li.append(el('span', '', (n.state === 'renamed' ? n.id + ' 改名成 ' + n.now : n.id + ' 已經沒有了') + '（' + where(n) + '）'));
        const b = h.btn(n.state === 'renamed' ? '換成新的' : '拿掉', 'btn-small', () => {
          write([{ op: 'kits_tidy', id: n.id }], '整理好了').then((ok) => { if (ok) h.render(); });
        });
        b.disabled = h.readonly();
        li.append(b);
        ul.append(li);
      });
      card.append(ul);
      const all = h.btn('全部整理', 'btn-small', () => write([{ op: 'kits_tidy' }], '整理好了').then((ok) => { if (ok) h.render(); }), 'check');
      all.disabled = h.readonly();
      card.append(all);
      return card;
    }

    // ---------------------------------------------------------------- 設定：一組
    function viewKit(v) {
      const body = h.body;
      if (!list) { h.setTitle('內建工具組'); loadingNote(v); return; }
      const k = list.kits.find((x) => x.id === v.kit);
      if (!k) { h.go(null, 'back'); return; }
      h.setTitle(k.name);
      const save = (ops, text) => write(ops, text).then((ok) => {
        if (!ok) return ok;
        return fetchList().then(() => { if (h.current() === v) h.render(); return ok; }, () => ok);
      });
      const ro = h.readonly();

      const head = el('div', 'set-card set-menu-head kit-head');
      head.style.setProperty('--c', k.color || '#7c5cff');
      const t = el('div', 'set-item-text');
      t.append(el('b', '', k.label), el('small', '', k.summary));
      head.append(orb(k, 'is-big'), t);
      body.append(head);

      // 1.2 的四顆鍵（＋開／關）
      const row = el('div', 'set-row kit-actions');
      if (!k.enabled) row.append(h.btn('開這一組', 'btn-primary', () => save([{ op: 'kits_enable', kit: k.id }], '開了：' + k.name), 'plus'));
      else {
        if (k.home && !k.in_launcher) row.append(h.btn('放到首頁', '', () => save([{ op: 'kits_enable', kit: k.id, home: true }], '放好了'), 'plus'));
        row.append(h.btn('不要這一組', 'btn-ghost', () => save([{ op: 'kits_disable', kit: k.id }], '拿掉了：' + k.name + '（你的修改與手勢都留著）'), 'minus'));
      }
      if (k.customized) row.append(h.btn('回到內建的樣子', '', () => confirmReset(k, save), 'refresh'));
      row.append(h.btn('變成我自己的', '', () => confirmOwn(k, save), 'pencil'));
      row.querySelectorAll('button').forEach((b) => { b.disabled = ro; });
      body.append(row);

      if (k.foreground) {
        body.append(h.note(k.foreground.off ? '這一組的鍵送給任何程式（不檢查最前面是什麼）'
          : '這一組的鍵只送給' + k.foreground.name + '：最前面不是' + k.foreground.name + '時不送，會說為什麼'));
      }
      Object.keys(k.options || {}).forEach((name) => {
        const txt = OPTION_TEXT[name] || [name, ''];
        const tg = h.toggle(txt[0], k.options[name], (on) => {
          const values = {};
          values[name] = on ? true : null;
          save([{ op: 'kits_options', kit: k.id, values }], '存好了');
        }, txt[1]);
        tg.querySelector('input').disabled = ro;
        body.append(tg);
      });

      // 項目：勾勾＝放在球裡；收起來的還在（手勢照樣可以綁）
      const shown = k.items.filter((i) => !i.hidden);
      body.append(h.section('項目', el('span', 'set-count', shown.length + ' 項在球裡')));
      const ol = el('ol', 'set-list kit-items');
      k.items.forEach((it) => {
        const li = el('li', 'set-item is-static kit-item' + (it.hidden ? ' is-hidden' : ''));
        li.dataset.id = it.id;
        const check = el('input');
        check.type = 'checkbox';
        check.className = 'kit-check';
        check.checked = !it.hidden;
        check.disabled = ro || it.extra;
        check.setAttribute('aria-label', (it.hidden ? '放回「' : '收起「') + it.label + '」');
        check.addEventListener('change', () => save([{ op: 'kits_hide', kit: k.id, item: it.id, hidden: !check.checked }],
          check.checked ? '放回去了：' + it.label : '收起來了：' + it.label));
        const tx = el('span', 'set-item-text');
        const tags = el('span', 'kit-tags');
        if (it.new) tags.append(tag('新', 'ok'));
        if (it.danger) tags.append(tag(it.confirm ? '有後果：按兩次' : '有後果', 'warn'));
        if (it.extra) tags.append(tag('你的'));
        if (it.changed.length) tags.append(tag('改過'));
        tx.append(el('b', '', it.label), el('small', '', it.hint || it.detail || ''), tags);
        const tools = el('span', 'set-item-tools');
        const i = shown.indexOf(it);
        if (i >= 0) {
          tools.append(iconBtn('chevron-up', '往上移', () => move(k, shown, i, -1, save), ro || i === 0),
            iconBtn('chevron-down', '往下移', () => move(k, shown, i, 1, save), ro || i === shown.length - 1));
        }
        if (it.extra) tools.append(iconBtn('x', '從這一組拿掉', () => save([{ op: 'kits_extra', kit: k.id, remove: it.id }], '拿掉了'), ro));
        else tools.append(iconBtn('pencil', '改名字', () => rename(it, save), ro));
        li.append(check, orb(it, 'is-small'), tx, tools);
        ol.append(li);
      });
      body.append(ol);
      const add = h.btn('新增到這裡', 'btn-primary set-add', () => addExtra(k, save), 'plus');
      add.disabled = ro;
      body.append(add);

      if (k.suggested.length) {
        body.append(h.section('建議的手勢', el('span', 'set-count', '預設不綁')));
        const sl = el('ol', 'set-list');
        k.suggested.forEach((s) => {
          const li = el('li', 'set-item is-static');
          const tx = el('span', 'set-item-text');
          tx.append(el('b', '', s.name), el('small', '', '→ ' + s.label));
          let tool;
          if (s.bound === s.action) tool = tag('綁好了', 'ok');
          else if (s.bound) tool = tag('已經綁了「' + (s.bound_label || s.bound) + '」');
          else {
            tool = h.btn('綁上', 'btn-small', () => {
              const b = {};
              b[s.gesture] = s.action;
              save([{ op: 'set_bindings', bindings: b }], '綁好了：' + s.name + ' → ' + s.label);
            }, 'hand');
            tool.disabled = ro;
          }
          li.append(orb({ icon: 'hand', color: '#22d3ee' }), tx, tool);
          sl.append(li);
        });
        body.append(sl);
      }
    }
    function iconBtn(icon, aria, onClick, disabled) {
      const b = el('button', 'set-icon-btn');
      b.type = 'button';
      b.innerHTML = ICON(icon);
      b.setAttribute('aria-label', aria);
      b.title = aria;
      b.disabled = !!disabled;
      b.addEventListener('click', onClick);
      return b;
    }
    function move(k, shown, i, d, save) {
      const ids = shown.map((x) => x.id);
      const j = i + d;
      [ids[i], ids[j]] = [ids[j], ids[i]];
      save([{ op: 'kits_order', kit: k.id, items: ids }], '排好了');
    }
    function rename(it, save) {
      const inp = el('input', 'set-input');
      inp.value = it.label;
      inp.maxLength = 40;
      inp.setAttribute('aria-label', '新的名字');
      const m = core.modal({
        title: '改「' + it.label + '」的名字', icon: 'pencil', body: [inp, el('p', 'modal-note', '只改名字；它送什麼不會變。')],
        actions: [
          { label: '用內建的名字', onClick: () => { m.close(); save([{ op: 'kits_item', id: it.id, values: { label: null } }], '改回來了'); } },
          { label: '取消' },
          { label: '改好了', primary: true, onClick: () => {
            m.close();
            const val = inp.value.trim();
            if (val && val !== it.label) save([{ op: 'kits_item', id: it.id, values: { label: val } }], '改好了：' + val);
          } },
        ],
      });
      setTimeout(() => inp.focus(), 50);
    }
    function addExtra(k, save) {
      const mine = ((h.snap() || {}).actions || []).filter((a) => !k.items.some((i) => i.id === a.id));
      if (!mine.length) { toast('err', '你還沒有自己的動作：先在「右邊的球」新增一個'); return; }
      const sel = el('select', 'set-input');
      sel.setAttribute('aria-label', '你的動作');
      mine.forEach((a) => { const o = el('option', '', a.label || a.id); o.value = a.id; sel.append(o); });
      const m = core.modal({
        title: '接一個你的工具到「' + k.name + '」', icon: 'plus',
        body: [sel, el('p', 'modal-note', '接在這一組的最後面；這一組的內容更新了，它照樣留著。')],
        actions: [{ label: '取消' }, { label: '接上', primary: true, onClick: () => {
          m.close();
          save([{ op: 'kits_extra', kit: k.id, add: sel.value }], '接好了');
        } }],
      });
    }
    function confirmReset(k, save) {
      const m = core.modal({
        title: '「' + k.name + '」回到內建的樣子？', icon: 'refresh',
        body: [el('p', 'modal-text', '收起的、接上的、排過的順序、改過的名字都拿掉。開著的照舊、手勢綁定不動。存檔前會先備份。')],
        actions: [{ label: '取消' }, { label: '回到內建的樣子', primary: true, onClick: () => {
          m.close();
          save([{ op: 'kits_reset', kit: k.id }], '回到內建的樣子了');
        } }],
      });
    }
    function confirmOwn(k, save) {
      const m = core.modal({
        title: '把「' + k.name + '」變成你自己的？', icon: 'pencil',
        body: [el('p', 'modal-text', '整組（現在的樣子）複製成你自己的球，之後每一項都能隨便改；首頁、手勢都換到你的那一份。'),
          el('p', 'modal-note', '之後它不再跟著新版本更新，內建的這一組會關掉；有後果的項目不再先問一次。存檔前會先備份。')],
        actions: [{ label: '取消' }, { label: '變成我的', primary: true, onClick: () => {
          m.close();
          write([{ op: 'kits_own', kit: k.id }], '好了：「' + k.name + '」現在是你的').then((ok) => {
            if (ok) h.go(null, 'back'); // 回到全部的組：這一組關了，你的那一份在首頁
          });
        } }],
      });
    }

    // ---------------------------------------------------------------- 設定首頁：提示＋首頁那一排的內建球
    function homeTop(body) {
      if (!list) {
        fetchList().then(() => { const c = h.current(); if (!c.view || c.view === 'home') h.render(); }).catch(() => {});
        return;
      }
      if (!list.declared) body.append(upgradeCard(true));
      const notes = list.notes.filter((n) => n.state !== 'off');
      if (notes.length) {
        const card = el('div', 'set-card kit-notes');
        card.append(el('b', '', '有 ' + notes.length + ' 個內建工具已經沒有了或改了名'));
        card.append(h.btn('看看', 'btn-small', () => h.go({ view: 'kits' }), 'toolbox'));
        body.append(card);
      }
      // 首頁那一排的內建球（kit.<組>）：settings.js 不認得它們（不在你的 [[actions]] 裡）——補上名字、圖示，點了打開那一組
      queueMicrotask(() => {
        body.querySelectorAll('li.set-item[data-id^="kit."]').forEach((li) => {
          const k = list && list.kits.find((x) => x.ball === li.dataset.id);
          if (!k) return;
          const name = li.querySelector('.set-item-text b');
          const sub = li.querySelector('.set-item-text small');
          if (name) name.textContent = k.label;
          if (sub) sub.textContent = '內建工具組 · ' + k.items.filter((i) => !i.hidden).length + ' 項';
          const o = li.querySelector('.set-item-main .set-orb');
          if (o) o.replaceWith(orb(k));
          const main = li.querySelector('.set-item-main');
          if (main && !main.dataset.kit) {
            main.dataset.kit = k.id;
            main.addEventListener('click', () => h.go({ view: 'kit', kit: k.id }));
          }
        });
      });
    }

    // ---------------------------------------------------------------- 編輯一個動作：執行之後（3.2）
    function editExtra(v, body) {
      const d = v.draft;
      if (!d || v.kind === 'menu') return;
      const help = el('small', 'set-help kit-after-help', AFTER_HELP[d.after_run || 'auto']);
      const seg = h.segmented(AFTER, d.after_run || 'auto', (val) => {
        d.after_run = val;
        help.textContent = AFTER_HELP[val];
      }, '執行之後');
      seg.classList.add('kit-after');
      const box = el('div', 'kit-after-box');
      box.append(el('span', 'set-label', '執行之後'), seg, help);
      body.append(box);
    }

    return {
      applyState(st) {
        const k = st && st.kits;
        if (!k || !k.choose || asked || !(st.settings && st.settings.writable)) return;
        asked = true;
        if (core.parts.claim('kitsFirstRun')) return; // 導覽（P11）接手：它會叫 kitsChooser
        setTimeout(firstRun, 300);
      },
      onEvent(ev) {
        if (ev.type === 'config') list = null;
      },
      kitsChooser(box, done) {
        fetchList().then((data) => {
          const pick = chooser(box, data, done);
          const go = el('button', 'btn btn-primary kit-chooser-go', '開始用');
          go.type = 'button';
          go.addEventListener('click', () => pick.commit());
          box.append(go);
        }).catch((e) => toast('err', '讀不到工具組：' + e.message));
      },
      settings(hh) {
        h = hh;
        return {
          links: [{ icon: 'toolbox', label: '內建工具組', sub: '媒體、瀏覽器、視窗…：收起一項、接上自己的、變成你的', view: 'kits' }],
          views: { kits: viewKits, kit: viewKit },
          homeTop,
          editExtra,
        };
      },
    };
  },
});
