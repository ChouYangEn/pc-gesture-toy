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
// 這支不執行任何動作；設定檔來的字（球、選項的名字）一律 textContent。
'use strict';
(function () {
  const STOP_WORD = {
    idle: '很久沒看到手', both_palms: '雙手張開停住', esc: 'Esc', hotkey: '快捷鍵', lock: '手勢鎖鎖上了',
    ui: '', disabled: '設定裡關掉了', shutdown: '', recording: '正在錄手勢', camera: '鏡頭關了',
  };
  const AIR_HINT = { frame: '快出畫面了', region: '到邊了：放下手再回來可以接著移' };

  window.GTNav = function (core) {
    const { S, ICON } = core;
    const el = core.el;
    let hint = null, hintLabel = null, hintWhere = null, pinch = null, banner = null;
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
      words.append(el('b', 'air-banner-title', '空中滑鼠開啟中'), el('small', 'air-banner-how', ''));
      const tag = el('span', 'air-banner-tag', '實驗室 · 測試中');
      const stop = el('button', 'air-banner-stop', '停止');
      stop.type = 'button';
      stop.addEventListener('click', () => stopAir());
      banner.append(ic, words, tag, stop);
      document.body.append(hint, pinch, banner);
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
      if (info.zone === 'stack') return '選項 ' + (info.index + 1) + '／' + info.count;
      if (info.kind === 'hide') return '最下面';  // 球那一排最後一站：「收起」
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
        node.classList.remove('nav-tick', 'nav-tick-up', 'nav-tick-down');
        void node.offsetWidth;
        node.classList.add('nav-tick', dir < 0 ? 'nav-tick-up' : 'nav-tick-down');
      }
      hint.classList.remove('is-tick'); void hint.offsetWidth; hint.classList.add('is-tick');
    }
    function begin(ev) {
      clearTimeout(endTimer);
      active = true;
      hand = ev.hand;
      document.body.classList.add('is-nav');
      const L = layout();
      showHint(L && L.navInfo ? L.navInfo() : null);
    }
    function finish(delay) {
      active = false;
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
        case 'move': tick(L.nav('move', ev.delta), ev.delta); break;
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

    // 捏的指示：貼在焦點那一格的左邊；那隻手捏住時收緊
    function placePinch() {
      if (!pinch) return;
      const on = (active || performance.now() < pointUntil) && S.visible && !document.body.classList.contains('is-strip');
      pinch.classList.toggle('is-on', on);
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
      const paused = on && !!S.air.paused;
      const hint = on ? AIR_HINT[S.air.hint] || '' : '';
      document.body.classList.toggle('is-airmouse', on);
      document.body.classList.toggle('is-airpaused', paused);
      if (!banner) return;
      banner.hidden = !on;
      banner.classList.toggle('is-paused', paused);
      banner.classList.toggle('is-hint', !!hint);
      banner.querySelector('.air-banner-icon').innerHTML = ICON(paused ? 'pause' : 'cursor');
      banner.querySelector('.air-banner-title').textContent = !paused ? '空中滑鼠開啟中'
        : S.air.hint === 'burst' ? '點太快了，先暫停一下' : '暫停中：手回到鏡頭前就繼續';
      const keys = S.air.hotkey ? S.air.hotkey.split(' + ').map((k) => k.charAt(0).toUpperCase() + k.slice(1)).join('+') : '';
      banner.querySelector('.air-banner-how').textContent = hint
        || '停下來：Esc' + (keys ? '、' + keys : '') + '、雙手張開停住' + (S.air.dry_run ? ' · 這台只記錄、不真的動游標' : '');
    }
    function stopAir() {
      core.api('/api/lab/air-mouse', { on: false }).then((r) => setAir(r.air_mouse)).catch((e) => core.toast('err', e.message));
    }
    function onAir(ev) {
      ensure();
      if (ev.op === 'refused') { core.toast('err', ev.message || '空中滑鼠開不了'); return; }
      if (ev.state) setAir(ev.state);
      else if ('active' in ev) setAir({ active: !!ev.active, paused: !!ev.paused, hint: ev.hint || '' }); // pause／resume／hint 也是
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
})();
