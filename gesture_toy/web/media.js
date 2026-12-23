// 媒體控制（gesture_toy/media）的畫面：媒體球上的「正在播放」、選單最上面的一張「正在播放」卡片（最下面是音量與麥克風）、
// 設定的「媒體與聲音」一頁。
//
//   狀態從 GET /api/media 拿一次（app.js 的 applyState 叫 start()），之後跟著 server 推的 media 事件走
//   （Windows 的媒體控制有變化、音量改了才推，不輪詢；卡片開著時另外每 15 秒補拿一次，時間軸在這裡自己往前算）。
//
//   媒體球：server 說哪幾顆是（indicator.orbs：選項裡有媒體動作或媒體鍵的選單，不認 id——內建工具組的 kit.media 也是），
//   在播＝三條會跳的等化器＋一圈很淡的光；暫停＝靜止的暫停記號；沒東西＝原本的樣子。
//   收起成右邊一條時：在播的話下面一個小點。prefers-reduced-motion：一樣的記號，但都不動。
//
//   卡片：縮圖、標題、哪個程式、時間軸（點一下跳過去）、上一首／倒退／播放暫停／快轉／下一首、速度、換控制的播放器。
//   按鈕走 POST /api/media/command（只有固定的 op 與數字）；換播放器走 POST /api/media/target。
//   「略過」：YouTube 自己出現「略過」按鈕時才亮（卡片開著、有 YouTube 時每 1.5 秒問一次 GET /api/media/skip，只看不按），
//   按了＝POST /api/media/command {"op": "press_skip"}：替你按 YouTube 那顆按鈕，廣告照樣先播到可以略過。
//   只有快捷鍵做得到的按鈕標一個小點（會短暫切到那個視窗）；都做不到的按鈕是灰的；按了卻沒送出（播放器不支援、沒有在播的）
//   照實說、黃色，不是錯誤。
//
//   聲音（「聲音」那一組 kit.sound、內建動作 sound.*）：選單裡（含下一層）有聲音的，卡片最下面多兩列——系統音量（滑桿、喇叭靜音）、
//   麥克風（看得到是不是靜音）。只有聲音的選單（kit.sound 自己一顆球）是一張只有這兩列的小卡片。讀不到的那一列不出現。
//   滑桿與兩顆開關也走 POST /api/media/command：{"op": "volume", "value": 0～1}、喇叭與麥克風 {"value": 1＝靜音｜0＝打開}
//   （設成那個樣子，不是切換）。
//
//   設定（window.GTParts 的 settings(h)）：「媒體與聲音」一頁＝[media]（控制誰、倒退快轉幾秒、加速一次多少、退回快捷鍵、
//   自動按「略過」與它的說明、「略過」按鈕上的字）＋建議的手勢（先看差異，再一次綁上沒綁的）。寫設定走 h.save（set_section、set_bindings）。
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
  // 選單（含下一層）有沒有聲音：sound.* 內建動作，或「聲音」那一組的球（kit.sound）
  function hasSound(menu, actions) {
    if (!menu || menu.type !== 'menu') return false;
    if (menu.id === 'kit.sound') return true;
    const own = (id) => /^sound\./.test(id) || id === 'kit.sound';
    return (menu.items || []).some((id) => {
      if (own(id)) return true;
      const a = actions && actions[id];
      return !!(a && a.type === 'menu' && (a.items || []).some(own));
    });
  }
  // 聲音那兩列畫什麼（snap.sound → 音量那一列、麥克風那一列；讀不到的不畫）
  function soundPlan(sound) {
    const s = sound || {};
    const vol = s.available && typeof s.volume === 'number';
    const mic = s.mic === true || s.mic === false;
    return {
      volume: vol ? Math.round(s.volume * 100) : null,
      muted: vol ? !!s.muted : null,
      mic: mic ? s.mic : null,
      show: vol || mic,
      reason: vol ? '' : (s.reason || ''),
    };
  }
  // [media] fallback_keys（true／false／一串動作名）→ 設定頁的三種：off｜speed｜all（其他的組合＝custom）
  const SPEED_OPS = ['faster', 'slower', 'speed_reset'];
  function fallbackMode(value, allOps) {
    const list = value === true ? allOps.slice() : Array.isArray(value) ? value : [];
    if (!list.length) return 'off';
    if (list.length === SPEED_OPS.length && SPEED_OPS.every((x) => list.includes(x))) return 'speed';
    if (allOps.length && allOps.every((x) => list.includes(x))) return 'all';
    return 'custom';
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
  const actions = () => (core && core.S && core.S.config && core.S.config.actions) || {};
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
    const media = isMediaMenu(menu, snap);
    const sound = hasSound(menu, actions());
    if (!media && !sound) {
      if (!snap) start(c).then(() => { if (isMediaMenu(menu, snap) && head.isConnected) mount(c, menu, head); });
      return;
    }
    if (head.querySelector('.m-card')) return;
    const root = el('div', 'm-card' + (media ? '' : ' is-sound-only'));
    root.setAttribute('role', 'group');
    root.setAttribute('aria-label', media ? '正在播放' : '音量與麥克風');
    card = { root, media, btns: {} };
    if (media) buildMedia(root);
    if (sound) buildSound(root);
    const sub0 = head.querySelector('.o-stack-sub');
    if (sub0 && sub0.nextSibling) head.insertBefore(root, sub0.nextSibling);
    else head.append(root);
    fill();
    keepTicking();
    if (!snap) start(c);
  }

  function buildMedia(root) {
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
    const btns = card.btns;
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
    // 設定（控制誰、倒退快轉幾秒、自動按「略過」、套用建議的手勢）：設定畫面的「媒體與聲音」
    const gear = el('button', 'm-btn m-small m-gear');
    gear.type = 'button';
    gear.innerHTML = ICON('gear');
    gear.setAttribute('aria-label', '媒體與聲音的設定（控制誰、倒退快轉幾秒、建議的手勢）');
    gear.title = gear.getAttribute('aria-label');
    gear.addEventListener('click', () => { if (core.openSettings) core.openSettings({ view: 'media' }); });
    foot.append(lab, skip, note, gear);

    root.append(top, bar, keys, foot);
    Object.assign(card, { img, title, sub, fillEl, time, track, sel, note, skip });
  }

  // 聲音那兩列：音量（喇叭靜音的鍵、滑桿、幾 %）、麥克風（一整列的開關：看得到是不是靜音）
  function buildSound(root) {
    const box = el('div', 'm-sound');
    const vol = el('div', 'm-vol');
    const spk = el('button', 'm-btn m-small m-spk');
    spk.type = 'button';
    spk.addEventListener('click', () => {
      const s = soundPlan(snap && snap.sound);
      soundCommand('volume_mute', s.muted ? 0 : 1);
    });
    const range = el('input', 'm-range');
    range.type = 'range';
    range.min = '0';
    range.max = '100';
    range.step = '1';
    range.setAttribute('aria-label', '系統音量');
    const pct = el('span', 'm-pct');
    // 拖的時候：數字跟著手、一邊拖一邊設（一次只送一個，送完才送下一個）；放開了才讓 server 的狀態蓋回來
    range.addEventListener('input', () => {
      card.dragging = true;
      paintRange(Number(range.value));
      sendVolume(Number(range.value) / 100);
    });
    range.addEventListener('change', () => {
      sendVolume(Number(range.value) / 100).then(() => { if (card) card.dragging = false; fill(); });
    });
    vol.append(spk, range, pct);

    const mic = el('button', 'm-mic');
    mic.type = 'button';
    mic.setAttribute('role', 'switch');
    mic.setAttribute('aria-label', '麥克風靜音');
    const micIco = el('span', 'm-mic-ico');
    micIco.innerHTML = ICON('mic');
    const micState = el('b', 'm-mic-state');
    mic.append(micIco, el('span', 'm-mic-text', '麥克風'), micState);
    mic.addEventListener('click', () => {
      const s = soundPlan(snap && snap.sound);
      soundCommand('mic_mute', s.mic ? 0 : 1);
    });
    const why = el('small', 'm-sound-why');
    box.append(vol, mic, why);
    if (!card.media) {
      const note = el('span', 'm-note');
      note.setAttribute('aria-live', 'polite');
      box.append(note);
      card.note = note;
    }
    root.append(box);
    Object.assign(card, { sound: box, vol, spk, range, pct, mic, micState, why });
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
    if (!card || !card.root.isConnected || !card.media) return;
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
    if (!skipper && card && card.media) {
      skipper = setInterval(pollSkip, 1500);
      pollSkip();
    }
    if (!poller) {
      poller = setInterval(() => { if (card && card.root.isConnected && !document.hidden) start(core); }, 15000);
    }
  }

  function fill() {
    if (!card || !snap) return;
    if (card.media) fillMedia();
    if (card.sound) fillSound();
  }

  function fillMedia() {
    const c = card;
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
    // 縮圖：只在換歌時拿一次（帶 token；放進 blob: 網址）。[kits.media] thumbnail = false 時 server 不給（cur.thumbnail 是 null）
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

  function paintRange(p) {
    card.pct.textContent = p + '%';
    card.range.style.setProperty('--p', p + '%');
  }
  function fillSound() {
    const c = card;
    const s = soundPlan(snap.sound);
    c.sound.hidden = !s.show && c.media;
    c.vol.hidden = s.volume === null;
    if (s.volume !== null) {
      if (!c.dragging) {
        c.range.value = String(s.volume);
        paintRange(s.volume);
      }
      c.vol.classList.toggle('is-muted', !!s.muted);
      // 喇叭的鍵：靜音時畫「聲音」那一組自己的靜音圖示（就是 sound.volume_mute 那一項的圖）
      const off = (actions()['sound.volume_mute'] || {}).icon || 'volume-down';
      c.spk.innerHTML = ICON(s.muted ? off : 'volume-up');
      c.spk.setAttribute('aria-pressed', s.muted ? 'true' : 'false');
      c.spk.setAttribute('aria-label', s.muted ? '取消靜音' : '靜音');
      c.spk.title = s.muted ? '靜音中：按一下取消' : '靜音';
    }
    c.mic.hidden = s.mic === null;
    if (s.mic !== null) {
      c.mic.setAttribute('aria-checked', s.mic ? 'true' : 'false');
      c.mic.classList.toggle('is-muted', s.mic);
      c.micState.textContent = s.mic ? '靜音中' : '開著';
      c.mic.title = s.mic ? '麥克風靜音中（每個程式都聽不到）：按一下打開' : '麥克風開著：按一下靜音';
    }
    // 只有聲音的小卡片：兩列都讀不到時說為什麼（大聲、小聲、靜音照樣可以用鍵盤的音量鍵）
    c.why.hidden = s.show || c.media;
    c.why.textContent = s.show ? '' : (s.reason || '讀不到系統的音量') + '：上面的「大聲／小聲」會改用鍵盤的音量鍵';
    if (!c.media && c.note && !c.note.dataset.hold) c.note.textContent = (snap.sound && snap.sound.demo) ? '示範（dry-run）' : '';
  }

  // 「略過」：有 YouTube 才出現；YouTube 自己的「略過」出現了才亮（按得下去）
  function paintSkip() {
    if (!card || !card.media) return;
    const sk = (snap && snap.skip) || {};
    card.skip.hidden = !sk.supported;
    card.skip.disabled = !skipAvail || busy;
    card.skip.classList.toggle('is-ready', skipAvail);
    card.skip.title = (skipAvail ? 'YouTube 現在可以略過：按一下替你按它的「略過」' : 'YouTube 出現「略過」按鈕時這裡會亮')
      + (sk.auto ? '\n自動按：開著' : '') + (sk.notice ? '\n' + sk.notice : '');
  }
  function pollSkip() {
    if (!card || !card.media || !card.root.isConnected || document.hidden || !snap || !snap.skip || !snap.skip.supported) return;
    core.api('/api/media/skip')
      .then((r) => { const was = skipAvail; skipAvail = !!r.available; if (was !== skipAvail) paintSkip(); })
      .catch(() => {});
  }

  function setThumb(url) {
    if (thumbUrl) URL.revokeObjectURL(thumbUrl);
    thumbUrl = url;
    if (!card || !card.media) return;
    card.img.hidden = !url;
    if (url) card.img.src = url;
    else card.img.removeAttribute('src');
  }

  // 卡片上的一句話：tone＝''（好了）｜'skip'（沒送出：黃色）｜'bad'（錯誤：紅色）；4 秒後回到平常的樣子
  function say(text, tone) {
    if (!card || !card.note) return;
    const n = card.note;
    n.textContent = text;
    n.classList.toggle('is-bad', tone === 'bad');
    n.classList.toggle('is-skip', tone === 'skip');
    n.dataset.hold = '1';
    clearTimeout(say.t);
    say.t = setTimeout(() => {
      if (card && card.note) { delete card.note.dataset.hold; card.note.classList.remove('is-bad', 'is-skip'); fill(); }
    }, 4000);
  }
  function report(r) {
    if (r.ok) say(r.message || '');
    else if (r.skipped) say(r.message || '沒有送出', 'skip');  // 播放器不支援、沒有在播、讀不到麥克風：說為什麼，不是錯誤
    else { say(r.message || '', 'bad'); core.toast('err', r.message); }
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
      report(r);
    } catch (e) {
      say(e.message, 'bad');
      core.toast('err', '媒體：' + e.message);
    } finally {
      busy = false;
      fill();
    }
  }

  // 聲音：不擋其他按鈕（拖滑桿時一直在送）；回來的狀態直接畫上去
  async function soundCommand(op, value) {
    try {
      const r = await core.api('/api/media/command', { op, value });
      if (r.media) apply(r.media);
      if (op !== 'volume' || !r.ok) report(r);
      return r;
    } catch (e) {
      say(e.message, 'bad');
      core.toast('err', '聲音：' + e.message);
      return null;
    }
  }
  let volWant = null;
  let volSending = null;
  function sendVolume(v) {
    volWant = Math.round(Math.min(1, Math.max(0, v)) * 100) / 100;
    if (!volSending) {
      volSending = (async () => {
        while (volWant !== null) {
          const v2 = volWant;
          volWant = null;
          await soundCommand('volume', v2);
        }
        volSending = null;
      })();
    }
    return volSending;
  }

  async function target(id) {
    try {
      apply(await core.api('/api/media/target', { target: id }));
    } catch (e) {
      core.toast('err', '換不了播放器：' + e.message);
      fill();
    }
  }

  // ---------------------------------------------------------------- 設定：「媒體與聲音」一頁（[media]＋建議的手勢）
  const SEEKS = [5, 10, 15, 30];
  const STEPS = [0.1, 0.25, 0.5];
  const DEFAULTS = { target: 'auto', seek_seconds: 10, speed_step: 0.25, fallback_keys: [], auto_press_skip: false, skip_names: [] };
  const ALL_KEY_OPS = ['play_pause', 'next', 'prev', 'seek_back', 'seek_forward', 'faster', 'slower', 'speed_reset'];

  function settingsView(h) {
    const body = h.body;
    h.setTitle('媒體與聲音');
    if (!snap) {
      body.append(h.note('讀取中…'));
      start(core).then(() => { if (snap && h.current().view === 'media') h.render(); });  // 讀到了才重畫（不會一直繞）
      return;
    }
    const ro = h.readonly();
    // 現在的值：設定檔寫的（剛存的也在）蓋在讀進來的（含預設）上面
    const parsed = (core.S.config && core.S.config.media) || {};
    const written = ((h.snap() || {}).sections || {}).media || {};
    const m = Object.assign({}, DEFAULTS, parsed, written);
    const save = (values, ok) => h.save([{ op: 'set_section', section: 'media', values }], ok || '存好了')
      .then((done) => { if (done) h.render(); return done; });

    body.append(h.note('控制正在播的 YouTube、Spotify、媒體播放器……視窗在背景也行（Windows 的媒體控制）。'
      + '這一頁寫在設定檔的 [media]；縮圖要不要顯示在「內建工具組 → 媒體」。'));

    // 控制誰
    body.append(h.section('控制誰'));
    const sel = el('select', 'set-input');
    const opts = [['auto', '自動（正在播的那一個）']];
    (snap.choices || []).filter((x) => x.source !== 'auto' && x.source !== 'missing').forEach((x) => opts.push([x.id, x.name + '（現在有）']));
    (snap.known || []).forEach((x) => { if (!opts.some((o) => o[0].toLowerCase() === x.id)) opts.push([x.id, x.name]); });
    if (!opts.some((o) => o[0].toLowerCase() === String(m.target).toLowerCase())) opts.push([m.target, m.target]);
    opts.forEach(([v, label]) => { const o = el('option', '', label); o.value = v; sel.append(o); });
    sel.value = (opts.find((o) => o[0].toLowerCase() === String(m.target).toLowerCase()) || opts[0])[0];
    sel.disabled = ro;
    sel.addEventListener('change', () => save({ target: sel.value }, '改好了：預設控制 ' + sel.selectedOptions[0].textContent));
    body.append(h.field('開機時控制哪一個', sel,
      '「自動」＝正在播的那一個（好幾個都在播：Windows 認為「現在的」那一個）。卡片上的「控制」只換這一次。'));

    // 倒退快轉、速度
    body.append(h.section('倒退、快轉、速度'));
    const seeks = SEEKS.includes(m.seek_seconds) ? SEEKS : SEEKS.concat([m.seek_seconds]).sort((a, b) => a - b);
    body.append(h.field('倒退／快轉一次', h.segmented(seeks.map((s) => [s, s + ' 秒']), m.seek_seconds,
      (v) => save({ seek_seconds: v }, '倒退／快轉一次 ' + v + ' 秒'), '倒退快轉幾秒'), '設定檔可以寫 1～300'));
    const steps = STEPS.includes(m.speed_step) ? STEPS : STEPS.concat([m.speed_step]).sort((a, b) => a - b);
    body.append(h.field('加速／減速一次', h.segmented(steps.map((s) => [s, '±' + s + '×']), m.speed_step,
      (v) => save({ speed_step: v }, '加速／減速一次 ' + v + ' 倍'), '加速減速一次多少'),
      '多數播放器不讓外面改速度（YouTube 也是）：「加速」那幾項預設收起'));

    // 退回快捷鍵
    body.append(h.section('Windows 做不到的時候'));
    const mode = fallbackMode(m.fallback_keys, ALL_KEY_OPS);
    const modes = [['off', '不要'], ['speed', '只有改速度'], ['all', '全部']];
    if (mode === 'custom') modes.push(['custom', '自訂（設定檔）']);
    const VALUES = { off: false, speed: SPEED_OPS.slice(), all: true };
    body.append(h.field('改按那個程式自己的快捷鍵', h.segmented(modes, mode, (v) => {
      if (v === 'custom') return;
      save({ fallback_keys: VALUES[v] }, v === 'off' ? '不用快捷鍵了' : '做不到的改按快捷鍵');
    }, '退回快捷鍵'), '例如 YouTube 改速度、沒有註冊的 VLC 3：會短暫把那個視窗叫到前面、按它自己的鍵、再切回來。'
      + '焦點在別的地方（留言框）時會打字進去，所以預設不要。'));

    // YouTube 的「略過」
    body.append(h.section('YouTube 的「略過」'));
    const notice = (snap.skip && snap.skip.notice) || '';
    const auto = h.toggle('YouTube 出現「略過」時自動按', !!m.auto_press_skip, (on) => {
      if (!on) { save({ auto_press_skip: false }, '不自動按了'); return; }
      const box = auto.querySelector('input');
      box.checked = false;  // 先問一次（說明照實寫），按了「打開」才存
      const dlg = core.modal({
        title: '自動按「略過」？', icon: 'next', tone: 'warn', body: [el('p', 'm-notice', notice)],
        actions: [
          { label: '取消' },
          { label: '打開', primary: true, onClick: () => { dlg.close(); save({ auto_press_skip: true }, '自動按「略過」：打開'); } },
        ],
      });
    }, notice);
    auto.classList.add('m-autoskip');
    auto.querySelector('input').disabled = ro;
    body.append(auto);
    body.append(h.note('手動：內建動作「按『略過』」（綁手勢、放進選單）或卡片上的「略過」——YouTube 自己的「略過」出現了才亮。'
      + '廣告照樣先播；不擋、不提早跳過。'));
    const names = el('textarea', 'set-input m-names');
    names.rows = 3;
    names.spellcheck = false;
    names.value = (m.skip_names || []).join('\n');
    names.placeholder = ((snap.skip && snap.skip.default_names) || []).join('\n');
    names.disabled = ro;
    body.append(h.field('「略過」按鈕上的字（一行一個；空白＝內建的那一組）', names,
      '你的 YouTube 是別的語言、按鈕的字不在內建的那一組時才要改。名字要整個一樣才會按。'));
    const row = el('div', 'set-row m-names-row');
    const saveNames = h.btn('存「略過」的字', 'btn-small', () => {
      const list = names.value.split('\n').map((s) => s.trim()).filter(Boolean);
      save({ skip_names: list.length ? list : null }, list.length ? '「略過」的字：' + list.length + ' 個' : '用內建的那一組');
    }, 'check');
    saveNames.disabled = ro;
    row.append(saveNames);
    body.append(row);

    // 聲音
    body.append(h.section('聲音'));
    const s = soundPlan(snap.sound);
    const bits = [];
    if (s.volume !== null) bits.push('音量 ' + s.volume + '%' + (s.muted ? '（靜音中）' : ''));
    if (s.mic !== null) bits.push('麥克風' + (s.mic ? '靜音中' : '開著'));
    body.append(h.note(bits.length
      ? '讀得到：' + bits.join('、') + '。媒體那一顆打開時最下面兩列就是它們；「大聲一點」等在「聲音」那一組（媒體的最後一項）。'
      : (s.reason || '讀不到系統的音量') + '。大聲、小聲、靜音會改用鍵盤的音量鍵；麥克風靜音用不了（不猜各家會議軟體的快捷鍵）。'));

    // 建議的手勢（媒體＋聲音兩組）：先看差異，按了才綁；已經綁了別的手勢不動
    body.append(h.section('建議的手勢', el('span', 'set-count', '預設不綁')));
    const sug = el('div', 'm-suggest');
    sug.append(h.note('讀取中…'));
    body.append(sug);
    core.api('/api/kits/list').then((list) => suggestions(h, sug, list, ro)).catch(() => { sug.textContent = ''; });
  }

  function suggestions(h, box, list, ro) {
    box.textContent = '';
    const rows = [];
    (list.kits || []).filter((k) => k.id === 'media' || k.id === 'sound').forEach((k) => {
      (k.suggested || []).forEach((g) => rows.push(Object.assign({ kit: k.name }, g)));
    });
    if (!rows.length) { box.append(h.note('沒有建議的手勢')); return; }
    const ol = el('ol', 'set-list');
    rows.forEach((g) => {
      const li = el('li', 'set-item is-static m-sug');
      const tx = el('span', 'set-item-text');
      tx.append(el('b', '', g.name), el('small', '', '→ ' + g.label + '（' + g.kit + '）'));
      const state = g.bound === g.action ? ['綁好了', 'ok', 'ok'] : g.bound
        ? ['已經綁了「' + (g.bound_label || g.bound) + '」', 'warn', 'other'] : ['還沒綁', '', 'free'];
      li.dataset.state = state[2];
      li.append(tx, el('span', 'set-tag m-tag' + (state[1] ? ' tone-' + state[1] : ''), state[0]));
      ol.append(li);
    });
    box.append(ol);
    const free = rows.filter((g) => !g.bound);
    const btn = h.btn(free.length ? '套用建議的手勢（' + free.length + ' 個）' : '都綁好了', 'btn-primary btn-small m-apply',
      () => applySuggestions(h, rows, free), 'hand');
    btn.disabled = ro || !free.length;
    box.append(btn);
  }

  function applySuggestions(h, rows, free) {
    const ul = el('ul', 'm-diff');
    free.forEach((g) => ul.append(el('li', 'is-add', '＋ ' + g.name + ' → ' + g.label)));
    rows.filter((g) => g.bound && g.bound !== g.action).forEach((g) => {
      ul.append(el('li', 'is-keep', '不動：' + g.name + ' 已經綁了「' + (g.bound_label || g.bound) + '」'));
    });
    const dlg = core.modal({
      title: '套用建議的手勢', icon: 'hand', body: [ul, el('p', 'modal-note', '只綁還沒綁的手勢；之後在「手勢」隨時可以改。')],
      actions: [
        { label: '取消' },
        { label: '綁上 ' + free.length + ' 個', primary: true, onClick: () => {
          dlg.close();
          const b = {};
          free.forEach((g) => { b[g.gesture] = g.action; });
          h.save([{ op: 'set_bindings', bindings: b }], '綁好了：' + free.length + ' 個手勢').then((ok) => { if (ok) h.render(); });
        } },
      ],
    });
  }

  // 卡片上自己的控制項有焦點時，方向鍵是它們的（滑桿調音量、下拉選單換播放器），不給版面拿去換球、換選項
  const OWN_KEYS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'];
  function ownsKey(e) {
    const t = e && e.target;
    if (!t || !t.classList || !OWN_KEYS.includes(e.key) || e.ctrlKey || e.altKey || e.metaKey) return false;
    return t.classList.contains('m-range') || t.classList.contains('m-select');
  }

  (window.GTParts = window.GTParts || []).push({
    name: 'media',
    make(c) {
      core = core || c;
      return {
        onKey: ownsKey,  // true＝這一下是卡片的：app.js 不再往下傳，瀏覽器照平常處理（滑桿動、選單換）
        settings(h) {
          return {
            links: [{ icon: 'music', label: '媒體與聲音', sub: '控制誰、倒退快轉幾秒、YouTube 的「略過」、建議的手勢', view: 'media' }],
            views: { media: () => settingsView(h) },
          };
        },
      };
    },
  });

  window.GTMedia = { start, onEvent, mount, paint, orbClasses, paintPlan, clock, isMediaMenu, hasSound, soundPlan, fallbackMode };
})();
