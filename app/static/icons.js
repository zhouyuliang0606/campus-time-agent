/* 共享线性图标精灵（2026-11-30）。
 * 页面里写 `<svg class="ic"><use href="#gi-x"/></svg>`，本文件在 <body> 开头注入 <symbol>。
 * `.ic` 的尺寸/描边走 glass.css（四页都引了它），页面自己的知识不塞进这里。
 * 只放导航/按钮图标；对话文案里的 emoji（👋、✅ 之类）是文案，不动。
 */
(function () {
  var S = [
    '<symbol id="gi-cal" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="17" rx="2.5"/><path d="M16 2.5v4M8 2.5v4M3 10h18"/></symbol>',
    '<symbol id="gi-check" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 12.5l2.8 2.8L16.5 9.5"/></symbol>',
    '<symbol id="gi-sliders" viewBox="0 0 24 24"><path d="M5 21v-7M5 10V3M12 21v-9M12 8V3M19 21v-5M19 12V3M2.5 14h5M9.5 8h5M16.5 16h5"/></symbol>',
    '<symbol id="gi-plus" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol>',
    '<symbol id="gi-box" viewBox="0 0 24 24"><path d="M21 8.2v7.6a1.6 1.6 0 0 1-.85 1.4l-7.35 4a1.6 1.6 0 0 1-1.6 0l-7.35-4A1.6 1.6 0 0 1 3 15.8V8.2a1.6 1.6 0 0 1 .85-1.4l7.35-4a1.6 1.6 0 0 1 1.6 0l7.35 4A1.6 1.6 0 0 1 21 8.2z"/><path d="M3.3 7.4L12 12.1l8.7-4.7M12 21.4v-9.3"/></symbol>',
    '<symbol id="gi-bowl" viewBox="0 0 24 24"><path d="M3 11h18a9 9 0 0 1-18 0z"/><path d="M12 11V4M9 4.5A3 3 0 0 1 12 2"/></symbol>',
    '<symbol id="gi-upload" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v13"/></symbol>',
    '<symbol id="gi-help" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><path d="M9.2 9.2a2.9 2.9 0 0 1 5.6 1c0 1.9-2.8 2.6-2.8 2.6v1M12 17.2h.01"/></symbol>',
    '<symbol id="gi-mic" viewBox="0 0 24 24"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18.5V22"/></symbol>',
    '<symbol id="gi-clip" viewBox="0 0 24 24"><path d="M20.4 11.1l-9.2 9.2a6 6 0 1 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5"/></symbol>',
    '<symbol id="gi-spark" viewBox="0 0 24 24"><path d="M12 3l2 5.2L19.5 10 14 12l-2 5.2L10 12 4.5 10 10 8.2 12 3z"/></symbol>',
    '<symbol id="gi-trash" viewBox="0 0 24 24"><path d="M4 7h16M10 4h4M6 7l1 13h10l1-13M10 11v6M14 11v6"/></symbol>',
    '<symbol id="gi-bell" viewBox="0 0 24 24"><path d="M18 8a6 6 0 1 0-12 0c0 6-2.5 7-2.5 7h17S18 14 18 8z"/><path d="M13.7 20a2 2 0 0 1-3.4 0"/></symbol>',
    '<symbol id="gi-doc" viewBox="0 0 24 24"><rect x="4" y="3" width="16" height="18" rx="2.5"/><path d="M8 8h8M8 12h8M8 16h5"/></symbol>',
    '<symbol id="gi-mail" viewBox="0 0 24 24"><rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M3 7l9 6 9-6"/></symbol>',
    '<symbol id="gi-compass" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.5"/><path d="M15.5 8.5l-2 5-5 2 2-5z"/></symbol>',
    '<symbol id="gi-shield" viewBox="0 0 24 24"><path d="M12 3l7 3v5.2c0 4.5-3 8.1-7 9.8-4-1.7-7-5.3-7-9.8V6l7-3z"/><path d="M9 12l2 2 4-4.5"/></symbol>',
    '<symbol id="gi-tools" viewBox="0 0 24 24"><path d="M14.5 6.5a4.5 4.5 0 0 0-6 5.6L3 17.6V21h3.4l5.5-5.5a4.5 4.5 0 0 0 5.6-6l-2.8 2.8-2.5-.6-.6-2.5 2.9-2.7z"/></symbol>',
    '<symbol id="gi-toolbox" viewBox="0 0 24 24"><path d="M3 9h18v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9z"/><path d="M8 9V6a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v3M3 14h18M10 14v2h4v-2"/></symbol>',
    '<symbol id="gi-inbox" viewBox="0 0 24 24"><path d="M4 4h16l2 11v3a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-3L4 4z"/><path d="M2 15h6l2 3h4l2-3h6"/></symbol>',
    '<symbol id="gi-megaphone" viewBox="0 0 24 24"><path d="M3 10v4h4l9 5V5L7 10H3z"/><path d="M19 9a4 4 0 0 1 0 6"/><path d="M7 14v6"/></symbol>',
    '<symbol id="gi-book" viewBox="0 0 24 24"><path d="M4 4h11a3 3 0 0 1 3 3v13H7a3 3 0 0 1-3-3V4z"/><path d="M4 17a3 3 0 0 1 3-3h11M8 8h6M8 11h4"/></symbol>',
    '<symbol id="gi-chart" viewBox="0 0 24 24"><path d="M4 20V4M4 20h17"/><path d="M8 16v-5M12 16V7M16 16v-8M20 16v-3"/></symbol>',
    '<symbol id="gi-receipt" viewBox="0 0 24 24"><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3z"/><path d="M9 8h6M9 12h6M9 16h4"/></symbol>',
    '<symbol id="gi-key" viewBox="0 0 24 24"><circle cx="8" cy="8" r="4.5"/><path d="M11.2 11.2L21 21M17 17l2-2M14 14l2-2"/></symbol>',
    '<symbol id="gi-mask" viewBox="0 0 24 24"><path d="M4 6c5-2 11-2 16 0v5c0 5-3.5 9-8 9s-8-4-8-9V6z"/><path d="M8 11h.01M16 11h.01M9 15c2 1.4 4 1.4 6 0"/></symbol>',
    '<symbol id="gi-lock" viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></symbol>',
    '<symbol id="gi-search" viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/></symbol>',
    '<symbol id="gi-archive" viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/></symbol>',
    '<symbol id="gi-refresh" viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.4 6.4"/><path d="M20 4v7h-7"/></symbol>',
    '<symbol id="gi-download" viewBox="0 0 24 24"><path d="M12 3v12M7 10l5 5 5-5M4 21h16"/></symbol>',
    '<symbol id="gi-x" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></symbol>',
    '<symbol id="gi-chat" viewBox="0 0 24 24"><path d="M4 5h16v11H9l-5 4V5z"/><path d="M8 9h8M8 12h5"/></symbol>',
    '<symbol id="gi-puzzle" viewBox="0 0 24 24"><path d="M10 4a2 2 0 1 1 4 0v2h3a1 1 0 0 1 1 1v3h2a2 2 0 1 1 0 4h-2v3a1 1 0 0 1-1 1h-3v2a2 2 0 1 1-4 0v-2H7a1 1 0 0 1-1-1v-3H4a2 2 0 1 1 0-4h2V7a1 1 0 0 1 1-1h3V4z"/></symbol>',
    '<symbol id="gi-store" viewBox="0 0 24 24"><path d="M4 10v10h16V10"/><path d="M3 6h18l-1.5 4a2.6 2.6 0 0 1-5 0 2.6 2.6 0 0 1-5 0 2.6 2.6 0 0 1-5 0L3 6z"/><path d="M9 20v-6h6v6"/></symbol>',
    '<symbol id="gi-user" viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4.5 21a7.5 7.5 0 0 1 15 0"/></symbol>',
    '<symbol id="gi-pin" viewBox="0 0 24 24"><path d="M12 21s7-5.5 7-11a7 7 0 1 0-14 0c0 5.5 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/></symbol>',
    '<symbol id="gi-repeat" viewBox="0 0 24 24"><path d="M17 3l3 3-3 3M4 12V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 12v3a3 3 0 0 1-3 3H4"/></symbol>',
    '<symbol id="gi-alert" viewBox="0 0 24 24"><path d="M12 3l9 16H3L12 3z"/><path d="M12 9v5M12 17h.01"/></symbol>',
    '<symbol id="gi-external" viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></symbol>'
  ].join("");
  var sprite = '<svg id="ct-icon-sprite" width="0" height="0" style="position:absolute" aria-hidden="true"><defs>' + S + "</defs></svg>";
  if (document.body) {
    document.body.insertAdjacentHTML("afterbegin", sprite);
  } else {
    document.addEventListener("DOMContentLoaded", function () {
      document.body.insertAdjacentHTML("afterbegin", sprite);
    });
  }
})();
