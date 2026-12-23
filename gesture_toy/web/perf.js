// 設定畫面的「效能」頁＋網頁這一邊的量測（window.GTPerf）。
//
// 數字從 GET /api/perf 來（gesture_toy/perf.py：鏡頭 fps、每一段幾 ms、武裝的漏斗、最近幾次觸發），
// 網頁自己再量三件事：server 推事件到網頁收到的延遲、收到「叫出來」到下一個畫出來的畫面、卡住主執行緒的長任務。
// 「複製效能報告」把兩邊合成一份純文字（只有數字：沒有影像、路徑、名字），擁有者貼回來給我們看。
//
// 掛進設定畫面的方式跟 lab.js 一樣（window.GTSettingsExtra）：把 lab.js 的那一份包起來，多一頁、多一個連結。
// 設定檔來的字一律 textContent（這頁根本沒有 innerHTML）。
'use strict';
(function () {
  const KEEP = 120;
  const lag = [];      // server 推出事件 → 網頁收到（ms）
  const shows = [];    // 收到「叫出來」→ 下一個畫好的畫面（ms）
  let longN = 0;
  let longMax = 0;
  const since = performance.now();

  function push(arr, v) { arr.push(v); if (arr.length > KEEP) arr.shift(); }
  function stats(arr) {
    if (!arr.length) return null;
    const v = arr.slice().sort((a, b) => a - b);
    const q = (p) => v[Math.min(v.length - 1, Math.max(0, Math.ceil(p * v.length) - 1))];
    return { n: v.length, p50: q(0.5), p95: q(0.95), max: v[v.length - 1] };
  }
  try { // 長任務（> 50 ms 卡住主執行緒）：Chromium／WebView2 有，其他瀏覽器沒有就算了
    new PerformanceObserver((list) => list.getEntries().forEach((e) => {
      longN += 1;
      longMax = Math.max(longMax, e.duration);
    })).observe({ type: 'longtask', buffered: true });
  } catch (e) { /* 不支援 */ }

  const P = window.GTPerf = {
    // app.js 每收到一個 SSE 事件先叫這裡（在處理之前：「叫出來」的處理時間也算進去）
    event(ev) {
      if (ev.ts && ev.type !== 'hello') push(lag, Math.max(0, Date.now() - ev.ts * 1000));
      if (ev.type === 'ui' && ev.op === 'show') {
        const t0 = performance.now();
        // 兩次 rAF：第二次的時候，叫出來之後的第一個畫面已經畫好了
        requestAnimationFrame(() => requestAnimationFrame(() => push(shows, performance.now() - t0)));
      }
    },
    page() {
      const mins = (performance.now() - since) / 60000;
      return { lag: stats(lag), show: stats(shows), long: { n: longN, perMin: mins > 0 ? longN / mins : 0, max: longMax } };
    },
    lines(fps) {
      const p = P.page();
      const ms = (s) => (s ? 'p50 ' + s.p50.toFixed(0) + ' · p95 ' + s.p95.toFixed(0) + ' ms' : '—');
      return [
        '網頁：事件延遲 ' + ms(p.lag) + ' · 收到「叫出來」→ 畫好 ' + ms(p.show)
          + ' · 長任務（>50 ms）每分鐘 ' + p.long.perMin.toFixed(1) + ' 次、最長 ' + p.long.max.toFixed(0) + ' ms'
          + (fps ? ' · 畫面 ' + fps.toFixed(0) + ' fps' : ''),
        '視窗：' + window.innerWidth + '×' + window.innerHeight + ' · 縮放 ' + (window.devicePixelRatio || 1),
      ];
    },
  };

  const inner = window.GTSettingsExtra;
  window.GTSettingsExtra = function (h) {
    const base = (inner && inner(h)) || {};
    const { core, el, btn, section, note, setTitle, body } = h;
    let view = null;   // 這一頁開著時：{tiles, pre, last, frames, fpsAt, fps, text}

    function tile(label) {
      const t = el('div', 'perf-tile');
      const v = el('b', '', '—');
      t.append(el('small', '', label), v);
      return { node: t, value: v };
    }

    function viewPerf() {
      setTitle('效能');
      body.append(note('覺得慢、要試好幾次的時候：照平常那樣用一下，再按「複製效能報告」貼給我們。只有數字，沒有影像、路徑、名字。'));
      const tiles = {
        cam: tile('鏡頭（送來／處理）'), infer: tile('推論（平均／p95）'), decide: tile('拍到 → 判完'),
        arm: tile('武裝（開始 → 武裝好）'), swipe: tile('滑成／沒滑成'), cpu: tile('CPU（整個程式）'),
      };
      const grid = el('div', 'perf-grid');
      Object.values(tiles).forEach((t) => grid.append(t.node));
      const pre = el('pre', 'perf-text', '量測中…');
      const row = el('div', 'set-row perf-actions');
      row.append(
        btn('複製效能報告', 'btn-small btn-primary', copy, 'check'),
        btn('重新量', 'btn-small', () => core.api('/api/perf/reset', {}).then(() => refresh()).catch((e) => core.toast('err', e.message)), 'refresh'),
      );
      body.append(grid, row, section('報告（複製的就是這一份）'), pre);
      view = { tiles, pre, last: 0, frames: 0, fpsAt: performance.now(), fps: 0, text: '' };
      refresh();
    }

    function fmt(s, digits) { return s ? s.avg.toFixed(digits) + ' / ' + s.p95.toFixed(digits) + ' ms' : '—'; }

    function refresh() {
      const v = view;
      if (!v) return;
      v.last = performance.now();
      core.api('/api/perf').then((r) => {
        if (view !== v) return;
        const s = r.perf || {};
        const f = s.funnel || {};
        const fps = s.fps || {};
        const ms = s.ms || {};
        v.tiles.cam.value.textContent = (fps.captured || 0).toFixed(0) + ' / ' + (fps.processed || 0).toFixed(0) + ' fps'
          + (s.mode && s.mode !== 'active' ? '（' + s.mode + '）' : '');
        v.tiles.infer.value.textContent = fmt(ms.infer, 0);
        v.tiles.decide.value.textContent = fmt(ms.decide, 0);
        v.tiles.arm.value.textContent = (f.arming || 0) + ' → ' + (f.armed || 0)
          + (s.arm_s ? '（' + s.arm_s.p50.toFixed(2) + ' s）' : '');
        v.tiles.swipe.value.textContent = (f.swiped || 0) + ' / ' + ((f.armed_missed || 0) + (f.armed_timeout || 0));
        v.tiles.cpu.value.textContent = s.cpu_percent === null || s.cpu_percent === undefined ? '—' : s.cpu_percent.toFixed(0) + '%';
        v.text = (r.text || '') + '\n' + P.lines(v.fps).join('\n');
        v.pre.textContent = v.text;
      }).catch(() => {});
    }

    function copy() {
      const text = (view && view.text) || '';
      const done = () => core.toast('ok', '效能報告複製好了：貼給我們就可以');
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done).catch(() => fallback(text, done));
      } else fallback(text, done);
    }
    function fallback(text, done) { // 舊的 WebView：選起來再複製
      const ta = el('textarea', 'perf-copy');
      ta.value = text;
      document.body.append(ta);
      ta.select();
      try { document.execCommand('copy'); done(); } catch (e) { core.toast('err', '複製不了：請選起來手動複製'); }
      ta.remove();
    }

    return {
      ...base,
      views: { ...(base.views || {}), perf: viewPerf },
      links: [...(base.links || []), { icon: 'bolt', label: '效能', sub: '鏡頭 fps、推論幾 ms、手勢要試幾次；一鍵複製報告', view: 'perf' }],
      frame(v) {
        if (base.frame) base.frame(v);
        if (v.view !== 'perf') { view = null; return; }
        if (!view) return;
        view.frames += 1;
        const now = performance.now();
        if (now - view.fpsAt >= 1000) { view.fps = view.frames * 1000 / (now - view.fpsAt); view.frames = 0; view.fpsAt = now; }
        if (now - view.last >= 1000) refresh();
      },
      onEvent(ev) { if (base.onEvent) base.onEvent(ev); },
    };
  };
})();
