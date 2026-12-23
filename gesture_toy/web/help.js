// 說明（**P11**；v040-experience.md 5.3、5.4）：狀態球旁邊的「?」、設定的「說明與導覽」（小抄、再看一次導覽、「不順嗎？」）。
//
// - 「?」：放在右邊那一排、狀態球的右邊（#o-rail 裡；orbs.js 是 P4 的，這裡只放自己的一顆鈕、不動它的元素）。
//   點了打開「現在可以做什麼」（小抄是 P10 的：core.parts.call('openSheet')；鍵盤的 ? 也是它）。
// - 設定 →「說明與導覽」：小抄、再看一次導覽（onboarding.js 的 openOnboarding）、「不順嗎？」的症狀表——每一列一顆鍵直接做那件事
//   （trial-week.md「不順的時候調哪裡」變成按鈕）；改設定一律走設定畫面的 h.save（同一個驗證器、版本、備份）。
// 掛載點：applyState、settings(h)。設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
// 這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'help',
  make(core) {
    const { el, ICON, toast } = core;
    const STRICTER = { easy: 'normal', normal: 'strict' };
    const SENSE = { easy: '容易', normal: '一般', strict: '嚴格' };
    let h = null;

    function button(label, cls, onClick, icon) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (icon) b.insertAdjacentHTML('afterbegin', ICON(icon));
      b.append(document.createTextNode(label));
      b.addEventListener('click', onClick);
      return b;
    }
    const sheet = () => core.parts.call('openSheet');

    // ---------------------------------------------------------------- 狀態球旁邊的「?」
    function mountBall() {
      const rail = document.querySelector('#o-rail');
      if (!rail || rail.querySelector('#gd-help-btn')) return;
      const b = el('button', 'gd-help-btn', '?');
      b.type = 'button';
      b.id = 'gd-help-btn';
      b.setAttribute('aria-label', '說明：現在可以做什麼');
      b.title = '現在可以做什麼（?）';
      b.addEventListener('click', (e) => { e.stopPropagation(); sheet(); });
      rail.insertBefore(b, rail.querySelector('#o-orbs'));
    }

    // ---------------------------------------------------------------- 設定：說明與導覽
    function sec(name) { return (((h.snap() || {}).sections || {})[name]) || {}; }
    function symptom(list, says, fix, note) {
      const li = el('li', 'set-item is-static gd-symptom');
      const t = el('span', 'set-item-text');
      t.append(el('b', '', says));
      if (note) t.append(el('small', '', note));
      li.append(t, fix);
      list.append(li);
    }
    function put(section, values, okText) {
      return h.save([{ op: 'set_section', section, values }], okText).then((ok) => { if (ok) h.render(); });
    }
    function viewHelp() {
      h.setTitle('說明與導覽');
      const body = h.body;
      const intro = el('div', 'set-card set-intro');
      intro.append(el('b', '', '不用記：忘了就按 ?'),
        el('small', '', '「現在可以做什麼」從你現在的設定算出來（只列開著的），所以永遠是對的。導覽不到一分鐘，沒有鏡頭也走得完。'));
      body.append(intro);
      const row = el('div', 'set-row gd-help-row');
      row.append(
        button('現在可以做什麼', 'btn-small btn-primary gd-help-sheet', sheet, 'keyboard'),
        button('再看一次導覽', 'btn-small gd-help-tour', () => core.parts.call('openOnboarding'), 'book'),
        button('練習場', 'btn-small btn-ghost', () => core.openPanel('practice'), 'target'),
      );
      body.append(row);

      body.append(h.section('不順嗎？'));
      const list = el('ol', 'set-list gd-symptoms');
      symptom(list, '揮了沒反應', button('看剛剛為什麼沒成', 'btn-small', () => h.go({ view: 'gd-log' }), 'clock'),
        '每一次沒滑成、觸發了卻沒執行，都記了原因');
      const sense = sec('gestures').sensitivity || 'easy';
      const duller = button('全部調鈍一級', 'btn-small', () => put('gestures', { sensitivity: STRICTER[sense] },
        '滑動的靈敏度：' + SENSE[STRICTER[sense]]), 'minus');
      duller.disabled = !STRICTER[sense];
      symptom(list, '一直誤觸', duller, '滑動現在是「' + (SENSE[sense] || sense) + '」' + (STRICTER[sense] ? '' : '（已經是最嚴格的了）')
        + '；單一個手勢在「剛剛發生什麼」那一列調');
      const mirror = sec('camera').mirror !== false;
      symptom(list, '左右相反', button('換過來', 'btn-small', () => put('camera', { mirror: !mirror },
        mirror ? '不鏡像了（你往右，畫面往左）' : '鏡像了（自拍視角）'), 'refresh'),
      '現在：' + (mirror ? '自拍視角（你往右，畫面也往右）' : '不鏡像'));
      const dock = (sec('app').dock) || 'edge';
      const tray = button('改成藏到系統匣', 'btn-small', () => put('app', { dock: 'tray' }, '收起時藏到系統匣'), 'sidebar');
      tray.disabled = dock === 'tray';
      symptom(list, '它擋到我了', tray, dock === 'tray' ? '已經是藏到系統匣了' : '收起時不留右邊那一條；用快捷鍵或手勢叫出來');
      const cam = button(core.camOn() ? '鏡頭開著' : '開鏡頭試試', 'btn-small', () => core.toggleCamera(), 'camera');
      cam.disabled = core.camOn();
      symptom(list, '鏡頭開不了', cam, '被別的程式（視訊會議）用著時會說，關掉那個程式之後會自己再試');
      symptom(list, '叫不出來', button('到練習場看看', 'btn-small', () => core.openPanel('practice'), 'target'),
        '看得到偵測到什麼、差多少；不會真的執行');
      body.append(list);
      body.append(el('small', 'set-help', '錯誤訊息只說發生什麼、為什麼、下一步按哪裡；英文的錯誤原文只進 log（log 只寫 id）。'));
    }

    return {
      applyState() { mountBall(); },
      settings(hh) {
        h = hh;
        return {
          links: [{ icon: 'book', label: '說明與導覽', sub: '現在可以做什麼、再看一次導覽、不順嗎？', view: 'gd-help' }],
          views: { 'gd-help': viewHelp },
        };
      },
      openHelp() { if (!core.openSettings) toast('err', '設定打不開'); else core.openSettings({ view: 'gd-help' }); },
    };
  },
});
