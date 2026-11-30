/* Theme bootstrap: apply the saved theme as early as possible to avoid
   a page flash. Must run synchronously in <head> (no async/defer):
   an external classic script in <head> blocks parsing just like the
   inline block it replaces, so first paint still sees the right theme.
   主题初始化：尽早应用已保存的主题，避免页面闪烁。必须在 <head> 里
   同步执行（不加 async/defer）：head 里的外联经典脚本同样会阻塞
   解析，与被替换的内联块效果一致，首屏仍能看到正确主题。 */
(function () {
  try {
    var t = localStorage.getItem("mbot-theme") || "classic";
    var m = localStorage.getItem("mbot-mode") || "light";
    var fixed = { starry: "dark", forest: "dark", ocean: "dark", obsidian: "dark", sunset: "light", sakura: "light", mint: "light", ice: "light", desert: "light" };
    document.documentElement.setAttribute("data-theme", t);
    document.documentElement.setAttribute("data-mode", fixed[t] || m);
  } catch (e) { /* 隐私模式下 localStorage 不可用时用默认主题 */ }
})();
