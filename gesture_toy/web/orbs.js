// 右邊一排球的版面（[app] layout = "orbs"，預設）。
//
//   球＝[launcher] items：menu 的球點了往左展開一疊選項（膠囊列），選項裡的 menu 再往下展開一層；
//   一般動作的球點了直接執行。最上面的小球是鏡頭／手勢的狀態，點開是鏡頭開關、手勢試試、最近的動作。
//   最下面固定一顆小的「收起」（內建、不能刪、不佔 1～9）：用手捏著往下拉到底、快速捏一下（或 End 再 Enter）就收起來。
//   狀態球點一下＝暫停／繼續手勢（鏡頭開著、或已經暫停的時候）；那一疊（鏡頭、手勢、最近）用左邊的小箭頭、右鍵、長按、
//   鍵盤的 Enter 打開（settings-redesign.md §7）。狀態球的顏色與小字＝一個指示（nav.js 的 GTIndicator：選／滑鼠／捲／暫停中）。
//
// 跟 app.js 的約定（grid.js 也一樣）：window.GTLayouts.<名字> = function (core) { return layout }
//   layout.mount() / unmount()       掛上／拿掉自己的事件
//   layout.render(animate)           設定（重新）載入
//   layout.show({menu, animate})     叫出來（animate＝播「升起來」）
//   layout.hide()                    收起來（播「沉下去」）
//   layout.onKey(e)                  鍵盤（Esc 關抽屜、C 開關鏡頭已經在 core 處理掉了）
//   layout.status(st)                鏡頭狀態（core.status() 的形狀）
//   layout.frame(now)                每一格（畫手、進度圈）
//   layout.feed()                    動態紀錄變了
//   layout.gesture(ev, meta)         手勢觸發了
//   layout.actionStart(id) / actionDone(id, ok, res)   res＝server 回的結果（沒做成、沒送出的那一列寫原因，S-A）
//   layout.confirm(id, secs)         有後果的項目按了第一下（計畫 1.9）：那一列寫「再按一次確認」＋倒數；回 false＝畫不了（退回提示）
//   layout.drawer(open)              輸出抽屜開關了
//   layout.nav(op, arg) / navInfo() / navTarget()   用手操作（nav.js）：跟鍵盤同一套，見下面「用手操作」
//   layout.show({status: true})      啟動時把狀態那一疊打開（[app] start_view = "status"）
//   layout.nudge()                   已經開著又被叫一次（上滑）：球依序閃一下，表示「收到了」（可以不實作）
//   （v0.4.0，P4；都可以不實作）
//   layout.indicator(ind)            一個指示（nav.js 的 GTIndicator.of）：狀態球的顏色、小字（三個地方同一個值）
//   layout.preselect(source)         叫出來的那一下：[launcher] open_at 決定焦點先放在哪、說為什麼（source＝誰叫的）
//   layout.say(text)                 沒滑成的那一行字（1.5 秒）
//   layout.ready()                   啟動器現在可以操作了嗎（焦點在、那一顆到位了、點得到）：量 A15 用
//   layout.navList()                 現在捏著選的那一層（會捲的那個盒子）：捲軸旁邊的「第 n／N」
//
// 動畫：CSS transform ＋ 這裡算出來的彈簧曲線（CSS linear()，沒有函式庫）；prefers-reduced-motion 一律不播。
// 設定檔來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(function () {
  window.GTLayouts = window.GTLayouts || {};

  // ---------------------------------------------------------------- 彈簧
  // 有阻尼的彈簧（質量 1、從 0 到 1、初速 0）。response＝大約一個來回的秒數，damping＜1＝會稍微衝過頭。
  // 取樣成 CSS 的 linear() 曲線：transition、animation、Web Animations 都能直接用。
  function spring(response, damping, samples) {
    const w0 = (2 * Math.PI) / response;
    const z = damping;
    const wd = w0 * Math.sqrt(1 - z * z);
    const dur = Math.min(2.4, Math.log(1000) / (z * w0)); // 誤差小於 0.1% 就算停了
    const pts = [];
    for (let i = 0; i <= samples; i++) {
      const t = (dur * i) / samples;
      const x = 1 - Math.exp(-z * w0 * t) * (Math.cos(wd * t) + ((z * w0) / wd) * Math.sin(wd * t));
      pts.push(Number(x.toFixed(4)));
    }
    pts[samples] = 1;
    return { easing: 'linear(' + pts.join(', ') + ')', ms: Math.round(dur * 1000) };
  }
  const HAS_LINEAR = window.CSS && CSS.supports('animation-timing-function', 'linear(0, 0.5, 1)');
  // 升起來：叫出來的那一刻就要看得到（擁有者：「慢悠悠打開」）。以前 0.62 秒的彈簧＋每顆晚 52 ms，最後一顆約 0.8 秒才到。
  // v0.4.0（6.4「球同時出現、150 ms 內，動畫可以繼續播但輸入馬上有效」）：每顆只晚 6 ms、最多 36 ms，起點近一點、亮一點，
  // 焦點在叫出來的同一格就放好（不等動畫）——e2e 量「手勢 → 可以操作」（A15）。
  const RISE = HAS_LINEAR ? spring(0.32, 0.82, 48) : { easing: 'cubic-bezier(.2, 1.25, .3, 1)', ms: 380 };
  const RISE_STAGGER = 6;    // 每顆球晚幾 ms
  const RISE_STAGGER_MAX = 36;
  const RISE_DY = 90;        // 從下面多遠升上來（px，最多）
  const HOLD_MS = 480;       // 長按狀態球多久＝打開那一疊（點一下是暫停）
  // 選項一排滑開、焦點移動（ROW）與打開一顆球的那一疊（SOFT）：同樣約 0.2 秒到位，彈的感覺不變
  const ROW = HAS_LINEAR ? spring(0.36, 0.76, 48) : { easing: 'cubic-bezier(.2, 1.2, .3, 1)', ms: 460 };
  const SOFT = HAS_LINEAR ? spring(0.4, 0.86, 40) : { easing: 'cubic-bezier(.16, 1, .3, 1)', ms: 440 };
  const root = document.documentElement.style;
  root.setProperty('--spring-row', ROW.easing);
  root.setProperty('--spring-row-ms', ROW.ms + 'ms');
  root.setProperty('--spring-soft', SOFT.easing);
  root.setProperty('--spring-soft-ms', SOFT.ms + 'ms');

  const MAG = 0.26;     // 滑鼠靠近時最多放大多少（像 macOS 的 Dock，但收斂一點）
  const MAG_SIGMA = 46; // 影響範圍（px）

  window.GTLayouts.orbs = function (core) {
    const { S, $, ICON } = core;
    const el = (tag, cls) => { const e = document.createElement(tag); if (cls) e.className = cls; return e; };

    let orbs = [];          // [{a, slot, btn}]，順序＝[launcher] items
    let sig = '';           // 設定的指紋：沒變就不重畫（重畫會打斷升起來的動畫）
    let focusOrb = 0;       // 鍵盤停在哪一顆；-1＝最上面的狀態球；orbs.length＝最下面的「收起」
    let hideOrb = null;     // 最下面那顆「收起」：{slot, btn}
    let open = null;        // {kind: 'menu'|'status', orb, page: [menu id…], expanded: id|null}
    let zone = 'rail';      // 'rail'＝在球上移動；'stack'＝在選項裡移動
    let rows = [];          // 看得到的選項（含展開的那一層），照畫面順序：{a, el, depth} 或狀態頁的 {el, action}
    let sel = 0;
    let anims = [];
    let resizer = null;

    let glyphName = '';
    let lockShown = false;  // 狀態那一疊畫的時候是不是暫停手勢（變了就重畫）
    let airShown = false;   // 空中滑鼠是不是開著（一樣：變了就重畫）
    let airWord = '';       // 那一列的小字（開著／暫停中／點太快了）：變了也重畫
    // 空中滑鼠那一列的小字：跟 nav.js 的橫幅同一套說法（暫停＝手不見了或剛回來還沒穩住；burst＝點太快了）
    function airSub(keys) {
      const a = S.air || {};
      if (!a.active) return '關著 · ' + (keys || '按這裡') + ' 開始';
      if (a.paused) return (a.hint === 'burst' ? '點太快了，先暫停一下' : '暫停中：手回到鏡頭前就繼續') + ' · Esc 停';
      return '開著：食指移動游標 · Esc 停';
    }
    let kbd = false;        // 最近是用鍵盤（才畫焦點圈、移動時才跳名字）；一碰滑鼠就關掉
    let ind = window.GTIndicator ? window.GTIndicator.current : { state: 'off', mode: '', word: '', edge: '', locked: false };
    let lastSt = null;      // 最後一次的 core.status()（指示變了要重畫小字）
    let why = null;         // 叫出來時預選的原因：{index, text, until}（球旁邊那個名字多一行小字）
    let sayTimer = 0;
    let holdTimer = 0;
    let held = false;       // 這一下是長按（打開了那一疊）：放開時的 click 不算暫停
    // 狀態球下面那兩三個字（欄很窄）
    const RAIL_LABEL = {
      off: '鏡頭關', starting: '啟動中', watching: '偵測中', idle: '偵測中', arming: '停住…',
      armed: '準備好', cooldown: '觸發！', fired: '觸發！', error: '錯誤', unavailable: '未安裝', locked: '暫停中',
      waiting: '等鏡頭',
    };
    const IND_ = () => window.GTIndicator || { camWaiting: () => false, pauseHow: () => '' };
    // 鏡頭「關＋原因」＝在等安靜的重試（P13）：畫成「等鏡頭」（data-state="waiting"），不是關
    const visState = (st) => (st.vs === 'off' && IND_().camWaiting(S.camera) ? 'waiting' : st.vs);
    const oneHand = () => ((S.config || {}).camera || {}).num_hands === 1;
    const MODE_GLYPH = { nav: 'pinch', mouse: 'cursor', scroll: 'arrow-down' };
    // 上次用的那顆球（[launcher] open_at = smart｜last）：只記 id，在這個瀏覽器（或原生視窗）自己的 localStorage
    const LAST_KEY = 'gesturetoy.lastOrb';
    function rememberOrb(id) { try { if (id) localStorage.setItem(LAST_KEY, id); } catch (e) { /* 不能存就算了 */ } }
    function lastOrbId() { try { return localStorage.getItem(LAST_KEY) || ''; } catch (e) { return ''; } }
    // 點狀態球＝暫停／繼續：鏡頭開著（有手勢可以停）、或已經暫停了（要能從這裡繼續）
    const canPause = () => core.camOn() || !!S.locked;

    const reduce = () => core.reduceMotion.matches;
    const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
    // 每一格（rAF）都會跑的地方只在值變了才寫 DOM：寫了一樣的值也會讓瀏覽器重算樣式
    const setData = (node, key, v) => { if (node && node.dataset[key] !== v) node.dataset[key] = v; };
    const setAttr = (node, key, v) => { if (node && node.getAttribute(key) !== v) node.setAttribute(key, v); };
    let stateColor = '';
    let stateColorOf = '';
    const arcShown = new WeakMap(); // 進度圈上一次寫的值
    function setGlyph(name) {
      if (name === glyphName) return;
      glyphName = name;
      $('#o-status-glyph').innerHTML = ICON(name);
    }
    const rootEl = () => $('#orbs-root');

    // ---------------------------------------------------------------- 球
    function buildRail() {
      const box = $('#o-orbs');
      box.textContent = '';
      orbs = S.config.launcher.map((id) => S.config.actions[id]).filter(Boolean).map((a, i) => {
        const slot = el('div', 'o-slot');
        slot.dataset.id = a.id;
        slot.dataset.type = a.type;
        if (a.color) slot.style.setProperty('--c', a.color);
        const btn = el('button', 'o-orb');
        btn.type = 'button';
        btn.setAttribute('aria-label', a.label + (a.type === 'menu' ? '（' + (a.items || []).length + ' 項）' : ''));
        btn.append(core.iconNode(a, 'o-orb-icon'));
        if (i < 9) {
          const n = el('span', 'o-num');
          n.textContent = String(i + 1);
          btn.append(n);
        }
        if (a.type === 'menu') btn.append(el('span', 'o-orb-more'));
        slot.append(btn);
        btn.addEventListener('click', () => { setOrbFocus(i, false); activateOrb(i, 'mouse'); });
        btn.addEventListener('contextmenu', (e) => { e.preventDefault(); editItem(a); });
        onHover(btn, () => { setOrbFocus(i, false); showTip(i); });
        btn.addEventListener('mouseleave', () => showTip(zone === 'rail' && document.activeElement === btn ? i : null));
        box.append(slot);
        return { a, slot, btn };
      });
      hideOrb = buildHideOrb();
      box.append(hideOrb.slot);
      focusOrb = Math.min(focusOrb, orbs.length);
      fitRail();
    }

    // 最下面那顆「收起」：內建、永遠在最後、不能刪，不算進 1～9。用手捏著往下拉，拉到底就是它（Esc 也是收起）
    const HIDE_TIP = '收起（Esc）';
    function buildHideOrb() {
      const slot = el('div', 'o-slot o-slot-hide');
      slot.dataset.type = 'hide';
      const btn = el('button', 'o-orb o-orb-hide');
      btn.type = 'button';
      btn.id = 'o-hide-orb';
      btn.setAttribute('aria-label', HIDE_TIP);
      const icon = el('span', 'o-orb-icon');
      icon.innerHTML = ICON('arrow-down');
      btn.append(icon);
      slot.append(btn);
      btn.addEventListener('click', () => { setOrbFocus(orbs.length, false); activateOrb(orbs.length, 'mouse'); });
      onHover(btn, () => { setOrbFocus(orbs.length, false); showTip(orbs.length); });
      btn.addEventListener('mouseleave', () => showTip(zone === 'rail' && document.activeElement === btn ? orbs.length : null));
      return { slot, btn };
    }
    const isHide = (i) => i === orbs.length;
    function railBtn(i) { return i === -1 ? $('#o-status') : isHide(i) ? hideOrb && hideOrb.btn : orbs[i] && orbs[i].btn; }
    function railSlot(i) { return isHide(i) ? hideOrb && hideOrb.slot : orbs[i] && orbs[i].slot; }

    // 球的大小跟著數量與視窗高度走：少的時候大顆、多的時候縮小，再多就捲動
    const HIDE_SLOT = 0.72; // 「收起」那一格的高度（orbs.css 的 .o-slot-hide 用同一個比例）
    function fitRail() {
      const box = $('#o-orbs');
      const n = Math.max(1, orbs.length) + HIDE_SLOT; // 最下面那顆「收起」小一點
      const avail = box.clientHeight || window.innerHeight * 0.7;
      const slot = Math.max(58, Math.min(90, Math.floor(avail / n)));
      const orb = Math.max(44, Math.min(66, slot - 20));
      const rail = $('#o-rail');
      rail.style.setProperty('--slot', slot + 'px');
      rail.style.setProperty('--orb', orb + 'px');
      rail.classList.toggle('is-crowded', slot * n > avail + 1);
      edges(box);
    }

    // 把 node 捲進 box 看得到的地方（只捲垂直）：球那一排、選項那一疊。用手捏著上下選、鍵盤、食指模式都走這裡，
    // 所以焦點那一格一定整個看得到，旁邊的捲軸跟著動。
    // - 位置沿著 offsetParent 一路加到 box（box 一定是 position: relative）：不受進場動畫的 transform 影響，也不怕中間
    //   有 position: relative 的 <li>（以前直接拿 offsetTop 減 box.offsetTop：選項的 <li> 是 relative，算出來永遠是負的，
    //   選單一長就一直捲回最上面，往下選的那一格跑到畫面外）。不用 scrollIntoView：它也會橫著捲，進場時選項還在右邊 38px
    // - 上下各留一格（6.3：「上下各留一項的邊」），下一格、上一格整個看得到（知道還有）；跑出視窗的那一截不算看得到
    // - 平滑地捲（prefers-reduced-motion 時直接跳）；連續好幾下時接著上一次的目標算，不被還在捲的位置騙
    const scrollGoal = new WeakMap();
    function reveal(box, node) {
      if (!box || !node) return;
      box.scrollLeft = 0;
      let top = 0;
      let n = node;
      while (n && n !== box) { top += n.offsetTop; n = n.offsetParent; }
      if (n !== box) return; // 不在 box 裡、或還沒排版
      const h = node.offsetHeight;
      const r = box.getBoundingClientRect();
      const clipTop = Math.max(0, -r.top);
      const view = box.clientHeight - clipTop - Math.max(0, r.bottom - window.innerHeight);
      const goal = scrollGoal.get(box);
      const cur = goal && performance.now() - goal.at < 600 ? goal.top : box.scrollTop;
      const pad = Math.max(0, Math.min(h + 8, Math.floor((view - h) / 2)));
      let to = cur;
      if (top - pad < cur + clipTop) to = top - pad - clipTop;
      else if (top + h + pad > cur + clipTop + view) to = top + h + pad - clipTop - view;
      to = Math.max(0, Math.min(Math.round(to), box.scrollHeight - box.clientHeight));
      if (Math.abs(to - box.scrollTop) < 1) { scrollGoal.delete(box); return; }
      scrollGoal.set(box, { top: to, at: performance.now() });
      if (reduce() || !box.scrollTo) { box.scrollTop = to; edges(box); } // 直接跳：不等下一格的 scroll 事件
      else box.scrollTo({ top: to, behavior: 'smooth' });
    }
    // 還有東西在上面／下面：那一邊淡出（orbs.css 的 [data-more]），跟捲軸一起告訴人「還有」
    function edges(box) {
      if (!box) return;
      const more = (box.scrollTop > 2 ? 'up ' : '') + (box.scrollTop + box.clientHeight < box.scrollHeight - 2 ? 'down' : '');
      if ((box.dataset.more || '') !== more.trim()) box.dataset.more = more.trim();
    }
    function onListScroll(e) { edges(e.currentTarget); }

    function setOrbFocus(i, domFocus) {
      focusOrb = Math.max(-1, Math.min(i, orbs.length));
      orbs.forEach((o, k) => o.slot.classList.toggle('is-focus', k === focusOrb && zone === 'rail'));
      if (hideOrb) hideOrb.slot.classList.toggle('is-focus', isHide(focusOrb) && zone === 'rail');
      $('#o-status').classList.toggle('is-focus', focusOrb === -1 && zone === 'rail');
      if (domFocus !== false) {
        const target = railBtn(focusOrb);
        if (target) target.focus({ preventScroll: true });
        if (focusOrb >= 0) reveal($('#o-orbs'), railSlot(focusOrb));
        showTip(kbd && focusOrb >= 0 && !open ? focusOrb : null);
      }
    }
    // 滑鼠「真的」移到上面才算選它。畫面在不動的游標底下變（球升起來、一疊展開、捏著換頁）時，Chromium 會補送
    // 沒有位移的滑鼠事件（mouseenter／mousemove）：那不是人動了滑鼠，不能把鍵盤或捏選好的那一格搶走——
    // 不然捏住選到「下一首」、放開卻執行了游標剛好停著的那一格（tests/e2e 抓到的）
    function onHover(node, fn) {
      let inside = false;
      node.addEventListener('mouseleave', () => { inside = false; });
      node.addEventListener('mousemove', (e) => {
        if (inside || !(e.movementX || e.movementY)) return;
        inside = true;
        fn(e);
      });
    }

    function setKbd(v) {
      if (kbd === v) return;
      kbd = v;
      rootEl().classList.toggle('is-kbd', v);
      if (!v) showTip(null); // 換成滑鼠：鍵盤留下來的名字收掉（滑鼠停到球上會再跳出來）
    }

    // 球的名字：浮在球的左邊。放在那一排外面，才不會被可以捲動的那一排裁掉。叫出來時預選的那一顆多一行為什麼（open_at）
    function showTip(i) {
      const tip = $('#o-tip');
      const o = i === null || i === undefined || open ? null : isHide(i) ? hideOrb && { a: { label: HIDE_TIP }, ...hideOrb } : orbs[i];
      if (!o) { tip.classList.remove('is-on'); return; }
      const r = o.btn.getBoundingClientRect();
      tip.textContent = o.a.label;
      if (why && why.index === i && performance.now() < why.until) {
        const sm = el('small', 'o-tip-why');
        sm.textContent = why.text;
        tip.append(sm);
      }
      tip.style.setProperty('--c', getComputedStyle(o.slot).getPropertyValue('--c'));
      tip.style.setProperty('--ty', Math.round(r.top + r.height / 2) + 'px');
      tip.style.setProperty('--tx', Math.round(window.innerWidth - r.left + 12) + 'px');
      tip.classList.remove('is-on'); void tip.offsetWidth; tip.classList.add('is-on');
    }

    function activateOrb(i, how) {
      if (isHide(i)) { if (open) close(); showTip(null); core.hide(); return; }
      const o = orbs[i];
      if (!o) return;
      if (o.a.type === 'menu') {
        if (open && open.kind === 'menu' && open.orb === i && how === 'mouse') { close(); return; }
        zone = 'rail';
        openStack({ kind: 'menu', orb: i, page: [o.a.id], expanded: null });
        if (how !== 'mouse') { zone = 'stack'; setSel(0); }
      } else {
        if (open) close();
        rememberOrb(o.a.id);
        core.run(o.a.id);
      }
    }

    // ---------------------------------------------------------------- 選項（往左展開的那一疊）
    function openStack(spec) {
      const reopen = open && open.kind === spec.kind && open.orb === spec.orb;
      showTip(null);
      open = spec;
      sel = 0;
      renderStack(!reopen);
      rootEl().classList.add('has-stack');
      orbs.forEach((o, k) => o.slot.classList.toggle('is-open', open.kind === 'menu' && k === open.orb));
      $('#o-status').classList.toggle('is-open', open.kind === 'status');
      place(true);
    }

    function close() {
      if (!open) return;
      open = null;
      zone = 'rail';
      rows = [];
      rootEl().classList.remove('has-stack');
      orbs.forEach((o) => o.slot.classList.remove('is-open'));
      $('#o-status').classList.remove('is-open');
      setOrbFocus(focusOrb, false);
    }

    function currentMenu() {
      return open && open.kind === 'menu' ? S.config.actions[open.page[open.page.length - 1]] : null;
    }

    function renderStack(animate) {
      const st = $('#o-stack');
      st.classList.toggle('is-status', open.kind === 'status');
      st.classList.toggle('no-anim', !animate);
      const head = $('#o-stack-head');
      const list = $('#o-rows');
      const foot = $('#o-stack-foot');
      head.textContent = '';
      list.textContent = '';
      if (foot) foot.textContent = '';
      rows = [];
      if (open.kind === 'status') renderStatusPage(head, list);
      else renderMenuPage(head, list, foot);
      if (animate) {
        st.classList.remove('pop'); void st.offsetWidth; st.classList.add('pop');
        list.scrollTop = 0; // 換了一頁（另一個選單、往下一層）：從最上面開始，不留上一頁捲到的位置
        scrollGoal.delete(list);
      }
      setSel(Math.min(sel, rows.length - 1), false);
    }

    function renderMenuPage(head, list, foot) {
      const menu = currentMenu();
      const anchor = S.config.actions[open.page[0]];
      $('#o-stack').style.setProperty('--c', (anchor && anchor.color) || 'var(--violet)');
      if (open.page.length > 1) {
        const back = el('button', 'o-back');
        back.type = 'button';
        back.innerHTML = ICON('back');
        const parent = S.config.actions[open.page[open.page.length - 2]];
        back.append(parent ? parent.label : '');
        back.addEventListener('click', () => popPage());
        head.append(back);
      }
      const title = el('div', 'o-stack-title');
      title.textContent = menu.label;
      const sub = el('div', 'o-stack-sub');
      const cat = menu.category && menu.category !== menu.label ? menu.category : '';
      sub.textContent = [cat, menu.hint, (menu.items || []).length + ' 項'].filter(Boolean).join(' · ');
      head.append(title, sub);
      if (window.GTMedia) window.GTMedia.mount(core, menu, head); // 媒體球：最上面一張「正在播放」（media.js）
      core.parts.call('stackHead', menu, head); // v0.4.0 的每一包：一疊的最上面（標題下面）

      let n = 0;
      (menu.items || []).forEach((id) => {
        const a = S.config.actions[id];
        if (!a) return;
        const li = el('li', 'o-li');
        li.append(makeRow(a, 0, n, n < 9 ? String(n + 1) : ''));
        penFor(li, a);
        failFor(li, a);
        n += 1;
        if (a.type === 'menu' && open.expanded === a.id) {
          const sublist = el('ol', 'o-sub');
          (a.items || []).forEach((cid, k) => {
            const c = S.config.actions[cid];
            if (!c) return;
            const sli = el('li', 'o-li');
            sli.append(makeRow(c, 1, k, '', a.id));
            penFor(sli, c);
            failFor(sli, c);
            sublist.append(sli);
          });
          li.append(sublist);
        }
        list.append(li);
      });
      // v0.4.0 的每一包：一疊的最下面（選項外面、#o-stack-foot；不在 ↑ ↓／捏住選的順序裡——要能選的請跟 orbs.js 說）
      if (foot) core.parts.call('stackFoot', menu, foot);
    }

    function rowShell(i, depth, color) {
      const b = el('button', 'o-row');
      b.type = 'button';
      b.style.setProperty('--i', String(i));
      if (color) b.style.setProperty('--c', color);
      b.dataset.depth = String(depth);
      return b;
    }

    function makeRow(a, depth, i, num, parentId) {
      const b = rowShell(i, depth, a.color);
      b.dataset.id = a.id;
      b.dataset.type = a.type;
      const orb = el('span', 'o-row-orb');
      orb.append(core.iconNode(a, 'o-row-icon'));
      if (num) {
        const k = el('span', 'o-num');
        k.textContent = num;
        orb.append(k);
      }
      const text = el('span', 'o-row-text');
      const label = el('b');
      label.textContent = a.label;
      text.append(label);
      const meta = el('span', 'o-row-meta');
      if (a.type === 'hotkey') {
        if (a.hint) {
          const small = el('small');
          small.textContent = a.hint;
          text.append(small);
        }
        meta.append(core.keycaps(a.keycaps, 'o-keys'));
      } else if (a.type === 'menu') {
        const small = el('small');
        small.textContent = a.hint || (a.items || []).length + ' 項';
        text.append(small);
        const chev = el('span', 'o-chev');
        chev.innerHTML = ICON('chevron');
        meta.append(chev);
        b.classList.toggle('is-expanded', open.expanded === a.id);
        b.setAttribute('aria-expanded', open.expanded === a.id ? 'true' : 'false');
      } else {
        text.append(core.detailNode(a, 'o-row-detail'));
        if (a.browser && a.browser.private) {
          const tag = el('span', 'o-tag');
          tag.textContent = '無痕';
          meta.append(tag);
        } else if (a.browser && a.browser.profile) {
          const tag = el('span', 'o-tag');
          tag.textContent = a.browser.profile;
          meta.append(tag);
        }
      }
      if (a.attention) b.classList.add('is-attention'); // 擴充組：要用的程式沒在跑，「開它」那一項亮一點（packs.decorate）
      b.title = a.label + (a.detail ? '\n' + a.detail : '') + '\n右鍵或旁邊的筆：編輯';
      b.append(orb, text, meta);
      const row = { a, el: b, depth, parent: parentId || null };
      const index = rows.length;
      rows.push(row);
      b.addEventListener('click', () => { zone = 'stack'; setSel(index, false); activateRow(row, 'mouse'); });
      onHover(b, () => { zone = 'stack'; setSel(index, false); });
      b.addEventListener('contextmenu', (e) => { e.preventDefault(); editItem(a); });
      return b;
    }

    // 筆：放在 <li> 裡、膠囊的右上角（不能放進 <button> 裡面）。網址的話直接跳到網址那一格
    function editItem(a) {
      if (!a || a.type === 'ui') return;
      close();
      core.openSettings({ edit: a.id, focus: { url: 'url', command: 'program', open: 'path', hotkey: 'keys' }[a.type] || null });
    }
    function penFor(li, a) {
      const pen = el('button', 'o-pen');
      pen.type = 'button';
      pen.tabIndex = -1;
      pen.innerHTML = ICON('pencil');
      pen.setAttribute('aria-label', '編輯「' + a.label + '」');
      pen.title = '編輯';
      pen.addEventListener('click', (e) => { e.stopPropagation(); editItem(a); });
      li.append(pen);
    }

    // ---- 沒做成、沒送出的那一列（S-A，v040-experience.md 3.6）：啟動器不收（server：只有成功才照 after_run 收）、
    // 那一列變色（data-state="error"｜"skipped"）、下面一行寫原因與下一步（改這個工具／再試一次），手還在選球。
    // 這一疊重畫（叫出來、換頁）時 FAIL_KEEP 毫秒內照樣畫回去；同一項再執行一次就拿掉
    const FAIL_KEEP = 15000;
    const fails = new Map(); // id → {state, message, until}
    function failFor(li, a) {
      li.querySelectorAll(':scope > .o-why').forEach((n) => n.remove());
      const b = li.querySelector(':scope > .o-row');
      const f = fails.get(a.id);
      if (!f || performance.now() > f.until) {
        fails.delete(a.id);
        if (b && b.dataset.state) delete b.dataset.state;
        return;
      }
      if (b) b.dataset.state = f.state;
      const box = el('div', 'o-why');
      box.dataset.state = f.state;
      box.setAttribute('role', 'status');
      const msg = el('span', 'o-why-text');
      msg.textContent = (f.state === 'skipped' ? '沒送出：' : '沒做成：') + (f.message || '');
      box.append(msg);
      const btn = (label, fn) => {
        const x = el('button', 'o-why-btn');
        x.type = 'button';
        x.textContent = label;
        x.addEventListener('click', (e) => { e.stopPropagation(); fn(); });
        box.append(x);
      };
      if (a.type !== 'ui') btn('改這個工具', () => editItem(a));
      btn('再試一次', () => core.run(a.id));
      const sub = li.querySelector(':scope > .o-sub');
      li.insertBefore(box, sub || null);
    }
    function markResult(id, ok, res) {
      if (ok) fails.delete(id);
      else fails.set(id, { state: res && res.skipped ? 'skipped' : 'error', message: (res && res.message) || '', until: performance.now() + FAIL_KEEP });
      const a = S.config.actions[id];
      const r = rowOf(id);
      if (a && r && r.parentElement) failFor(r.parentElement, a);
      const slot = slotOf(id);
      if (slot) {
        if (ok) delete slot.dataset.state;
        else slot.dataset.state = res && res.skipped ? 'skipped' : 'error';
      }
    }

    function activateRow(row, how) {
      if (!row) return;
      if (row.action) { row.action(); return; }
      const a = row.a;
      if (a.type === 'menu') {
        if (row.depth === 0) {
          const opening = open.expanded !== a.id;
          open.expanded = opening ? a.id : null;
          const idx = rows.indexOf(row);
          renderStack(false);
          setSel(opening && how !== 'mouse' ? idx + 1 : idx, how !== 'mouse');
          animateSub();
          place();
        } else {
          // 第三層：整疊換成那個選單（上面有「‹ 返回」）；記住現在在哪，退回來時還原
          (open.trail = open.trail || []).push({ expanded: open.expanded, sel: rows.indexOf(row) });
          open.page.push(a.id);
          open.expanded = null;
          sel = 0;
          renderStack(true);
          place();
          setSel(0);
        }
        return;
      }
      if (open && open.kind === 'menu' && open.page) rememberOrb(open.page[0]);
      core.run(a.id);
    }

    function animateSub() {
      $('#o-rows').querySelectorAll('.o-sub .o-row').forEach((r) => r.classList.add('enter'));
    }

    // 到頭或尾還繼續往那邊：停在那裡（不繞回去），焦點那一格往那個方向輕輕彈一下（nav.js 的 GTIndicator.bump、nav.css 的 .nav-end）
    function bump(node, dir) { if (window.GTIndicator) window.GTIndicator.bump(node, dir); }

    function setSel(i, domFocus) {
      if (!rows.length) { sel = 0; return; }
      if (domFocus !== false && zone === 'stack' && rows[sel] && (i < 0 || i > rows.length - 1)) bump(rows[sel].el, i < 0 ? -1 : 1);
      sel = Math.max(0, Math.min(i, rows.length - 1));
      rows.forEach((r, k) => r.el.classList.toggle('is-sel', k === sel && zone === 'stack'));
      orbs.forEach((o) => o.slot.classList.remove('is-focus'));
      if (hideOrb) hideOrb.slot.classList.remove('is-focus');
      $('#o-status').classList.remove('is-focus');
      if (zone === 'rail') setOrbFocus(focusOrb, false);
      if (domFocus !== false && zone === 'stack') {
        rows[sel].el.focus({ preventScroll: true });
        reveal($('#o-rows'), rows[sel].el);
      }
    }

    function back() {
      const row = rows[sel];
      if (row && row.depth === 1 && open.expanded) {
        const parent = rows.findIndex((r) => r.a && r.a.id === open.expanded && r.depth === 0);
        open.expanded = null;
        renderStack(false);
        setSel(parent);
        place();
      } else if (open && open.expanded) {
        open.expanded = null;
        renderStack(false);
        setSel(sel);
        place();
      } else if (open && open.page && open.page.length > 1) {
        popPage();
      } else {
        close();
        setOrbFocus(focusOrb);
      }
    }

    function popPage() {
      open.page.pop();
      const was = (open.trail || []).pop() || { expanded: null, sel: 0 };
      open.expanded = was.expanded;
      sel = was.sel;
      renderStack(true);
      place();
      setSel(was.sel);
    }

    // 那一疊放在被點的球的左邊、垂直置中在那顆球上（碰到上下緣就夾住），再拉一條線連過去
    function place(first) {
      if (!open) return;
      const st = $('#o-stack');
      const anchor = open.kind === 'status' ? $('#o-status-orb') : orbs[open.orb] && orbs[open.orb].btn;
      if (!anchor) return;
      const vh = window.innerHeight;
      const mTop = 48; // 左上角的 GestureToy 那一列
      const mBottom = 12;
      const ar = anchor.getBoundingClientRect();
      const cy = ar.top + ar.height / 2;
      const h = Math.min(st.scrollHeight, vh - mTop - mBottom);
      const top = Math.max(mTop, Math.min(cy - h / 2, vh - h - mBottom));
      if (first) st.classList.add('no-move');
      st.style.setProperty('--y', Math.round(top) + 'px');
      if (first) { void st.offsetWidth; st.classList.remove('no-move'); }
      const sr = st.getBoundingClientRect();
      const link = $('#o-link');
      const x0 = sr.right;
      const x1 = ar.left + ar.width * 0.12;
      link.style.setProperty('--x', Math.round(x0) + 'px');
      link.style.setProperty('--w', Math.max(0, Math.round(x1 - x0)) + 'px');
      link.style.setProperty('--ly', Math.round(cy) + 'px');
      link.style.setProperty('--c', getComputedStyle(open.kind === 'status' ? $('#o-status') : orbs[open.orb].slot).getPropertyValue('--c'));
      if (first) { link.classList.remove('draw'); void link.offsetWidth; link.classList.add('draw'); }
      edges($('#o-rows'));
    }

    // ---------------------------------------------------------------- 狀態球的那一疊
    // 進度圈（準備時跑滿、準備好時倒數）：track ＋ arc 兩個圓，周長 2π·46
    const RING_C = 2 * Math.PI * 46;
    function ringSvg(cls) {
      const NS = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('viewBox', '0 0 100 100');
      svg.setAttribute('class', 'o-ring ' + cls);
      svg.setAttribute('aria-hidden', 'true');
      ['o-track', 'o-arc'].forEach((c) => {
        const ci = document.createElementNS(NS, 'circle');
        ci.setAttribute('class', c);
        ci.setAttribute('cx', '50');
        ci.setAttribute('cy', '50');
        ci.setAttribute('r', '46');
        svg.append(ci);
      });
      return svg;
    }

    function renderStatusPage(head, list) {
      const st = core.status();
      $('#o-stack').style.setProperty('--c', 'var(--state)');
      const cam = el('div', 'o-cam');
      cam.id = 'o-cam';
      cam.dataset.state = visState(st);
      cam.classList.toggle('has-hand', st.hand);
      const lens = el('div', 'o-cam-lens');
      const ring = ringSvg('o-cam-ring');
      const cv = el('canvas', 'o-cam-canvas');
      cv.id = 'o-cam-canvas';
      const glyph = el('span', 'o-cam-glyph');
      glyph.innerHTML = ICON(st.on ? 'hand' : 'camera');
      lens.append(ring, cv, glyph);
      const words = el('div', 'o-cam-words');
      const b = el('b');
      b.id = 'o-cam-label';
      b.textContent = statusText(st).label;
      const sm = el('small');
      sm.id = 'o-cam-sub';
      sm.textContent = statusText(st).sub;
      const priv = el('span', 'o-privacy');
      priv.id = 'o-cam-privacy';
      priv.textContent = '● 鏡頭開啟中 · 影像不存檔、不上傳';
      priv.hidden = !st.privacy;
      words.append(b, sm, priv);
      cam.append(lens, words);
      head.append(cam, coverageBox());
      Promise.resolve().then(updateCoverage);  // 這一疊接上畫面之後馬上填字（不等下一格：一秒只畫 20 格、沒事時更慢）

      let i = 0;
      const add = (icon, label, sub, meta, action, color) => {
        const r = rowShell(i++, 0, color);
        const orb = el('span', 'o-row-orb');
        orb.innerHTML = ICON(icon, 'ico o-row-icon');
        const text = el('span', 'o-row-text');
        const bb = el('b');
        bb.textContent = label;
        const s2 = el('small');
        s2.textContent = sub;
        text.append(bb, s2);
        const mm = el('span', 'o-row-meta');
        if (meta) mm.append(meta);
        r.append(orb, text, mm);
        const li = el('li', 'o-li');
        li.append(r);
        list.append(li);
        const row = { el: r, depth: 0, action };
        const index = rows.length;
        rows.push(row);
        r.addEventListener('click', () => { zone = 'stack'; setSel(index, false); action(); });
        onHover(r, () => { zone = 'stack'; setSel(index, false); });
        return r;
      };

      const sw = el('span', 'o-switch');
      sw.id = 'o-cam-switch';
      sw.setAttribute('aria-hidden', 'true');
      sw.dataset.on = st.on ? 'true' : 'false';
      sw.dataset.err = String(S.camera.state === 'error');
      sw.dataset.wait = String(IND_().camWaiting(S.camera));
      sw.append(el('span', 'o-switch-knob'));
      const inst = (S.state || {}).camera_install || {};
      // 鏡頭出錯停下來（重試用完了）：這一列就是「重試」（開關本來就是：error 算關著，按下去＝再開一次）；
      // 在等安靜的重試（P13）：按下去＝現在就試（runtime 的 retry_now）
      const camSub = st.supported ? (st.on ? '開著 · 按 C 或這裡關掉' : S.camera.state === 'error' ? '出錯了 · 按 C 或這裡重試'
        : IND_().camWaiting(S.camera) ? '等一下會自己再試 · 按 C 或這裡現在就試' : '關著 · 按 C 或這裡打開')
        : inst.running ? '正在安裝鏡頭套件…' : inst.available ? '還沒安裝 · 按這裡一鍵安裝（約 ' + inst.estimate_mb + ' MB）' : '不能用 · 按這裡看原因';
      const camRow = add('camera', '鏡頭', camSub, sw, () => core.toggleCamera(), '#22d3ee');
      camRow.dataset.navGuard = 'camera'; // 用手捏「進入」關不了鏡頭（關了就沒有手勢能把它開回來）
      camRow.setAttribute('role', 'switch');
      camRow.setAttribute('aria-checked', st.on ? 'true' : 'false');
      if (!st.supported && !inst.available) camRow.classList.add('is-disabled');

      // 有綁的手勢（不分手的那一個；最多 5 個，鎖另外一列）：「試試」＝不開鏡頭走一次同樣的綁定
      const g = S.config.gestures;
      const seen = new Set();
      (S.config.bindings || []).filter((bd) => !/^(left|right)\./.test(bd.gesture) && bd.action !== 'ui.lock')
        .slice(0, 5).forEach((bd) => {
          if (seen.has(bd.gesture)) return;
          seen.add(bd.gesture);
          const meta = core.gestureMeta(bd.gesture);
          const t = el('span', 'o-try');
          t.textContent = '試試';
          const m = ((S.state || {}).gesture_meta || {})[meta.id] || {};
          const sub = m.clutch ? '張開手掌停 ' + g.arm_hold + ' 秒，' + g.arm_window + ' 秒內' + meta.text
            : (meta.glyph ? meta.glyph + ' ' : '') + '比出來停住就觸發';
          add(meta.icon, meta.text + ' → ' + bd.label, sub, t, () => core.simulate(bd.gesture), '#f472b6');
        });
      // 暫停全部手勢（0.3.0 的名字改掉了）：狀態球點一下也是它；暫停時狀態球、那條光都是琥珀色＋⏸
      lockShown = S.locked;
      const lk = el('span', 'o-switch');
      lk.setAttribute('aria-hidden', 'true');
      lk.dataset.on = S.locked ? 'true' : 'false';
      lk.append(el('span', 'o-switch-knob'));
      // 只看一隻手（[camera] num_hands = 1）時沒有「雙手張開停住」：說狀態球、快捷鍵（nav.js 的 pauseHow）
      const lockRow = add('pause', '暫停手勢', S.locked ? '暫停中：手勢不做任何事 · ' + IND_().pauseHow(S.config, true)
        : IND_().pauseHow(S.config, false), lk, () => core.run('ui.lock'), '#fbbf24');
      lockRow.setAttribute('role', 'switch');
      lockRow.setAttribute('aria-checked', S.locked ? 'true' : 'false');
      // 用手操作工具列（nav.js）：在這裡說一次怎麼用；空中滑鼠（實驗室）打開了才出現，開關就在這裡
      if ((S.config.navigation || {}).enabled !== false) {
        add('pinch', '用手操作工具列', '捏住上下選・快速捏一下進入・左右換頁', null, () => { close(); core.openSettings({ view: 'navigation' }); }, '#22d3ee');
      }
      airShown = !!(S.air && S.air.active);
      if ((S.config.air_mouse || {}).enabled) {
        const am = el('span', 'o-switch');
        am.setAttribute('aria-hidden', 'true');
        am.dataset.on = airShown ? 'true' : 'false';
        am.append(el('span', 'o-switch-knob'));
        const keys = ((S.config.air_mouse || {}).hotkey || []).join('+');
        airWord = airSub(keys);
        const airRow = add('cursor', '空中滑鼠（實驗室）', airWord,
          am, () => core.api('/api/lab/air-mouse', { on: !(S.air && S.air.active) }).catch((e) => core.toast('err', e.message)), '#fbbf24');
        airRow.setAttribute('role', 'switch');
        airRow.setAttribute('aria-checked', airShown ? 'true' : 'false');
      }
      add('target', '練習場', '看得到偵測到什麼、一步一步練，不會真的執行', null, () => { close(); core.openPanel('practice'); }, '#a3e635');
      add('box', '手勢盒', '用食指指、快速捏一下就執行（' + (((S.config.gesture_box || {}).menu && S.config.actions[S.config.gesture_box.menu]) ? S.config.actions[S.config.gesture_box.menu].label : '—') + '）',
        null, () => { close(); core.openPanel('box'); }, '#e879f9');
      if (S.lastOutput) {
        add('terminal', '上一次的指令輸出', S.lastOutput.title, null, () => core.reopenDrawer(), '#a3e635');
      }
      add('gear', '設定', '球、選項、圖示、手勢綁定、匯入匯出', core.keycaps([','], 'o-keys'), () => { close(); core.openSettings(); }, '#8b5cf6');
      add('arrow-down', '收起', '收到背景；' + (S.config.summon_hotkey || []).join('+') + ' 或上滑叫回來',
        core.keycaps(['Esc'], 'o-keys'), () => core.hide(), '#94a3b8');

      const feedHead = el('li', 'o-section');
      feedHead.textContent = '最近';
      list.append(feedHead);
      const feed = el('li', 'o-li');
      const ol = el('ol', 'o-feed o-feed-panel');
      ol.id = 'o-panel-feed';
      feed.append(ol);
      list.append(feed);
      renderFeedInto(ol, 5);
    }

    // 鏡頭的整個畫面（小地圖）：每隻手一個點（左／右）。上面那顆圓是放大、跟著手走的畫面，偵測本身是整個畫面、兩隻手：
    // 這裡讓人一眼看到。只有座標（手掌中心），沒有影像。
    function coverageBox() {
      const box = el('div', 'o-cover');
      const map = el('div', 'o-cover-map');
      map.id = 'o-cover-map';
      map.setAttribute('aria-hidden', 'true');
      ['left', 'right'].forEach((h) => {
        const dot = el('span', 'o-cover-dot');
        dot.dataset.hand = h;
        dot.textContent = h === 'left' ? '左' : '右';
        dot.hidden = true;
        map.append(dot);
      });
      const text = el('div', 'o-cover-text');
      const b = el('b');
      b.id = 'o-cover-count';
      const sm = el('small');
      sm.id = 'o-cover-note';
      text.append(b, sm);
      box.append(map, text);
      return box;
    }
    function updateCoverage() {
      const map = $('#o-cover-map');
      if (!map) return;
      const on = core.camOn();
      const hands = on ? (S.hands || []).filter((h) => h.points && h.points.length === 21) : [];
      const ar = String(S.aspect || 4 / 3);
      if (map.dataset.ar !== ar) { map.dataset.ar = ar; map.style.aspectRatio = ar; }
      ['left', 'right'].forEach((h) => {
        const dot = map.querySelector('.o-cover-dot[data-hand="' + h + '"]');
        const hd = hands.find((x) => x.hand === h);
        if (dot.hidden !== !hd) dot.hidden = !hd;
        if (!hd) return;
        const c = [0, 5, 9, 13, 17].reduce((a, i) => [a[0] + hd.points[i][0] / 5, a[1] + hd.points[i][1] / 5], [0, 0]);
        const left = Math.round(Math.min(1, Math.max(0, c[0])) * 100) + '%';
        const top = Math.round(Math.min(1, Math.max(0, c[1])) * 100) + '%';
        if (dot.style.left !== left) dot.style.left = left;
        if (dot.style.top !== top) dot.style.top = top;
      });
      const preview = ((S.config || {}).camera || {}).preview !== false;
      let count = '鏡頭關著';
      if (on) count = hands.length === 2 ? '看到 2 隻手' : hands.length === 1 ? '看到' + core.HAND_NAME[hands[0].hand] : preview ? '沒看到手' : '偵測中';
      // [camera] num_hands = 1（P13，比較省）：只看一隻手——不要說「兩隻手」
      const handsSeen = oneHand() ? '一隻手（設定只看一隻）' : '兩隻手';
      // 鏡頭真的給的大小、寬高比、fps（camera.status_text：「整個畫面 1280×720（16:9，寬視野） · 30 fps · 提醒」）
      const parts = String(S.camera.message || '').split(' · ');
      const head = /(\d+×\d+)(?:（([^）]*)）)?/.exec(parts[0] || '');
      const fps = parts.slice(1).find((x) => / fps$/.test(x));
      const warn = parts.slice(1).filter((x) => !/ fps$/.test(x)).join('；');
      const size = head ? '（' + [head[1], head[2], fps].filter(Boolean).join('，') + '）' : '';
      const note = !preview && on ? '預覽關著：看不到位置（偵測照常是整個畫面）'
        : '偵測整個畫面、' + handsSeen + size + (warn ? '。' + warn : '；上面的圓只是放大跟著手');
      setText($('#o-cover-count'), count);
      setText($('#o-cover-note'), note);
      setData(map.parentNode, 'n', String(hands.length));
    }

    function openStatus(how) {
      if (open && open.kind === 'status' && how === 'mouse') { close(); return; }
      focusOrb = -1;
      zone = 'rail';
      openStack({ kind: 'status', orb: -1, page: null, expanded: null });
      if (how === 'key') { zone = 'stack'; setSel(0); }
    }

    function renderFeedInto(ol, n) {
      if (core.parts.claim('feedList', ol, n)) return; // v0.4.0（P11，log.js）：「最近」由紀錄那一包畫（刪一筆、清除、不顯示）
      ol.textContent = '';
      if (!S.feed.length) {
        const li = el('li', 'o-feed-empty');
        li.textContent = '還沒有動作。點一顆球、按數字鍵，或比個手勢。';
        ol.append(li);
        return;
      }
      S.feed.slice(0, n).forEach((f) => ol.append(core.feedItem(f, 'o-feed')));
    }

    // ---------------------------------------------------------------- 升起來／沉下去
    function cancelAnims() {
      anims.forEach((a) => { try { a.cancel(); } catch (e) { /* 已經結束 */ } });
      anims = [];
    }

    function riseTargets() {
      return [$('#o-status'), statusMore, ...orbs.map((o) => o.slot), hideOrb && hideOrb.slot, $('#o-foot')].filter(Boolean);
    }

    function rise() {
      cancelAnims();
      rootEl().classList.remove('is-sunk');
      if (reduce() || !Element.prototype.animate) return;
      const vh = window.innerHeight;
      // 一開始就看得到（不從全透明、不從畫面最底下飛上來）：距離短、起點半透明，一出現就能點、能用鍵盤
      riseTargets().forEach((t, i) => {
        const r = t.getBoundingClientRect();
        const dy = Math.min(RISE_DY, vh - r.top + 40);
        anims.push(t.animate([
          { transform: 'translateY(' + dy + 'px) scale(.82)', opacity: 0.55 },
          { transform: 'translateY(0) scale(1)', opacity: 1 },
        ], { duration: RISE.ms, delay: Math.min(RISE_STAGGER_MAX, i * RISE_STAGGER), easing: RISE.easing, fill: 'backwards' }));
      });
      anims.push($('#o-spine').animate([
        { transform: 'scaleY(0)', opacity: 0 }, { transform: 'scaleY(1)', opacity: 1 },
      ], { duration: RISE.ms, easing: SOFT.easing, fill: 'backwards' }));
      anims.push($('#o-hero').animate([
        { transform: 'translateY(14px)', opacity: 0 }, { transform: 'none', opacity: 1 },
      ], { duration: SOFT.ms, delay: 60, easing: SOFT.easing, fill: 'backwards' }));
      // 升起來的途中就打開了一疊（啟動時的狀態那一疊、剛叫出來就用手捏著選）：那時球還在半路上，
      // 那一疊是對著半路的球擺的。球都到位了再擺一次（被 sink／cancel 打斷的就算了）
      Promise.all(anims.map((a) => a.finished)).then(() => place(), () => {});
    }

    function sink() {
      cancelAnims();
      if (reduce() || !Element.prototype.animate) { rootEl().classList.add('is-sunk'); return; }
      const vh = window.innerHeight;
      const ts = riseTargets().reverse();
      ts.forEach((t, i) => {
        const r = t.getBoundingClientRect();
        const dy = Math.min(420, vh - r.top + 40);
        anims.push(t.animate([
          { transform: 'none', opacity: 1 },
          { transform: 'translateY(' + dy + 'px) scale(.7)', opacity: 0 },
        ], { duration: 260, delay: i * 22, easing: 'cubic-bezier(.55, 0, .8, .15)', fill: 'forwards' }));
      });
      anims.push($('#o-spine').animate([{ transform: 'scaleY(1)', opacity: 1 }, { transform: 'scaleY(0)', opacity: 0 }],
        { duration: 320, delay: 90, easing: 'cubic-bezier(.55, 0, .8, .15)', fill: 'forwards' }));
      anims.push($('#o-hero').animate([{ opacity: 1 }, { opacity: 0, transform: 'translateY(16px)' }],
        { duration: 220, easing: 'ease-in', fill: 'forwards' }));
    }

    // ---------------------------------------------------------------- 滑鼠靠近就放大（Dock）
    function onRailMove(e) {
      if (reduce()) return;
      const y = e.clientY;
      orbs.forEach((o) => {
        const r = o.slot.getBoundingClientRect();
        const d = y - (r.top + r.height / 2);
        o.slot.style.setProperty('--mag', (1 + MAG * Math.exp(-(d * d) / (2 * MAG_SIGMA * MAG_SIGMA))).toFixed(3));
      });
    }
    function onRailLeave() { orbs.forEach((o) => o.slot.style.setProperty('--mag', '1')); }

    // ---------------------------------------------------------------- 找選單在哪顆球底下（手勢叫出某個選單）
    // 球本身 → 打開；球的選項 → 打開並展開它；再下一層 → 換頁到它的上一層並展開它
    function pathTo(menuId) {
      for (let i = 0; i < orbs.length; i++) {
        const a = orbs[i].a;
        if (a.id === menuId) return { orb: i, page: [a.id], expanded: null };
        if (a.type !== 'menu') continue;
        for (const id of a.items || []) {
          if (id === menuId) return { orb: i, page: [a.id], expanded: id };
          const b = S.config.actions[id];
          if (b && b.type === 'menu' && (b.items || []).includes(menuId)) {
            return { orb: i, page: [a.id, b.id], expanded: menuId };
          }
        }
      }
      return null;
    }

    function openMenuById(menuId) {
      const p = pathTo(menuId);
      if (!p) return;
      focusOrb = p.orb;
      openStack({ kind: 'menu', orb: p.orb, page: p.page, expanded: p.expanded });
      zone = 'stack';
      const idx = p.expanded ? rows.findIndex((r) => r.a && r.a.id === p.expanded) + 1 : 0;
      setSel(Math.max(0, idx));
    }

    // ---------------------------------------------------------------- 事件
    function onPointer(e) { if (e.movementX || e.movementY || e.type === 'pointerdown') setKbd(false); }
    function onResize() { fitRail(); place(); showTip(null); }
    function onVeil() { close(); }

    // 狀態球：點一下＝暫停／繼續（settings-redesign.md §7 第 1 條）；長按、右鍵、左邊的小箭頭＝打開那一疊。
    // 鏡頭關著（沒有手勢可以停）而且沒有暫停：點一下照舊是打開那一疊（開鏡頭的開關在裡面）
    let statusMore = null;
    function onStatusClick() {
      if (held) { held = false; return; }
      if (canPause()) { togglePause(); return; }
      openStatus('mouse');
    }
    function togglePause() {
      setOrbFocus(-1, false);
      core.run('ui.lock'); // server 送 lock 事件：狀態球、那條光、紀錄一起變（叫出本身也一樣：只有人按才會執行）
    }
    function onStatusDown(e) {
      if (e.button !== 0) return;
      held = false;
      clearTimeout(holdTimer);
      holdTimer = setTimeout(() => { held = true; openStatus('hold'); }, HOLD_MS);
    }
    function onStatusUp() { clearTimeout(holdTimer); }
    function onStatusMenu(e) { e.preventDefault(); clearTimeout(holdTimer); openStatus('hold'); }
    function onStatusMore() { setOrbFocus(-1, false); openStatus('mouse'); }
    function makeStatusMore() {
      const b = el('button', 'o-status-more');
      b.type = 'button';
      b.id = 'o-status-more';
      b.innerHTML = ICON('chevron');
      b.setAttribute('aria-label', '鏡頭與手勢（打開）');
      b.title = '鏡頭、手勢、最近（右鍵或長按狀態球也可以）';
      b.addEventListener('click', onStatusMore);
      return b;
    }
    // 狀態球的小字、圖示、說明：一個指示（暫停中／選／滑鼠／捲）優先，沒有的話是鏡頭的狀態
    function paintStatus() {
      const st = lastSt;
      if (!st) return;
      const s = $('#o-status');
      const vs = visState(st);
      const word = ind.state !== 'off' ? ind.word : RAIL_LABEL[vs] || vs;
      setText($('#o-status-label'), word);
      const how = canPause() ? (S.locked ? '點一下繼續' : '點一下暫停') : '點一下打開';
      setAttr(s, 'aria-label', '鏡頭與手勢：' + (ind.state !== 'off' ? ind.word : st.label) + '（' + how + '；右鍵打開）');
      setAttr(s, 'title', how + '手勢 · 右鍵、長按或左邊的箭頭：鏡頭與手勢');
      if (!s.classList.contains('flash')) {
        setGlyph(ind.state === 'paused' ? 'pause' : ind.state === 'engaged' ? MODE_GLYPH[ind.mode] || 'hand'
          : st.vs === 'locked' ? 'pause' : st.on ? 'hand' : 'camera');
      }
      const hero = $('#o-hero-cam');
      setData(hero, 'presence', ind.state);
      const t = statusText(st);
      setText($('#o-hero-cam-label'), t.label);
      setText($('#o-hero-cam-sub'), t.sub);
      const lbl = $('#o-cam-label');
      if (lbl && open && open.kind === 'status') { setText(lbl, t.label); setText($('#o-cam-sub'), t.sub); }
    }
    // 時鐘下面那一列、狀態那一疊的標題：一個指示（暫停中／接手中）＞等鏡頭＞鏡頭的狀態
    function statusText(st) {
      if (ind.system) return { label: '暫停中', sub: ind.say + ' · 好了就自己繼續' }; // 鎖定、UAC、全螢幕遊戲（P3）
      if (ind.state === 'paused') {
        return { label: '暫停中', sub: ind.locked ? '手勢不做任何事 · ' + IND_().pauseHow(S.config, true) : '手回到鏡頭前就繼續' };
      }
      if (ind.state === 'engaged') return { label: '接手中：' + ind.word, sub: ind.edge ? '快出畫面了：往中間一點' : st.sub };
      if (visState(st) === 'waiting') return { label: '等鏡頭', sub: S.camera.message + ' · 會自己再試，按 C 現在就試' };
      return { label: st.label, sub: st.sub };
    }
    function onOut() { core.reopenDrawer(); }
    function onGear() { close(); core.openSettings(); }

    function slotOf(id) { const o = orbs.find((x) => x.a.id === id); return o && o.slot; }
    function rowOf(id) { const r = rows.find((x) => x.a && x.a.id === id); return r && r.el; }

    // 「再按一次確認（3 秒）」（計畫 1.9；server 的 hooks.AskAgain）：寫在那一列的說明的位置，每秒少一，時間到或做了就拿掉。
    // 不用提示：這個版面的提示在最下面，會蓋住最下面那一列——偏偏要再按的就是它
    const asks = new Map(); // 那一列 → {tag, timer}
    function askAgain(node, secs) {
      clearAsk(node);
      const tag = el('small', 'o-row-ask');
      tag.setAttribute('role', 'status');
      let left = Math.max(1, Math.round(secs));
      const paint = () => { tag.textContent = '再按一次確認（' + left + ' 秒）'; };
      paint();
      (node.querySelector('.o-row-text') || node).append(tag);
      node.classList.add('is-asking');
      const timer = setInterval(() => { left -= 1; if (left <= 0) clearAsk(node); else paint(); }, 1000);
      asks.set(node, { tag, timer });
    }
    function clearAsk(node) {
      const a = node && asks.get(node);
      if (!a) return;
      clearInterval(a.timer);
      a.tag.remove();
      node.classList.remove('is-asking');
      asks.delete(node);
    }

    function pulse(node, ok) {
      if (!node) return;
      node.classList.remove('is-running', 'ok', 'bad', 'pulse');
      void node.offsetWidth;
      node.classList.add('pulse', ok ? 'ok' : 'bad');
      setTimeout(() => node.classList.remove('pulse'), 900);
    }

    return {
      mount() {
        window.addEventListener('resize', onResize);
        $('#o-veil').addEventListener('click', onVeil);
        $('#o-status').addEventListener('click', onStatusClick);
        $('#o-status').addEventListener('pointerdown', onStatusDown);
        ['pointerup', 'pointerleave', 'pointercancel'].forEach((t) => $('#o-status').addEventListener(t, onStatusUp));
        $('#o-status').addEventListener('contextmenu', onStatusMenu);
        if (!statusMore) statusMore = makeStatusMore();
        $('#o-rail').insertBefore(statusMore, $('#o-orbs'));
        onHover($('#o-status'), () => setOrbFocus(-1, false));
        $('#o-out').addEventListener('click', onOut);
        $('#o-gear').addEventListener('click', onGear);
        $('#o-rail').addEventListener('mousemove', onRailMove);
        $('#o-rail').addEventListener('mouseleave', onRailLeave);
        if (window.ResizeObserver) { resizer = new ResizeObserver(() => { fitRail(); place(); edges($('#o-orbs')); }); resizer.observe($('#o-orbs')); }
        $('#o-orbs').addEventListener('scroll', onListScroll, { passive: true });
        $('#o-rows').addEventListener('scroll', onListScroll, { passive: true });
        rootEl().addEventListener('pointerdown', onPointer);
        rootEl().addEventListener('pointermove', onPointer);
      },
      unmount() {
        window.removeEventListener('resize', onResize);
        $('#o-veil').removeEventListener('click', onVeil);
        $('#o-status').removeEventListener('click', onStatusClick);
        $('#o-status').removeEventListener('pointerdown', onStatusDown);
        ['pointerup', 'pointerleave', 'pointercancel'].forEach((t) => $('#o-status').removeEventListener(t, onStatusUp));
        $('#o-status').removeEventListener('contextmenu', onStatusMenu);
        if (statusMore) statusMore.remove();
        $('#o-out').removeEventListener('click', onOut);
        $('#o-gear').removeEventListener('click', onGear);
        $('#o-rail').removeEventListener('mousemove', onRailMove);
        $('#o-rail').removeEventListener('mouseleave', onRailLeave);
        rootEl().removeEventListener('pointerdown', onPointer);
        rootEl().removeEventListener('pointermove', onPointer);
        $('#o-orbs').removeEventListener('scroll', onListScroll);
        $('#o-rows').removeEventListener('scroll', onListScroll);
        if (resizer) resizer.disconnect();
        cancelAnims();
      },

      render() {
        const next = JSON.stringify([S.config.launcher, S.config.actions, S.config.bindings, S.config.gestures]);
        if (next === sig) return;
        sig = next;
        buildRail();
        if (open && open.kind === 'menu') {
          const still = open.page.every((id) => S.config.actions[id] && S.config.actions[id].type === 'menu')
            && orbs[open.orb] && orbs[open.orb].a.id === open.page[0];
          if (still) { if (open.expanded && !S.config.actions[open.expanded]) open.expanded = null; openStack(open); } else close();
        } else if (open) {
          openStack(open);
        }
        setOrbFocus(focusOrb, false);
      },

      show(opts) {
        if (opts.menu && S.config.actions[opts.menu]) openMenuById(opts.menu);
        else if (opts.status && !open) openStatus('boot'); // 啟動時：鏡頭狀態、手勢清單、「鏡頭開啟中」一眼看得到
        if (opts.animate) rise(); else { cancelAnims(); rootEl().classList.remove('is-sunk'); }
        // 焦點在叫出來的這一格就放好（輸入馬上有效，不等動畫）；原生視窗拿到焦點比較晚：下一格、80 ms 後再確認一次
        const focusNow = () => {
          const t = zone === 'stack' && rows[sel] ? rows[sel].el : railBtn(focusOrb);
          if (t && document.activeElement !== t) t.focus({ preventScroll: true });
        };
        if (zone === 'stack' && rows[sel]) focusNow(); else setOrbFocus(focusOrb);
        requestAnimationFrame(focusNow);
        setTimeout(focusNow, 80);
      },
      hide() {
        close();
        showTip(null);
        sink();
      },
      nudge() {
        if (reduce()) return;
        orbs.forEach((o, i) => setTimeout(() => pulse(o.slot, true), i * 45));
      },

      // ---------------------------------------------------------------- v0.4.0（P4）
      // 一個指示（nav.js 的 part 'indicator' 叫）：狀態球的 data-presence＝那條光、橫幅的，同一個值
      indicator(next) {
        ind = next || ind;
        const s = $('#o-status');
        setData(s, 'presence', ind.state);
        setData(s, 'mode', ind.mode);
        setData(s, 'edge', ind.edge);
        setData(s, 'locked', ind.locked ? 'true' : 'false');
        paintStatus();
      },

      // 叫出來的那一下（[launcher] open_at）：焦點先放在哪一顆、說為什麼。叫出本身絕不執行任何東西；數字鍵照樣是第 N 顆。
      // 用手叫出（source＝gesture｜simulate）：smart 遇到正在播＝媒體那一疊直接打開（焦點還在球上：捏住上下＝換一顆、往左＝進去）；
      // 鍵盤（hotkey）：焦點圈、為什麼；滑鼠、系統匣、點那條光：只把焦點放過去（不打開、不跳字，免得點下去反而關掉）
      preselect(source) {
        const IND = window.GTIndicator;
        if (!IND || !orbs.length) return null;
        const hand = IND.HAND_SOURCES.includes(source);
        const loud = hand || source === 'hotkey';
        const opts = S.config.launcher_opts || {};
        const ids = orbs.map((o) => o.a.id);
        const media = orbs.filter((o) => o.slot.classList.contains('m-playing')).map((o) => o.a.id);
        const pick = IND.pickOpenAt(opts.open_at || 'smart', { ids, last: lastOrbId(), media, hand,
          playing: document.body.dataset.media === 'playing' });
        why = pick.why && loud ? { index: pick.index, text: IND.WHY_TEXT[pick.why], until: performance.now() + 2600 } : null;
        if (loud) setKbd(true);
        if (pick.index === -1) {
          openStatus('preview');
          setOrbFocus(-1);
          return pick;
        }
        if (open) close();
        zone = 'rail';
        if (pick.open) {
          openStack({ kind: 'menu', orb: pick.index, page: [ids[pick.index]], expanded: null });
          if (why) { // 那一疊的標題下面一行小字：為什麼是它
            const chip = el('div', 'o-why');
            chip.textContent = why.text;
            const sub = $('#o-stack-head .o-stack-sub');
            if (sub) sub.after(chip); else $('#o-stack-head').append(chip);
          }
        }
        setOrbFocus(pick.index);
        if (why && !open) showTip(pick.index);
        return pick;
      },

      // 沒滑成的那一行字：狀態球左邊浮 1.5 秒（收成一條時由 nav.js 寫在那條光上）
      say(text) {
        let n = $('#o-say');
        if (!n) {
          n = el('div', 'o-say');
          n.id = 'o-say';
          n.setAttribute('role', 'status');
          rootEl().append(n);
        }
        const r = $('#o-status-orb').getBoundingClientRect();
        n.textContent = text;
        n.style.setProperty('--ty', Math.round(r.top + r.height / 2) + 'px');
        n.style.setProperty('--tx', Math.round(window.innerWidth - r.left + 12) + 'px');
        n.classList.remove('is-on'); void n.offsetWidth; n.classList.add('is-on');
        clearTimeout(sayTimer);
        sayTimer = setTimeout(() => n.classList.remove('is-on'), 1500);
        const s = $('#o-status');
        s.classList.remove('is-miss'); void s.offsetWidth; s.classList.add('is-miss');
        setTimeout(() => s.classList.remove('is-miss'), 900);
      },

      // 可以操作了嗎（A15）：焦點在那一格、看得到、點那裡點得到它（6.4：動畫可以繼續播，但輸入馬上有效）。
      // settled＝還要那一顆的動畫走到只差一點點（< 12 px）：給「到位了沒」的量測
      ready(settled) {
        if (!S.visible || rootEl().classList.contains('is-sunk')) return false;
        const t = zone === 'stack' && open && rows[sel] ? rows[sel].el : railBtn(focusOrb);
        if (!t || document.activeElement !== t) return false;
        const box = zone === 'stack' ? t : focusOrb === -1 ? $('#o-status') : railSlot(focusOrb);
        const cs = getComputedStyle(box);
        if (Number(cs.opacity) < 0.5) return false;
        if (settled && cs.transform && cs.transform !== 'none' && Math.abs(new DOMMatrixReadOnly(cs.transform).m42) > 12) return false;
        const r = t.getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return !!hit && (hit === t || t.contains(hit));
      },

      // 現在捏著選的那一層（會捲的盒子）：選項那一疊、或球太多要捲的那一排
      navList() {
        if (zone === 'stack' && open) return $('#o-rows');
        return $('#o-rail').classList.contains('is-crowded') ? $('#o-orbs') : null;
      },

      onKey(e) {
        const k = e.key;
        setKbd(true);
        if (zone === 'stack' && open) {
          switch (k) {
            case 'ArrowDown': e.preventDefault(); setSel(sel + 1); return;
            case 'ArrowUp': e.preventDefault(); setSel(sel - 1); return;
            case 'Home': e.preventDefault(); setSel(0); return;
            case 'End': e.preventDefault(); setSel(rows.length - 1); return;
            case 'Enter':
            case ' ': e.preventDefault(); activateRow(rows[sel]); return;
            case 'ArrowLeft': {
              e.preventDefault();
              const r = rows[sel];
              if (r && r.a && r.a.type === 'menu' && !(r.depth === 0 && open.expanded === r.a.id)) activateRow(r);
              else if (r && r.depth === 0 && r.a && open.expanded === r.a.id) setSel(sel + 1);
              return;
            }
            case 'ArrowRight':
            case 'Escape':
            case 'Backspace': e.preventDefault(); back(); return;
            default:
              if (/^[1-9]$/.test(k)) {
                const tops = rows.filter((r) => r.depth === 0);
                const r = tops[Number(k) - 1];
                if (r) { setSel(rows.indexOf(r)); activateRow(r); }
              }
              return;
          }
        }
        switch (k) {
          case 'ArrowDown':
          case 'ArrowUp': {
            e.preventDefault();
            // 往下最後一站是「收起」（orbs.length）；到頭再往那邊＝停在那裡、彈一下
            const next = k === 'ArrowDown' ? Math.min(orbs.length, focusOrb + 1) : Math.max(-1, focusOrb - 1);
            if (next === focusOrb) { bump(focusOrb === -1 ? $('#o-status') : railSlot(focusOrb), k === 'ArrowDown' ? 1 : -1); break; }
            const was = !!open;
            setOrbFocus(next, !was);
            // 已經有一疊開著（像選單列）：移到別顆球就換成那顆的；不是選單的球（含「收起」）就把那一疊收起來
            if (was) {
              if (next === -1) openStatus('preview');
              else if (orbs[next] && orbs[next].a.type === 'menu') openStack({ kind: 'menu', orb: next, page: [orbs[next].a.id], expanded: null });
              else { close(); }
              setOrbFocus(next);
            }
            break;
          }
          case 'Home': e.preventDefault(); setOrbFocus(0); break;
          case 'End': e.preventDefault(); if (open) close(); setOrbFocus(orbs.length); break; // 最下面的「收起」：End → Enter
          case 'ArrowLeft':
          case 'Enter':
          case ' ': {
            e.preventDefault();
            if (focusOrb === -1) { openStatus('key'); break; }
            if (isHide(focusOrb)) { if (k !== 'ArrowLeft') activateOrb(focusOrb, 'key'); break; }
            const o = orbs[focusOrb];
            if (o && (k !== 'ArrowLeft' || o.a.type === 'menu')) activateOrb(focusOrb, 'key');
            break;
          }
          case 'ArrowRight':
          case 'Backspace':
            if (open) { e.preventDefault(); close(); }
            break;
          case 'Escape':
            e.preventDefault();
            if (open) close(); else core.hide();
            break;
          default:
            if (/^[1-9]$/.test(k) && orbs[Number(k) - 1]) {
              setOrbFocus(Number(k) - 1);
              activateOrb(Number(k) - 1, 'key');
            }
        }
      },

      status(st) {
        const s = $('#o-status');
        lastSt = st;
        const vs = visState(st);
        setData(s, 'state', vs);
        s.classList.toggle('has-hand', st.hand);
        s.classList.toggle('is-on', st.on);
        setData($('#o-hero-cam'), 'state', vs);
        paintStatus();
        if (open && open.kind === 'status') {
          const lbl = $('#o-cam-label');
          if (lbl) {
            setData($('#o-cam'), 'state', vs);
            $('#o-cam').classList.toggle('has-hand', st.hand);
            const t = statusText(st);
            setText(lbl, t.label);
            setText($('#o-cam-sub'), t.sub);
            const priv = $('#o-cam-privacy');
            if (priv.hidden !== !st.privacy) priv.hidden = !st.privacy;
            const sw = $('#o-cam-switch');
            if (sw.dataset.on !== String(st.on) || sw.dataset.err !== String(S.camera.state === 'error')
              || sw.dataset.wait !== String(IND_().camWaiting(S.camera))
              || lockShown !== S.locked || airShown !== !!(S.air && S.air.active)
              || ((S.config.air_mouse || {}).enabled && airWord !== airSub(((S.config.air_mouse || {}).hotkey || []).join('+')))) renderStack(false);
          }
        }
      },

      frame() {
        const st = core.status();
        const off = String(RING_C * (1 - st.progress));
        const vis = st.progress > 0.002 ? '1' : '0';
        const railArc = $('#o-status-ring .o-arc');
        if (arcShown.get(railArc) !== off + vis) { // 讀回來的字跟寫進去的不一樣（會加 px）：記住自己寫過什麼
          arcShown.set(railArc, off + vis);
          railArc.style.strokeDashoffset = off;
          railArc.style.opacity = vis;
        }
        if (stateColorOf !== st.vs) { // getComputedStyle 會逼瀏覽器馬上重算樣式：只在狀態變了才讀
          stateColorOf = st.vs;
          stateColor = getComputedStyle($('#o-status')).getPropertyValue('--state').trim() || '#22d3ee';
        }
        const color = stateColor;
        if (st.on) core.drawHand($('#o-status-canvas'), 58, color, 2.6);
        const big = open && open.kind === 'status' && $('#o-cam-canvas');
        if (big) {
          core.drawHand(big, 112, color, 2.4);
          updateCoverage();
          const arc = $('#o-stack-head .o-cam-ring .o-arc');
          if (arc && arcShown.get(arc) !== off + vis) { arcShown.set(arc, off + vis); arc.style.strokeDashoffset = off; arc.style.opacity = vis; }
        }
      },

      feed() {
        renderFeedInto($('#o-feed'), 3);
        const panel = $('#o-panel-feed');
        if (panel) renderFeedInto(panel, 5);
      },

      gesture(ev, meta) {
        const s = $('#o-status');
        setGlyph(meta.icon);
        s.classList.remove('flash'); void s.offsetWidth; s.classList.add('flash');
        setTimeout(() => s.classList.remove('flash'), 1200);
        const slot = ev.action && slotOf(ev.action);
        if (slot) pulse(slot, true);
      },

      actionStart(id) {
        const n = rowOf(id) || slotOf(id);
        if (n) n.classList.add('is-running');
      },
      // res＝server 回的結果（ok、skipped、message）：沒做成、沒送出的那一列留著原因（S-A：markResult）
      actionDone(id, ok, res) {
        if (ok) clearAsk(rowOf(id)); // 做了＝不用再問；沒做（就是在問的那一下：app.js 的 run() 拿到回應也會叫這裡）留著
        [rowOf(id), slotOf(id)].forEach((n) => { if (n) { n.classList.remove('is-running'); pulse(n, ok); } });
        // 在問「再按一次確認」的那一下（res.confirm，hooks.AskAgain）不是沒做成：confirm() 寫在那一列上，不寫「沒送出」
        if (res && res.action_type !== 'menu' && !(res.confirm > 0)) markResult(id, ok, res);
      },
      confirm(id, secs) {
        const n = rowOf(id);
        if (!n || !n.isConnected || !n.getClientRects().length) return false; // 那一疊收起來了：app.js 退回提示
        n.classList.remove('is-running');
        askAgain(n, secs);
        return true;
      },

      drawer(isOpen) {
        $('#o-out').hidden = !S.lastOutput;
        $('#o-out').classList.toggle('is-active', isOpen);
      },

      // ---------------------------------------------------------------- 用手操作（nav.js，server 的 nav 事件）
      // 跟鍵盤是同一套，所以行為一定一樣：move ±n＝↑↓ 按 n 下、page in＝←（打開選項、展開子選單）、
      // page out＝→（退回一層）、activate＝Enter、point y＝（食指模式）直接移到清單的那個位置（0～1）。
      nav(op, arg) {
        const key = (k) => this.onKey({ key: k, preventDefault() {} });
        if (op === 'move') {
          for (let i = 0; i < Math.abs(arg); i++) key(arg > 0 ? 'ArrowDown' : 'ArrowUp');
        } else if (op === 'page') {
          key(arg === 'in' ? 'ArrowLeft' : 'ArrowRight');
        } else if (op === 'activate') {
          const r = zone === 'stack' && open ? rows[sel] : null;
          if (r && r.el.dataset.navGuard === 'camera' && core.camOn()) {
            core.toast('info', '用手關不了鏡頭（關了就沒辦法用手開回來）：按 C 或用滑鼠點');
            return this.navInfo();
          }
          key('Enter');
        } else if (op === 'point') {
          const info = this.navInfo();
          const target = Math.min(info.count - 1, Math.max(0, Math.floor(arg * info.count)));
          if (target !== info.index) this.nav('move', target - info.index);
        }
        return this.navInfo();
      },
      // 現在焦點在哪一排、第幾個、叫什麼（給提示那一行）；狀態球算 rail 的第 0 個
      navInfo() {
        if (zone === 'stack' && open && rows.length) {
          const r = rows[sel];
          const b = r && r.el.querySelector('b');
          return { zone: 'stack', index: sel, count: rows.length, label: b ? b.textContent : '',
            kind: r && r.a ? r.a.type : 'status' };
        }
        const o = orbs[focusOrb];
        // 0＝狀態球、1～n＝球、n+1＝最下面的「收起」
        return { zone: 'rail', index: focusOrb + 1, count: orbs.length + 2, orbs: orbs.length,
          label: focusOrb === -1 ? '鏡頭與手勢' : isHide(focusOrb) ? '收起' : o ? o.a.label : '',
          kind: focusOrb === -1 ? 'status' : isHide(focusOrb) ? 'hide' : o ? o.a.type : '' };
      },
      navTarget() {
        if (zone === 'stack' && open && rows[sel]) return rows[sel].el;
        return focusOrb === -1 ? $('#o-status-orb') : railBtn(focusOrb);
      },
    };
  };
})();
