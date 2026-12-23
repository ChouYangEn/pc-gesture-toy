// 校正與空中滑鼠的教學（十步，只在 GestureToy 自己的視窗上真的點）（**P12** 負責；P0 只放了空殼）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：make(core) 回傳的物件可以有
//   applyState(st)、onEvent(ev)、frame(now)、onKey(e)（回 true＝這一下是我的）、settings(h)、stackHead(menu, el)、stackFoot(menu, el)；
//   自己的畫面放在 core.layer()（#parts-layer）。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'calibrate',
  make() { return {}; },
});
