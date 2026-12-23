// 內建工具組的畫面：設定裡一顆內建的球最上面那一排（收起／放回、＋ 新增到這裡、回到內建的樣子、變成我自己的）、「0.4.0 有做好的工具組：[看看]」、執行之後（**P5** 負責；P0 只放了空殼）。
//
// 掛載點（app.js 檔頭、docs/plans/v040-contract.md「網頁的掛載點」）：make(core) 回傳的物件可以有
//   applyState(st)、onEvent(ev)、frame(now)、onKey(e)（回 true＝這一下是我的）、settings(h)、stackHead(menu, el)、stackFoot(menu, el)；
//   自己的畫面放在 core.layer()（#parts-layer）。這支只改自己，不改 app.js、settings.js、orbs.js、index.html。
// 設定檔與別的程式來的字一律 textContent；innerHTML 只放 icons.js 的 SVG。
'use strict';
(window.GTParts = window.GTParts || []).push({
  name: 'kits',
  make() { return {}; },
});
