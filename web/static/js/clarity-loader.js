/* Microsoft Clarity loader (externalised so CSP script-src needs no
   'unsafe-inline'). The Clarity project id comes from the
   data-clarity-id attribute of this script tag (rendered by the
   template only when MBOT_CLARITY_ID is configured).
   Microsoft Clarity 加载器（外联，CSP script-src 不再需要
   'unsafe-inline'）。Clarity 项目 ID 由本 script 标签的
   data-clarity-id 属性传入（模板仅在配了 MBOT_CLARITY_ID 时渲染）。 */
(function () {
  var id = document.currentScript
    && document.currentScript.getAttribute("data-clarity-id");
  if (!id) {
    return;
  }
  (function (c, l, a, r, i, t, y) {
    c[a] = c[a] || function () { (c[a].q = c[a].q || []).push(arguments); };
    t = l.createElement(r);
    t.async = 1;
    t.src = "https://www.clarity.ms/tag/" + i;
    y = l.getElementsByTagName(r)[0];
    y.parentNode.insertBefore(t, y);
  })(window, document, "clarity", "script", id);
})();
