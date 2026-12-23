// 校正與空中滑鼠的教學（**P12**；camera-controller.md 4.8、v040-experience.md 4.1／4.4／4.9／9.8）。
//
//   校正（≤ 60 秒，440 px）：哪隻手 → 舒服的範圍（6 秒）→ 鍵盤帶（2 秒）→ 停住不動（2 秒）→ 捏三次（6 秒）→ 頭在哪（選，2 秒）→ 看結果、存。
//     量是 server 量的（lab/calibrate.py：鏡頭執行緒只在記憶體留手的幾個數字），這裡只說「開始錄哪一步」、畫骨架與結果、
//     最後說「要存哪幾步」（POST /api/calibrate/apply：寫進去的數字只從 server 量到的來）。沒有鏡頭：只剩哪隻手、回到預設。
//   教學（60 秒，練習場那麼寬）：移動、點、雙擊、拖、右鍵、捲、先離開、全部停。目標都在這一頁上；
//     開著時 server 讓空中滑鼠只在 GestureToy 自己的視窗上按下、捲動（POST /api/calibrate/tutorial，每 10 秒說一次「還開著」），
//     游標在別的視窗上＝不送，這裡說「這一下在視窗外面」。沒成的原因（air_mouse 的 click_cancelled、hint）說成怎麼改。
//
// 入口：設定 →「校正與空中滑鼠教學」、練習場（練完的那一張）、別包 core.parts.call('openCalibrate'|'openTutorial')（P11 的導覽）。
// 掛載點：onEvent、frame、onKey、panel（校正＝settings：手勢只顯示、不執行；教學＝practice：視窗拉寬、手勢不執行）、settings(h)。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'calibrate',
  make(core) {
    const { el, api, toast, ICON, S } = core;
    const HAND_NAME = core.HAND_NAME;
    const PREP = 2;              // 開始錄之前倒數幾秒
    const POLL_MS = 150;
    const BEAT_MS = 10000;       // 教學：多久跟 server 說一次「還開著」（server 30 秒沒聽到就收掉）
    const DONE_KEY = 'gesturetoy.tutorial.done';
    const STEPS = [
      { key: 'hand', title: '你主要用哪隻手？', icon: 'hand',
        how: '空中滑鼠跟著這隻手；另一隻是指令手。滑動、手勢照樣兩隻手都認。' },
      { key: 'region', title: '舒服的範圍', icon: 'cursor', sec: 6,
        how: '手肘放在桌上，像擦一扇小窗戶一樣，在舒服的地方隨便移動。量你的手平常在哪、動多大，游標的速度跟著調。' },
      { key: 'keyboard', title: '鍵盤在哪', icon: 'keyboard', sec: 2,
        how: '把手放回鍵盤上，像要打字一樣。這條線以下的手＝在打字，不會接手、不會點。鏡頭看不到鍵盤也沒關係。' },
      { key: 'still', title: '停住不動', icon: 'target', sec: 2,
        how: '把手舉在舒服的地方，盡量不動：量你的手抖多少，太抖的話游標會穩一點。' },
      { key: 'pinch', title: '捏三次', icon: 'pinch', sec: 6,
        how: '拇指碰食指捏緊，再自然地放開（不用張很開），做三次。量你捏多緊、放開時手指鬆到哪。' },
      { key: 'face', title: '頭在哪（可以跳過）', icon: 'user', sec: 2, optional: true,
        how: '用手托著下巴：手在臉附近（抓頭、推眼鏡、托腮）時不會觸發、不會點。' },
    ];
    const WHY = {
      camera: '鏡頭關著', not_seen: '看不到手：手要在畫面裡', few: '動作太少了：再做一次',
      no_pinch: '捏緊跟放開分不太開：捏緊一點、放開一點再做一次', overlap: '鍵盤跟你操作的範圍疊在一起（鏡頭太低？）：先不設鍵盤帶',
      high: '量到的位置不太對：再做一次', cancelled: '取消了',
    };
    const SPEED_NAME = { slow: '慢', normal: '中', fast: '快', small: '小動作' };
    const TUT = [
      { key: 'move', title: '移動', icon: 'cursor', need: 3, how: '把手舉到鏡頭前，移動游標，去碰三個圓點。慢慢移比較準、快一點走得遠。' },
      { key: 'click', title: '點一下', icon: 'pinch', need: 3, how: '拇指碰食指、馬上放開＝左鍵。點三顆按鈕——點的時候游標不會動。' },
      { key: 'double', title: '雙擊', icon: 'folder', need: 1, how: '很快捏兩下＝雙擊：打開這個資料夾。' },
      { key: 'drag', title: '拖曳', icon: 'drag', need: 1, how: '捏住卡片、移到框裡、放開。捏住之後先停一下再移，起點比較準。' },
      { key: 'right', title: '右鍵', icon: 'chevron', need: 1, how: '拇指碰「中指」一下＝右鍵：在方塊上叫出選單。' },
      { key: 'scroll', title: '捲動', icon: 'chevron-down', need: 1, how: '拇指碰中指捏住、往上撥＝捲動：捲到清單最下面。甩一下放開會繼續滑。' },
      { key: 'pause', title: '先離開', icon: 'hand', need: 1, how: '握拳、或把手放下＝暫停（游標留在原地、按著的鍵放開）。手回來穩一下就接著用。' },
      { key: 'stop', title: '全部停', icon: 'stop', need: 1, how: '按 Esc、或兩隻手張開停住＝空中滑鼠關掉。' },
    ];
    // 沒成的原因（air_mouse 的 click_cancelled、hint）→ 怎麼改
    const MISS = {
      unsure: '沒認出是哪根手指：只用那一根碰拇指，其他手指張開一點。',
      held: '捏太久了：碰一下就馬上放開（捏住不動是「按住」）。',
      outside: '這一下在 GestureToy 的視窗外面，沒有送出（教學只在這個視窗裡點）。',
      edge: '手太靠近畫面邊了：往中間一點再捏。',
      rate: '兩組點擊太近了：慢一點再點。',
      burst: '點太快了，先停一下。',
      lost: '手不見了：這一下取消了。',
      elevated: '這個視窗是系統管理員權限：點不到。',
      too_long: '拖太久了，先放開。',
      frame: '手快出畫面了：往中間一點。',
      region: '到邊了：手放下、回到中間再來（像把滑鼠拿起來放回滑鼠墊中間）。',
    };
    const ADVICE = {
      unsure: '常常認不出哪根手指：重新校正「捏三次」，或手指張開一點再捏。',
      held: '常常捏太久：捏一下就放，像按滑鼠一樣。',
      edge: '手常常在畫面邊上：坐近一點，或重新校正「舒服的範圍」。',
      lost: '手常常不見：光線亮一點、袖子別蓋住手掌。',
      outside: '游標常常跑出視窗：重新校正「舒服的範圍」，游標的速度會跟著調。',
      frame: '手常常快出畫面：坐近一點，或重新校正「舒服的範圍」。',
      region: '常常到邊：重新校正「舒服的範圍」。',
      slow_double: '雙擊常常太慢：在同一個地方很快捏兩下。',
      early_drop: '拖曳常常太早放開：到框裡才鬆開手指（或重新校正「捏三次」）。',
      index_not_middle: '右鍵常常變成左鍵：用中指碰拇指。',
    };

    let cal = null;    // 校正開著：{root, card, i, st, hand, keep, busy, timer, poll, trail, cv, prep}
    let tut = null;    // 教學開著：{root, card, i, counts, misses, beat, startedAir, tip, paused, flash}
    let setv = null;   // 設定裡那一頁：{body, box}

    // ---------------------------------------------------------------- 小零件
    function button(label, cls, onClick, icon) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (icon) b.insertAdjacentHTML('afterbegin', ICON(icon));
      if (label) b.append(document.createTextNode(label));
      b.addEventListener('click', onClick);
      return b;
    }
    function iconSpan(name, cls) {
      const s = el('span', cls || 'cal-ic');
      s.innerHTML = ICON(name);
      return s;
    }
    const num = (v, d) => {
      if (v === null || v === undefined) return '—';
      const k = Math.pow(10, d === undefined ? 2 : d);
      return String(Math.round(v * k) / k);
    };
    const pct = (v) => (v === null || v === undefined ? '—' : Math.round(v * 100) + '%');
    function overlay(cls, label) {
      const root = el('div', 'cal ' + cls);
      root.setAttribute('role', 'dialog');
      root.setAttribute('aria-modal', 'true');
      root.setAttribute('aria-label', label);
      const card = el('section', 'cal-card');
      root.append(card);
      core.layer().append(root);
      return { root, card };
    }
    function head(card, steps, i, onClose, closeLabel) {
      const h = el('header', 'cal-head');
      const dots = el('span', 'cal-dots');
      dots.setAttribute('role', 'img');
      dots.setAttribute('aria-label', '第 ' + Math.min(i + 1, steps.length) + '／' + steps.length + ' 步');
      steps.forEach((_s, j) => {
        const d = el('span', 'cal-dot');
        if (j < i) d.classList.add('is-done');
        if (j === i) d.classList.add('is-now');
        dots.append(d);
      });
      const x = button('', 'btn-small btn-ghost cal-close', onClose, 'x');
      x.setAttribute('aria-label', closeLabel);
      x.title = closeLabel;
      h.append(dots, el('span', 'cal-count', Math.min(i + 1, steps.length) + '／' + steps.length), x);
      card.append(h);
    }
    function sync() { core.syncPanel(); }
    function camOff() { return !core.camOn(); }

    // ================================================================ 校正
    function openCalibrate() {
      if (cal) return;
      if (tut) closeTutorial();
      const o = overlay('cal-wizard', '校正');
      const pr = ((S.config || {}).presence || {});
      cal = { root: o.root, card: o.card, i: 0, st: null, hand: pr.main_hand || 'right', keep: {}, busy: false,
        timer: 0, poll: 0, trail: [], cv: null, back: document.activeElement, prep: 0 };
      document.body.classList.add('has-cal');
      sync();
      render();
      refresh().then(() => { if (cal && cal.i === 0) render(); });
    }
    function closeCalibrate() {
      const c = cal;
      if (!c) return;
      cal = null;
      clearTimeout(c.timer);
      clearInterval(c.poll);
      if (c.st && c.st.recording) api('/api/calibrate/cancel', {}).catch(() => {});
      c.root.remove();
      document.body.classList.remove('has-cal');
      sync();
      if (c.back && c.back.focus && document.contains(c.back)) c.back.focus({ preventScroll: true });
    }
    function refresh() {
      return api('/api/calibrate/state').then((st) => { if (cal) cal.st = st; return st; })
        .catch((e) => { toast('err', e.message); return null; });
    }
    function step() { return STEPS[cal.i] || null; }
    function result(key) { return ((cal && cal.st && cal.st.results) || {})[key] || null; }

    function render() {
      if (!cal) return;
      const card = cal.card;
      card.textContent = '';
      cal.cv = null;
      const s = step();
      card.dataset.step = s ? s.key : 'summary';
      head(card, STEPS.concat([{ key: 'summary' }]), cal.i, closeCalibrate, '關掉校正');
      if (!s) { renderSummary(card); return; }
      const title = el('h2', 'cal-title');
      title.id = 'cal-title';
      title.append(iconSpan(s.icon), document.createTextNode(s.title));
      card.append(title, el('p', 'cal-how', s.how));
      if (s.key === 'hand') { renderHand(card); return; }
      const stage = el('div', 'cal-stage');
      const cv = el('canvas', 'cal-canvas');
      cv.setAttribute('role', 'img');
      cv.setAttribute('aria-label', '鏡頭看到的手（只有 21 個點，沒有影像）與量到的範圍');
      cal.cv = cv;
      const big = el('div', 'cal-big');
      big.id = 'cal-big';
      big.setAttribute('aria-live', 'polite');
      stage.append(cv, big);
      card.append(stage);
      const r = result(s.key);
      const rec = !!(cal.st && cal.st.recording && cal.st.recording.step === s.key);
      const line = el('p', 'cal-result');
      line.id = 'cal-result';
      line.setAttribute('role', 'status');
      if (r) {
        line.dataset.ok = r.ok ? 'true' : 'false';
        line.append(iconSpan(r.ok ? 'check' : 'x', 'cal-result-ic'), document.createTextNode(r.ok ? said(s.key, r) : (WHY[r.why] || '沒量到')));
      } else if (camOff()) {
        line.dataset.ok = 'false';
        line.append(iconSpan('camera', 'cal-result-ic'), document.createTextNode('鏡頭關著：開鏡頭才量得到，或跳過這一步。'));
      } else {
        line.textContent = rec ? '量著…照上面說的做。' : '準備好了就按「開始」：倒數 ' + PREP + ' 秒後量 ' + s.sec + ' 秒。';
      }
      card.append(line);
      const foot = el('footer', 'cal-foot');
      if (cal.i > 0) foot.append(button('上一步', 'btn-ghost cal-back', () => go(cal.i - 1)));
      foot.append(el('span', 'cal-gap'));
      if (camOff()) foot.append(button('開鏡頭', 'btn-small cal-cam', () => core.toggleCamera(), 'camera'));
      const go1 = button(r ? '再量一次' : '開始', (r ? 'btn-ghost' : 'btn-primary') + ' cal-go', () => start(s), r ? 'refresh' : 'target');
      go1.disabled = camOff() || rec || cal.prep > 0;
      foot.append(go1);
      const ok = !!(r && r.ok);
      const next = button(ok ? '下一步' : '跳過', (ok ? 'btn-primary' : 'btn-ghost') + ' cal-next', () => go(cal.i + 1), ok ? 'check' : null);
      next.disabled = rec || cal.prep > 0;
      foot.append(next);
      card.append(foot);
      paintBig();
      setTimeout(() => { if (cal && cal.card === card && !rec && !cal.prep) (go1.disabled ? next : go1).focus({ preventScroll: true }); }, 30);
    }

    function renderHand(card) {
      const row = el('div', 'cal-hands');
      row.setAttribute('role', 'radiogroup');
      row.setAttribute('aria-label', '主要用哪隻手');
      ['left', 'right'].forEach((h) => {
        const b = el('button', 'cal-hand');
        b.type = 'button';
        b.dataset.hand = h;
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', cal.hand === h ? 'true' : 'false');
        const ic = iconSpan('hand', 'cal-hand-ic');
        if (h === 'left') ic.classList.add('is-left');
        b.append(ic, el('b', '', HAND_NAME[h]));
        b.addEventListener('click', () => { cal.hand = h; render(); });
        row.append(b);
      });
      card.append(row);
      if (camOff()) card.append(el('p', 'cal-note', '鏡頭關著：只能選哪隻手。開鏡頭之後再來量其他的（設定 →「校正與空中滑鼠教學」）。'));
      const foot = el('footer', 'cal-foot');
      foot.append(el('span', 'cal-gap'));
      if (camOff()) foot.append(button('直接看結果', 'btn-ghost cal-skip-all', () => go(STEPS.length)));
      const next = button('下一步', 'btn-primary cal-next', () => go(1), 'check');
      foot.append(next);
      card.append(foot);
      setTimeout(() => { if (cal && cal.card === card) next.focus({ preventScroll: true }); }, 30);
    }

    // 量到的結果說成一句話
    function said(key, r) {
      const v = r.show || {};
      const vals = r.values || {};
      if (key === 'region') {
        return '你的範圍約 ' + num(v.width_cm, 0) + ' 公分寬' + (v.speed ? '，游標速度：' + (SPEED_NAME[v.speed] || v.speed) : '')
          + '；手掌約畫面高的 ' + pct(v.palm);
      }
      if (key === 'keyboard') return v.absent ? '鏡頭看不到放在鍵盤上的手：不用鍵盤帶' : '鍵盤帶在畫面 ' + pct(v.line) + ' 以下：那裡的手不接手';
      if (key === 'still') return '靜止時抖動約 ' + num(v.jitter_mm, 1) + ' 公釐（' + num(v.fps, 0) + ' 格／秒）：' + (v.min_cutoff ? '游標會穩一點' : '很穩，照預設');
      if (key === 'pinch') {
        const same = vals['gestures.pinch_on'] === null && vals['gestures.pinch_off'] === null;
        return '捏緊 ' + num(v.tight) + '、放開 ' + num(v.rest) + ' 個手掌' + (same ? '：照預設就好' : '：捏住 ' + num(v.on) + '／放開 ' + num(v.off))
          + (v.loose ? '（捏得比較鬆：點的時候指尖要碰實）' : '');
      }
      if (key === 'face' && v.zone) return '頭的區域：畫面 ' + pct(v.zone[0]) + '～' + pct(v.zone[2]) + '、往上到頂、往下到 ' + pct(v.zone[3]);
      return '好了';
    }

    function go(i) {
      if (!cal) return;
      clearTimeout(cal.timer);
      cal.prep = 0;
      cal.i = Math.max(0, Math.min(STEPS.length, i));
      cal.trail = [];
      render();
    }

    function start(s) {
      if (!cal || cal.prep > 0) return;
      cal.prep = PREP;
      cal.trail = [];
      render();
      const tick = () => {
        if (!cal || step() !== s) return;
        cal.prep -= 1;
        if (cal.prep > 0) { paintBig(); cal.timer = setTimeout(tick, 1000); return; }
        api('/api/calibrate/record', { step: s.key, hand: cal.hand }).then((st) => {
          if (!cal) return;
          cal.st = st;
          render();
          clearInterval(cal.poll);
          cal.poll = setInterval(pollRec, POLL_MS);
        }).catch((e) => { toast('err', e.message); if (cal) { cal.prep = 0; render(); } });
      };
      paintBig();
      cal.timer = setTimeout(tick, 1000);
    }
    function pollRec() {
      if (!cal) return;
      refresh().then((st) => {
        if (!cal || !st) return;
        if (!st.recording) { clearInterval(cal.poll); cal.poll = 0; render(); return; }
        paintBig();
      });
    }
    function paintBig() {
      const b = cal && cal.card.querySelector('#cal-big');
      if (!b) return;
      const rec = cal.st && cal.st.recording;
      let t = '';
      let state = '';
      if (cal.prep > 0) { t = String(cal.prep); state = 'prep'; } else if (rec) { t = Math.ceil(rec.left) + ' 秒'; state = 'rec'; }
      if (b.textContent !== t) b.textContent = t;
      b.dataset.state = state;
      const st = cal.card.querySelector('.cal-stage');
      if (st) st.dataset.state = state;
    }

    // 骨架＋量到的東西：舒服的範圍（綠框）、鍵盤帶（琥珀線）、頭的區域（粉紅框）、錄範圍時錨點的軌跡
    function drawCal() {
      const cv = cal && cal.cv;
      if (!cv || !cv.isConnected) return;
      core.drawStage(cv, { labels: false });
      const { ctx, w, h } = core.fitCanvas(cv);
      const aspect = S.aspect || 4 / 3;
      let fw = w, fh = w / aspect;
      if (fh > h) { fh = h; fw = h * aspect; }
      const ox = (w - fw) / 2, oy = (h - fh) / 2;
      const X = (x) => ox + x * fw;
      const Y = (y) => oy + y * fh;
      const s = step();
      const rec = cal.st && cal.st.recording;
      if (s && s.key === 'region' && rec) {
        const hd = (S.hands || []).find((x) => x.hand === cal.hand) || (S.hands || [])[0];
        if (hd && hd.points && hd.points.length === 21) {
          const p = hd.points;
          const cx = (p[0][0] + p[5][0] + p[9][0] + p[13][0] + p[17][0]) / 5;
          const cy = (p[0][1] + p[5][1] + p[9][1] + p[13][1] + p[17][1]) / 5;
          cal.trail.push([0.6 * p[5][0] + 0.4 * cx, 0.6 * p[5][1] + 0.4 * cy]);
          if (cal.trail.length > 240) cal.trail.shift();
        }
      }
      if (cal.trail.length > 1) {
        ctx.strokeStyle = 'rgba(52,211,153,.55)';
        ctx.lineWidth = 2;
        ctx.beginPath();
        cal.trail.forEach(([x, y], i) => (i ? ctx.lineTo(X(x), Y(y)) : ctx.moveTo(X(x), Y(y))));
        ctx.stroke();
      }
      const reg = result('region');
      if (reg && reg.ok && reg.show && reg.show.region && s && (s.key === 'region' || s.key === 'keyboard')) {
        const [x0, y0, x1, y1] = reg.show.region;
        ctx.strokeStyle = '#34d399';
        ctx.lineWidth = 2;
        ctx.strokeRect(X(x0), Y(y0), X(x1) - X(x0), Y(y1) - Y(y0));
      }
      const kb = result('keyboard');
      const line = kb && kb.ok ? (kb.show || {}).line : (s && s.key === 'keyboard' ? ((cal.st || {}).current || {}).keyboard_line : null);
      if (line) {
        ctx.strokeStyle = '#fbbf24';
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 5]);
        ctx.beginPath(); ctx.moveTo(X(0), Y(line)); ctx.lineTo(X(1), Y(line)); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = 'rgba(251,191,36,.08)';
        ctx.fillRect(X(0), Y(line), fw, Y(1) - Y(line));
      }
      const fz = result('face');
      const zone = fz && fz.ok ? (fz.show || {}).zone : (s && s.key === 'face' ? ((cal.st || {}).current || {}).face_zone : null);
      if (zone) {
        ctx.strokeStyle = '#f472b6';
        ctx.lineWidth = 2;
        ctx.setLineDash([3, 4]);
        ctx.strokeRect(X(zone[0]), Y(zone[1]), X(zone[2]) - X(zone[0]), Y(zone[3]) - Y(zone[1]));
        ctx.setLineDash([]);
      }
      if (camOff() || !(S.hands || []).length) {
        ctx.fillStyle = 'rgba(141,146,184,.9)';
        ctx.font = '600 12px ' + getComputedStyle(document.body).fontFamily;
        ctx.textAlign = 'center';
        ctx.fillText(camOff() ? '鏡頭關著' : '把手舉到鏡頭前', w / 2, oy + 22);
      }
    }

    // 最後一步：每一步量到什麼、要存哪幾步（打勾）、存、回到預設
    function renderSummary(card) {
      const title = el('h2', 'cal-title');
      title.id = 'cal-title';
      title.append(iconSpan('check'), document.createTextNode('看一下、存起來'));
      card.append(title);
      const list = el('ul', 'cal-sum');
      const cur = (cal.st || {}).current || {};
      STEPS.forEach((s) => {
        const li = el('li', 'cal-sum-item');
        li.dataset.step = s.key;
        const r = s.key === 'hand' ? { ok: true } : result(s.key);
        const can = !!(r && r.ok);
        if (cal.keep[s.key] === undefined) cal.keep[s.key] = can;
        li.dataset.ok = can ? 'true' : 'false';
        const box = el('input');
        box.type = 'checkbox';
        box.checked = can && cal.keep[s.key];
        box.disabled = !can;
        box.addEventListener('change', () => { cal.keep[s.key] = box.checked; });
        const text = el('span', 'cal-sum-text');
        text.append(el('b', '', s.title.replace(/？|（可以跳過）/g, '')));
        let sub;
        if (s.key === 'hand') sub = HAND_NAME[cal.hand] + (cur.main_hand && cur.main_hand !== cal.hand ? '（現在是' + HAND_NAME[cur.main_hand] + '）' : '');
        else if (r && r.ok) sub = said(s.key, r);
        else sub = (r ? (WHY[r.why] || '沒量到') : '沒量') + '：不改';
        text.append(el('small', '', sub));
        const lab = el('label', 'cal-sum-row');
        lab.append(box, text);
        li.append(lab);
        list.append(li);
      });
      card.append(list);
      const st = cal.st || {};
      if (st.writable === false) card.append(el('p', 'cal-note tone-high', '沒辦法存：' + (st.reason || '設定檔不能寫')));
      card.append(el('p', 'cal-note', '存的是一般的設定值：可以在設定裡手改、可以隨時重來；「回到預設」拿掉校正寫的每一個值。'));
      const foot = el('footer', 'cal-foot');
      foot.append(button('上一步', 'btn-ghost cal-back', () => go(STEPS.length - 1)));
      foot.append(button('回到預設', 'btn-ghost cal-reset', resetAll, 'refresh'));
      foot.append(el('span', 'cal-gap'));
      const save = button('存起來', 'btn-primary cal-save', saveAll, 'check');
      save.disabled = st.writable === false || cal.busy;
      foot.append(save);
      card.append(foot);
      setTimeout(() => { if (cal && cal.card === card) save.focus({ preventScroll: true }); }, 30);
    }
    function saveAll() {
      if (!cal || cal.busy) return;
      const steps = STEPS.map((s) => s.key).filter((k) => cal.keep[k]);
      cal.busy = true;
      render();
      api('/api/calibrate/state').then((st) => api('/api/calibrate/apply', { rev: st.rev, steps, hand: cal.hand }))
        .then((r) => {
          const n = Object.keys(r.written || {}).length;
          toast('ok', n ? '校正存好了（' + n + ' 個值）' : '沒有要改的');
          if (setv) paintSettings();
          if (!cal) return;
          cal.busy = false;
          finishCalibrate();
        })
        .catch((e) => { toast('err', '沒有存：' + e.message); if (cal) { cal.busy = false; render(); } });
    }
    function finishCalibrate() {
      const card = cal.card;
      card.textContent = '';
      card.dataset.step = 'done';
      head(card, STEPS.concat([{ key: 'summary' }]), STEPS.length + 1, closeCalibrate, '關掉校正');
      const title = el('h2', 'cal-title');
      title.id = 'cal-title';
      title.append(iconSpan('check'), document.createTextNode('校正好了'));
      card.append(title, el('p', 'cal-how', '要不要用 60 秒試試空中滑鼠？教學只會在這個視窗裡點：游標跑到別的視窗上，捏了也不會點。'));
      const foot = el('footer', 'cal-foot');
      foot.append(button('之後再說', 'btn-ghost cal-later', closeCalibrate));
      foot.append(el('span', 'cal-gap'));
      const t = button('空中滑鼠教學', 'btn-primary cal-to-tut', () => { closeCalibrate(); openTutorial(); }, 'cursor');
      foot.append(t);
      card.append(foot);
      setTimeout(() => t.focus({ preventScroll: true }), 30);
    }
    function resetAll() {
      core.modal({
        title: '回到預設？', icon: 'refresh',
        body: [el('p', '', '拿掉校正寫的每一個值（哪隻手、鍵盤帶、頭的區域、手掌大小、範圍、平滑、捏的鬆緊），空中滑鼠的速度回到「中」。')],
        actions: [{ label: '取消' }, { label: '回到預設', danger: true, onClick: (m) => { m.close(); doReset(); } }],
      });
    }
    function doReset() {
      return api('/api/calibrate/state').then((st) => api('/api/calibrate/reset', { rev: st.rev }))
        .then(() => {
          toast('ok', '回到預設了');
          if (cal) { cal.keep = {}; refresh().then(render); }
          if (setv) paintSettings();
        })
        .catch((e) => toast('err', '沒有改：' + e.message));
    }

    // ================================================================ 教學
    function openTutorial() {
      if (tut) return;
      if (cal) closeCalibrate();
      const o = overlay('cal-tut', '空中滑鼠教學');
      tut = { root: o.root, card: o.card, i: 0, counts: {}, misses: {}, beat: 0, startedAir: false,
        back: document.activeElement, tip: '', paused: false, flash: 0 };
      document.body.classList.add('has-cal', 'has-cal-tut');
      sync();
      beat();
      tut.beat = setInterval(beat, BEAT_MS);
      renderTut();
    }
    function beat() { return api('/api/calibrate/tutorial', { on: true }).catch(() => {}); }
    function closeTutorial() {
      const t = tut;
      if (!t) return;
      tut = null;
      clearInterval(t.beat);
      clearTimeout(t.flash);
      api('/api/calibrate/tutorial', { on: false }).catch(() => {});
      if (t.startedAir && S.air && S.air.active) api('/api/lab/air-mouse', { on: false }).catch(() => {});
      t.root.remove();
      document.body.classList.remove('has-cal', 'has-cal-tut');
      sync();
      if (t.back && t.back.focus && document.contains(t.back)) t.back.focus({ preventScroll: true });
    }
    function airLine() {
      const a = S.air || {};
      const enabled = !!(((S.config || {}).air_mouse || {}).enabled);
      const box = el('div', 'cal-air');
      box.id = 'cal-air';
      box.dataset.state = a.active ? (a.paused ? 'paused' : 'on') : 'off';
      const word = a.active ? (a.paused ? '空中滑鼠暫停中：手回到鏡頭前' : '空中滑鼠開著：你的手在控制游標')
        : '空中滑鼠關著（也可以先用真的滑鼠走一遍）';
      box.append(iconSpan('cursor', 'cal-air-ic'), el('span', 'cal-air-word', word));
      if (!a.active && tut && tut.i < TUT.length - 1) {
        box.append(button(enabled ? '開始空中滑鼠' : '打開並開始', 'btn-small btn-primary cal-air-go', startAir, 'cursor'));
      }
      return box;
    }
    function startAir() {
      const enabled = !!(((S.config || {}).air_mouse || {}).enabled);
      const on = () => api('/api/lab/air-mouse', { on: true }).then((r) => {
        if (tut) tut.startedAir = true;
        S.air = Object.assign({}, S.air || {}, r.air_mouse);
        if (tut) renderTut();
      });
      const first = enabled ? Promise.resolve() : api('/api/settings').then((s) => api('/api/settings/apply',
        { rev: s.rev, ops: [{ op: 'set_section', section: 'air_mouse', values: { enabled: true } }] }));
      first.then(on).catch((e) => toast('err', e.message));
    }

    function renderTut() {
      if (!tut) return;
      const card = tut.card;
      card.textContent = '';
      const s = TUT[tut.i];
      card.dataset.step = s ? s.key : 'done';
      head(card, TUT, tut.i, closeTutorial, '結束教學');
      if (!s) { renderTutDone(card); return; }
      const title = el('h2', 'cal-title');
      title.id = 'cal-title';
      title.append(iconSpan(s.icon), document.createTextNode(s.title));
      card.append(title, el('p', 'cal-how', s.how));
      card.append(airLine());
      const stage = el('div', 'cal-tut-stage');
      stage.dataset.step = s.key;
      TARGETS[s.key](stage, s);
      card.append(stage);
      const tipBox = el('p', 'cal-tip');
      tipBox.id = 'cal-tip';
      tipBox.setAttribute('role', 'status');
      tipBox.textContent = tut.tip;
      tipBox.hidden = !tut.tip;
      card.append(tipBox);
      const foot = el('footer', 'cal-foot');
      if (tut.i > 0) foot.append(button('上一步', 'btn-ghost cal-back', () => goTut(tut.i - 1)));
      foot.append(el('span', 'cal-gap'));
      foot.append(button('跳過', 'btn-ghost cal-next', () => goTut(tut.i + 1)));
      card.append(foot);
    }
    function goTut(i) {
      if (!tut) return;
      clearTimeout(tut.flash);
      tut.i = Math.max(0, Math.min(TUT.length, i));
      tut.tip = '';
      tut.paused = false;
      if (tut.i >= TUT.length) {
        try { localStorage.setItem(DONE_KEY, '1'); } catch (e) { /* 不能存就算了 */ }
      }
      renderTut();
    }
    function tip(text, key) {
      if (!tut) return;
      tut.tip = text;
      if (key) tut.misses[key] = (tut.misses[key] || 0) + 1;
      const t = tut.card.querySelector('#cal-tip');
      if (!t) return;
      t.textContent = text;
      t.hidden = !text;
      t.classList.remove('go'); void t.offsetWidth; t.classList.add('go');
    }
    // 一個目標做到了：亮綠、打勾；這一步夠了就說「做到了」、往下一步
    function hit(node, key) {
      if (!tut || !TUT[tut.i] || TUT[tut.i].key !== key) return;
      if (node) {
        if (node.classList.contains('is-done')) return;
        node.classList.add('is-done');
        node.append(iconSpan('check', 'cal-hit'));
      }
      tut.counts[key] = (tut.counts[key] || 0) + 1;
      tip('');
      if (tut.counts[key] >= TUT[tut.i].need) {
        const fl = el('div', 'cal-flash', '做到了 ✓');
        fl.setAttribute('role', 'status');
        tut.card.append(fl);
        const i = tut.i;
        clearTimeout(tut.flash);
        tut.flash = setTimeout(() => { if (tut && tut.i === i) goTut(i + 1); }, core.reduceMotion.matches ? 300 : 700);
      }
    }
    function target(cls, label, icon) {
      const b = el('button', 'cal-t ' + cls);
      b.type = 'button';
      if (icon) b.append(iconSpan(icon, 'cal-t-ic'));
      if (label) b.append(el('span', 'cal-t-label', label));
      return b;
    }
    function inside(node, e) {
      const r = node.getBoundingClientRect();
      return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
    }
    const TARGETS = {
      move(stage) {
        [[0.12, 0.2], [0.82, 0.28], [0.46, 0.76]].forEach(([x, y], i) => {
          const d = target('cal-dotgt', '', null);
          d.setAttribute('aria-label', '圓點 ' + (i + 1));
          d.style.left = (x * 100) + '%';
          d.style.top = (y * 100) + '%';
          d.addEventListener('pointerenter', () => hit(d, 'move'));
          d.addEventListener('focus', () => hit(d, 'move'));   // 用鍵盤走一遍也可以
          stage.append(d);
        });
      },
      click(stage) {
        const row = el('div', 'cal-row');
        ['一', '二', '三'].forEach((n) => {
          const b = target('cal-btn', '按鈕' + n, null);
          b.addEventListener('click', (e) => { if (e.detail <= 1) hit(b, 'click'); });
          row.append(b);
        });
        stage.append(row);
      },
      double(stage) {
        const f = target('cal-folder', '我的資料夾', 'folder');
        let last = 0;
        f.addEventListener('click', (e) => {
          if (e.detail !== 1) return;
          const now = performance.now();
          if (last && now - last < 1500) tip('兩下要快一點：在同一個地方很快捏兩下。', 'slow_double');
          last = now;
        });
        f.addEventListener('dblclick', () => { last = 0; f.classList.add('is-open'); hit(f, 'double'); });
        stage.append(f);
      },
      drag(stage) {
        const drop = el('div', 'cal-drop');
        drop.append(el('span', '', '放到這裡'));
        const card = target('cal-chip', '卡片', 'drag');
        let from = null;
        card.addEventListener('pointerdown', (e) => {
          from = { x: e.clientX, y: e.clientY };
          try { card.setPointerCapture(e.pointerId); } catch (err) { /* 舊的瀏覽器 */ }
          card.classList.add('is-drag');
        });
        card.addEventListener('pointermove', (e) => {
          if (!from) return;
          card.style.transform = 'translate(' + (e.clientX - from.x) + 'px,' + (e.clientY - from.y) + 'px)';
          drop.classList.toggle('is-over', inside(drop, e));
        });
        const end = (e) => {
          if (!from) return;
          const moved = Math.hypot(e.clientX - from.x, e.clientY - from.y);
          from = null;
          card.classList.remove('is-drag');
          drop.classList.remove('is-over');
          card.style.transform = '';
          if (inside(drop, e)) { drop.append(card); hit(card, 'drag'); return; }
          if (moved > 12) tip('放開得太早：拖的時候兩根手指要一直碰著，到框裡才放開。', 'early_drop');
        };
        card.addEventListener('pointerup', end);
        card.addEventListener('pointercancel', end);
        stage.append(card, drop);
      },
      right(stage) {
        const b = target('cal-block', '在我上面按右鍵', 'box');
        b.addEventListener('contextmenu', (e) => {
          e.preventDefault();
          if (!b.querySelector('.cal-menu')) {
            const m = el('span', 'cal-menu');
            ['複製', '貼上', '內容'].forEach((x) => m.append(el('span', '', x)));
            b.append(m);
          }
          hit(b, 'right');
        });
        b.addEventListener('click', () => tip('這次是左鍵（食指）：換成拇指碰「中指」。', 'index_not_middle'));
        stage.append(b);
      },
      scroll(stage) {
        const list = el('div', 'cal-list');
        list.tabIndex = 0;
        list.setAttribute('aria-label', '一長串清單：捲到最下面');
        for (let i = 1; i <= 30; i++) list.append(el('div', 'cal-list-row' + (i === 30 ? ' is-end' : ''), i === 30 ? '最下面 ✓' : '第 ' + i + ' 行'));
        list.addEventListener('scroll', () => {
          if (list.scrollTop + list.clientHeight >= list.scrollHeight - 4) hit(list, 'scroll');
        });
        stage.append(list);
      },
      pause(stage) {
        const p = el('div', 'cal-pausebox');
        p.id = 'cal-pausebox';
        p.dataset.state = tut.paused ? 'paused' : 'wait';
        p.append(iconSpan('hand', 'cal-t-ic'), el('span', 'cal-t-label', tut.paused ? '暫停了：手回到鏡頭前' : '握拳、或把手放下'));
        stage.append(p);
      },
      stop(stage) {
        const p = el('div', 'cal-pausebox');
        p.append(iconSpan('stop', 'cal-t-ic'), el('span', 'cal-t-label', 'Esc，或兩隻手張開停住'));
        stage.append(p);
      },
    };
    function renderTutDone(card) {
      const title = el('h2', 'cal-title');
      title.id = 'cal-title';
      title.append(iconSpan('check'), document.createTextNode('教學做完了'));
      card.append(title);
      card.append(el('p', 'cal-how', '拇指碰食指＝左鍵（兩下＝雙擊、捏住移動＝拖）；碰中指＝右鍵（捏住撥＝捲）；握拳或手放下＝先離開；Esc 或雙手張開＝全部停。'));
      const top = Object.keys(tut.misses).filter((k) => ADVICE[k]).sort((a, b) => tut.misses[b] - tut.misses[a]).slice(0, 2);
      if (top.length) {
        const ul = el('ul', 'cal-advice');
        top.forEach((k) => ul.append(el('li', '', ADVICE[k] + '（' + tut.misses[k] + ' 次）')));
        card.append(el('p', 'cal-note', '這幾樣最常出錯：'), ul);
      }
      const foot = el('footer', 'cal-foot');
      foot.append(button('再練一次', 'btn-ghost cal-again', () => { tut.counts = {}; tut.misses = {}; goTut(0); }, 'refresh'));
      if (top.length) foot.append(button('重新校正', 'btn-ghost cal-recal', () => { closeTutorial(); openCalibrate(); }, 'target'));
      foot.append(el('span', 'cal-gap'));
      const b = button('好了', 'btn-primary cal-end', closeTutorial, 'check');
      foot.append(b);
      card.append(foot);
      setTimeout(() => b.focus({ preventScroll: true }), 30);
    }
    function onAir(ev) {
      if (!tut) return;
      const s = TUT[tut.i];
      if (ev.op === 'click_cancelled' && MISS[ev.reason]) tip(MISS[ev.reason], ev.reason);
      else if (ev.op === 'hint' && MISS[ev.hint]) tip(MISS[ev.hint], ev.hint);
      else if (ev.op === 'pause' && ev.reason === 'burst') tip(MISS.burst, 'burst');
      if (s && s.key === 'pause') {
        if (ev.op === 'pause' && ev.reason !== 'burst' && !tut.paused) { tut.paused = true; renderTut(); }
        else if (ev.op === 'resume' && tut.paused) { tut.paused = false; hit(null, 'pause'); }
      } else if (s && s.key === 'stop' && ev.op === 'stop') {
        hit(null, 'stop');
      }
      if ('active' in ev || ev.state) {   // 空中滑鼠開了、停了、暫停了：那一行跟著變（nav.js 先更新 S.air，這一格之後再畫）
        setTimeout(() => {
          const old = tut && tut.card.querySelector('#cal-air');
          if (!old) return;
          const now = airLine();
          if (now.dataset.state !== old.dataset.state) old.replaceWith(now);
        }, 0);
      }
    }

    // ================================================================ 設定裡的一頁
    function paintSettings() {
      if (!setv || !setv.body.isConnected) { setv = null; return; }
      api('/api/calibrate/state').then((st) => {
        if (!setv) return;
        const box = setv.box;
        box.textContent = '';
        const c = st.current || {};
        const rows = [
          ['主要用哪隻手', HAND_NAME[c.main_hand] || '右手'],
          ['鍵盤帶', c.keyboard_line ? '畫面 ' + pct(c.keyboard_line) + ' 以下' : '沒有（沒校正過）'],
          ['頭的區域', c.face_zone ? pct(c.face_zone[0]) + '～' + pct(c.face_zone[2]) + '、往下到 ' + pct(c.face_zone[3]) : '預設'],
          ['平常的手掌', c.palm ? '畫面高的 ' + pct(c.palm) : '沒校正過'],
          ['空中滑鼠的範圍', '左右各扣 ' + pct(c.margin_x) + '、上下各扣 ' + pct(c.margin_y)],
          ['空中滑鼠的速度', c.speed ? (SPEED_NAME[c.speed] || c.speed) : '—'],
          ['平滑（min_cutoff）', num(c.min_cutoff)],
          ['捏住／放開', num(c.pinch_on) + '／' + num(c.pinch_off) + ' 個手掌'],
        ];
        const ul = el('ul', 'cal-now');
        rows.forEach(([k, v]) => { const li = el('li'); li.append(el('span', '', k), el('b', '', v)); ul.append(li); });
        box.append(ul);
      }).catch(() => {});
    }
    function settingsPart(h) {
      return {
        links: [{ icon: 'target', label: '校正與空中滑鼠教學', sub: '哪隻手、舒服的範圍、鍵盤帶、捏的鬆緊；60 秒的空中滑鼠教學', view: 'calibrate' }],
        views: {
          calibrate() {
            h.setTitle('校正與空中滑鼠教學');
            const body = h.body;
            body.append(h.note('校正約 40 秒：用鏡頭量你的手（只有 21 個點，不存影像），寫成一般的設定值。每一步都可以跳過、隨時可以重來。'));
            const box = el('div', 'set-card cal-now-box');
            body.append(box);
            const row = el('div', 'cal-set-row');
            row.append(button('開始校正', 'btn-primary cal-open', openCalibrate, 'target'),
              button('空中滑鼠教學', 'cal-open-tut', openTutorial, 'cursor'),
              button('回到預設', 'btn-ghost cal-set-reset', resetAll, 'refresh'));
            body.append(row);
            let done = false;
            try { done = localStorage.getItem(DONE_KEY) === '1'; } catch (e) { /* 讀不到就當沒做過 */ }
            body.append(el('small', 'set-help', done ? '空中滑鼠教學做過了：想複習隨時再來。'
              : '空中滑鼠教學 60 秒：移動、點、雙擊、拖、右鍵、捲。教學只在這個視窗裡點：游標在別的視窗上，捏了也不會點。'));
            setv = { body, box };
            paintSettings();
          },
        },
      };
    }

    return {
      panel() { return tut ? 'practice' : cal ? 'settings' : ''; },
      onEvent(ev) {
        if (ev.type === 'air_mouse') onAir(ev);
        else if (ev.type === 'camera' && cal && !(cal.st && cal.st.recording) && !cal.prep) render();
        else if (ev.type === 'config' && setv) paintSettings();
      },
      frame() { if (cal) drawCal(); },
      onKey(e) {
        if (!cal && !tut) return false;
        if (e.key === 'Escape') { e.preventDefault(); if (cal) closeCalibrate(); else closeTutorial(); return true; }
        return true;   // 開著時每一個鍵都是這裡的（數字鍵、逗號不會跑到後面的啟動器）；Tab、空白照瀏覽器的預設
      },
      settings: settingsPart,
      openCalibrate,
      openTutorial,
    };
  },
});
