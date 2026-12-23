// 用手操作工具列的畫面（server 的 nav 事件，gestures/navigator.py）＋實驗室「空中滑鼠開啟中」的那一條。
//
//   window.GTNav(core) → { onEvent(ev), applyState(st), frame(now) }
//
// 焦點怎麼動一律交給 layout 的 nav()（orbs.js：跟鍵盤同一套 ↑ ↓ ← → Enter），這裡只畫：
//   - 焦點圈更亮、每走一格「喀」一下（.nav-tick）
//   - 一個小小的捏的指示（跟著焦點那一格；捏住時收緊）
//   - 提示「停住再捏，上下選・快速捏一下進入・左右換頁」＋現在停在哪一個（放開本身什麼都不做：navigator.py；
//     要先停住才算捏：gestures/navgate.py）
// 空中滑鼠開著時：最上面一條很明顯的橫幅（Esc／快捷鍵／雙手張開停住都能停），收成一條時那一條也變色。
//   在動（active）＝紅黃色、會閃；暫停（paused：手不見了、手剛回來還沒穩住）＝灰藍色、不閃，「暫停中：手回到鏡頭前就繼續」；
//   提醒（hint）：frame＝「快出畫面了」、region＝「到邊了：放下手再回來可以接著移」（換掉下面那一行字，不加高）；
//   burst＝點太快了、自動暫停一下（暫停的標題換成「點太快了，先暫停一下」）。
// 一個指示（P4，docs/plans/v040-experience.md 3.7、6.4；settings-redesign.md §11.2）：手的狀態只有一個答案——
//   window.GTIndicator.of(S) 把 presence 事件（P1）、手勢暫停（S.locked）、空中滑鼠、正在捏著選合成 off｜engaged｜paused
//   （＋mode：選｜滑鼠｜捲、edge：快出畫面了），下面的 part 'indicator' 把它一次寫到三個地方：狀態球（版面的 indicator()）、
//   收起時那條光（#edge-strip）、空中滑鼠的橫幅（#air-banner）——同一個 data-presence、同一個顏色（app.css 的 --ind-*；
//   游標旁的光圈是 P3 畫的，顏色在 gesture_toy/indicator.py，tests/test_sidebar.py 比對兩邊一樣）。
//   那條光另外看得到做到哪一步：看到手＝亮一點、張開手掌停住＝從下往上填滿、準備好＝變綠、滑成＝往外閃、沒滑成＝琥珀色＋一行字。
//   叫出來的那一下：[launcher] open_at（焦點先放在哪、為什麼）、idle_collapse（用手勢叫出、幾秒沒互動就收回去）。
//   量延遲（A14、A15）：事件的時間戳 → 畫面有反應、啟動器可以操作（GTIndicator.marks；tests/e2e 讀）。
// 這支不執行任何動作；設定檔來的字（球、選項的名字）一律 textContent。
'use strict';
(function () {
  // ---------------------------------------------------------------- 一個指示：純函式（tests/test_sidebar.py 用 node 跑）
  const IND_STATES = ['off', 'engaged', 'paused'];
  const IND_MODES = ['', 'nav', 'mouse', 'scroll'];
  const IND_EDGES = ['', 'left', 'right', 'top', 'bottom'];
  const IND_WORD = { nav: '選', mouse: '滑鼠', scroll: '捲' };
  // 準備好了、卻沒滑成（那條光閃琥珀色＋這一行；1.5 秒）。還沒準備就滑（too_early）、停到一半手掌合起來（closed）
  // 是平常的手在動，不說（不然拿杯子、打字都在閃）
  const MISS_SAY = {
    too_short: '差一點：再滑遠一點', too_slow: '太慢了：快一點滑', diagonal: '斜掉了：直直地滑', exited_early: '太早出畫面了',
  };
  const WHY_TEXT = { playing: '因為正在播放', last: '上次用的' };
  // 系統讓手勢全部暫停（P3 的 system 事件：code＝session｜secure｜game）：狀態球的小字、說明那一行
  const SYSTEM_WORD = { session: '鎖定中', secure: 'UAC', game: '遊戲中' };
  const SYSTEM_SAY = { session: '電腦鎖定中', secure: '系統對話框（UAC）開著', game: '全螢幕遊戲中：手勢暫停' };
  const HAND_SOURCES = ['gesture', 'simulate'];   // 用手叫出來的（「試試」也算）
  const SAY_MS = 1500;

  // 系統讓手勢全部暫停的原因（P3）：system 事件帶 paused＋code；/api/state 的 system 只有 {session, fullscreen}，
  // 那時候只認得出「鎖定、睡眠」（遊戲要不要暫停看設定，等事件來）
  function systemPause(sys) {
    if (!sys) return '';
    if (sys.paused !== undefined) return sys.paused ? (SYSTEM_SAY[sys.code] ? sys.code : 'session') : '';
    return sys.session && sys.session !== 'active' ? 'session' : '';
  }

  // 手的狀態 → 全 app 同一個指示。S＝app.js 的狀態；navPinch＝正在捏著選（P1 還沒送 presence 時的退路）
  function indicatorOf(S, navPinch) {
    const p = (S && S.presence) || {};
    const air = (S && S.air) || {};
    const sys = systemPause(S && S.system);
    let state = 'off';
    let mode = '';
    let from = 'none';
    if (sys) { state = 'paused'; from = 'system'; }        // 鎖定、UAC、全螢幕遊戲：系統好了自己繼續
    else if (S && S.locked) { state = 'paused'; from = 'lock'; }  // 暫停全部手勢：手回來也不會自己繼續
    else if (p.state === 'engaged' || p.state === 'paused') {
      state = p.state;
      mode = IND_MODES.includes(p.mode) ? p.mode : '';
      from = 'presence';
    } else if (air.active) { state = air.paused ? 'paused' : 'engaged'; mode = 'mouse'; from = 'air'; }
    else if (navPinch) { state = 'engaged'; mode = 'nav'; from = 'nav'; }
    const edge = state !== 'off' && from !== 'lock' && from !== 'system' && IND_EDGES.includes(p.edge) ? p.edge || '' : '';
    const word = sys ? SYSTEM_WORD[sys] : state === 'paused' ? '暫停中' : state === 'engaged' ? IND_WORD[mode] || '接手中' : '';
    return { state, mode: state === 'off' ? '' : mode, word, edge, locked: !!(S && S.locked), occupied: !!p.occupied, from,
      system: sys, say: sys ? SYSTEM_SAY[sys] : '' };
  }

  // core.status() → 收起時那條光：準備中（填到哪）／準備好（綠，剩下的時間）／看到手
  function stripOf(st) {
    const vs = (st && st.vs) || 'off';
    const arm = vs === 'arming' ? 'arming' : vs === 'armed' ? 'armed' : '';
    const fill = arm ? Math.max(0, Math.min(1, Number(st.progress) || 0)) : 0;
    return { arm, fill: Math.round(fill * 40) / 40, hand: !!(st && st.hand) };
  }

  // [launcher] open_at：叫出來時焦點放在哪一顆（index；-1＝狀態球）、要不要直接打開那一疊、為什麼。
  // 只用一個訊號（媒體在不在播），而且永遠說出原因；叫出本身絕不執行任何東西。
  // ctx：{ids: 球的 id（照順序）, last: 上次用的那顆, playing: 有東西在播, media: 在播的那幾顆球, hand: 用手叫出來的}
  function pickOpenAt(mode, ctx) {
    const ids = ctx.ids || [];
    if (mode === 'status') return { index: -1, open: true, why: '' };
    if (mode === 'top' || !ids.length) return { index: 0, open: false, why: '' };
    if (mode === 'smart' && ctx.playing) {
      const m = ids.findIndex((id) => (ctx.media || []).includes(id));
      if (m >= 0) return { index: m, open: !!ctx.hand, why: 'playing' };
    }
    const last = ids.indexOf(ctx.last || '');
    if ((mode === 'smart' || mode === 'last') && last >= 0) return { index: last, open: false, why: 'last' };
    return { index: 0, open: false, why: '' };
  }

  // 到底了：那一格加 .nav-end（nav.css：往那個方向彈一下；prefers-reduced-motion 時只亮一下），一下子就拿掉
  const bumpTimers = new WeakMap();
  function bumpNode(node, dir) {
    if (!node || !node.classList) return;
    node.classList.remove('nav-tick', 'nav-tick-up', 'nav-tick-down', 'nav-end', 'nav-end-up', 'nav-end-down');
    void node.offsetWidth;
    node.classList.add('nav-end', dir < 0 ? 'nav-end-up' : 'nav-end-down');
    clearTimeout(bumpTimers.get(node));
    bumpTimers.set(node, setTimeout(() => node.classList.remove('nav-end', 'nav-end-up', 'nav-end-down'), 420));
  }

  // 鏡頭「關＋原因」＝開不到、在等每 30 秒一次的安靜重試（P13 的 [camera] retry）：它還想開著——是「等鏡頭」，不是「關」
  function camWaiting(cam) { return !!cam && cam.state === 'off' && !!cam.message; }

  // 暫停全部手勢（0.3.0 的名字改掉了）怎麼暫停／繼續：狀態球一定可以；[hotkeys] 有綁 ui.lock 就說那組鍵；
  // 只看一隻手（[camera] num_hands = 1，P13）時「雙手張開停住」比不出來，就不說它
  function pauseHow(cfg, resume) {
    const c = cfg || {};
    const keys = ((c.hotkeys || {})['ui.lock'] || []).join('+');
    const both = (c.camera || {}).num_hands === 1 ? '' : '雙手張開停住 ' + Math.round(Number((c.gestures || {}).both_hold || 1) * 100) / 100 + ' 秒';
    const ways = ['點狀態球'].concat(keys ? ['按 ' + keys] : [], both ? [both] : []);
    const said = ways.length > 1 ? ways.slice(0, -1).join('、') + '或' + ways[ways.length - 1] : ways[0];
    return said + (resume ? '就繼續' : '就暫停');
  }

  function p95(arr) {
    if (!arr.length) return null;
    const v = arr.slice().sort((a, b) => a - b);
    return v[Math.min(v.length - 1, Math.ceil(0.95 * v.length) - 1)];
  }

  const IND = window.GTIndicator = {
    of: indicatorOf, stripOf, pickOpenAt, camWaiting, pauseHow, systemPause, MISS_SAY, WHY_TEXT, SYSTEM_SAY, HAND_SOURCES, IND_STATES,
    bump: bumpNode,
    current: indicatorOf({}, false),
    // 延遲（ms）：feedback＝事件的時間戳（server 送出）→ 畫面有反應（那條光、球）；usable＝叫出的手勢 → 啟動器可以操作
    // （焦點在、看得到、點得到：6.4「動畫可以繼續播但輸入馬上有效」）；settled＝那一顆也到位了（差 < 12 px）。
    // *Page＝網頁收到事件之後的那一段（server → 網頁的傳送不算）：機器忙的時候分得出是誰慢
    marks: { feedback: [], usable: [], settled: [], feedbackPage: [], usablePage: [] },
    stats() {
      const m = IND.marks;
      const o = {};
      Object.keys(m).forEach((k) => { o[k] = p95(m[k]); });
      o.n = [m.feedback.length, m.usable.length];
      return o;
    },
  };
  let navPinch = false;     // 正在捏著選（GTNav 的 begin／finish）
  const STOP_WORD = {
    idle: '很久沒看到手', both_palms: '雙手張開停住', esc: 'Esc', hotkey: '快捷鍵', lock: '手勢暫停了',
    ui: '', disabled: '設定裡關掉了', shutdown: '', recording: '正在錄手勢', camera: '鏡頭關了',
    session: '電腦鎖定了', secure: '系統對話框（UAC）開著', game: '全螢幕遊戲中',
  };
  const AIR_HINT = { frame: '快出畫面了', region: '到邊了：放下手再回來可以接著移' };

  window.GTNav = function (core) {
    const { S, ICON } = core;
    const el = core.el;
    let hint = null, hintLabel = null, hintWhere = null, pinch = null, banner = null, count = null;
    let active = false;      // 一次捏正在進行
    let hand = null;
    let pointUntil = 0;      // 食指模式：最近有沒有在指
    let endTimer = 0;

    function ensure() {
      if (hint) return;
      hint = el('div', 'nav-hint');
      hint.id = 'nav-hint';
      hint.setAttribute('role', 'status');
      hint.hidden = true;
      const top = el('div', 'nav-hint-top');
      hintWhere = el('span', 'nav-hint-where');
      hintLabel = el('b', 'nav-hint-label');
      top.append(hintWhere, hintLabel);
      const how = el('div', 'nav-hint-how');
      [['pinch', '停住再捏，上下選'], ['check', '快速捏一下進入'], ['arrow-left', '左右換頁']].forEach(([icon, text], i) => {
        const s = el('span', 'nav-hint-step');
        s.innerHTML = ICON(icon);
        s.append(text);
        // 分隔的點跟後面那一段黏在一起：窄的時候整段換行，不會留一個點吊在行尾
        if (i) s.prepend(el('span', 'nav-hint-dot', '・'));
        how.append(s);
      });
      hint.append(top, how);

      // 清單很長、捏著上下選的時候：捲軸旁邊「第 7／15」（跟著捲軸的位置走；捲不動的清單不出現）
      count = el('div', 'nav-count');
      count.id = 'nav-count';
      count.setAttribute('aria-hidden', 'true');

      pinch = el('div', 'nav-pinch');
      pinch.id = 'nav-pinch';
      pinch.setAttribute('aria-hidden', 'true');
      pinch.append(el('span', 'nav-pinch-ring'), el('span', 'nav-pinch-dot'));

      banner = el('div', 'air-banner');
      banner.id = 'air-banner';
      banner.setAttribute('role', 'alert');
      banner.hidden = true;
      const ic = el('span', 'air-banner-icon');
      ic.innerHTML = ICON('cursor');
      const words = el('span', 'air-banner-words');
      const more = el('span', 'air-banner-more');  // S-B：「更多」環的格子、黏鍵、兩手縮放（server 的 air_mouse 事件帶過來）
      more.hidden = true;
      words.append(el('b', 'air-banner-title', '空中滑鼠開啟中'), el('small', 'air-banner-how', ''), more);
      const tag = el('span', 'air-banner-tag', '實驗室 · 測試中');
      const stop = el('button', 'air-banner-stop', '停止');
      stop.type = 'button';
      stop.addEventListener('click', () => stopAir());
      banner.append(ic, words, tag, stop);
      document.body.append(hint, pinch, count, banner);
    }

    const layout = () => core.layout();
    // 看得到才導覽：收起來、視窗被縮小（document.hidden）、對話框開著、設定／練習場／手勢盒蓋著工具列的時候，
    // 捏不能在看不到的地方選、執行東西（server 那邊這時也不送 nav；這裡擋住「剛打開、還沒告訴 server」的那一下）
    const BLOCKING = ['has-modal', 'has-settings', 'has-practice'];
    const canNav = () => {
      const L = layout();
      return !!(L && L.nav && S.visible && !document.hidden && !BLOCKING.some((c) => document.body.classList.contains(c)));
    };

    // ---------------------------------------------------------------- 用手操作工具列
    function where(info) {
      if (!info) return '';
      if (info.kind === 'hide') return '最下面';  // 球那一排（方塊格）最後一站：「收起」
      if (info.zone === 'stack') return '選項 ' + (info.index + 1) + '／' + info.count;
      if (info.zone === 'grid') return '方塊 ' + (info.index + 1) + '／' + (info.tiles || info.count);
      return info.index === 0 ? '狀態' : '球 ' + info.index + '／' + (info.orbs || info.count - 1);
    }
    function showHint(info, point) {
      hint.hidden = false;
      hint.classList.toggle('is-point', !!point);
      hintWhere.textContent = where(info);
      hintLabel.textContent = info ? info.label : '';
    }
    function tick(info, dir) {
      showHint(info);
      const L = layout();
      const node = L && L.navTarget && L.navTarget();
      if (node && !core.reduceMotion.matches) {
        node.classList.remove('nav-tick', 'nav-tick-up', 'nav-tick-down', 'nav-end');
        void node.offsetWidth;
        node.classList.add('nav-tick', dir < 0 ? 'nav-tick-up' : 'nav-tick-down');
      }
      hint.classList.remove('is-tick'); void hint.offsetWidth; hint.classList.add('is-tick');
    }
    // 拖到頭或尾再繼續拖：停在那裡（不繞回去），焦點圈往那個方向輕輕彈一下＝到底了（少一點動畫時：不彈、亮一下）
    function bump(info, dir) {
      showHint(info);
      const L = layout();
      const node = L && L.navTarget && L.navTarget();
      if (node) window.GTIndicator.bump(node, dir);
    }
    function begin(ev) {
      clearTimeout(endTimer);
      active = true;
      navPinch = true;
      hand = ev.hand;
      document.body.classList.add('is-nav');
      const L = layout();
      showHint(L && L.navInfo ? L.navInfo() : null);
    }
    function finish(delay) {
      active = false;
      navPinch = false;
      clearTimeout(endTimer);
      endTimer = setTimeout(() => {
        if (active || performance.now() < pointUntil) return;
        document.body.classList.remove('is-nav', 'is-nav-point');
        if (hint) hint.hidden = true;
      }, delay === undefined ? 900 : delay);
    }

    function onNav(ev) {
      ensure();
      if (!canNav()) return;
      const L = layout();
      switch (ev.op) {
        case 'start': begin(ev); break;
        case 'move': {
          const before = L.navInfo ? L.navInfo() : null;
          const info = L.nav('move', ev.delta);
          if (before && info && before.zone === info.zone && before.index === info.index && ev.delta) bump(info, ev.delta);
          else tick(info, ev.delta);
          break;
        }
        case 'page': tick(L.nav('page', ev.dir), 0); break;
        case 'point': {
          pointUntil = performance.now() + 1200;
          document.body.classList.add('is-nav', 'is-nav-point');
          hand = ev.hand;
          const before = L.navInfo();
          const info = L.nav('point', ev.y);
          if (info.index !== before.index) tick(info, info.index - before.index); else showHint(info, true);
          hint.classList.add('is-point');
          finish(1300);
          break;
        }
        case 'activate': {
          const node = L.navTarget && L.navTarget();
          L.nav('activate');
          if (node && !core.reduceMotion.matches) {
            node.classList.remove('nav-press'); void node.offsetWidth; node.classList.add('nav-press');
            setTimeout(() => node.classList.remove('nav-press'), 500);
          }
          showHint(L.navInfo());
          break;
        }
        case 'end': finish(); break;
        default: break; // summon：server 自己把視窗叫出來
      }
    }

    // 捲軸旁邊的「第 n／N」：在捲動的那一層（選項那一疊、太多球時的那一排）右邊、捲軸的拇指旁邊
    let countKey = '';
    function placeCount(on) {
      if (!count) return;
      const L = layout();
      const box = on && L && L.navList ? L.navList() : null;
      const info = box && L.navInfo ? L.navInfo() : null;
      if (!box || !info || box.scrollHeight <= box.clientHeight + 2) {
        if (count.classList.contains('is-on')) count.classList.remove('is-on');
        return;
      }
      const r = box.getBoundingClientRect();
      const thumb = box.clientHeight * box.clientHeight / box.scrollHeight;
      const y = r.top + box.scrollTop / box.scrollHeight * box.clientHeight + thumb / 2;
      const n = info.zone === 'rail' ? info.index : info.index + 1;
      const total = info.zone === 'rail' ? (info.orbs || info.count) : info.count;
      const text = '第 ' + Math.max(1, Math.min(n, total)) + '／' + total;
      if (count.textContent !== text) count.textContent = text;
      // 選項那一疊：貼在捲軸左邊（那一疊裡面）；太多球的那一排：貼在那一排的左邊
      const x = box.id === 'o-orbs' ? r.left - 4 : r.right - 14;
      const key = Math.round(x) + ',' + Math.round(Math.min(Math.max(y, r.top + 10), r.bottom - 10));
      if (key !== countKey) {
        countKey = key;
        const [x, yy] = key.split(',');
        count.style.setProperty('--x', x + 'px');
        count.style.setProperty('--y', yy + 'px');
      }
      if (!count.classList.contains('is-on')) count.classList.add('is-on');
    }

    // 捏的指示：貼在焦點那一格的左邊；那隻手捏住時收緊
    function placePinch() {
      if (!pinch) return;
      const on = (active || performance.now() < pointUntil) && S.visible && !document.body.classList.contains('is-strip');
      pinch.classList.toggle('is-on', on);
      placeCount(on);
      if (!on) return;
      const L = layout();
      const node = L && L.navTarget && L.navTarget();
      if (!node) return;
      const r = node.getBoundingClientRect();
      pinch.style.setProperty('--x', Math.max(15, Math.round(r.left - 18)) + 'px');
      pinch.style.setProperty('--y', Math.round(r.top + r.height / 2) + 'px');
      const h = (S.hands || []).find((x) => x.hand === hand);
      pinch.classList.toggle('is-pinched', !!(h && h.pinch));
    }

    // ---------------------------------------------------------------- 實驗室：空中滑鼠
    function setAir(state) {
      S.air = Object.assign({}, S.air || {}, state || {});
      const on = !!S.air.active;              // 開著（在動或暫停）
      // 讓位中（S-A：啟動器展開、手在選球）：不是「暫停」——一個指示說「接手中・選」，游標先停在原地
      const yielded = on && !!S.air.yielded;
      const paused = on && !!S.air.paused && !yielded;
      const hint = on ? AIR_HINT[S.air.hint] || '' : '';
      document.body.classList.toggle('is-airmouse', on);
      document.body.classList.toggle('is-airpaused', paused);
      if (!banner) return;
      banner.hidden = !on;
      banner.classList.toggle('is-paused', paused);
      banner.classList.toggle('is-yielded', yielded);
      banner.classList.toggle('is-hint', !!hint && !yielded);
      banner.querySelector('.air-banner-icon').innerHTML = ICON(paused ? 'pause' : 'cursor');
      banner.querySelector('.air-banner-title').textContent = yielded ? '手在選球：游標先停在這裡'
        : !paused ? '空中滑鼠開啟中'
        : S.air.hint === 'burst' ? '點太快了，先暫停一下' : '暫停中：手回到鏡頭前就繼續';
      const keys = S.air.hotkey ? S.air.hotkey.split(' + ').map((k) => k.charAt(0).toUpperCase() + k.slice(1)).join('+') : '';
      banner.querySelector('.air-banner-how').textContent = yielded
        ? '執行一個工具、或收起啟動器，手就回到游標（不用重新比）'
        : hint || '停下來：Esc' + (keys ? '、' + keys : '') + '、雙手張開停住' + (S.air.dry_run ? ' · 這台只記錄、不真的動游標' : '');
      paintMore(banner.querySelector('.air-banner-more'), on && !paused && !yielded ? S.air : null);
    }
    // S-B：環開著＝一排格子（選到的亮起來；光圈上畫的是同一份）；黏鍵（「下一下加 Ctrl」「Ctrl 鎖住」「下一下拖用中鍵」）、
    // 兩手縮放一直看得到。字一律 textContent。
    const ARROW = { up: '↑', right: '→', down: '↓', left: '←', up_left: '↖', up_right: '↗', down_left: '↙', down_right: '↘' };
    function paintMore(box, a) {
      if (!box) return;
      box.textContent = '';
      const ring = a && a.ring, st = (a && a.sticky) || {};
      const chip = (cls, text, on) => {
        const c = el('span', 'air-chip ' + cls, text);
        if (on) c.classList.add('is-on');
        box.append(c);
        return c;
      };
      if (ring && ring.slots) {
        Object.keys(ARROW).filter((k) => ring.slots[k]).forEach((k) => {
          const c = chip('air-chip-slot', ARROW[k] + ' ' + ring.slots[k].name, ring.selected === k);
          c.dataset.slot = k;
        });
        chip('air-chip-label', ring.label || '', false);
      } else {
        const lock = (m) => (st[m] === 'lock' ? ' 鎖住' : '');
        if (st.ctrl) chip('air-chip-sticky', (st.ctrl === 'lock' ? 'Ctrl' : '下一下加 Ctrl') + lock('ctrl'), true);
        if (st.shift) chip('air-chip-sticky', (st.shift === 'lock' ? 'Shift' : '下一下加 Shift') + lock('shift'), true);
        if (st.middle_drag) chip('air-chip-sticky', '下一下拖用中鍵', true);
        if (a && a.zoom === 'active') chip('air-chip-zoom', '兩手縮放中', true);
      }
      box.hidden = !box.childNodes.length;
      banner.classList.toggle('is-ring', !!(ring && ring.slots));
    }
    function stopAir() {
      core.api('/api/lab/air-mouse', { on: false }).then((r) => setAir(r.air_mouse)).catch((e) => core.toast('err', e.message));
    }
    function onAir(ev) {
      ensure();
      if (ev.op === 'refused') { core.toast('err', ev.message || '空中滑鼠開不了'); return; }
      if (ev.state) setAir(ev.state);
      else if ('active' in ev) {
        // pause／resume／hint、S-A 的 yield（啟動器展開：手在選球）／back（收起：手回到游標）也是；S-B 的事件另外帶著環、黏鍵、縮放
        const st = { active: !!ev.active, paused: !!ev.paused, hint: ev.hint || '', yielded: !!ev.yielded };
        ['ring', 'sticky', 'zoom'].forEach((k) => { if (k in ev) st[k] = ev[k]; });
        setAir(st);
      }
      if (ev.op === 'start') core.toast('info', '空中滑鼠開了：食指移動游標、捏一下＝點、捏住＝拖曳');
      else if (ev.op === 'pause' && ev.reason === 'burst') core.toast('info', '點太快了，先暫停一下');
      else if (ev.op === 'stop') {
        const why = STOP_WORD[ev.reason] !== undefined ? STOP_WORD[ev.reason] : String(ev.reason || '').replace(/^error: /, '出錯：');
        core.toast(String(ev.reason || '').startsWith('error') ? 'err' : 'info', '空中滑鼠停了' + (why ? '（' + why + '）' : ''));
      } else if (ev.op === 'click' && banner && !core.reduceMotion.matches) {
        banner.classList.remove('is-click'); void banner.offsetWidth; banner.classList.add('is-click');
      }
    }
    // 頁面有焦點時的 Esc（Windows 上開著的時候 Esc 本來就是全域的「停」）
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && S.air && S.air.active) { e.preventDefault(); e.stopPropagation(); stopAir(); }
    }, true);

    return {
      onEvent(ev) {
        if (ev.type === 'nav') onNav(ev);
        else if (ev.type === 'air_mouse') onAir(ev);
      },
      applyState(st) {
        ensure();
        if (st.air_mouse) setAir(st.air_mouse);
      },
      frame() { placePinch(); },
      stopAir,
    };
  };

  // ---------------------------------------------------------------- part 'indicator'（P4）
  // 一個指示寫到三個地方、收起時那條光的回饋、叫出來的那一下（open_at、idle_collapse）、延遲的量測。
  // 用 window.GTParts（docs/plans/v040-contract.md「網頁的掛載點」）：每一個事件、每一格、整份狀態都拿得到，不用改 app.js。
  function indicatorPart(core) {
    const { S } = core;
    const $ = (sel) => document.querySelector(sel);
    const body = document.body;
    const setData = (node, key, v) => { if (node && node.dataset[key] !== v) node.dataset[key] = v; };
    const strip = () => $('#edge-strip');
    const isStrip = () => body.classList.contains('is-strip');
    let sig = '';
    let shownBefore = !!S.visible;   // 這個事件之前看得到嗎：叫出來是不是「新的一次」
    let fill = -1;
    let bits = null;                 // 那條光裡面加的兩個東西：{fill, say}
    let sayTimer = 0;
    const flashTimers = {};
    let idle = 0;                    // idle_collapse 的計時器
    let summon = null;               // 最近一次「叫出」的手勢：{ts, at}
    let waitUsable = null;           // 等啟動器可以操作：{t0（秒）, until}

    function stripBits() {
      const b = strip();
      if (!b) return null;
      if (!bits || !bits.fill.isConnected) {
        const f = document.createElement('i');
        f.className = 'edge-fill';
        f.setAttribute('aria-hidden', 'true');
        const say = document.createElement('b');
        say.className = 'edge-say';
        say.setAttribute('aria-hidden', 'true');
        b.append(f, say);
        bits = { fill: f, say };
      }
      return bits;
    }

    // 一個指示 → 三個地方，同一個值、同一個時刻（狀態球由版面的 indicator() 畫，它拿到的就是這一個）
    function paint(force) {
      const ind = indicatorOf(S, navPinch);
      IND.current = ind;
      const wait = camWaiting(S.camera);
      const key = [ind.state, ind.mode, ind.edge, ind.locked, ind.occupied, ind.system, wait].join('|');
      if (key === sig && !force) return ind;
      sig = key;
      setData(body, 'camwait', wait ? 'true' : 'false'); // 那條光：等鏡頭（app.css），不是關著的暗
      setData(body, 'system', ind.system);               // 系統讓手勢暫停（鎖定、UAC、遊戲）
      [strip(), $('#air-banner'), $('#nav-hint'), body].forEach((n) => {
        setData(n, 'presence', ind.state);
        setData(n, 'mode', ind.mode);
        setData(n, 'edge', ind.edge);
        setData(n, 'locked', ind.locked ? 'true' : 'false');
      });
      if (strip()) strip().title = ind.say ? 'GestureToy · ' + ind.say : 'GestureToy';
      const b = strip();
      if (b) b.setAttribute('aria-label', '展開 GestureToy' + (ind.word ? '（' + ind.word + '）' : wait ? '（等鏡頭再試）' : ''));
      const L = core.layout();
      if (L && L.indicator) L.indicator(ind);
      return ind;
    }

    // 收起時那條光：準備中從下往上填、準備好變綠（剩下的時間慢慢退）、看到手亮一點
    function paintStrip() {
      const b = strip();
      if (!b || !stripBits()) return;
      const plan = stripOf(core.status());
      setData(b, 'arm', plan.arm);
      setData(b, 'hand', plan.hand ? 'true' : 'false');
      if (plan.fill !== fill) { fill = plan.fill; b.style.setProperty('--fill', String(fill)); }
    }
    function flash(cls, ms) {
      const b = strip();
      if (!b) return;
      // 滑成了＝「往外閃」（is-fired）只在這裡；app.js 的 flashStrip 只管「看到了卻沒執行」的黃光（is-refused）
      b.classList.remove('is-fired', 'is-miss', 'is-refused');
      void b.offsetWidth;
      b.classList.add(cls);
      clearTimeout(flashTimers[cls]);
      flashTimers[cls] = setTimeout(() => b.classList.remove(cls), ms);
    }
    function say(text) {
      const bb = stripBits();
      const b = strip();
      if (!bb || !b) return;
      bb.say.textContent = text;
      b.title = 'GestureToy · ' + text;
      b.classList.add('has-say');
      clearTimeout(sayTimer);
      sayTimer = setTimeout(() => b.classList.remove('has-say'), SAY_MS);
    }

    // ---- 延遲：事件的時間戳（server 送出的那一刻）→ 畫面
    function push(kind, ms) {
      const a = IND.marks[kind];
      a.push(Math.max(0, Math.round(ms)));
      if (a.length > 200) a.shift();
    }
    function mark(ev) {
      if (!ev || !ev.ts || document.hidden) return;
      const t = ev.ts * 1000;
      const rx = Date.now();
      // 兩次 rAF：第二次的時候，有反應的那一格已經畫出來了
      requestAnimationFrame(() => requestAnimationFrame(() => { push('feedback', Date.now() - t); push('feedbackPage', Date.now() - rx); }));
    }

    // ---- 用手勢叫出、幾秒完全沒有互動（沒捏、沒鍵盤、滑鼠沒進來）→ 自己收回去：誤叫出的代價＝看到它出來又回去
    function armIdle() {
      cancelIdle();
      const secs = Number(((S.config || {}).launcher_opts || {}).idle_collapse);
      if (!(secs > 0)) return;
      idle = setTimeout(collapseIfIdle, secs * 1000);
    }
    function cancelIdle() { if (idle) { clearTimeout(idle); idle = 0; } }
    function collapseIfIdle() {
      idle = 0;
      const busy = ['has-modal', 'has-settings', 'has-practice', 'is-nav'].some((c) => body.classList.contains(c));
      if (!S.visible || busy || core.drawerOpen() || IND.current.state === 'engaged') return;
      core.hide();
    }
    const interacted = () => { if (idle) cancelIdle(); };
    document.addEventListener('keydown', interacted, true);
    document.addEventListener('pointerdown', interacted, true);
    document.addEventListener('wheel', interacted, { capture: true, passive: true });
    document.addEventListener('pointermove', (e) => { if (e.movementX || e.movementY) interacted(); }, { capture: true, passive: true });

    function isMenu(id) { const a = id && ((S.config || {}).actions || {})[id]; return !!a && a.type === 'menu'; }
    function onGesture(ev) {
      if (ev.practice || performance.now() < (S.replayUntil || 0)) return;
      if (ev.action === 'ui.show' || ev.action === 'ui.toggle' || isMenu(ev.action)) summon = { ts: ev.ts, at: performance.now() };
      if (ev.suppressed || ev.locked) return; // 沒執行：app.js 已經讓那條光閃黃光、紀錄寫了原因
      if (isStrip()) flash('is-fired', 650);
      mark(ev);
    }
    function onMiss(ev) {
      const text = MISS_SAY[ev.reason];
      if (!text || ['has-practice', 'has-settings', 'has-modal'].some((c) => body.classList.contains(c))) return; // 練習場自己說得更細
      if (IND.current.state === 'paused') return; // 暫停中（暫停手勢、鎖定、遊戲）：滑成了也不會執行，不要叫人「再滑遠一點」
      if (isStrip()) { flash('is-miss', 900); say(text); }
      else {
        const L = core.layout();
        if (!S.visible || !L || !L.say) return;
        L.say(text);
      }
      mark(ev);
    }
    function onUi(ev, fresh) {
      if (ev.op === 'show') {
        if (!fresh || ev.already) return;    // 已經開著：不搶焦點、不重新計時
        const L = core.layout();
        if (!ev.menu && L && L.preselect) L.preselect(ev.source || 'ui');
        const t0 = summon && summon.ts && performance.now() - summon.at < 2000 ? summon.ts : ev.ts;
        summon = null;
        waitUsable = t0 ? { t0, rx: Date.now(), until: performance.now() + 4000, usable: false } : null;
        if (ev.source === 'gesture') armIdle(); else cancelIdle();
      } else if (['hide', 'strip', 'settings', 'panel'].includes(ev.op)) {
        cancelIdle();
        if (ev.op === 'strip') paintStrip();
      }
    }
    function checkUsable() {
      const L = core.layout();
      const w = waitUsable;
      if (performance.now() > w.until) { waitUsable = null; return; }
      // 這一格的 rAF 裡才知道「可以了」：下一格的 rAF＝這一格已經畫出來了，那時候才記（不算早）
      if (!w.usable && L && L.ready && L.ready()) {
        w.usable = true;
        requestAnimationFrame(() => { push('usable', Date.now() - w.t0 * 1000); push('usablePage', Date.now() - w.rx); });
      } else if (w.usable && (!L || !L.ready || L.ready(true))) {
        waitUsable = null;
        requestAnimationFrame(() => push('settled', Date.now() - w.t0 * 1000));
      }
    }

    return {
      applyState() { paint(true); shownBefore = !!S.visible; },
      onEvent(ev) {
        const fresh = !shownBefore;
        switch (ev.type) {
          case 'gesture': onGesture(ev); break;
          case 'miss': onMiss(ev); break;
          case 'detector':
            if (isStrip()) {
              const b = strip();
              const was = b ? b.dataset.arm || '' : '';
              paintStrip();
              if (b && b.dataset.arm && b.dataset.arm !== was) mark(ev);
            }
            break;
          case 'ui': onUi(ev, fresh); break;
          case 'pinch': case 'nav': interacted(); break;
          case 'air_mouse': if (ev.op !== 'hint') interacted(); break;
          default: break;
        }
        const ind = paint(ev.type === 'config' || ev.type === 'packs');
        if (ev.type === 'presence' || ev.type === 'lock' || ev.type === 'system') mark(ev);
        if (ev.type === 'presence' && ind.state === 'engaged') interacted();
        shownBefore = !!S.visible;
      },
      frame() {
        if (isStrip()) paintStrip();
        paint();
        if (waitUsable) checkUsable();
        shownBefore = !!S.visible;
      },
    };
  }
  (window.GTParts = window.GTParts || []).push({ name: 'indicator', make: indicatorPart });
})();
