// 手指組合滑動（fingers.<組合>.swipe_<方向>）的選擇器與小表：設定畫面（settings.js）與練習場（practice.js）共用。
// 原生 JS，沒有框架。
//
//   const F = window.GTFingers;
//   F.index(gestures)          → { resolve(mask, dir) → 目錄的一筆（別名對到原本的手勢）| null, of(id) → {mask, dir} | null }
//   F.picker(el, pick, onChange) → 四根手指的開關＋方向（pick＝{mask, dir}；改了就 onChange(新的 pick)）
//   F.matrix(el, idx, bindings, pick, onPick) → 15 種組合 × 3 個方向的小表：哪些綁了（點一格＝選它）
//   F.maskLabel('1100') → 「食指＋中指」；F.mini(el, mask) → 四根小柱子（畫面上的小手）
//
// 名字的規則跟 gesture_toy/gestures/library/finger_swipes.py 一樣：四個 0／1 依序是食指、中指、無名指、小指（1＝伸直），
// 方向 up／left／right。哪些是原本的手勢（1111＝武裝滑動、1100 左右＝V 手勢）不寫死，從 GET /api/gestures 的 aliases 算。
// 設定檔來的字一律 textContent（這裡沒有 innerHTML）。
'use strict';
(function () {
  const FINGERS = [['index', '食指'], ['middle', '中指'], ['ring', '無名指'], ['pinky', '小指']];
  const DIRS = [['up', '↑', '上滑'], ['left', '←', '左滑'], ['right', '→', '右滑']];
  const MASKS = ['1000', '0100', '0010', '0001', '1100', '1010', '1001', '0110', '0101', '0011',
    '1110', '1101', '1011', '0111', '1111'];
  const RE = /^fingers\.([01]{4})\.swipe_(up|left|right)$/;
  const DIR_NAME = { up: '上滑', left: '左滑', right: '右滑' };

  function rawId(mask, dir) { return 'fingers.' + mask + '.swipe_' + dir; }
  function parse(id) {
    const m = RE.exec(id || '');
    return m && m[1] !== '0000' ? { mask: m[1], dir: m[2] } : null;
  }
  function maskLabel(mask) {
    if (mask === '1111') return '四指全開';
    const on = FINGERS.filter((f, i) => mask[i] === '1').map((f) => f[1]);
    return on.length ? on.join('＋') : '四指收起';
  }
  function label(mask, dir) { return maskLabel(mask) + ' ' + DIR_NAME[dir]; }

  // 目錄（GET /api/gestures 的 gestures）→ 組合＋方向 對到哪一個手勢；別名（aliases）也算
  function index(gestures) {
    const byRaw = {};
    const back = {};
    (gestures || []).forEach((g) => {
      [g.id].concat(g.aliases || []).forEach((name) => {
        const p = parse(name);
        if (!p) return;
        byRaw[rawId(p.mask, p.dir)] = g;
        if (!back[g.id]) back[g.id] = p;
      });
    });
    return {
      resolve: (mask, dir) => byRaw[rawId(mask, dir)] || null,
      of: (id) => back[id] || null,
      size: Object.keys(byRaw).length,
    };
  }

  function mini(el, mask) {
    const m = el('span', 'fx-mini');
    m.setAttribute('aria-hidden', 'true');
    FINGERS.forEach((f, i) => { const b = el('i'); if (mask[i] === '1') b.className = 'is-on'; m.append(b); });
    return m;
  }

  function picker(el, pick, onChange) {
    const wrap = el('div', 'fx-pick');
    const chips = el('div', 'fx-chips');
    chips.setAttribute('role', 'group');
    chips.setAttribute('aria-label', '伸出哪幾根手指（大拇指不管）');
    FINGERS.forEach(([key, name], i) => {
      const on = pick.mask[i] === '1';
      const b = el('button', 'fx-chip');
      b.type = 'button';
      b.dataset.finger = key;
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.append(el('span', 'fx-chip-bar'), el('span', 'fx-chip-name', name), el('small', 'fx-chip-state', on ? '伸出' : '收起'));
      b.addEventListener('click', () => {
        const bits = pick.mask.split('');
        bits[i] = bits[i] === '1' ? '0' : '1';
        onChange({ mask: bits.join(''), dir: pick.dir });
      });
      chips.append(b);
    });
    const dirs = el('div', 'set-seg fx-dirs');
    dirs.setAttribute('role', 'radiogroup');
    dirs.setAttribute('aria-label', '往哪裡滑');
    DIRS.forEach(([d, arrow, name]) => {
      const b = el('button', 'set-seg-btn');
      b.type = 'button';
      b.setAttribute('role', 'radio');
      b.setAttribute('aria-checked', pick.dir === d ? 'true' : 'false');
      b.append(el('b', 'fx-arrow', arrow), document.createTextNode(name));
      b.addEventListener('click', () => onChange({ mask: pick.mask, dir: d }));
      dirs.append(b);
    });
    const code = el('div', 'fx-code');
    code.append(el('span', 'fx-code-bits', pick.mask), el('small', '', '食・中・無・小（1＝伸出）'));
    wrap.append(chips, dirs, code);
    return wrap;
  }

  // 一格的綁定：不分手（●）、只有左手（左）、只有右手（右）、兩隻手各綁（左右）
  function bindingMark(bindings, id) {
    const b = bindings || {};
    if (b[id]) return { mark: '●', text: '綁了' };
    const l = b['left.' + id];
    const r = b['right.' + id];
    if (l && r) return { mark: '左右', text: '左右手各綁一個' };
    if (l) return { mark: '左', text: '只綁左手' };
    if (r) return { mark: '右', text: '只綁右手' };
    return { mark: '', text: '沒綁' };
  }

  function matrix(el, idx, bindings, pick, onPick) {
    const grid = el('div', 'fx-matrix');
    grid.setAttribute('role', 'grid');
    grid.setAttribute('aria-label', '手指組合：哪些綁了');
    grid.append(el('span', 'fx-corner'));
    MASKS.forEach((m) => {
      const h = el('span', 'fx-col' + (m === pick.mask ? ' is-sel' : ''));
      h.title = maskLabel(m) + '（' + m + '）';
      h.append(mini(el, m));
      grid.append(h);
    });
    DIRS.forEach(([d, arrow, name]) => {
      const rh = el('span', 'fx-rowhead' + (d === pick.dir ? ' is-sel' : ''), arrow);
      rh.title = name;
      grid.append(rh);
      MASKS.forEach((m) => {
        const g = idx.resolve(m, d);
        const b = el('button', 'fx-cell');
        b.type = 'button';
        const st = g ? bindingMark(bindings, g.id) : { mark: '', text: '沒有這個手勢' };
        b.textContent = st.mark;
        if (st.mark) b.classList.add('is-bound');
        if (m === pick.mask && d === pick.dir) b.classList.add('is-sel');
        if (g && g.category !== 'fingers') b.classList.add('is-alias');
        if (g) b.dataset.risk = g.risk;
        b.setAttribute('aria-label', label(m, d) + '：' + st.text);
        b.title = label(m, d) + '（' + m + '）：' + st.text + (g && g.category !== 'fingers' ? '（＝「' + g.name + '」）' : '');
        b.addEventListener('click', () => onPick({ mask: m, dir: d }));
        grid.append(b);
      });
    });
    return grid;
  }

  window.GTFingers = { FINGERS, DIRS, MASKS, parse, rawId, maskLabel, label, index, mini, picker, matrix, bindingMark };
})();
