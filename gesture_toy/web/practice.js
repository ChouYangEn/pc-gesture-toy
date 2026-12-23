// 練習場與手勢盒：兩個「大畫面」，共用一個 #practice 疊層。原生 JS，沒有框架。
//
//   window.GTPractice(core) → { open('practice'|'box', {target}), close(), isOpen(), onKey(e), onEvent(ev), frame() }
//
// - 練習場：畫出兩隻手的骨架（只有座標，沒有影像）、每隻手現在的狀態，兩種練法：
//   「一步一步」（準備、上滑、左揮、右揮、捏、雙手張開，每個做幾次、太慢太短的提示）、
//   「任選一個手勢」（內建＋自己錄的，挑一個照著說明比，數成功幾次；手指組合用 fingers.js 的選擇器挑）。
//   右邊「手勢庫看到的」＝引擎的 snapshot：每隻手現在比的姿勢、看到的手指組合（1100）、五根手指伸直多少、停住的進度、
//   武裝、拖曳、雙手。
//   滑動（上／左／右）那幾步另外有：一段示範動畫（停住 → 圈變綠 → 滑出去）、即時的量表（這一筆走了多遠、花了幾秒，
//   跟要的比；沒滑成時停在那一次）、沒滑成的原因用白話說（太慢、差幾公分、斜掉、手太早出畫面、還沒準備好、手掌合起來）。
//   練習場開著時 server 會評估所有手勢，但只回報、不執行任何動作（runtime.handle_gesture）。
//   沒有鏡頭也能用「模擬一次」學流程。
// - 手勢盒：一顆球（[gesture_box] menu）的項目排成一格一格；食指尖是指標，停在哪一格就亮哪一格，快速捏一下＝執行
//   （放開的 pinch 事件帶 snap：server 用跟工具列同一條規則判斷，navigator.is_snap；捏住一陣子、捏著拖動都不算）
//   （跟用滑鼠點一樣，走 POST /api/actions/{id}）。
//
// 設定檔來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(function () {
  const FINGERS = [['thumb', '拇'], ['index', '食'], ['middle', '中'], ['ring', '無'], ['pinky', '小']];
  const DRILL = [
    { key: 'arm', title: '準備', icon: 'hand', anim: 'arm', need: 3,
      how: (g) => '張開手掌（五指打開），對著鏡頭停住 ' + g.arm_hold + ' 秒：圈跑滿、變綠就是準備好了。準備好之後 ' + g.arm_window + ' 秒內的滑動才算數。' },
    { key: 'motion.swipe_up', title: '上滑', icon: 'arrow-up', anim: 'up', need: 3,
      how: '先準備好（張開停住），再把手往上滑一段（不用很快）。手指放鬆、滑出畫面上緣都沒關係。' },
    { key: 'motion.swipe_left', title: '左揮', icon: 'arrow-left', anim: 'left', need: 3, how: '先準備好，再往左揮一段。' },
    { key: 'motion.swipe_right', title: '右揮', icon: 'arrow-right', anim: 'right', need: 3, how: '先準備好，再往右揮一段。' },
    { key: 'pinch', title: '快速捏一下', icon: 'pinch', anim: 'pinch', need: 3,
      how: '拇指尖很快碰一下食指尖就放開，手不要動。這是工具列的「進入」、手勢盒的「執行」；捏住不放、捏著移動都不算。' },
    { key: 'two.both_open', title: '雙手張開停住', icon: 'hands', anim: 'both', need: 1, hands: 2,
      how: (g) => '兩隻手都張開、一起停住 ' + g.both_hold + ' 秒。平常它是「暫停手勢」（所有手勢先不執行）；在練習場裡不會真的暫停。' },
  ];
  const DIR_WORD = { up: '往上', down: '往下', left: '往左', right: '往右' };
  const SWIPE_DIR = { 'motion.swipe_up': 'up', 'motion.swipe_down': 'down', 'motion.swipe_left': 'left', 'motion.swipe_right': 'right' };
  const LEVEL_NAME = { easy: '容易', normal: '一般', strict: '嚴格' };
  // 沒滑成的原因（server 的 miss 事件：reason＋數字），用白話說「怎麼改」
  const MISS_TIP = {
    too_slow: (d) => '太慢了：' + (d.limit ? window.GTNum(d.limit) + ' 秒內' : '快一點') + '滑完' + (d.seconds ? '（這次用了 ' + window.GTNum(d.seconds) + ' 秒）' : '') + '。',
    too_short: (d) => '距離不夠：再' + (DIR_WORD[d.direction] || '遠') + ' ' + Math.max(1, shortCm(d)) + ' 公分'
      + (d.distance ? '（這次走了要的 ' + Math.round(d.distance * 100) + '%）' : '') + '。',
    diagonal: (d) => '斜掉了：直直地' + (DIR_WORD[d.direction] || '往一個方向') + '，不要斜著滑。',
    exited_early: () => '手跑出畫面太早：從畫面中間開始滑，或坐遠一點（滑出去之前要先走一段）。',
    too_early: (d) => '還沒準備好就滑了：先張開手掌停住 ' + window.GTNum(d.need || 0.5) + ' 秒，等圈跑滿、變綠再滑。',
    closed: (d) => '手掌一動就合起來了：準備好之前要張開停住 ' + window.GTNum(d.need || 0.5) + ' 秒；準備好之後滑的時候手可以放鬆。',
  };
  const FREE_NEED = 3;
  const FOPT = '__fingers';   // 「任選」的下拉選單裡代表「手指組合（用選擇器挑）」的那一項
  // 差幾公分：跟量表上的兩個數字一致（都先四捨五入成公分再減）
  function shortCm(d) {
    if (d.need && d.palms !== undefined) return Math.round(d.need * 9) - Math.round(d.palms * 9);
    return Math.round(d.short_cm || 0);
  }

  window.GTPractice = function (core) {
    const { S, $, ICON, api, toast } = core;
    const el = core.el;
    const F = window.GTFingers;
    const HAND_NAME = core.HAND_NAME;
    const HAND_COLOR = core.HAND_COLOR;
    const root = $('#practice');
    const body = $('#pr-body');
    let mode = null;
    let how = 'drill';         // drill＝一步一步｜free＝任選一個手勢
    let step = 0;
    let counts = {};
    let tip = '';
    let target = null;         // 任選：練哪一個手勢（目錄的 id）
    let viaFingers = false;    // 任選：是不是用手指組合的選擇器挑的
    let fpick = { mask: '1100', dir: 'up' };
    let catalog = null;        // GET /api/gestures 的 gestures
    let box = null;            // {tiles: [{a, el}], hover, hand, press: {hand, tile}｜null（捏住時指著哪一格）}
    let lastPinch = 0;
    let live = null;           // 「手勢庫看到的」那一塊的節點
    let meter = null;          // 滑動的量表：{dir, el, dist, time, text}
    let lastTry = null;        // 上一次滑動的結果（量表停在那一次）：{ok, reason, data, at}

    // ---------------------------------------------------------------- 共用
    // 設定裡實際生效的秒數（說明文字一律用這裡的，不寫死）
    function timing() {
      const g = (S.config || {}).gestures || {};
      return { arm_hold: core.num(g.arm_hold || 0.5), arm_window: core.num(g.arm_window || 2.5), both_hold: core.num(g.both_hold || 1) };
    }
    function camOff() { return !core.camOn(); }
    // [camera] num_hands = 1（P13）：鏡頭只看一隻手，雙手手勢比不出來——說出來，不要讓人對著鏡頭比半天
    function oneHandOnly(hands) { return (hands || 1) > 1 && ((S.config || {}).camera || {}).num_hands === 1; }
    function oneHandNote() {
      return el('p', 'pr-note tone-high', '鏡頭設成只看一隻手（[camera] num_hands = 1）：雙手手勢比不出來，用「模擬一次」看流程就好。');
    }
    function camNote(text) {
      const n = el('div', 'pr-cam');
      n.innerHTML = ICON('camera');
      n.append(el('span', '', text));
      const b = el('button', 'btn btn-small btn-primary', '開鏡頭');
      b.type = 'button';
      b.addEventListener('click', () => core.toggleCamera());
      n.append(b);
      return n;
    }
    function libHand(name) {
      return ((((S.det || {}).lib || {}).hands) || []).find((h) => h.hand === name) || null;
    }
    function gname(id) { return core.gestureMeta(id).text; }
    function handState(name) {
      const d = ((S.det || {}).hands || {})[name];
      const g = (S.config || {}).gestures || { arm_hold: 0.5, arm_window: 2.5 };
      const seen = (S.hands || []).find((x) => x.hand === name);
      const lib = libHand(name);
      if (!seen) return { text: '沒看到', tone: 'off' };
      if (seen.pinch) return { text: '捏住', tone: 'pinch' };
      if (d && d.state === 'arming') return { text: '張開手掌…穩住 ' + ((d.progress || 0) * g.arm_hold).toFixed(1) + 's', tone: 'arming' };
      if (d && d.state === 'armed') return { text: '準備好了 ' + (d.remaining || 0).toFixed(1) + 's：滑！', tone: 'armed' };
      if (lib && lib.hold && !lib.hold.fired && lib.hold.progress < 1) {
        return { text: gname(lib.hold.name) + ' 停住… ' + Math.round(lib.hold.progress * 100) + '%', tone: 'arming' };
      }
      if (lib && lib.pose) return { text: '看到：' + gname(lib.pose), tone: 'watching' };
      return { text: seen.open ? '張開手掌：停住就準備好' : '看到了', tone: 'watching' };
    }
    function loadCatalog() {
      if (catalog) return Promise.resolve(catalog);
      return api('/api/gestures').then((g) => { catalog = g.gestures || []; return catalog; });
    }

    // ---------------------------------------------------------------- 練習場
    function renderPractice() {
      $('#pr-title').textContent = '練習場';
      meter = null;
      root.classList.remove('is-box');
      body.textContent = '';
      const stage = el('div', 'pr-stage');
      const cv = el('canvas', 'pr-canvas');
      cv.id = 'pr-canvas';
      const chips = el('div', 'pr-chips');
      ['left', 'right'].forEach((h) => {
        const c = el('div', 'pr-chip');
        c.id = 'pr-chip-' + h;
        c.style.setProperty('--c', HAND_COLOR[h]);
        c.append(el('b', '', HAND_NAME[h]), el('span', '', ''));
        chips.append(c);
      });
      const fl = el('div', 'pr-flash');
      fl.id = 'pr-flash';
      const lock = el('div', 'pr-lock');
      lock.id = 'pr-lock';
      lock.hidden = true;
      lock.innerHTML = ICON('lock');
      lock.append(el('span', '', '手勢暫停中（雙手張開停住就繼續）'));
      stage.append(cv, chips, fl, lock);
      if (camOff()) stage.append(camNote('鏡頭關著：開鏡頭就看得到你的手；不開也可以用「模擬一次」先學流程。'));
      body.append(stage);

      const side = el('div', 'pr-side');
      const tabs = el('div', 'set-seg pr-tabs');
      tabs.setAttribute('role', 'radiogroup');
      tabs.setAttribute('aria-label', '怎麼練');
      [['drill', '一步一步', 'check'], ['free', '任選一個手勢', 'hand']].forEach(([k, label, icon]) => {
        const b = el('button', 'set-seg-btn');
        b.type = 'button';
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', how === k ? 'true' : 'false');
        b.innerHTML = ICON(icon);
        b.append(document.createTextNode(label));
        b.addEventListener('click', () => { how = k; tip = ''; renderPractice(); });
        tabs.append(b);
      });
      side.append(tabs);
      if (how === 'free') renderFree(side); else renderDrill(side);
      side.append(renderLive());
      body.append(side);
    }

    function renderDrill(side) {
      const s = DRILL[step];
      if (!s) {
        const done = el('div', 'pr-card pr-done');
        const ic = el('span', 'pr-done-icon');
        ic.innerHTML = ICON('check');
        done.append(ic, el('b', '', '全部練完了！'), el('p', 'pr-how', '試試「任選一個手勢」：內建的都能練，手指組合也是。綁動作在「設定 → 手勢」。'));
        const again = el('button', 'btn btn-primary', '再練一次');
        again.type = 'button';
        again.addEventListener('click', () => { step = 0; counts = {}; tip = ''; renderPractice(); });
        done.append(again);
        // 空中滑鼠的教學、校正（P12：calibrate.js）：從這裡也到得了
        const tutBtn = el('button', 'btn pr-tut');
        tutBtn.type = 'button';
        tutBtn.innerHTML = ICON('cursor');
        tutBtn.append('空中滑鼠教學（60 秒）');
        tutBtn.addEventListener('click', () => { close(); core.parts.call('openTutorial'); });
        const calBtn = el('button', 'btn btn-ghost pr-cal');
        calBtn.type = 'button';
        calBtn.innerHTML = ICON('target');
        calBtn.append('校正');
        calBtn.addEventListener('click', () => { close(); core.parts.call('openCalibrate'); });
        done.append(tutBtn, calBtn);
        side.append(done);
      } else {
        const card = el('div', 'pr-card');
        card.dataset.anim = swipeDir(s.key) ? 'swipe' : s.anim;  // 滑動那幾步下面有完整的示範，上面的小圖不動
        const hint = el('div', 'pr-hint');
        hint.setAttribute('aria-hidden', 'true');
        const glyph = el('span', 'pr-hint-glyph');
        glyph.innerHTML = ICON(s.icon);
        hint.append(el('span', 'pr-hint-ring'), glyph);
        const n = counts[s.key] || 0;
        const head = el('div', 'pr-card-head');
        head.append(el('small', '', '第 ' + (step + 1) + ' 步，共 ' + DRILL.length + ' 步'), el('b', '', s.title), dots(n, s.need));
        const top = el('div', 'pr-card-top');
        top.append(hint, head);
        const text = typeof s.how === 'function' ? s.how(timing()) : s.how;
        card.append(top, el('p', 'pr-how', text));
        if (oneHandOnly(s.hands)) card.append(oneHandNote());
        const dir = swipeDir(s.key);
        if (dir) card.append(swipeDemo(dir), meterBox(dir), levelLine());
        card.append(tipBox());
        const acts = el('div', 'pr-acts');
        acts.append(simBtn(() => simulate(s)), smallBtn('跳過', 'btn-ghost', () => { step += 1; tip = ''; renderPractice(); }));
        card.append(acts);
        side.append(card);
      }
      const list = el('ol', 'pr-steps');
      DRILL.forEach((d, i) => {
        const done = (counts[d.key] || 0) >= d.need;
        const li = el('li');
        const b = el('button', 'pr-step' + (i === step ? ' is-now' : '') + (done ? ' is-done' : ''));
        b.type = 'button';
        const ic = el('span', 'pr-step-icon');
        ic.innerHTML = ICON(done ? 'check' : d.icon);
        b.append(ic, el('span', '', d.title));
        b.addEventListener('click', () => { step = i; tip = ''; renderPractice(); });
        li.append(b);
        list.append(li);
      });
      side.append(list);
    }

    // 任選一個手勢：挑一個（分類、含自己錄的），照說明比；觸發一次＝一個點
    function renderFree(side) {
      const card = el('div', 'pr-card pr-free');
      if (!catalog) {
        card.append(el('p', 'pr-how', '讀取手勢清單…'));
        side.append(card);
        loadCatalog().then(() => { if (mode === 'practice' && how === 'free') renderPractice(); })
          .catch((e) => toast('err', e.message));
        return;
      }
      const idx = F.index(catalog);
      const picked = viaFingers && fpick.mask !== '0000' ? idx.resolve(fpick.mask, fpick.dir) : null;
      const g = viaFingers ? picked : catalog.find((x) => x.id === target) || catalog.find((x) => x.id === 'pose.thumbs_up') || catalog[0];
      target = g ? g.id : null;
      const pick = el('select', 'set-input pr-pick');
      pick.setAttribute('aria-label', '練哪一個手勢');
      const groups = {};
      catalog.forEach((x) => {
        let og = groups[x.category];
        if (!og) { og = el('optgroup'); og.label = x.category_label; groups[x.category] = og; pick.append(og); }
        if (x.category === 'fingers') {
          // 手指組合不一個一個列（45 種）：選這一項，下面出現四根手指＋方向的選擇器
          if (!og.childElementCount) { const o = el('option', '', '🖐️ 選手指組合（食中無小＋方向）'); o.value = FOPT; og.append(o); }
          return;
        }
        const o = el('option', '', (x.glyph ? x.glyph + ' ' : '') + x.name);
        o.value = x.id;
        og.append(o);
      });
      pick.value = viaFingers ? FOPT : g.id;
      pick.addEventListener('change', () => {
        viaFingers = pick.value === FOPT;
        if (!viaFingers) target = pick.value;
        tip = '';
        renderPractice();
      });
      if (viaFingers) {
        card.append(pick, F.picker(el, fpick, (p) => { fpick = p; tip = ''; renderPractice(); }));
        if (!g) {
          card.append(el('p', 'pr-note', fpick.mask === '0000' ? '至少伸出一根手指（四根都收起來是握拳）。' : '沒有這個組合。'));
          side.append(card);
          return;
        }
      }
      const hint = el('div', 'pr-hint pr-hint-emoji');
      hint.setAttribute('aria-hidden', 'true');
      hint.append(el('span', 'pr-hint-ring'), el('span', 'pr-hint-glyph', g.glyph || '✋'));
      const n = counts['free:' + g.id] || 0;
      const head = el('div', 'pr-card-head');
      head.append(el('small', '', (viaFingers ? '手指組合' : g.category_label) + (g.clutch ? ' · 要先準備' : '') + (g.hands === 2 ? ' · 兩隻手' : '')),
        el('b', '', viaFingers ? F.label(fpick.mask, fpick.dir) : g.name), dots(Math.min(n, FREE_NEED), FREE_NEED));
      const top = el('div', 'pr-card-top');
      top.append(hint, head);
      card.dataset.anim = 'free';
      if (!viaFingers) card.append(pick);
      card.append(top, el('p', 'pr-how', g.how));
      if (viaFingers && g.category !== 'fingers') card.append(el('p', 'pr-note', '這個組合就是原本的「' + g.name + '」' + (g.clutch ? '：要先張開手掌停住準備，再滑。' : '：大拇指要收起來。')));
      if (g.gate && !g.clutch) card.append(el('p', 'pr-note', '先比「' + gname(g.gate) + '」，再做這個動作。'));
      if (oneHandOnly(g.hands)) card.append(oneHandNote());
      if (!g.fires) card.append(el('p', 'pr-note', '連續的手勢：沒有「觸發」的那一下，看下面的數值（拖曳、縮放比例）在動就對了。'));
      if (g.risk !== 'low' && g.risk_note) card.append(el('p', 'pr-note tone-' + g.risk, '誤觸風險' + g.risk_label + '：' + g.risk_note));
      if (n >= FREE_NEED) card.append(el('p', 'pr-note tone-ok', '做到了 ' + n + ' 次 ✓ 想綁一個動作：設定 → 手勢 →「' + g.name + '」。'));
      if (swipeDir(g.id)) card.append(swipeDemo(swipeDir(g.id)), meterBox(swipeDir(g.id)), levelLine());
      card.append(tipBox());
      const acts = el('div', 'pr-acts');
      const sim = simBtn(() => {
        api('/api/gestures/' + encodeURIComponent(g.id) + '/simulate', {}).catch((e) => toast('err', e.message));
      });
      sim.disabled = !g.fires;
      const next = smallBtn('下一個', 'btn-ghost', () => {
        if (viaFingers) {
          // 手指組合：同一個組合換下一個方向，三個方向都練過換下一個組合
          const di = F.DIRS.findIndex(([d]) => d === fpick.dir);
          const mi = F.MASKS.indexOf(fpick.mask);
          fpick = di < F.DIRS.length - 1 ? { mask: fpick.mask, dir: F.DIRS[di + 1][0] }
            : { mask: F.MASKS[(mi + 1) % F.MASKS.length], dir: F.DIRS[0][0] };
        } else {
          const order = catalog.filter((x) => x.category !== 'fingers');
          const i = order.findIndex((x) => x.id === g.id);
          target = order[(i + 1) % order.length].id;
        }
        tip = '';
        renderPractice();
      });
      acts.append(sim, next);
      card.append(acts);
      side.append(card);
    }

    // 手勢庫看到的：每隻手的姿勢、五根手指、停住的進度；雙手、拖曳、縮放
    function renderLive() {
      const wrap = el('div', 'pr-card pr-live');
      wrap.append(el('small', 'pr-live-title', '手勢庫看到的'));
      const cols = el('div', 'pr-live-cols');
      live = { hands: {}, extra: el('div', 'pr-live-extra') };
      ['left', 'right'].forEach((h) => {
        const col = el('div', 'pr-live-hand');
        col.style.setProperty('--c', HAND_COLOR[h]);
        const name = el('b', 'pr-live-name', '—');
        const mask = el('small', 'pr-live-mask', '');
        const bars = el('div', 'pr-fingers');
        const fill = {};
        FINGERS.forEach(([f, label]) => {
          const b = el('span', 'pr-finger');
          const bar = el('i');
          b.append(bar, el('small', '', label));
          bars.append(b);
          fill[f] = bar;
        });
        const hold = el('div', 'pr-hold');
        const holdBar = el('i');
        const holdText = el('small', 'pr-hold-text', '');
        hold.append(holdBar);
        col.append(el('small', 'pr-live-side', HAND_NAME[h]), name, mask, bars, hold, holdText);
        cols.append(col);
        live.hands[h] = { col, name, mask, fill, holdBar, holdText };
      });
      wrap.append(cols, live.extra);
      return wrap;
    }
    // 每一格都會經過的寫入：值沒變就不碰 DOM（碰了瀏覽器就要重算樣式；量到光是 data-tone 每秒寫 195 次）
    const setD = (n, k, v) => { if (n.dataset[k] !== v) n.dataset[k] = v; };
    const setS = (n, k, v) => { if (n.style[k] !== v) n.style[k] = v; };
    const setH = (n, v) => { if (n.hidden !== v) n.hidden = v; };
    function updateLive() {
      if (!live) return;
      const lib = (S.det || {}).lib || {};
      ['left', 'right'].forEach((h) => {
        const n = live.hands[h];
        const d = libHand(h);
        const present = !!(d && d.present) && core.camOn();
        if (n.col.classList.contains('is-off') === present) n.col.classList.toggle('is-off', !present);
        const meta = present && d.pose ? core.gestureMeta(d.pose) : null;
        const text = !present ? '沒看到' : meta ? (meta.glyph ? meta.glyph + ' ' : '') + meta.text : '認不出來';
        if (n.name.textContent !== text) n.name.textContent = text;
        // 手指組合（食指、中指、無名指、小指；大拇指不管）：看到哪一個、停好了沒
        const fsw = present ? d.finger_swipe : null;
        let mt = '';
        if (present) {
          if (fsw && fsw.state === 'ready') mt = F.maskLabel(fsw.mask) + '（' + fsw.mask + '）停好了：滑！';
          else if (d.pinched) mt = '捏著（不算手指組合）';
          else if (d.mask) mt = '看到：' + F.maskLabel(d.mask) + '（' + d.mask + '）';
          else mt = '看到：手指看不清楚';
        }
        if (n.mask.textContent !== mt) n.mask.textContent = mt;
        setD(n.mask, 'tone', fsw && fsw.state === 'ready' ? 'ready' : '');
        FINGERS.forEach(([f]) => {
          const v = present && d.fingers ? d.fingers[f] || 0 : 0;
          setS(n.fill[f], 'height', Math.round(v * 20) * 5 + '%');  // 5% 一格：手的小抖動不用每一格重排
          setD(n.fill[f], 'tone', v >= 0.6 ? 'ext' : v <= 0.4 ? 'curl' : 'mid');
        });
        let p = 0;
        let ht = '';
        if (present && d.hold) { p = d.hold.progress; ht = gname(d.hold.name) + (d.hold.fired ? ' ✓' : ' 停住 ' + Math.round(p * 100) + '%'); }
        else if (present && d.clutch && d.clutch.state === 'arming') { p = d.clutch.progress || 0; ht = '準備中 ' + Math.round(p * 100) + '%'; }
        else if (present && d.clutch && d.clutch.state === 'armed') { p = 1; ht = '準備好了：滑、推、拉'; }
        else if (fsw && fsw.state === 'holding') { p = fsw.progress || 0; ht = F.maskLabel(fsw.mask) + ' 停住 ' + Math.round(p * 100) + '%'; }
        else if (fsw && fsw.state === 'ready') { p = 1; ht = '往上、左、右滑'; }
        else if (present && d.drag) ht = '拖曳 dx ' + d.drag.dx + ' · dy ' + d.drag.dy;
        else if (present && d.pinched) ht = '捏住';
        setS(n.holdBar, 'width', Math.round(p * 100) + '%');
        if (n.holdText.textContent !== ht) n.holdText.textContent = ht;
      });
      const extra = [];
      (lib.two || []).forEach((t) => extra.push(gname(t.name) + ' ' + Math.round(t.progress * 100) + '%'));
      if (lib.zoom) extra.push('雙手縮放 ×' + lib.zoom.ratio);
      if (lib.last) extra.push('上一個：' + gname(lib.last.name) + (HAND_NAME[lib.last.hand] ? '（' + HAND_NAME[lib.last.hand] + '）' : ''));
      const t = extra.join(' · ');
      if (live.extra.textContent !== t) live.extra.textContent = t;
    }

    // ---------------------------------------------------------------- 滑動：示範動畫、量表
    function swipeDir(key) { return SWIPE_DIR[key] || ''; }
    function cm(palms) { return Math.round(palms * 9); }  // 一個手掌（手腕到中指根部）大約 9 公分
    function levelLine() {
      const g = (S.config || {}).gestures || {};
      const lv = LEVEL_NAME[g.sensitivity] || '';
      return el('p', 'pr-level', '靈敏度：' + (lv || '—') + (g.sensitivity === 'easy' ? '' : '（想容易一點：設定 → 手勢 → 靈敏度）'));
    }
    // 一次好的滑動：手出現 → 停住、圈跑滿變綠（準備好）→ 滑出去（滑出畫面也算）→ ✓。只有 CSS 動畫。
    function swipeDemo(dir) {
      const wrap = el('div', 'pr-demo-wrap');
      const d = el('div', 'pr-demo');
      d.dataset.dir = dir;
      d.setAttribute('aria-hidden', 'true');
      const hand = el('span', 'pr-demo-hand');
      hand.innerHTML = ICON('hand');
      hand.append(el('i', 'pr-demo-ring'));
      const ok = el('span', 'pr-demo-ok');
      ok.innerHTML = ICON('check');
      d.append(el('span', 'pr-demo-trail'), hand, ok);
      const steps = el('ol', 'pr-demo-steps');
      [['1', '張開停住'], ['2', '圈變綠'], ['3', DIR_WORD[dir] + '滑' + (dir === 'up' ? '（出畫面也算）' : '')]].forEach(([n, t]) => {
        const li = el('li');
        li.append(el('b', '', n), el('span', '', t));
        steps.append(li);
      });
      wrap.append(d, steps);
      return wrap;
    }
    function meterBox(dir) {
      const box = el('div', 'pr-meter');
      box.dataset.state = 'idle';
      const row = (label) => {
        const r = el('div', 'pr-meter-row');
        const bar = el('span', 'pr-meter-bar');
        const fill = el('i');
        bar.append(fill, el('b', 'pr-meter-mark'));
        const val = el('small', 'pr-meter-val', '');
        r.append(el('small', 'pr-meter-label', label), bar, val);
        box.append(r);
        return { fill, val };
      };
      const text = el('p', 'pr-meter-text', '');
      const dist = row('距離');
      const time = row('時間');
      box.append(text);
      meter = { dir, el: box, dist, time, text };
      updateMeter();
      return box;
    }
    function setBar(b, ratio, valText) {
      setS(b.fill, 'width', Math.round(Math.max(0, Math.min(1.25, ratio)) / 1.25 * 100) + '%');
      if (b.val.textContent !== valText) b.val.textContent = valText;
    }
    // 量表：武裝中的這一筆（偵測器的快照，跟手勢庫同一個裁判）；沒在滑的時候停在上一次
    function updateMeter() {
      if (!meter || !meter.el.isConnected) return;
      const det = S.det || {};
      const st = det.state === 'armed' && det.stroke && det.stroke.moving ? det.stroke : null;
      let state = 'idle';
      let text = '';
      let d = null;
      if (st) {
        state = 'live';
        d = { palms: st.distance, need: st.need, seconds: st.seconds, limit: st.limit, direction: st.dir };
        text = (DIR_WORD[st.dir] || '') + '滑…';
      } else if (lastTry && performance.now() - lastTry.at < 8000) {
        state = lastTry.ok ? 'ok' : 'miss';
        d = lastTry.data;
        text = lastTry.ok ? '滑成了 ✓' : '上一次：' + (MISS_TIP[lastTry.reason] ? MISS_TIP[lastTry.reason](d).split('：')[0] : '沒滑成');
      } else if (det.state === 'armed') {
        state = 'ready';
        text = '準備好了：現在' + (DIR_WORD[meter.dir] || '') + '滑！';
      } else {
        text = '張開手掌停住準備，之後這裡會量你滑了多遠、多快。';
      }
      setD(meter.el, 'state', state);
      if (meter.text.textContent !== text) meter.text.textContent = text;
      const palms = d && d.palms !== undefined ? d.palms : 0;
      const need = d && d.need ? d.need : 0;
      setBar(meter.dist, need ? palms / need : 0, need ? cm(palms) + ' / ' + cm(need) + ' 公分' : '');
      // 時間的尺是「一筆最多幾秒」；太慢的提示另外說這個距離要幾秒內滑完
      const secs = d && d.seconds !== undefined ? d.seconds : 0;
      const limit = d && (d.max_time || d.limit) ? (d.max_time || d.limit) : 0;
      setBar(meter.time, limit ? secs / limit : 0, limit ? secs.toFixed(1) + ' / ' + core.num(limit) + ' 秒' : '');
      setD(meter.time.fill, 'over', limit && secs > limit ? 'true' : 'false');
    }

    function dots(n, need) {
      const d = el('div', 'pr-dots');
      d.setAttribute('aria-label', '完成 ' + n + ' / ' + need);
      for (let i = 0; i < need; i++) d.append(el('span', 'pr-dot' + (i < n ? ' is-on' : '')));
      return d;
    }
    function tipBox() {
      const tb = el('div', 'pr-tip');
      tb.id = 'pr-tip';
      tb.setAttribute('role', 'status');
      tb.textContent = tip;
      tb.hidden = !tip;
      return tb;
    }
    function smallBtn(label, cls, onClick) {
      const b = el('button', 'btn btn-small ' + (cls || ''), label);
      b.type = 'button';
      b.addEventListener('click', onClick);
      return b;
    }
    function simBtn(onClick) {
      const b = el('button', 'btn btn-small');
      b.type = 'button';
      b.innerHTML = ICON('spark');
      b.append('模擬一次');
      b.addEventListener('click', onClick);
      return b;
    }
    function simulate(s) {
      if (s.key === 'arm') { count('arm', null, '準備', true); return; }
      if (s.key === 'pinch') { count('pinch', 'right', '快速捏一下', true); return; }
      api('/api/gestures/' + encodeURIComponent(s.key) + '/simulate', {}).catch((e) => toast('err', e.message));
    }
    function count(key, hand, text, simulated) {
      const label = (hand ? HAND_NAME[hand] + ' ' : '') + text + ' ✓' + (simulated ? '（模擬）' : '');
      showFlash(label, hand);
      if (how === 'free') {
        if (key !== target) return;
        counts['free:' + key] = (counts['free:' + key] || 0) + 1;
        tip = '';
        renderPractice();
        showFlash(label, hand);
        return;
      }
      const s = DRILL[step];
      if (!s || s.key !== key) return;
      counts[key] = (counts[key] || 0) + 1;
      tip = '';
      if (counts[key] >= s.need) step += 1;
      renderPractice();
      showFlash(label, hand);
    }
    function showFlash(text, hand) {
      const f = $('#pr-flash');
      if (!f) return;
      f.textContent = text;
      f.style.setProperty('--c', HAND_COLOR[hand] || '#a3e635');
      f.classList.remove('go'); void f.offsetWidth; f.classList.add('go');
    }

    // ---------------------------------------------------------------- 手勢盒
    function renderBox() {
      $('#pr-title').textContent = '手勢盒';
      root.classList.add('is-box');
      body.textContent = '';
      live = null;
      const cfg = S.config;
      const menuId = (cfg.gesture_box || {}).menu;
      const menu = cfg.actions[menuId];
      const head = el('div', 'box-head');
      const sub = el('p', 'box-sub', '用食指指、快速捏一下（拇指碰食指）就執行；捏住不放、捏著移動都不算。滑鼠點也可以。');
      const menus = cfg.launcher.map((id) => cfg.actions[id]).filter((a) => a && a.type === 'menu');
      const pick = el('select', 'set-input box-pick');
      pick.setAttribute('aria-label', '盒子裡放哪一顆球');
      menus.forEach((a) => { const o = el('option', '', a.label); o.value = a.id; pick.append(o); });
      pick.value = menuId || '';
      pick.addEventListener('change', () => {
        api('/api/settings').then((snap) => api('/api/settings/apply', { rev: snap.rev, ops: [{ op: 'set_section', section: 'gesture_box', values: { menu: pick.value } }] }))
          .then(() => toast('ok', '手勢盒換成「' + cfg.actions[pick.value].label + '」')).catch((e) => toast('err', e.message));
      });
      head.append(sub, pick);
      body.append(head);
      if (S.locked) body.append(el('p', 'box-warn', '手勢暫停中：捏不會執行。雙手張開停住 ' + timing().both_hold + ' 秒就繼續。'));
      if (camOff()) body.append(camNote('鏡頭關著：開鏡頭就能用手指；現在用滑鼠點。'));
      const area = el('div', 'box-area');
      area.id = 'box-area';
      const grid = el('div', 'box-grid');
      const tiles = [];
      ((menu && menu.items) || []).forEach((id) => {
        const a = cfg.actions[id];
        if (!a) return;
        const t = el('button', 'box-tile');
        t.type = 'button';
        t.dataset.id = id;
        if (a.color) t.style.setProperty('--c', a.color);
        const orb = el('span', 'box-orb');
        orb.append(core.iconNode(a, 'box-icon'));
        t.append(orb, el('b', '', a.label));
        t.addEventListener('click', () => fire(t, a));
        grid.append(t);
        tiles.push({ a, el: t });
      });
      if (!tiles.length) grid.append(el('p', 'set-help', '這顆球是空的：到設定裡放幾個東西進去。'));
      const cursor = el('div', 'box-cursor');
      cursor.id = 'box-cursor';
      cursor.setAttribute('aria-hidden', 'true');
      area.append(grid, cursor);
      body.append(area);
      box = { tiles, hover: null, hand: null, press: null, last: null, frozen: null };
    }
    function fire(tileEl, a) {
      tileEl.classList.remove('is-fired'); void tileEl.offsetWidth; tileEl.classList.add('is-fired');
      core.run(a.id);
    }
    // 指標：用最近捏過的那隻手；沒有的話右手、再左手。畫面中間 70% 對到整個盒子（手不用伸到鏡頭邊上）
    // **捏著的時候指標定住**（P12，P1 留下的）：捏的那一下手指會把指尖拖走——定在捏之前最後的位置、亮的那一格不換，
    // 放開才再跟手。**移動超過半格才換格**：指標離開亮著的那一格、但還在它外面半格以內，不換（在兩格中間抖不會閃來閃去）。
    function boxFrame() {
      if (!box) return;
      const cursor = $('#box-cursor');
      const area = $('#box-area');
      if (!cursor || !area) return;
      const hands = (S.hands || []).filter((h) => h.pointer);
      const hd = hands.find((h) => h.hand === box.hand) || hands.find((h) => h.hand === 'right') || hands[0];
      if (!hd || camOff()) { cursor.classList.remove('is-on'); setHover(null); box.frozen = null; return; }
      box.hand = hd.hand;
      const r = area.getBoundingClientRect();
      const pinching = !!hd.pinch || !!(box.press && box.press.hand === hd.hand);
      let x, y;
      if (pinching && (box.frozen || box.last)) {
        box.frozen = box.frozen || box.last;
        ({ x, y } = box.frozen);
      } else {
        box.frozen = null;
        const nx = Math.min(1, Math.max(0, (hd.pointer[0] - 0.15) / 0.7));
        const ny = Math.min(1, Math.max(0, (hd.pointer[1] - 0.15) / 0.7));
        // 盒子比畫面高（項目多、視窗矮）：指標只對到看得到的那一段，指到上下緣就往那邊捲（捏著的時候不捲：指標定住了）
        const vr = body.getBoundingClientRect();
        const top = Math.max(r.top, vr.top);
        const visH = Math.max(1, Math.min(r.bottom, vr.bottom) - top);
        x = nx * r.width;
        y = (top - r.top) + ny * visH;
        edgeScroll(ny);
        box.last = { x, y };
      }
      cursor.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)';
      cursor.style.setProperty('--c', HAND_COLOR[hd.hand]);
      cursor.classList.add('is-on');
      cursor.classList.toggle('is-pinch', pinching);
      cursor.dataset.frozen = pinching ? 'true' : 'false';
      if (pinching) return;   // 捏著：亮的那一格不換（放開時執行的就是捏下去那一刻指著的那一格）
      const px = r.left + x, py = r.top + y;
      const hit = document.elementFromPoint(px, py);
      const tile = hit && hit.closest ? hit.closest('.box-tile') : null;
      const now = box.hover;
      if (now && tile !== now.el) {
        const tr = now.el.getBoundingClientRect();
        const mx = tr.width / 2, my = tr.height / 2;
        if (px > tr.left - mx && px < tr.right + mx && py > tr.top - my && py < tr.bottom + my) return;   // 還沒超過半格
      }
      setHover(box.tiles.find((t) => t.el === tile) || null);
    }
    // 指標在看得到的那一段的上下 12% 以內：往那邊捲，越靠邊越快（每一格最多 12px）
    function edgeScroll(ny) {
      const max = body.scrollHeight - body.clientHeight;
      if (max <= 0) return;
      const EDGE = 0.12;
      const v = ny > 1 - EDGE ? (ny - (1 - EDGE)) / EDGE : ny < EDGE ? -(EDGE - ny) / EDGE : 0;
      if (v) body.scrollTop = Math.max(0, Math.min(max, body.scrollTop + Math.round(v * 12)));
    }
    function setHover(t) {
      if (!box || box.hover === t) return;
      if (box.hover) box.hover.el.classList.remove('is-hover');
      box.hover = t;
      if (t) t.el.classList.add('is-hover');
    }

    // ---------------------------------------------------------------- 事件
    function onEvent(ev) {
      if (!mode) return;
      if (mode === 'practice') {
        if (ev.type === 'gesture') {
          if (SWIPE_DIR[ev.gesture] && ev.source !== 'simulate') {
            const st = (S.det || {}).stroke || {};
            lastTry = { ok: true, at: performance.now(), data: { palms: st.need || 0, need: st.need || 0, seconds: 0, limit: st.limit || 0 } };
          }
          count(ev.gesture, ev.hand || null, ev.name || gname(ev.gesture), ev.source === 'simulate');
        } else if (ev.type === 'detector') {
          (ev.hand_events || []).forEach((h) => { if (h.kind === 'armed' && how === 'drill') count('arm', h.hand, '準備好了', false); });
        } else if (ev.type === 'pinch' && !ev.down && ev.snap && how === 'drill') {
          count('pinch', ev.hand, '快速捏一下', false); // 跟工具列、手勢盒同一條規則（server 的 snap）
        } else if (ev.type === 'miss') {
          const f = MISS_TIP[ev.reason];
          tip = (ev.hand ? HAND_NAME[ev.hand] + ' · ' : '') + (f ? f(ev) : '再試一次');
          if (ev.need && ev.limit) lastTry = { ok: false, reason: ev.reason, at: performance.now(), data: ev };
          const tb = $('#pr-tip');
          if (tb) { tb.textContent = tip; tb.hidden = false; tb.classList.remove('go'); void tb.offsetWidth; tb.classList.add('go'); }
        }
      } else if (mode === 'box' && ev.type === 'pinch' && box) {
        // 捏住：記下指著哪一格（捏著的時候指標是定住的）；放開：只有快速捏一下（ev.snap）才執行那一格
        if (ev.down) { box.hand = ev.hand; box.press = { hand: ev.hand, tile: null }; boxFrame(); box.press.tile = box.hover; return; }
        const press = box.press;
        box.press = null;
        if (!press || press.hand !== ev.hand || !ev.snap || !press.tile || S.locked) return; // 手勢暫停中不執行
        const now = performance.now();
        if (now - lastPinch < 450) return; // 一次捏只算一下
        lastPinch = now;
        fire(press.tile.el, press.tile.a);
        const c = $('#box-cursor');
        if (c) { c.classList.remove('is-click'); void c.offsetWidth; c.classList.add('is-click'); }
      }
    }
    let stageDrawn = '';
    function frame() {
      if (!mode) return;
      if (mode === 'box') { boxFrame(); return; }
      const cv = $('#pr-canvas');
      if (!cv) return;
      const stageKey = S.rev + '|' + cv.width + '|' + cv.height;
      if (stageKey !== stageDrawn) { core.drawStage(cv); stageDrawn = S.rev + '|' + cv.width + '|' + cv.height; }  // 骨架沒換就不重畫
      ['left', 'right'].forEach((hn) => {
        const chip = $('#pr-chip-' + hn);
        if (!chip) return;
        const st = handState(hn);
        if (chip.lastChild.textContent !== st.text) chip.lastChild.textContent = st.text;
        setD(chip, 'tone', st.tone);
      });
      updateLive();
      updateMeter();
      const lock = $('#pr-lock');
      if (lock) setH(lock, !S.locked);
    }

    // ---------------------------------------------------------------- 開關
    function open(m, opts) {
      opts = opts || {};
      mode = m === 'box' ? 'box' : 'practice';
      root.hidden = false;
      root.classList.remove('is-leaving');
      void root.offsetWidth;
      root.classList.add('is-in');
      document.body.classList.add('has-practice');
      core.syncPanel();
      catalog = null; // 每次打開重讀（可能剛錄了一個新的）
      if (mode === 'practice') {
        step = 0; counts = {}; tip = ''; lastTry = null;
        if (opts.target) {
          how = 'free';
          target = opts.target;
          const fp = F.parse(opts.target);  // 從設定的手指組合來的：用選擇器顯示
          viaFingers = !!fp;
          if (fp) fpick = fp;
        }
        renderPractice();
      } else renderBox();
      setTimeout(() => { const b = $('#pr-close'); if (b) b.focus({ preventScroll: true }); }, 60);
    }
    function close() {
      if (!mode) return;
      mode = null;
      box = null;
      live = null;
      meter = null;
      root.classList.remove('is-in');
      root.classList.add('is-leaving');
      document.body.classList.remove('has-practice');
      core.syncPanel();
      setTimeout(() => { if (!mode) { root.hidden = true; root.classList.remove('is-leaving'); } }, core.reduceMotion.matches ? 0 : 240);
    }
    $('#pr-close').addEventListener('click', close);
    return {
      open, close, frame, onEvent,
      isOpen: () => !!mode,
      mode: () => mode || 'none',
      refresh() { if (mode === 'box') renderBox(); else if (mode === 'practice') { catalog = null; renderPractice(); } },
      onKey(e) { if (e.key === 'Escape') { e.preventDefault(); close(); } },
    };
  };
})();
