// 第一次啟動的導覽（**P11**；v040-experience.md 5.1）：四張卡、每張一件事、一顆主要的鍵、右上角永遠有「跳過」，
// **沒有鏡頭也走得完**，≤ 60 秒（SECONDS 是每一張的預算；tests/test_history.py 加總、e2e 真的走一次並計時）。
//
//   1 這是你的啟動器（球、鍵盤）  2 怎麼叫它出來（碰邊、快捷鍵、手勢；鏡頭開著可以當場試）
//   3 你的工具列（P5 的 kitsChooser：要放哪幾組）  4 鏡頭是選配的＋隱私（開不開鏡頭、要不要記下你做過什麼）
//
// 只有全新的設定資料夾會自己出現（server 說的：/api/state 的 history.onboarding.show——種子的 [kits] choose、onboarding.json）；
// 升級的人不會被打斷。設定 →「說明與導覽」→「再看一次導覽」（help.js 叫 core.parts.call('openOnboarding')）。
// 導覽開著時 server 讓手勢只顯示、不執行（POST /api/history/onboarding {op: open}；關掉、走完、跳過都告訴它）。
// 第一次的「要放哪幾組」由這裡接手（kitsFirstRun() 回 true，P5 就不自己跳出來問）；跳過或沒選＝照種子的預設（kits_choose）。
//
// 掛載點：applyState、onEvent、onKey（開著時每一個鍵都是導覽的）、kitsFirstRun、openOnboarding；畫面放在 core.layer()。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'onboarding',
  make(core) {
    const { el, api, toast, ICON, S } = core;
    const SECONDS = [10, 15, 20, 15];
    const TITLES = ['這是你的啟動器', '怎麼叫它出來', '你的工具列', '鏡頭是選配的'];
    const MODES = [['session', '只在這次開著時'], ['keep', '一直記著'], ['off', '不要記']];
    const SUMMON = ['ui.show', 'ui.toggle'];
    let ob = null;        // 開著：{root, card, step, fresh, back, chosen, saw}
    let finished = false; // 這一頁已經走完／跳過了（重新連上時的 applyState 不要又跳出來）
    let timer = 0;

    const info = () => ((S.state || {}).history || {}).onboarding || {};
    const due = () => !!info().show && !finished;
    const post = (op, step) => api('/api/history/onboarding', step === undefined ? { op } : { op, step }).catch(() => ({}));
    function writeOps(ops, okText) {
      return api('/api/settings').then((s) => api('/api/settings/apply', { rev: s.rev, ops }))
        .then(() => { if (okText) toast('ok', okText); return true; })
        .catch((e) => { toast('err', '沒有存：' + e.message); return false; });
    }
    function button(label, cls, onClick, icon) {
      const b = el('button', 'btn ' + (cls || ''));
      b.type = 'button';
      if (icon) b.insertAdjacentHTML('afterbegin', ICON(icon));
      b.append(document.createTextNode(label));
      b.addEventListener('click', onClick);
      return b;
    }
    function line(icon, ...nodes) {
      const li = el('li', 'gd-ob-line');
      const ic = el('span', 'gd-ob-line-icon');
      ic.innerHTML = ICON(icon);
      const t = el('span', 'gd-ob-line-text');
      nodes.forEach((n) => t.append(typeof n === 'string' ? document.createTextNode(n) : n));
      li.append(ic, t);
      return li;
    }
    function camWord() {
      const st = (S.camera || {}).state;
      if (st === 'starting') return '鏡頭啟動中…';
      if (core.camOn()) return '鏡頭開著';
      if (st === 'unavailable') return '鏡頭套件還沒裝（按「開鏡頭」一鍵安裝）';
      if (st === 'error') return '鏡頭開不了' + ((S.camera || {}).message ? '：' + S.camera.message : '');
      return '鏡頭關著';
    }

    // ---------------------------------------------------------------- 四張卡
    function cardWhat(body) {
      body.append(el('p', 'gd-ob-lead', '右邊每一顆球是一組工具：點一下打開、再點一下執行。'));
      const rail = el('div', 'gd-ob-rail');
      rail.setAttribute('aria-label', '你現在的球');
      ((S.config || {}).launcher || []).slice(0, 5).forEach((id) => {
        const a = ((S.config || {}).actions || {})[id];
        if (!a) return;
        const o = el('span', 'gd-ob-orb');
        o.style.setProperty('--c', a.color || '#7c5cff');
        o.append(core.iconNode(a, 'gd-ob-orb-icon'), el('small', '', a.label));
        rail.append(o);
      });
      if (rail.childElementCount) body.append(rail);
      const keys = el('ul', 'gd-ob-lines');
      keys.append(
        line('keyboard', core.keycaps(['←'], 'gd-ob-keys'), ' 打開　', core.keycaps(['↑'], 'gd-ob-keys'), core.keycaps(['↓'], 'gd-ob-keys'),
          ' 選　', core.keycaps(['Enter'], 'gd-ob-keys'), ' 執行'),
        line('back', core.keycaps(['Esc'], 'gd-ob-keys'), ' 退回／收起　', core.keycaps(['1'], 'gd-ob-keys'), '～',
          core.keycaps(['9'], 'gd-ob-keys'), ' 直接執行第幾個'),
      );
      body.append(keys, el('p', 'gd-ob-note', '它不會自己做任何事：只有你按了、比了才會執行。'));
    }
    function cardSummon(body) {
      body.append(el('p', 'gd-ob-lead', '它平常縮在螢幕右邊。這三種都叫得出來：'));
      const hot = (S.config || {}).summon_hotkey || [];
      const pause = window.GTIndicator && window.GTIndicator.pauseHow ? window.GTIndicator.pauseHow(S.config, false) : '雙手張開停住就暫停';
      const ul = el('ul', 'gd-ob-lines');
      ul.append(
        line('cursor', '滑鼠推到螢幕最右邊，停一下'),
        hot.length ? line('keyboard', core.keycaps(hot, 'gd-ob-keys'), '（任何時候都可以）')
          : line('keyboard', '全域快捷鍵（設定 → 操作與按鍵）'),
        line('hand', '張開手掌停一下（圈圈跑滿），再往上滑（鏡頭開著時）'),
        line('pause', '想讓手勢全部休息：' + pause),
      );
      body.append(ul);
      const tryBox = el('div', 'gd-ob-try');
      tryBox.setAttribute('role', 'status');
      ob.tryBox = tryBox;
      paintTry();
      body.append(tryBox);
    }
    function paintTry() {
      const box = ob && ob.tryBox;
      if (!box) return;
      box.textContent = '';
      box.dataset.ok = ob.saw ? 'true' : 'false';
      const ic = el('span', 'gd-ob-try-icon');
      ic.innerHTML = ICON(ob.saw ? 'check' : core.camOn() ? 'hand' : 'camera');
      const t = el('span', '', ob.saw ? '看到了！就是這樣：這個手勢隨時可以把啟動器叫出來。'
        : core.camOn() ? '現在試試：張開手掌停一下、往上滑（導覽開著時只顯示、不會真的執行）。'
          : '鏡頭關著也沒關係：最後一張可以打開它。滑鼠、鍵盤現在就能用。');
      box.append(ic, t);
    }
    function cardKits(body) {
      const box = el('div', 'gd-ob-kits');
      ob.kitBox = box;
      body.append(box);
      core.parts.call('kitsChooser', box, () => {   // P5：勾好了寫進設定（kits_choose）→ 下一張
        if (!ob) return;
        ob.chosen = true;
        go(3);
      });
      body.append(el('p', 'gd-ob-note', '之後隨時加、隨時拿掉：設定 → 內建工具組。'));
    }
    function cardCamera(body) {
      body.append(el('p', 'gd-ob-lead', '沒有鏡頭也全部能用：滑鼠、鍵盤都可以。開鏡頭之後，用手就能叫出它、選工具。'));
      const priv = el('div', 'gd-ob-private');
      const pi = el('span', 'gd-ob-line-icon');
      pi.innerHTML = ICON('shield');
      priv.append(pi, el('span', '', '影像只在這台電腦的記憶體裡：不存檔、不上傳，畫面上只看得到你手的 21 個點。'));
      body.append(priv);
      const cam = el('div', 'gd-ob-cam');
      const word = el('b', 'gd-ob-cam-word', camWord());
      ob.camWord = word;
      const on = button('開鏡頭', 'btn-small gd-ob-cam-on', () => {
        if (!core.camOn()) core.toggleCamera();
        ob.camChoice = 'on';
        paintCam();
      }, 'camera');
      const off = button('先不要，用鍵盤滑鼠就好', 'btn-small btn-ghost gd-ob-cam-off', () => {
        if (core.camOn()) core.toggleCamera();
        if (ob.camChoice !== 'off') writeOps([{ op: 'set_section', section: 'camera', values: { enabled: false } }]);
        ob.camChoice = 'off';
        paintCam();
      });
      ob.camButtons = [on, off];
      const row = el('div', 'gd-ob-row');
      row.append(on, off);
      cam.append(word, row);
      body.append(cam);
      paintCam();
      body.append(el('p', 'gd-ob-q', '要記下你做過什麼嗎？（「最近」與「剛剛發生什麼」）'));
      const cur = ((S.config || {}).privacy || {}).history || 'session';
      const seg = el('div', 'gd-ob-seg');
      seg.setAttribute('role', 'radiogroup');
      seg.setAttribute('aria-label', '要記下你做過什麼嗎？');
      MODES.forEach(([k, label]) => {
        const b = el('button', 'gd-ob-seg-btn', label);
        b.type = 'button';
        b.dataset.mode = k;
        b.setAttribute('role', 'radio');
        b.setAttribute('aria-checked', k === cur ? 'true' : 'false');
        b.addEventListener('click', () => {
          if (b.getAttribute('aria-checked') === 'true') return;
          seg.querySelectorAll('.gd-ob-seg-btn').forEach((x) => x.setAttribute('aria-checked', x === b ? 'true' : 'false'));
          writeOps([{ op: 'set_section', section: 'privacy', values: { history: k } }], '紀錄：' + label);
        });
        seg.append(b);
      });
      body.append(seg, el('p', 'gd-ob-note', '「只在這次開著時」關掉就清掉、不寫進硬碟。之後在 設定 → 紀錄與隱私 隨時改、隨時清。'));
    }
    function paintCam() {
      if (!ob || !ob.camWord) return;
      ob.camWord.textContent = camWord();
      const [on, off] = ob.camButtons;
      on.setAttribute('aria-pressed', core.camOn() || ob.camChoice === 'on' ? 'true' : 'false');
      off.setAttribute('aria-pressed', ob.camChoice === 'off' ? 'true' : 'false');
    }
    const CARDS = [cardWhat, cardSummon, cardKits, cardCamera];

    // ---------------------------------------------------------------- 開、換、關
    function render() {
      const { card, step } = ob;
      card.textContent = '';
      card.dataset.step = String(step);
      ob.tryBox = ob.kitBox = ob.camWord = null;
      const head = el('header', 'gd-ob-head');
      const dots = el('span', 'gd-ob-dots');
      dots.setAttribute('role', 'img');
      dots.setAttribute('aria-label', '第 ' + (step + 1) + '／' + CARDS.length + ' 張');
      CARDS.forEach((_c, i) => { const d = el('span', 'gd-ob-dot'); if (i <= step) d.classList.add('is-on'); dots.append(d); });
      const skip = button('跳過', 'btn-small btn-ghost gd-ob-skip', () => finish('skip'));
      skip.setAttribute('aria-label', '跳過導覽');
      head.append(dots, el('span', 'gd-ob-count', (step + 1) + '／' + CARDS.length), skip);
      const title = el('h2', 'gd-ob-title', TITLES[step]);
      title.id = 'gd-ob-title';
      const body = el('div', 'gd-ob-body');
      CARDS[step](body);
      const foot = el('footer', 'gd-ob-foot');
      if (step > 0) foot.append(button('上一步', 'btn-ghost gd-ob-back', () => go(step - 1)));
      foot.append(el('span', 'gd-ob-gap'));
      const last = step === CARDS.length - 1;
      const next = button(last ? '開始用' : '下一步', 'btn-primary gd-ob-next', () => (last ? finish('done') : step === 2 ? commitKits() : go(step + 1)),
        last ? 'check' : null);
      foot.append(next);
      card.append(head, title, body, foot);
      setTimeout(() => { if (ob && ob.card === card && card.contains(next)) next.focus({ preventScroll: true }); }, 30);
    }
    // 第 3 張按「下一步」：勾的跟現在開著的一樣（再看一次導覽時）就不寫；第一次一定寫（拿掉 [kits] choose）
    function commitKits() {
      const box = ob.kitBox;
      const go3 = box && box.querySelector('.kit-chooser-go');
      const picked = box ? [...box.querySelectorAll('.kit-pick input:checked')].map((i) => i.value) : [];
      const now = ((S.config || {}).kits || {}).enabled || [];
      if (go3 && (ob.fresh || picked.join() !== now.join())) { go3.click(); return; }   // kits.js 寫完會叫 done → 第 4 張
      if (!go3 && ob.fresh && !ob.chosen) writeOps([{ op: 'kits_choose' }]).then((ok) => { if (ok && ob) ob.chosen = true; });
      go(3);
    }
    function go(step) {
      if (!ob) return;
      ob.step = Math.max(0, Math.min(CARDS.length - 1, step));
      if (ob.fresh) post('step', ob.step);
      render();
    }
    function open(rerun) {
      if (ob) return;
      clearTimeout(timer);
      const fresh = !finished && !!info().show;
      const root = el('div', 'gd-ob');
      root.setAttribute('role', 'dialog');
      root.setAttribute('aria-modal', 'true');
      root.setAttribute('aria-labelledby', 'gd-ob-title');
      const card = el('section', 'gd-ob-card');
      root.append(card);
      core.layer().append(root);
      document.body.classList.add('has-gd-ob');
      const start = fresh && !rerun ? Math.min(CARDS.length - 1, Math.max(0, info().step || 0)) : 0;
      ob = { root, card, step: start, fresh, back: document.activeElement, chosen: false, saw: false, camChoice: '' };
      post('open');
      render();
    }
    function finish(kind) {
      const o = ob;
      if (!o) return;
      ob = null;
      finished = finished || o.fresh;
      o.root.remove();
      document.body.classList.remove('has-gd-ob');
      if (o.fresh) post(kind === 'skip' ? 'skip' : 'done', o.step); else post('close');
      // 第一次：沒選過要放哪幾組＝照種子的預設（只拿掉 [kits] choose）
      if (o.fresh && !o.chosen && ((S.state || {}).kits || {}).choose) writeOps([{ op: 'kits_choose' }]);
      if (o.back && o.back.focus && document.contains(o.back)) o.back.focus({ preventScroll: true });
      if (kind === 'done') setTimeout(() => core.parts.call('openSheet'), 300);  // 5.1：結束後打開「現在可以做什麼」一次（P10）
    }

    return {
      applyState() {
        if (ob || !due()) return;
        clearTimeout(timer);
        timer = setTimeout(() => { if (!ob && due()) open(false); }, 400);
      },
      onEvent(ev) {
        if (!ob) return;
        if (ev.type === 'gesture' && ob.step === 1 && !ob.saw
          && (SUMMON.indexOf(ev.action) >= 0 || /\.swipe_up$/.test(ev.gesture || ''))) {
          ob.saw = true;
          paintTry();
        } else if (ev.type === 'camera') {
          if (ob.step === 1) paintTry();
          if (ob.step === 3) paintCam();
        }
      },
      onKey(e) {
        if (!ob) return false;
        const t = e.target;
        const inControl = t && t.closest && t.closest('button, input, label, select, textarea, a');
        if (e.key === 'Escape') { e.preventDefault(); finish('skip'); return true; }
        if (!inControl && e.key === 'Enter') { e.preventDefault(); ob.card.querySelector('.gd-ob-next').click(); return true; }
        if (!inControl && e.key === 'ArrowRight' && ob.step < CARDS.length - 1 && ob.step !== 2) { e.preventDefault(); go(ob.step + 1); return true; }
        if (!inControl && e.key === 'ArrowLeft' && ob.step > 0) { e.preventDefault(); go(ob.step - 1); return true; }
        return true;   // 開著時每一個鍵都是導覽的（數字鍵、逗號、C 不會跑到後面的啟動器）；Tab、空白照瀏覽器的預設
      },
      kitsFirstRun() { return due(); },
      openOnboarding() { open(true); },
    };
  },
});
