// 「最近」與事件紀錄「剛剛發生什麼」、紀錄與隱私（**P11**；v040-experience.md 8.1、6.5）。
//
// 資料只有一份：server 的紀錄（gesture_toy/history.py）——/api/state 的 history（最近用過的工具、[privacy] 的開關、導覽）、
// history 事件（op＝add｜remove｜clear）、GET /api/history/list（整份事件紀錄＋每個手勢「不是我要的」可以怎麼改）。
// 一筆只有 id：名字在**畫面上**才從 id 查（設定裡已經沒有的工具，keep 模式有一份當時的名字）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：
//   applyState、onEvent、onKey；feedList(ol, n)（orbs.js 畫「最近」時先問：由這一包畫，狀態那一疊的每一列有 ✕、最下面「清除全部」）；
//   quietAction(ev)（app.js：「不要記下我用過這個」的工具——提示只說「已開啟」、不進紀錄）；
//   settings(h)：「剛剛發生什麼」「紀錄與隱私」兩頁、編輯動作的「不要記下我用過這個」（editExtra）。
// 改設定一律走設定畫面的 h.save（/api/settings/apply：版本、備份、同一個驗證器）；刪、清走 /api/history/*（不收路徑）。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'log',
  make(core) {
    const { el, api, toast, ICON, S } = core;
    const SRC = { ui: '點選', gesture: '手勢', hotkey: '快捷鍵', simulate: '試試' };
    // 沒滑成的原因：那條光的提示有的就用它那一句（nav.js 的 GTIndicator.MISS_SAY），一個原因一句話
    const MISS_TEXT = { too_short: '差一點：再滑遠一點', too_slow: '太慢了：快一點滑', diagonal: '斜掉了：直直地滑',
      exited_early: '太早出畫面了' };
    const MODES = [
      ['session', '只在這次開著的時候（建議）', '關掉 GestureToy 就清掉；不寫進硬碟'],
      ['keep', '一直記著', '下次打開還看得到（存在這台電腦，不上傳）'],
      ['off', '不要記', '「最近」「剛剛發生什麼」都不會有東西'],
    ];
    const SIZES = [50, 200, 1000];
    const NOT_RECENT = ['menu', 'ui'];   // 打開一顆球、叫出／收起／暫停不算「用了一個工具」（history.NOT_RECENT）
    const RECENT_MAX = 12;
    const LOG_MAX = 80;                  // 「剛剛發生什麼」一次畫幾筆

    let hist = null;      // /api/state 的 history
    let recent = [];      // 最近用過的工具（新的在前）
    let h = null;         // 設定畫面的小零件
    let listing = null;   // GET /api/history/list
    let loading = null;
    let redraw = 0;
    const opened = new Set();   // 「不是我要的」展開了哪幾列（重畫之後還開著）

    const privacy = () => (S.config && S.config.privacy) || { history: 'session', show_recent: true };
    const missText = (r) => ((window.GTIndicator || {}).MISS_SAY || {})[r] || MISS_TEXT[r] || '沒滑成';
    const settingsOpen = () => !!document.querySelector('#settings:not([hidden])');
    function labelOf(id, e) {
      const a = ((S.config || {}).actions || {})[id];
      return a ? a.label : (e && e.label) || id || '';
    }
    function handWord(hand) { return core.HAND_NAME[hand] || ''; }
    function clock(t) {
      return new Date(t * 1000).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    }
    function button(label, cls, onClick, icon, aria) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (icon) b.insertAdjacentHTML('afterbegin', ICON(icon));
      if (label) b.append(document.createTextNode(label));
      if (aria) { b.setAttribute('aria-label', aria); b.title = aria; }
      b.addEventListener('click', onClick);
      return b;
    }

    // ---------------------------------------------------------------- 「最近」（首頁、狀態那一疊）
    function paint() {
      const p = privacy();
      document.body.classList.toggle('gd-no-recent', p.history === 'off' || p.show_recent === false);
      const l = core.layout();
      if (l && l.feed) l.feed();
    }
    function feedEntry(e) {
      const kind = e.result === 'ok' ? 'ok' : e.result === 'skipped' ? 'skipped' : 'err';   // 沒送出＝黃色（不是錯誤）
      const sub = [SRC[e.source] || '', e.result === 'skipped' ? '沒送出' : e.result === 'err' ? '沒做成' : '', e.message || '']
        .filter(Boolean).join(' · ');
      return { kind, icon: kind === 'ok' ? 'check' : kind === 'skipped' ? 'spark' : 'x', text: labelOf(e.action, e), sub,
        t: e.t * 1000 };
    }
    function feedRow(e, panel) {
      const li = core.feedItem(feedEntry(e), 'o-feed');
      li.dataset.entry = String(e.id);
      if (!panel) return li;
      li.classList.add('gd-feed-item');
      const x = el('button', 'gd-feed-x');
      x.type = 'button';
      x.innerHTML = ICON('x');
      x.setAttribute('aria-label', '刪掉這一筆：' + labelOf(e.action, e));
      x.title = '刪掉這一筆（Delete）';
      x.addEventListener('click', (ev) => { ev.stopPropagation(); removeEntry(e.id); });
      li.append(x);
      return li;
    }
    function feedTools() {
      const li = el('li', 'gd-feed-tools');
      const clear = button('清除全部', 'btn-small btn-ghost gd-feed-clear', () => clearAll(), 'trash');
      clear.disabled = !recent.length;
      li.append(
        button('剛剛發生什麼', 'btn-small btn-ghost gd-feed-log', () => core.openSettings({ view: 'gd-log' }), 'clock'),
        clear,
        button('不顯示', 'btn-small btn-ghost gd-feed-hide', () => showRecent(false), 'eye',
          '不在首頁顯示「最近」（設定 → 紀錄與隱私 可以再打開）'),
      );
      return li;
    }
    // orbs.js 畫「最近」之前先問（renderFeedInto 的 core.parts.claim('feedList', ol, n)）：拿到狀態了就由這一包畫
    function feedList(ol, n) {
      if (!hist) return false;
      ol.textContent = '';
      if (privacy().history === 'off') return true;   // 整區藏起來（guide.css 的 body.gd-no-recent）
      const panel = ol.id === 'o-panel-feed';
      if (!recent.length) ol.append(el('li', 'o-feed-empty', '還沒有動作。點一顆球、按數字鍵，或比個手勢。'));
      recent.slice(0, n).forEach((e) => ol.append(feedRow(e, panel)));
      if (panel) ol.append(feedTools());
      return true;
    }

    function removeEntry(id) {
      recent = recent.filter((e) => e.id !== id);
      paint();
      return api('/api/history/remove', { id }).catch((e) => { if (e.status !== 404) toast('err', '刪不掉：' + e.message); });
    }
    function clearAll() {
      return api('/api/history/clear', {}).then(() => toast('ok', '紀錄清掉了')).catch((e) => toast('err', '清不掉：' + e.message));
    }
    function writePrivacy(values, okText) {
      const ops = [{ op: 'set_section', section: 'privacy', values }];
      if (h && settingsOpen()) return h.save(ops, okText);
      return api('/api/settings').then((s) => api('/api/settings/apply', { rev: s.rev, ops }))
        .then(() => { if (okText) toast('ok', okText); return true; })
        .catch((e) => { toast('err', '沒有存：' + e.message); return false; });
    }
    function showRecent(on) {
      return writePrivacy({ show_recent: on }, on ? '「最近」會顯示在首頁' : '「最近」藏起來了（設定 → 紀錄與隱私 可以再打開）');
    }

    // 「不要記下我用過這個」（no_history）的工具：app.js 的 onAction 先問這裡——提示只說「已開啟」、不說名字、不進紀錄
    function quietAction(ev) {
      const a = ((S.config || {}).actions || {})[ev.action_id];
      if (!a || !a.no_history) return false;
      if (performance.now() < (S.replayUntil || 0)) return true;   // 剛連上時補送的上一個動作：不再說一次
      const l = core.layout();
      if (ev.source !== 'ui' && l && l.actionDone) l.actionDone(ev.action_id, !!ev.ok);
      if (ev.output !== null && ev.output !== undefined && ev.action_type === 'command') {
        core.openDrawer('不記錄的工具', ev.exit_code, ev.output);
      } else if (ev.ok) {
        toast('ok', '已開啟');
      } else {
        toast(ev.skipped ? 'skip' : 'err', (ev.skipped ? '沒送出' : '沒做成') + (ev.message ? '：' + ev.message : ''));   // 沒送出＝黃色
      }
      return true;
    }

    // ---------------------------------------------------------------- 剛剛發生什麼（設定的一頁）
    function load() {
      if (!loading) {
        loading = api('/api/history/list').then((r) => { listing = r; loading = null; return r; },
          (e) => { loading = null; throw e; });
      }
      return loading;
    }
    function invalidate() {
      listing = null;
      if (!h || !settingsOpen() || h.current().view !== 'gd-log') return;
      clearTimeout(redraw);
      redraw = setTimeout(() => load().then(() => { if (settingsOpen() && h.current().view === 'gd-log') rerender(); })
        .catch(() => {}), 250);
    }
    function rerender() {
      const b = document.querySelector('#set-body');
      h.current().scroll = b ? b.scrollTop : 0;
      h.render();
    }
    function entryText(e) {
      const hw = handWord(e.hand);
      if (e.kind === 'miss') {
        return { icon: 'x', title: hw + core.gestureMeta(e.gesture).text + ' 沒滑成', sub: missText(e.reason), tone: 'miss' };
      }
      if (e.kind === 'gesture') {
        const g = core.gestureMeta(e.gesture);
        const title = hw + g.text + (e.action ? ' → ' + labelOf(e.action, e) : '');
        if (e.result === 'ran') return { icon: g.icon, title, sub: '執行了' + (e.source === 'simulate' ? '（試試）' : ''), tone: 'ran' };
        if (e.result === 'suppressed') return { icon: 'pause', title, sub: '沒有執行：' + (e.why || e.reason), tone: 'held' };
        return { icon: g.icon, title, sub: '沒有綁定任何動作', tone: 'held' };
      }
      const word = e.result === 'ok' ? '做好了' : e.result === 'skipped' ? '沒送出' : '沒做成';
      return { icon: e.result === 'ok' ? 'check' : e.result === 'skipped' ? 'spark' : 'x', title: labelOf(e.action, e),
        sub: [SRC[e.source] || '', word + (e.message ? '：' + e.message : '')].filter(Boolean).join(' · '),
        tone: e.result === 'ok' ? 'ran' : e.result === 'skipped' ? 'held' : 'err' };
    }
    function fixesOf(e) {
      if (!listing || e.kind === 'action' || !e.gesture) return [];
      return (listing.fixes || {})[(e.hand || '') + '|' + e.gesture] || [];
    }
    function applyFix(e, f) {
      const name = handWord(e.hand) + core.gestureMeta(e.gesture).text;
      const ok = { dull: name + '：調鈍了（' + (f.note || '') + '）', hand: name + '：' + f.label,
        unbind: '拿掉了「' + name + '」的綁定' }[f.kind];
      return h.save(f.ops, ok).then((saved) => { if (saved) { opened.delete(e.id); listing = null; rerender(); } });
    }
    function fixPanel(e) {
      const box = el('div', 'gd-fix');
      box.id = 'gd-fix-' + e.id;
      box.append(el('small', 'set-help', '這一下不是你要的？'));
      const row = el('div', 'gd-fix-row');
      fixesOf(e).forEach((f) => {
        const b = button(f.label, 'btn-small' + (f.kind === 'unbind' ? ' btn-ghost' : ''), () => applyFix(e, f),
          f.kind === 'dull' ? 'minus' : f.kind === 'hand' ? 'hand' : 'trash');
        b.dataset.fix = f.kind + (f.hand ? ':' + f.hand : '');
        if (f.note) b.title = f.note;
        row.append(b);
      });
      const page = button('打開它的設定', 'btn-small btn-ghost', () => h.go({ view: 'gesture', id: e.gesture }), 'gear');
      page.dataset.fix = 'page';
      row.append(page);
      box.append(row);
      const dull = fixesOf(e).find((f) => f.kind === 'dull');
      if (dull && dull.note) box.append(el('small', 'set-help', '調鈍一點：' + dull.note));
      return box;
    }
    function logRow(e) {
      const li = el('li', 'set-item gd-log-item');
      li.dataset.kind = e.kind;
      li.dataset.result = e.result;
      li.dataset.entry = String(e.id);
      const tx = entryText(e);
      li.dataset.tone = tx.tone;
      const orb = el('span', 'set-orb is-plain gd-log-icon');
      orb.innerHTML = ICON(tx.icon) || ICON('spark');
      const t = el('span', 'set-item-text');
      t.append(el('b', '', tx.title), el('small', '', tx.sub));
      const time = el('span', 'gd-log-time', clock(e.t));
      const tools = el('span', 'set-item-tools');
      if (fixesOf(e).length) {
        const why = button('不是我要的', 'btn-small gd-log-fix', () => {
          if (opened.has(e.id)) opened.delete(e.id); else opened.add(e.id);
          rerender();
        });
        why.setAttribute('aria-expanded', opened.has(e.id) ? 'true' : 'false');
        why.setAttribute('aria-controls', 'gd-fix-' + e.id);
        tools.append(why);
      }
      const x = el('button', 'set-icon-btn gd-log-x');
      x.type = 'button';
      x.innerHTML = ICON('x');
      x.setAttribute('aria-label', '刪掉這一筆：' + tx.title);
      x.title = '刪掉這一筆';
      x.addEventListener('click', () => {
        if (listing) listing.entries = listing.entries.filter((y) => y.id !== e.id);
        li.remove();
        removeEntry(e.id);
      });
      tools.append(x);
      const main = el('div', 'gd-log-main');
      main.append(orb, t, time, tools);
      li.append(main);
      if (opened.has(e.id)) li.append(fixPanel(e));
      return li;
    }
    function viewLog() {
      h.setTitle('剛剛發生什麼');
      const body = h.body;
      if (privacy().history === 'off') {
        body.append(h.note('現在設定成「不要記」：這裡不會有東西。', 'warn'));
        body.append(button('紀錄與隱私', 'btn-small', () => h.go({ view: 'gd-privacy' }), 'shield'));
        return;
      }
      const intro = el('div', 'set-card set-intro');
      intro.append(el('b', '', '觸發了什麼、為什麼沒執行、哪一下沒滑成'),
        el('small', '', '誤觸了：在那一列按「不是我要的」，調鈍一點、只認一隻手或拿掉。這裡只記 id，名字是現在查的；'
          + (privacy().history === 'keep' ? '一直記著（存在這台電腦）。' : '關掉 GestureToy 就清掉。')));
      body.append(intro);
      if (!listing) {
        body.append(h.note('讀取中…'));
        load().then(() => { if (settingsOpen() && h.current().view === 'gd-log') rerender(); })
          .catch((e) => toast('err', '讀不到紀錄：' + e.message));
        return;
      }
      const n = listing.entries.length;
      const clear = button('清除全部', 'btn-small btn-ghost gd-log-clear', () => clearAll().then(() => { listing = null; rerender(); }), 'trash');
      clear.disabled = !n;
      body.append(h.section('最近 ' + Math.min(n, LOG_MAX) + ' 筆', el('span', 'set-count', '最多記 ' + listing.size + ' 筆')), clear);
      if (!n) {
        body.append(h.note('還沒有東西。比個手勢、點一顆球，這裡就會記下來。'));
        return;
      }
      const ol = el('ol', 'set-list gd-log');
      listing.entries.slice(0, LOG_MAX).forEach((e) => ol.append(logRow(e)));
      body.append(ol, el('small', 'set-help', '要不要記、記幾筆、log 寫什麼：設定 → 紀錄與隱私。'));
    }

    // ---------------------------------------------------------------- 紀錄與隱私（設定的一頁）
    function viewPrivacy() {
      h.setTitle('紀錄與隱私');
      const body = h.body;
      const sec = (((h.snap() || {}).sections || {}).privacy) || {};
      const cur = { history: sec.history || 'session', size: sec.history_size || 200, show: sec.show_recent !== false,
        log: sec.log_actions !== false };
      const put = (values, msg) => h.save([{ op: 'set_section', section: 'privacy', values }], msg)
        .then((ok) => { if (ok) { listing = null; h.render(); } });
      body.append(h.section('要記下你做過什麼嗎？'));
      const modes = el('div', 'gd-modes');
      modes.setAttribute('role', 'radiogroup');
      modes.setAttribute('aria-label', '要記下你做過什麼嗎？');
      MODES.forEach(([k, label, help]) => {
        const b = el('button', 'gd-mode');
        b.type = 'button';
        b.dataset.mode = k;
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', k === cur.history ? 'true' : 'false');
        const dot = el('span', 'gd-mode-dot');
        dot.setAttribute('aria-hidden', 'true');
        const t = el('span', 'gd-mode-text');
        t.append(el('b', '', label), el('small', '', help));
        b.append(dot, t);
        b.addEventListener('click', () => { if (k !== cur.history) put({ history: k }, '紀錄：' + label.replace('（建議）', '')); });
        modes.append(b);
      });
      body.append(modes);
      body.append(h.section('記幾筆'));
      body.append(h.segmented(SIZES.map((n) => [String(n), n + ' 筆']), String(cur.size),
        (k) => put({ history_size: Number(k) }, '最多記 ' + k + ' 筆'), '記幾筆'));
      body.append(h.section('顯示與 log'));
      body.append(h.toggle('在首頁顯示「最近」', cur.show, (on) => put({ show_recent: on }, on ? '「最近」會顯示' : '「最近」藏起來了'),
        '分享螢幕時不想被看到就關掉'));
      body.append(h.toggle('log 裡也不要寫我做了什麼', !cur.log,
        (on) => put({ log_actions: !on }, on ? 'log 只留錯誤' : 'log 會寫做了哪個工具（只寫 id）'),
        '只留錯誤；回報問題時比較難查。log 本來就只寫 id：不寫名字、網址、路徑、指令的參數'));
      body.append(h.section('清掉'));
      const row = el('div', 'set-row gd-clear-row');
      row.append(
        button('清除紀錄', 'btn-small', () => clearAll().then(() => { listing = null; }), 'trash'),
        button('清除紀錄與 log', 'btn-small btn-danger gd-purge', () => confirmPurge(), 'trash'),
      );
      body.append(row, el('small', 'set-help', '「清除紀錄與 log」：清掉「最近」、剛剛發生什麼、使用次數、log 檔。清掉就拿不回來。'));
      body.append(h.section('單一個工具'));
      body.append(el('small', 'set-help', '不想被記下的工具（例如無痕的連結）：編輯那個工具 →「不要記下我用過這個」。'));
      body.append(h.section('密碼鎖'));
      body.append(h.note('之後的版本：可以鎖住設定、某一顆球或某一個工具（方便鎖，擋的是順手點開；不是加密）。'
        + '設定檔的 [lock] 先留著位置，現在沒有作用。'));
    }
    function confirmPurge() {
      core.modal({
        title: '清除紀錄與 log？', icon: 'trash', tone: 'warn',
        body: [el('p', '', '清掉「最近」、剛剛發生什麼、使用次數，並把 GestureToy 自己的 log 檔清空。清掉就拿不回來。')],
        actions: [
          { label: '取消' },
          { label: '清除', danger: true, onClick: (m) => {
            m.close();
            api('/api/history/purge', {}).then((r) => {
              listing = null;
              toast('ok', '清掉了：' + r.entries + ' 筆紀錄、' + r.logs + ' 個 log 檔');
            }).catch((e) => toast('err', '清不掉：' + e.message));
          } },
        ],
      });
    }

    // ---------------------------------------------------------------- 編輯一個動作：不要記下我用過這個（8.1）
    function editExtra(v, body) {
      const d = v.draft;
      if (!d || v.kind === 'menu') return;
      const box = el('div', 'gd-quiet');
      box.append(h.toggle('不要記下我用過這個', !!d.no_history, (on) => { d.no_history = on; },
        '不進「最近」、剛剛發生什麼、log；執行時的提示只說「已開啟」，不說名字'));
      body.append(box);
    }

    return {
      applyState(st) {
        hist = st.history || null;
        recent = ((hist && hist.recent) || []).slice();
        paint();
      },
      onEvent(ev) {
        if (ev.type === 'history') {
          if (ev.op === 'add' && ev.entry) {
            const e = ev.entry;
            if (e.kind === 'action' && NOT_RECENT.indexOf(e.type) < 0 && !recent.some((x) => x.id === e.id)) {
              recent.unshift(e);
              recent = recent.slice(0, RECENT_MAX);
              paint();
            }
          } else if (ev.op === 'remove') {
            recent = recent.filter((e) => e.id !== ev.id);
            paint();
          } else if (ev.op === 'clear') {
            recent = [];
            paint();
          }
          invalidate();
        } else if (ev.type === 'config') {
          paint();
          invalidate();
        }
      },
      onKey(e) {
        // 「最近」的 ✕ 有焦點：Delete 也刪
        const a = document.activeElement;
        if ((e.key === 'Delete' || e.key === 'Backspace') && a && a.classList.contains('gd-feed-x')) {
          e.preventDefault();
          a.click();
          return true;
        }
        return false;
      },
      feedList, quietAction,
      settings(hh) {
        h = hh;
        return {
          links: [
            { icon: 'clock', label: '剛剛發生什麼', sub: '觸發了什麼、為什麼沒執行、沒滑成；不是你要的就在這裡改', view: 'gd-log' },
            { icon: 'shield', label: '紀錄與隱私', sub: '要不要記、記幾筆、首頁的「最近」、清除紀錄與 log', view: 'gd-privacy' },
          ],
          views: { 'gd-log': viewLog, 'gd-privacy': viewPrivacy },
          editExtra,
        };
      },
    };
  },
});
