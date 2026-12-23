// 設定畫面的兩頁（settings.js 用 window.GTSettingsExtra 掛進來）：
//   「用手操作工具列」＝[navigation]、「實驗室：空中滑鼠」＝[air_mouse]（測試中、預設關）。
//
// 寫入一律是 settings.js 的 save（set_section → server 用讀檔同一個驗證器，不合格整批不寫）；
// 空中滑鼠的開始／停止是 POST /api/lab/air-mouse {"on": bool}，而且要先在這裡打開。
// 預覽只畫 21 個點（跟練習場一樣），沒有影像：鏡頭畫面中間那一塊（扣掉邊）＝整個主螢幕那麼大；白點是游標跟的錨點（食指根＋手掌中心）。
// 手離開鏡頭＝暫停（不會關掉）；「接著移」（relative，預設）手回來從游標現在的位置走，「指哪到哪」（absolute）跳到指的地方。
'use strict';
(function () {
  // 手的骨架（跟 MediaPipe 的 HAND_CONNECTIONS 一樣）
  const BONES = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12],
    [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20]];

  window.GTSettingsExtra = function (h) {
    const { core, el, btn, section, field, input, segmented, toggle, note, save, setTitle, body } = h;
    const S = core.S;
    const sec = (name) => (((h.snap() || {}).sections || {})[name]) || {};
    const num = (v, d) => (v === undefined || v === null || v === '' ? d : Number(v));
    let lab = null; // 實驗室那一頁開著時：{button, state, margins}

    function errBox() { const b = el('div', 'set-errors'); b.hidden = true; return b; }
    function numInput(value, step, min, max) {
      const i = input(value, '', 'number');
      i.step = String(step); i.min = String(min); i.max = String(max);
      return i;
    }
    function mapRow(gesture, keyText, what) {
      const r = el('div', 'lab-map-row');
      r.append(el('span', 'lab-map-gesture', gesture), el('kbd', '', keyText), el('span', 'lab-map-what', what));
      return r;
    }

    // ---------------------------------------------------------------- 用手操作工具列（[navigation]）
    function viewNav() {
      setTitle('用手操作工具列');
      const nav = sec('navigation');
      const errs = errBox();
      const put = (values, msg) => save([{ op: 'set_section', section: 'navigation', values }], msg, errs).then(() => h.render());
      body.append(note('開著鏡頭、啟動器展開的時候，不用碰滑鼠就能選工具。跟鍵盤是同一套：選、進入、換頁。'
        + '手先停一下再捏才算（滑動途中手指剛好靠在一起不算）。'));
      const map = el('div', 'lab-map');
      map.append(
        mapRow('捏住往上／往下', '↑ ↓', '一格一格選（在球之間，或打開的選項裡）；選項很多時選到哪裡就捲到哪裡'),
        mapRow('在球那一排往下拉到底', '↓', '停在最下面的「收起」：再快速捏一下就收起來'),
        mapRow('快速捏一下', 'Enter', '進入：打開那顆球、執行那個選項（手剛伸進來就捏的不算）'),
        mapRow('捏住往左', '←', '往裡面一頁：打開選項、展開子選單（選項就在左邊）'),
        mapRow('捏住往右', '→', '退回上一頁（往球那邊回去）'),
        mapRow('放開', '—', '什麼都不做：選好、換好頁、捏久了再放開，焦點都留在原地'),
      );
      body.append(map);
      body.append(toggle('用手操作工具列', nav.enabled !== false, (on) => put({ enabled: on }, on ? '打開了：捏住上下選、快速捏一下進入' : '關掉了'),
        '收成右邊一條的時候：捏住不動一下＝展開'));
      body.append(section('哪隻手'));
      body.append(segmented([['any', '哪隻都可以'], ['left', '左手'], ['right', '右手']], nav.hand || 'any',
        (k) => put({ hand: k }, { any: '哪隻手都可以', left: '只用左手', right: '只用右手' }[k]), '哪隻手'));
      body.append(el('small', 'set-help', '正在操作的那隻手不會觸發別的手勢（另一隻手照常）。'));
      body.append(section('加速'));
      body.append(segmented([['off', '不加速'], ['low', '一點'], ['high', '很多']], nav.acceleration || 'low',
        (k) => put({ acceleration: k }, '加速：' + { off: '不加速', low: '一點', high: '很多' }[k]), '加速'));
      body.append(el('small', 'set-help', '像滑鼠的指標加速：手動得快，一下走好幾格；慢慢動還是一格一格。'));
      body.append(section('距離'));
      const step = numInput(num(nav.step, 0.35), 0.05, 0.15, 1.5);
      const hold = numInput(num(nav.summon_hold, 0.8), 0.1, 0, 5);
      const row = el('div', 'set-row set-row-2');
      row.append(field('一格＝幾個手掌', step, '預設 0.35'), field('收起時捏住幾秒展開', hold, '0＝不用捏住展開'));
      body.append(row);
      body.append(section('快速捏一下（進入）'));
      body.append(el('small', 'set-help', '捏住之後可以先調位置：只有很快捏一下、手沒動，才會進入。常常沒反應就把秒數調大，常常誤點就調小。'));
      const tapMax = numInput(num(nav.tap_max, 0.4), 0.05, 0.15, 1);
      const tapMove = numInput(num(nav.tap_move, 0.25), 0.05, 0.05, 0.6);
      const row2 = el('div', 'set-row set-row-2');
      row2.append(field('幾秒內放開才算', tapMax, '預設 0.4'), field('手最多動幾個手掌', tapMove, '預設 0.25'));
      body.append(row2, btn('儲存', 'btn-small btn-primary', () => put({
        step: Number(step.value), summon_hold: Number(hold.value), tap_max: Number(tapMax.value), tap_move: Number(tapMove.value),
      }, '已儲存'), 'check'));
      body.append(section('食指模式'));
      body.append(toggle('食指指著選', !!nav.pointer, (on) => put({ pointer: on }, on ? '食指模式打開了' : '食指模式關掉了'),
        '比「食指」：指尖的高度對到清單的位置，快速捏一下＝進入。開著的時候「食指」這個手勢不會觸發。'));
      body.append(errs);
    }

    // ---------------------------------------------------------------- 實驗室：空中滑鼠（[air_mouse]）
    function viewLab() {
      setTitle('實驗室：空中滑鼠');
      const air = sec('air_mouse');
      const enabled = air.enabled === true;
      const errs = errBox();
      const put = (values, msg) => save([{ op: 'set_section', section: 'air_mouse', values }], msg, errs).then(() => h.render());
      const warn = note('測試中。開著的時候你的手就是滑鼠，它可以點到任何東西。停下來：Esc、' + hotkeyText(air)
        + '、雙手張開停住、按「停止」。手離開鏡頭只是暫停：按著的鍵馬上放開，手回來就接著用。', 'warn');
      warn.classList.add('lab-warn');
      body.append(warn);
      body.append(toggle('打開空中滑鼠（實驗室）', enabled, (on) => put({ enabled: on },
        on ? '打開了：按 ' + hotkeyText(air) + ' 或下面的「開始」' : '關掉了（開著的話也停了）'),
      '打開之後才會註冊快捷鍵；平常不會動你的游標'));

      const live = el('div', 'set-card lab-live');
      const state = el('div', 'lab-state');
      const go = btn('開始', 'btn-primary', () => toggleAir(), 'cursor');
      go.disabled = !enabled;
      live.append(state, go);
      body.append(live);

      // 按鍵（v040-experience.md 9.7 的小抄；寫死的規矩在 lab/air_mouse.py）
      body.append(section('按鍵'));
      const map = el('div', 'lab-map');
      map.append(
        mapRow('拇指碰食指一下', '左鍵', '兩下＝雙擊、三下＝選一整段（都在第一下的位置）'),
        mapRow('拇指碰食指捏住＋移動', '拖', '移超過約 2 公分才開始拖；捏住先停一下再移比較準'),
        mapRow('拇指碰中指一下', '右鍵', '很快放開、沒移動才算'),
        mapRow('拇指碰中指捏住＋移動', '捲', '第一下往哪邊（上下或左右）就鎖住那一軸；甩一下放開會繼續滑'),
        mapRow('兩根手指分不清楚', '—', '什麼都不送（光圈閃一下「沒認出是哪根手指」）：寧可漏一下，也不按錯鍵'),
      );
      body.append(map);
      const lim = (S.air || {}).limits || {};
      body.append(el('small', 'set-help', '捏的那一刻不按：放開時才點、移出去才拖，所以點的時候游標不會被帶走。手在動、手指一直在動（打字、講話）、'
        + '拇指只是靠著（拿手機）的時候不點；手剛伸進來、在畫面邊上也不點。'
        + (lim.click_gap ? window.GTNum(lim.burst_window) + ' 秒內按下超過 ' + lim.burst_downs + ' 次會先暫停一下。' : '')));
      body.append(toggle('拇指碰中指一下＝右鍵', air.right_click !== false, (on) => put({ right_click: on }, '已儲存')));
      body.append(toggle('很快三下＝三擊（選一整段）', air.triple_click !== false, (on) => put({ triple_click: on }, '已儲存')));

      body.append(section('捲動'));
      const scroll = air.scroll === true ? 'two_finger' : air.scroll === false ? 'off' : (air.scroll || 'middle_drag');
      body.append(segmented([['middle_drag', '拇指碰中指捏住拖'], ['two_finger', '食指＋中指上下'], ['off', '不要']], scroll,
        (k) => put({ scroll: k }, { middle_drag: '捲動：拇指碰中指捏住拖', two_finger: '捲動：比食指＋中指上下移動（舊的做法）', off: '不捲動' }[k]), '捲動'));
      body.append(segmented([['natural', '內容跟著手走'], ['wheel', '像滾輪']], air.scroll_direction || 'natural',
        (k) => put({ scroll_direction: k }, k === 'natural' ? '手往上＝內容往上（像觸控板）' : '手往上＝往上捲（像滾輪）'), '捲動的方向'));
      body.append(toggle('甩一下放開會繼續滑', air.momentum !== false, (on) => put({ momentum: on }, '已儲存'), '再捏一下就停'));

      // S-B：「更多」環（捏住不動一下）、中鍵、黏鍵、兩手縮放（v040-experience.md 9.3～9.6；lab/more.py，數字寫死）
      body.append(section('「更多」環、中鍵、縮放'));
      const moreMap = el('div', 'lab-map lab-more');
      moreMap.append(
        mapRow('拇指碰食指捏住不動一下', '環', '游標旁長出「更多」：往一格移、放開＝選；原地放開、3 秒沒選＝取消'),
        mapRow('環：往上／往右', '中鍵／右鍵', '在捏之前游標的位置按（中鍵在連結上＝新分頁、在分頁上＝關掉分頁）'),
        mapRow('環：往左／左上', 'Ctrl／Shift', '只管下一下（多選、範圍選），送完自己放開；同一格再選一次＝鎖住'),
        mapRow('環：右上', '中鍵拖', '下一次捏住拖按的是中鍵（自動捲動、平移畫布）'),
        mapRow('兩手都捏住、停一下，拉開／靠近', '縮放', 'Ctrl＋滾輪，送到游標底下的視窗；講話、拿東西的手不算'),
      );
      body.append(moreMap);
      body.append(el('small', 'set-help', '環開著的那幾秒也可以用鍵盤：↑ ↓ ← → 選、Enter 送出（環收起來，這幾個鍵就還給原本的程式）。'));
      const hold = num(air.more_hold, 0.6);
      body.append(el('div', 'set-label lab-more-label', '捏住不動多久出現環'));
      body.append(segmented([['0.6', '0.6 秒'], ['1', '1 秒'], ['0', '不要環']], hold === 0 ? '0' : hold >= 1 ? '1' : '0.6',
        (k) => put({ more_hold: Number(k) }, k === '0' ? '不要「更多」環：捏住不動什麼都不做' : '捏住不動 ' + k + ' 秒出現「更多」環'),
        '捏住多久出現「更多」環'));
      const calibrated = air.ring_pinch_ok === true;
      body.append(el('div', 'set-label lab-more-label', '中鍵怎麼按'));
      body.append(segmented([['menu', '「更多」環'], ['ring_pinch', '拇指碰無名指'], ['off', '不要中鍵']], air.middle_click || 'menu',
        (k) => put({ middle_click: k }, { menu: '中鍵：「更多」環往上', ring_pinch: calibrated ? '中鍵：拇指碰無名指' : '量過才有：先去校正（現在還是走「更多」環）', off: '不要中鍵' }[k]),
        '中鍵'));
      const ringHelp = el('small', 'set-help lab-ring-pinch', calibrated
        ? '校正量過：你的無名指分得開。選「拇指碰無名指」＝碰一下是中鍵、捏住拖是中鍵拖。'
        : '「拇指碰無名指」要先校正量過才有作用（無名指常跟中指一起彎，認錯就是右鍵↔中鍵，在分頁上會關掉分頁）；沒量過選了也照樣走「更多」環。');
      ringHelp.dataset.calibrated = calibrated ? '1' : '0';
      body.append(ringHelp);
      body.append(toggle('環上的「下一下加 Ctrl／Shift」', air.sticky_keys !== false, (on) => put({ sticky_keys: on }, '已儲存'),
        '多選（Ctrl＋點）、範圍選（Shift＋點）；5 秒沒點也放開，暫停、停下來一定放開'));
      body.append(toggle('兩手捏住拉開／靠近＝縮放', (air.zoom || 'two_hands') === 'two_hands',
        (on) => put({ zoom: on ? 'two_hands' : 'off' }, on ? '兩手縮放打開了' : '兩手縮放關掉了'), '每拉開 10% 一格，最多每 0.1 秒一格'));

      const absolute = air.mapping === 'absolute';
      body.append(section('移動'));
      const legacy = { off: '', low: 'normal', high: 'fast' }[air.acceleration] || '';
      body.append(segmented([['slow', '慢'], ['normal', '中'], ['fast', '快'], ['small', '小動作']], air.speed || legacy || 'normal',
        (k) => put({ speed: k, acceleration: null }, '速度：' + { slow: '慢', normal: '中', fast: '快', small: '小動作（只轉手腕）' }[k]), '速度'));
      body.append(el('small', 'set-help', '像滑鼠：慢慢動很準、動得快走得遠（照手實際移動幾公分算，離鏡頭遠近都一樣）。停住一下會自動變精準。'
        + '「小動作」：只轉手腕、手指就能掃過整個螢幕。'));
      body.append(segmented([['relative', '接著移（像滑鼠）'], ['absolute', '指哪到哪']], absolute ? 'absolute' : 'relative',
        (k) => put({ mapping: k, lost_stop: null }, k === 'absolute' ? '指哪到哪：手在哪、游標就在哪' : '接著移：手回來從游標現在的位置走'), '怎麼對到螢幕'));
      body.append(el('small', 'set-help', absolute
        ? '手在哪、游標就在哪（綠框的邊＝螢幕的邊）。手離開再回來，游標會滑到你指的地方。'
        : '看手移動了多少。手放下再回來，從游標現在的位置接著走（不會跳）。手到綠框的邊、游標還沒到螢幕邊，會提示「到邊了」：放下手、回到中間再來。'));
      body.append(section('範圍', el('span', 'set-count', absolute ? '綠框＝整個主螢幕' : '綠框＝「到邊了」的範圍')));
      const cv = el('canvas', 'lab-preview');
      cv.id = 'lab-preview';
      cv.setAttribute('role', 'img');
      cv.setAttribute('aria-label', '鏡頭畫面裡哪一塊對到螢幕（只畫手的 21 個點，沒有影像）');
      body.append(cv);
      const mx = numInput(num(air.margin_x, 0.15), 0.01, 0, 0.4);
      const my = numInput(num(air.margin_y, 0.15), 0.01, 0, 0.4);
      const r1 = el('div', 'set-row set-row-2');
      r1.append(field('左右各扣', mx, '0～0.4（畫面寬的比例）'), field('上下各扣', my, '0～0.4'));
      body.append(r1);
      body.append(section('平滑'));
      // 新的單位（手掌）：存檔時一起寫 d_cutoff；只有 min_cutoff／beta 沒有 d_cutoff 的是舊的畫面單位（讀的時候換算過了）
      const old = (air.beta !== undefined || air.min_cutoff !== undefined) && air.d_cutoff === undefined;
      if (old) body.append(note('這裡的數字是舊版的單位（畫面座標），讀的時候已經換算成手掌單位；按「儲存」就改寫成新的。'));
      const mc = numInput(old ? 0.8 : num(air.min_cutoff, 0.8), 0.1, 0.05, 10);
      const beta = numInput(old ? 1.5 : num(air.beta, 1.5), 0.1, 0, 50);
      const r2 = el('div', 'set-row set-row-2');
      r2.append(field('穩定（min_cutoff）', mc, '越小越穩、但越黏'), field('跟手（beta）', beta, '越大，快的時候越跟手'));
      body.append(r2);
      const idle = numInput(num(air.idle_off, 0), 1, 0, 240);
      body.append(field('很久沒看到手就關掉（分鐘）', idle, '0＝不關：手不見只是暫停，回來就接著用'));
      body.append(btn('儲存範圍與平滑', 'btn-small btn-primary lab-save', () => put({
        margin_x: Number(mx.value), margin_y: Number(my.value), min_cutoff: Number(mc.value), beta: Number(beta.value),
        d_cutoff: num(air.d_cutoff, 1.0), idle_off: Number(idle.value), lost_stop: null, // lost_stop：舊的欄位，存檔時順手拿掉
      }, '已儲存'), 'check'));
      body.append(section('進階'));
      body.append(segmented([['knuckle', '食指根（建議）'], ['palm', '手掌'], ['tip', '指尖']], air.anchor || 'knuckle',
        (k) => put({ anchor: k }, '游標跟著' + { knuckle: '食指根與手掌中心', palm: '手掌中心', tip: '食指尖' }[k]), '游標跟著哪裡'));
      body.append(el('small', 'set-help', '捏、點的時候動的是指尖：跟著食指根，點的時候游標才不會被拖走。'));
      body.append(toggle('停住自動變精準', air.precision !== false, (on) => put({ precision: on }, '已儲存'), '慢慢移的時候走得更少、停住時游標完全不動'));
      body.append(toggle('游標旁的光圈', air.overlay !== false, (on) => put({ overlay: on }, '已儲存'), '看得到接手中、暫停、拖曳、捲動（只有 Windows 畫得出來）'));
      body.append(section('哪隻手'));
      body.append(segmented([['any', '哪隻都可以'], ['left', '左手'], ['right', '右手']], air.hand || 'any',
        (k) => put({ hand: k }, '已儲存'), '哪隻手'));
      body.append(errs);
      lab = { go, state, mx, my, enabled, absolute, shown: null }; // 預覽每一格都讀輸入框：改了還沒存也馬上看得到
      paintState();
    }

    function hotkeyText(air) {
      const keys = air.hotkey || ['ctrl', 'alt', 'm'];
      return keys.length ? keys.map((k) => k.charAt(0).toUpperCase() + k.slice(1)).join('+') : '（沒有快捷鍵）';
    }
    function toggleAir() {
      const on = !(S.air && S.air.active);
      core.api('/api/lab/air-mouse', { on }).then((r) => { S.air = Object.assign({}, S.air || {}, r.air_mouse); paintState(); })
        .catch((e) => core.toast('err', e.message));
    }
    function paintState() {
      if (!lab) return;
      const a = S.air || {};
      const paused = !!(a.active && a.paused);
      const burst = paused && a.hint === 'burst';
      const key = [!!a.active, paused, burst, lab.enabled, !!a.dry_run].join();
      if (key === lab.shown) return;
      lab.shown = key;
      lab.state.textContent = '';
      lab.state.append(el('b', '', burst ? '點太快了，先暫停一下' : paused ? '暫停中：手回到鏡頭前就繼續' : a.active ? '開著：你的食指在控制游標' : lab.enabled ? '關著' : '還沒打開（上面的開關）'),
        el('small', '', a.dry_run ? '這台不是 Windows：只記錄、不會真的動游標' : '只用主螢幕'));
      lab.state.classList.toggle('is-on', !!a.active && !paused);
      lab.state.classList.toggle('is-paused', paused);
      lab.go.textContent = '';
      lab.go.insertAdjacentHTML('afterbegin', core.ICON(a.active ? 'stop' : 'cursor'));
      lab.go.append(a.active ? '停止' : '開始');
      lab.go.classList.toggle('btn-danger', !!a.active);
      lab.go.disabled = !lab.enabled && !a.active;
    }

    // 預覽：鏡頭畫面（虛線框）、中間對到螢幕的那一塊（綠框）、食指尖、右下角的小螢幕＋游標會在哪
    function drawPreview() {
      const cv = document.getElementById('lab-preview');
      if (!cv || !lab) return;
      const { ctx, w, h: hh } = core.fitCanvas(cv);
      ctx.clearRect(0, 0, w, hh);
      const aspect = S.aspect || 4 / 3;
      let fw = w * 0.74, fh = fw / aspect;
      if (fh > hh - 8) { fh = hh - 8; fw = fh * aspect; }
      const ox = 4, oy = (hh - fh) / 2;
      ctx.strokeStyle = 'rgba(255,255,255,.18)';
      ctx.setLineDash([4, 5]);
      ctx.strokeRect(ox + 0.5, oy + 0.5, fw - 1, fh - 1);
      ctx.setLineDash([]);
      const mx = Math.min(0.4, Math.max(0, Number(lab.mx.value) || 0));
      const my = Math.min(0.4, Math.max(0, Number(lab.my.value) || 0));
      ctx.strokeStyle = '#34d399';
      ctx.lineWidth = 2;
      ctx.shadowColor = '#34d399';
      ctx.shadowBlur = 10;
      ctx.strokeRect(ox + fw * mx, oy + fh * my, fw * (1 - 2 * mx), fh * (1 - 2 * my));
      ctx.shadowBlur = 0;
      const hd = (S.hands || [])[0];
      let uv = null;
      if (hd && hd.points && hd.points[8]) {
        // 錨點＝0.6×食指根（第 5 點）＋0.4×手掌中心（第 0、5、9、13、17 點的平均）：游標跟的是它，不是指尖
        const pc = [0, 5, 9, 13, 17].reduce((a, i) => [a[0] + hd.points[i][0] / 5, a[1] + hd.points[i][1] / 5], [0, 0]);
        const x = 0.6 * hd.points[5][0] + 0.4 * pc[0], y = 0.6 * hd.points[5][1] + 0.4 * pc[1];
        const P = hd.points.map(([px, py]) => [ox + px * fw, oy + py * fh]);
        ctx.strokeStyle = 'rgba(244,114,182,.75)';
        ctx.lineWidth = 1.6;
        BONES.forEach(([a, b]) => { ctx.beginPath(); ctx.moveTo(P[a][0], P[a][1]); ctx.lineTo(P[b][0], P[b][1]); ctx.stroke(); });
        ctx.fillStyle = '#fff';
        ctx.beginPath(); ctx.arc(ox + x * fw, oy + y * fh, 5, 0, Math.PI * 2); ctx.fill();
        uv = [Math.min(1, Math.max(0, (x - mx) / (1 - 2 * mx))), Math.min(1, Math.max(0, (y - my) / (1 - 2 * my)))];
      }
      const sw = Math.max(60, w - fw - 20), sh = sw * 9 / 16;
      const sx = w - sw - 4, sy = oy + fh - sh;
      ctx.fillStyle = 'rgba(52,211,153,.08)';
      ctx.fillRect(sx, sy, sw, sh);
      ctx.strokeStyle = '#34d399';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(sx + 0.5, sy + 0.5, sw - 1, sh - 1);
      ctx.fillStyle = 'rgba(214,219,255,.7)';
      ctx.font = '600 11px ' + getComputedStyle(document.body).fontFamily;
      ctx.textAlign = 'left';
      ctx.fillText('主螢幕', sx, sy - 6);
      if (uv && lab.absolute) { // 接著移：游標在哪看的是位移，不是指尖在框裡的位置，就不畫了
        const cx = sx + uv[0] * sw, cy = sy + uv[1] * sh;
        ctx.fillStyle = (S.air && S.air.active) ? '#fbbf24' : '#fff';
        ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + 9, cy + 4); ctx.lineTo(cx + 4, cy + 5); ctx.lineTo(cx + 2, cy + 10); ctx.closePath(); ctx.fill();
      } else if (!uv) {
        ctx.fillStyle = 'rgba(141,146,184,.9)';
        ctx.fillText(core.camOn() ? '把手舉到鏡頭前' : '鏡頭關著', ox + 10, oy + 18);
      }
    }

    return {
      views: { navigation: viewNav, lab: viewLab },
      links: [
        { icon: 'pinch', label: '用手操作工具列', sub: '捏住上下選、快速捏一下進入、左右換頁；加速、食指模式', view: 'navigation' },
        { icon: 'flask', label: '實驗室：空中滑鼠', sub: '測試中 · 手移動電腦的游標；拇指碰食指＝左鍵、碰中指＝右鍵／捲', view: 'lab' },
      ],
      frame(v) {
        if (v.view !== 'lab') { lab = null; return; }
        paintState();
        drawPreview();
      },
      onEvent(ev) { if (ev.type === 'air_mouse') paintState(); },
    };
  };
})();
