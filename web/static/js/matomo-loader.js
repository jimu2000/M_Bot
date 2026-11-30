/* Matomo loader (externalised so CSP script-src needs no
   'unsafe-inline'). The tracker URL and site id come from the
   data-matomo-url / data-matomo-site-id attributes of this script tag
   (rendered by the template only when MBOT_MATOMO_URL and
   MBOT_MATOMO_SITE_ID are both configured).
   Matomo 加载器（外联，CSP script-src 不再需要 'unsafe-inline'）。
   跟踪地址与站点 ID 由本 script 标签的 data-matomo-url /
   data-matomo-site-id 属性传入（模板仅在两者都配了时渲染）。 */
(function () {
  var el = document.currentScript;
  var u = el && el.getAttribute("data-matomo-url");
  var siteId = el && el.getAttribute("data-matomo-site-id");
  if (!u || !siteId) {
    return;
  }
  var _paq = window._paq = window._paq || [];
  _paq.push(['trackPageView']);
  _paq.push(['enableLinkTracking']);
  (function () {
    _paq.push(['setTrackerUrl', u + 'matomo.php']);
    _paq.push(['setSiteId', siteId]);
    var d = document, g = d.createElement('script'),
      s = d.getElementsByTagName('script')[0];
    g.async = true;
    g.src = u + 'matomo.js';
    s.parentNode.insertBefore(g, s);
  })();
})();
