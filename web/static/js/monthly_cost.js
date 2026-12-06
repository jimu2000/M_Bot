/* 本月消费页：调 GET /api/monthly-cost 渲染各账号本月至今费用。 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }

  // List separator for region names: "、" in Chinese, ", " in English. 订阅区域名单的分隔符：中文“、”，英文“, ”。
  function listSep() {
    return I18n && I18n.getLang && I18n.getLang() === "en" ? ", " : "、";
  }

  function fmtMoney(amount, currency) {
    var n = Number(amount) || 0;
    return n.toFixed(2) + " " + (currency || "SGD");
  }

  // Load month-to-date costs for all accounts (through the frontend cache; force=true skips the cache and re-fetches). 加载全部账号本月消费（走前端缓存；force=true 时跳过缓存重新拉取）。
  function loadMonthlyCost(force) {
    document.getElementById("monthly-cost-loading").hidden = false;
    document.getElementById("monthly-cost-error").hidden = true;
    document.getElementById("monthly-cost-cards").hidden = true;
    MBot.cachedApi("monthly-cost", "/api/monthly-cost", !!force).then(function (res) {
      var month = res.month || "";
      document.getElementById("monthly-cost-month").textContent =
        month ? "(" + month + ")" : "";
      var totals = res.totals || {};
      var totalText = Object.keys(totals).map(function (cur) {
        return fmtMoney(totals[cur], cur);
      }).join(listSep());
      document.getElementById("monthly-cost-total").textContent =
        totalText || fmtMoney(0, "SGD");
      var listEl = document.getElementById("monthly-cost-list");
      listEl.innerHTML = (res.accounts || []).map(function (acct) {
        var label = MBot.escapeHtml(acct.label || acct.profile || "—");
        if (acct.error) {
          return "<div class=\"card\"><h2>" + label + "</h2>" +
            "<p style=\"color: var(--danger);\">" +
            MBot.escapeHtml(t("monthly_cost.failed")) + "：" +
            MBot.escapeHtml(acct.error || "") + "</p></div>";
        }
        var over = !!acct.over_budget;
        var status = over ? t("monthly_cost.over") : t("monthly_cost.within");
        var statusClass = over ? "monthly-cost-status-over" : "monthly-cost-status-ok";
        var regions = (acct.regions || []).join(listSep()) || t("monthly_cost.none");
        return "<div class=\"card\"><h2>" + label + "</h2>" +
          "<div class=\"monthly-cost-row\">" +
          "<span class=\"monthly-cost-amount\">" +
          MBot.escapeHtml(fmtMoney(acct.mtd_cost, acct.currency)) + "</span>" +
          "<span class=\"" + statusClass + "\">" + MBot.escapeHtml(status) + "</span>" +
          "</div>" +
          "<p class=\"monthly-cost-meta\">" +
          MBot.escapeHtml(t("monthly_cost.budget") + ": " +
            fmtMoney(acct.budget, acct.currency)) + "</p>" +
          "<p class=\"monthly-cost-meta\">" +
          MBot.escapeHtml(t("monthly_cost.regions") + ": " + regions) + "</p>" +
          "</div>";
      }).join("");
      document.getElementById("monthly-cost-loading").hidden = true;
      document.getElementById("monthly-cost-cards").hidden = false;
    }).catch(function (err) {
      document.getElementById("monthly-cost-loading").hidden = true;
      document.getElementById("monthly-cost-error-text").textContent =
        t("monthly_cost.load_failed", {error: err.message || err});
      document.getElementById("monthly-cost-error").hidden = false;
    });
  }

  document.getElementById("btn-refresh-monthly-cost").addEventListener("click", function () {
    loadMonthlyCost(true);
  });

  loadMonthlyCost(false);
})();
