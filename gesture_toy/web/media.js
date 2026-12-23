// 媒體控制（gesture_toy/media）的畫面：媒體球上的「正在播放」、選單最上面的一張「正在播放」卡片。
//
//   狀態從 GET /api/media 拿一次（app.js 的 applyState 叫 start()），之後跟著 server 推的 media 事件走
//   （Windows 的媒體控制有變化才推，不輪詢；卡片開著時另外每 15 秒補拿一次，時間軸在這裡自己往前算）。
//
//   媒體球：server 說哪幾顆是（indicator.orbs：選項裡有媒體動作或媒體鍵的選單，不認 id），
//   在播＝三條會跳的等化器＋一圈很淡的光；暫停＝靜止的暫停記號；沒東西＝原本的樣子。
//   收起成右邊一條時：在播的話下面一個小點。prefers-reduced-motion：一樣的記號，但都不動。
//
//   卡片：縮圖、標題、哪個程式、時間軸（點一下跳過去）、上一首／倒退／播放暫停／快轉／下一首、速度、換控制的播放器。
//   按鈕走 POST /api/media/command（只有固定的 op 與數字）；換播放器走 POST /api/media/target。
//   「略過」：YouTube 自己出現「略過」按鈕時才亮（卡片開著、有 YouTube 時每 1.5 秒問一次 GET /api/media/skip，只看不按），
//   按了＝POST /api/media/command {"op": "press_skip"}：替你按 YouTube 那顆按鈕，廣告照樣先播到可以略過。
//   只有快捷鍵做得到的按鈕標一個小點（會短暫切到那個視窗）；都做不到的按鈕是灰的。
//
// 設定檔與播放器來的字一律 textContent；innerHTML 只放 icons.js 的圖示。
'use strict';
(function () {
  const STATES = ['playing', 'paused', 'none'];

  // ---------------------------------------------------------------- 純函式（tests/test_media_web.py 用 node 跑）
  // 一個狀態 → 球上要加的 class。reduce＝prefers-reduced-motion：記號一樣，但不動
  function orbClasses(state, reduce) {
    if (state === 'playing') return reduce ? ['m-playing', 'm-static'] : ['m-playing'];
    if (state === 'paused') return ['m-paused'];
    return [];
  }
  // 整份狀態 → 每顆媒體球的 class、body 的 data-media（收起時的小點）
  function paintPlan(snap, reduce) {
    const ind = (snap && snap.indicator) || {};
    const state = STATES.includes(ind.state) ? ind.state : 'none';
    const orbs = {};
    (ind.orbs || []).forEach((id) => { orbs[id] = orbClasses(state, reduce); });
    return { state, orbs, app: ind.app || '', name: ind.name || '' };
  }
  function clock(sec) {
    if (sec === null || sec === undefined || !isFinite(sec)) return '';
    const s = Math.max(0, Math.round(sec));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = String(s % 60).padStart(2, '0');
    return h ? h + ':' + String(m).padStart(2, '0') + ':' + r : m + ':' + r;
  }
  function isMediaMenu(menu, snap) {
    if (!menu || menu.type !== 'menu') return false;
    const orbs = (snap && snap.indicator && snap.indicator.orbs) || [];
    return orbs.includes(menu.id) || (menu.items || []).some((id) => /^media\./.test(id));
  }

  // ---------------------------------------------------------------- 狀態
  let core = null;
  let snap = null;
  let gotAt = 0;          // 拿到 snap 的時間（performance.now）：時間軸從這裡往前算
  let fetching = null;
  let lastStart = -Infinity;
  let card = null;        // 現在畫著的卡片 {root, …}；選單關了它就不在頁面上了
  let thumbKey = null;
  let thumbUrl = null;
  let ticker = null;
  let poller = null;
  let skipper = null;
  let skipAvail = false;
  let observer = null;
  let busy = false;

  const reduce = () => !!(core && core.reduceMotion && core.reduceMotion.matches);
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };

  function start(c) {
    core = c;
    watchRail();
    const now = performance.now();
    if (fetching) return fetching;
    if (now - lastStart < 1500) return Promise.resolve(snap);
    lastStart = now;
    fetching = core.api('/api/media')
      .then((s) => { apply(s); return s; })
      .catch(() => snap)
      .finally(() => { fetching = null; });
    return fetching;
  }

  function onEvent(ev, c) {
    if (c) core = c;
    if (!ev || ev.type !== 'media') return;
    apply(ev);
  }

  function apply(s) {
    snap = s;
    gotAt = performance.now();
    paint();
    if (card && card.root.isConnected) fill();
  }

  // ---------------------------------------------------------------- 媒體球
  const ALL = ['m-playing', 'm-paused', 'm-static'];
  function decorate(slot, classes) {
    ALL.forEach((k) => slot.classList.toggle(k, classes.includes(k)));
    let eq = slot.querySelector(':scope > .m-eq');
    if (!classes.length) { if (eq) eq.remove(); const r = slot.querySelector(':scope > .m-ring'); if (r) r.remove(); return; }
    if (!eq) {
      eq = el('span', 'm-eq');
      eq.setAttribute('aria-hidden', 'true');
      eq.append(el('i'), el('i'), el('i'));
      const ring = el('span', 'm-ring');
      ring.setAttribute('aria-hidden', 'true');
      slot.append(ring, eq);
    }
  }
  function paint() {
    const plan = paintPlan(snap, reduce());
    document.body.dataset.media = plan.state;
    document.querySelectorAll('.o-slot[data-id]').forEach((slot) => {
      decorate(slot, plan.orbs[slot.dataset.id] || []);
    });
  }
  // 球是 orbs.js 重畫的（設定改了、版面換了）：重畫完再掛一次
  function watchRail() {
    if (observer) return;
    const rail = document.getElementById('o-orbs');
    if (!rail || !window.MutationObserver) return;
    observer = new MutationObserver(() => { if (snap) paint(); });
    observer.observe(rail, { childList: true });
    if (core && core.reduceMotion && core.reduceMotion.addEventListener) {
      core.reduceMotion.addEventListener('change', () => { if (snap) paint(); });
    }
  }

  // ---------------------------------------------------------------- 卡片
  const BUTTONS = [
    ['prev', 'prev', '上一首'],
    ['seek_back', 'arrow-left', '倒退'],
    ['play_pause', 'play-pause', '播放／暫停'],
    ['seek_forward', 'arrow-right', '快轉'],
    ['next', 'next', '下一首'],
  ];

  function mount(c, menu, head) {
    core = c;
    if (!isMediaMenu(menu, snap)) {
      if (!snap) start(c).then(() => { if (isMediaMenu(menu, snap) && head.isConnected) mount(c, menu, head); });
      return;
    }
    if (head.querySelector('.m-card')) return;
    const root = el('div', 'm-card');
    root.setAttribute('role', 'group');
    root.setAttribute('aria-label', '正在播放');
    const top = el('div', 'm-top');
    const art = el('div', 'm-art');
    const img = el('img', 'm-img');
    img.alt = '';
    img.hidden = true;
    art.append(img);
    const words = el('div', 'm-words');
    const title = el('b', 'm-title');
    const sub = el('small', 'm-sub');
    words.append(title, sub);
    top.append(art, words);

    const bar = el('div', 'm-bar');
    const track = el('button', 'm-track');
    track.type = 'button';
    track.setAttribute('aria-label', '時間軸：點一下跳過去');
    const fillEl = el('span', 'm-fill');
    track.append(fillEl);
    const time = el('span', 'm-time');
    bar.append(track, time);
    track.addEventListener('click', (e) => {
      const cur = snap && snap.current;
      if (!cur || !cur.duration || !(cur.caps && cur.caps.seek)) return;
      const r = track.getBoundingClientRect();
      const x = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
      command('seek_to', Math.round(x * cur.duration * 10) / 10);
    });

    const keys = el('div', 'm-keys');
    const btns = {};
    BUTTONS.forEach(([op, icon, label]) => {
      const b = el('button', 'm-btn' + (op === 'play_pause' ? ' is-main' : ''));
      b.type = 'button';
      b.innerHTML = ICON(icon);
      b.setAttribute('aria-label', label);
      b.addEventListener('click', () => command(op));
      btns[op] = b;
      keys.append(b);
    });
    const speed = el('div', 'm-speed');
    [['slower', 'minus', '減速'], ['speed_reset', null, '正常速度'], ['faster', 'plus', '加速']].forEach(([op, icon, label]) => {
      const b = el('button', 'm-btn m-small' + (icon ? '' : ' m-rate'));
      b.type = 'button';
      if (icon) b.innerHTML = ICON(icon);
      else b.textContent = '1×';
      b.setAttribute('aria-label', label);
      b.addEventListener('click', () => command(op));
      btns[op] = b;
      speed.append(b);
    });
    keys.append(speed);

    const foot = el('div', 'm-foot');
    const lab = el('label', 'm-target');
    lab.append(el('span', '', '控制'));
    const sel = el('select', 'm-select');
    sel.setAttribute('aria-label', '控制哪一個播放器');
    sel.addEventListener('change', () => target(sel.value));
    lab.append(sel);
    const note = el('span', 'm-note');
    note.setAttribute('aria-live', 'polite');
    const skip = el('button', 'm-skipbtn', '略過');
    skip.type = 'button';
    skip.hidden = true;
    skip.setAttribute('aria-label', '按 YouTube 的「略過」');
    skip.addEventListener('click', () => command('press_skip').then(() => { skipAvail = false; paintSkip(); pollSkip(); }));
    foot.append(lab, skip, note);

    root.append(top, bar, keys, foot);
    const sub0 = head.querySelector('.o-stack-sub');
    if (sub0 && sub0.nextSibling) head.insertBefore(root, sub0.nextSibling);
    else head.append(root);
    card = { root, img, title, sub, fillEl, time, track, btns, sel, note, skip };
    fill();
    keepTicking();
    if (!snap) start(c);
  }

  function ICON(name) { return core && core.ICON ? core.ICON(name) : ''; }

  function position() {
    const cur = snap && snap.current;
    if (!cur || cur.position === null || cur.position === undefined) return null;
    let pos = cur.position;
    if (cur.status === 'playing') pos += ((performance.now() - gotAt) / 1000) * (cur.rate || 1);
    return cur.duration ? Math.min(pos, cur.duration) : pos;
  }

  function tick() {
    if (!card || !card.root.isConnected) return;
    const cur = snap && snap.current;
    const pos = position();
    const dur = cur && cur.duration;
    card.fillEl.style.transform = 'scaleX(' + (pos !== null && dur ? Math.min(1, pos / dur) : 0) + ')';
    card.time.textContent = pos !== null ? clock(pos) + (dur ? ' / ' + clock(dur) : '') : '';
  }

  function keepTicking() {
    if (!ticker) {
      ticker = setInterval(() => {
        if (!card || !card.root.isConnected) {
          clearInterval(ticker); ticker = null; clearInterval(poller); poller = null; clearInterval(skipper); skipper = null;
          return;
        }
        tick();
      }, 1000);
    }
    if (!skipper) {
      skipper = setInterval(pollSkip, 1500);
      pollSkip();
    }
    if (!poller) {
      poller = setInterval(() => { if (card && card.root.isConnected && !document.hidden) start(core); }, 15000);
    }
  }

  function fill() {
    const c = card;
    if (!c || !snap) return;
    const cur = snap.current;
    c.root.classList.toggle('is-empty', !cur || cur.source !== 'smtc');
    c.root.dataset.state = (cur && cur.status) || 'none';
    if (cur && cur.source === 'smtc') {
      c.title.textContent = cur.title || '（沒有標題）';
      c.sub.textContent = [cur.artist, cur.name].filter(Boolean).join(' · ');
    } else if (cur) {
      c.title.textContent = cur.name;
      c.sub.textContent = cur.source === 'window' ? '只能用快捷鍵控制（沒有註冊到 Windows 的媒體控制）' : '現在沒有在播放';
    } else {
      c.title.textContent = '現在沒有在播放的東西';
      c.sub.textContent = snap.available ? 'Chrome、Spotify… 播一下就會出現在這裡' : (snap.reason || '');
    }
    // 按鈕：Windows 的媒體控制做得到＝一般；只有快捷鍵做得到＝標一個小點；都不行＝灰的
    Object.entries(c.btns).forEach(([op, b]) => {
      const o = (snap.ops || {})[op] || {};
      const can = !!(o.native || o.keys || o.media_key);
      b.disabled = !can || busy;
      b.classList.toggle('is-keys', !o.native && !!o.keys);
      const label = b.getAttribute('aria-label');
      b.title = !can ? label + '：這個播放器不接受' : (!o.native && o.keys ? label + '（用快捷鍵：會短暫切到那個視窗）' : label);
    });
    const play = c.btns.play_pause;
    play.innerHTML = ICON(cur && cur.status === 'playing' ? 'pause' : 'play-pause');
    c.btns.speed_reset.textContent = (cur && cur.rate ? Number(cur.rate.toFixed(2)) : 1) + '×';
    c.track.disabled = !(cur && cur.duration && cur.caps && cur.caps.seek);
    paintSkip();
    // 換播放器
    const choices = snap.choices || [];
    const want = (snap.target && snap.target.setting) || 'auto';
    const sig = choices.map((x) => x.id + '\u0001' + x.name).join('\u0002') + '\u0003' + want;
    if (c.sel.dataset.sig !== sig) {
      c.sel.dataset.sig = sig;
      c.sel.textContent = '';
      choices.forEach((x) => {
        const o = el('option', '', x.name + (x.source === 'missing' ? '（沒有在播放）' : x.source === 'window' ? '（快捷鍵）' : ''));
        o.value = x.id;
        c.sel.append(o);
      });
      const match = choices.find((x) => x.id.toLowerCase() === want.toLowerCase());
      c.sel.value = match ? match.id : 'auto';
    }
    if (!c.note.dataset.hold) c.note.textContent = snap.demo ? '示範（dry-run）' : '';
    // 縮圖：只在換歌時拿一次（帶 token；放進 blob: 網址）
    const key = cur && cur.thumbnail ? cur.thumbnail : null;
    if (key !== thumbKey) {
      thumbKey = key;
      if (!key) setThumb(null);
      else {
        fetch('/api/media/thumbnail', { headers: { 'X-GestureToy-Token': core.token } })
          .then((r) => (r.ok ? r.blob() : null))
          .then((b) => { if (thumbKey === key) setThumb(b ? URL.createObjectURL(b) : null); })
          .catch(() => setThumb(null));
      }
    } else if (thumbUrl && c.img.src !== thumbUrl) {
      c.img.src = thumbUrl;
      c.img.hidden = false;
    }
    tick();
  }

  // 「略過」：有 YouTube 才出現；YouTube 自己的「略過」出現了才亮（按得下去）
  function paintSkip() {
    if (!card) return;
    const sk = (snap && snap.skip) || {};
    card.skip.hidden = !sk.supported;
    card.skip.disabled = !skipAvail || busy;
    card.skip.classList.toggle('is-ready', skipAvail);
    card.skip.title = (skipAvail ? 'YouTube 現在可以略過：按一下替你按它的「略過」' : 'YouTube 出現「略過」按鈕時這裡會亮')
      + (sk.auto ? '\n自動按：開著' : '') + (sk.notice ? '\n' + sk.notice : '');
  }
  function pollSkip() {
    if (!card || !card.root.isConnected || document.hidden || !snap || !snap.skip || !snap.skip.supported) return;
    core.api('/api/media/skip')
      .then((r) => { const was = skipAvail; skipAvail = !!r.available; if (was !== skipAvail) paintSkip(); })
      .catch(() => {});
  }

  function setThumb(url) {
    if (thumbUrl) URL.revokeObjectURL(thumbUrl);
    thumbUrl = url;
    if (!card) return;
    card.img.hidden = !url;
    if (url) card.img.src = url;
    else card.img.removeAttribute('src');
  }

  function say(text, bad) {
    if (!card) return;
    card.note.textContent = text;
    card.note.classList.toggle('is-bad', !!bad);
    card.note.dataset.hold = '1';
    clearTimeout(say.t);
    say.t = setTimeout(() => { if (card) { delete card.note.dataset.hold; card.note.classList.remove('is-bad'); fill(); } }, 4000);
  }

  async function command(op, value) {
    if (busy) return;
    busy = true;
    if (card) Object.values(card.btns).forEach((b) => { b.disabled = true; });
    try {
      const body = { op };
      if (value !== undefined) body.value = value;
      const r = await core.api('/api/media/command', body);
      if (r.media) apply(r.media);
      say(r.message || '', !r.ok);
      if (!r.ok) core.toast('err', r.message);
    } catch (e) {
      say(e.message, true);
      core.toast('err', '媒體：' + e.message);
    } finally {
      busy = false;
      fill();
    }
  }

  async function target(id) {
    try {
      apply(await core.api('/api/media/target', { target: id }));
    } catch (e) {
      core.toast('err', '換不了播放器：' + e.message);
      fill();
    }
  }

  window.GTMedia = { start, onEvent, mount, paint, orbClasses, paintPlan, clock, isMediaMenu };
})();
