/* 证书管理页：调 GET /api/cert/status 渲染证书状态，续期走 POST /api/cert/renew（异步任务 + 轮询状态）。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var renewTimer = null;
  var currentDomain = null;

  /* 状态文案走 i18n 字典（值是键名，使用处再 t()，语言切换才生效）。 */
  var STATUS_TEXT = {
    valid: "cert.status_valid",
    expiring: "cert.status_expiring",
    expired: "cert.status_expired",
    none: "cert.status_none",
  };

  /* 来源里只有 nginx 需要翻译（其余是产品名原文）；值是 i18n 键名。 */
  var SOURCE_TEXT = {
    nginx: "cert.source_nginx",
  };

  function fmtHours(hours) {
    if (hours == null) return "—";
    if (hours < 0) return t("cert.expired_hours", { hours: Math.abs(hours) });
    var days = Math.floor(hours / 24);
    if (days > 0) return t("cert.remaining_days", { days: days, hours: hours % 24 });
    return t("cert.remaining_hours", { hours: hours });
  }

  function loadCert() {
    document.getElementById("cert-loading").hidden = false;
    document.getElementById("cert-error").hidden = true;
    document.getElementById("cert-cards").hidden = true;
    MBot.api("/api/cert/status").then(function (res) {
      currentDomain = res.domain;
      document.getElementById("cert-acme").textContent = res.acmeEnabled ? t("cert.installed") : t("cert.not_installed");
      var sourceKey = SOURCE_TEXT[res.source];
      document.getElementById("cert-source").textContent =
        sourceKey ? t(sourceKey) : (res.source || "—");
      document.getElementById("cert-domain").textContent = res.domain || "—";
      document.getElementById("cert-issuer").textContent = res.issuer || "—";
      document.getElementById("cert-not-before").textContent =
        res.notBefore ? MBot.formatTime(res.notBefore) : "—";
      document.getElementById("cert-not-after").textContent =
        res.notAfter ? MBot.formatTime(res.notAfter) : "—";
      document.getElementById("cert-remaining").textContent = fmtHours(res.remainingHours);
      var statusEl = document.getElementById("cert-status");
      var statusKey = STATUS_TEXT[res.status];
      statusEl.textContent = statusKey ? t(statusKey) : (res.status || "—");
      statusEl.style.color = res.status === "valid" ? "var(--success, #22c55e)"
        : res.status === "expiring" ? "var(--warning, #eab308)"
        : res.status === "expired" ? "var(--danger)" : "inherit";
      var renewBtn = document.getElementById("btn-renew-cert");
      var canRenew = res.domain && res.source === "acme.sh" && res.acmeEnabled;
      renewBtn.disabled = !canRenew;
      var hint = "";
      if (!res.domain) hint = t("cert.hint_no_cert");
      else if (res.source === "certbot") hint = t("cert.hint_certbot");
      else if (res.source === "lego") hint = t("cert.hint_lego");
      else if (res.source === "nginx") hint = t("cert.hint_not_acme");
      else if (!res.acmeEnabled) hint = t("cert.hint_no_acme");
      document.getElementById("cert-renew-hint").textContent = hint;
      document.getElementById("cert-loading").hidden = true;
      document.getElementById("cert-cards").hidden = false;
    }).catch(function (err) {
      document.getElementById("cert-loading").hidden = true;
      document.getElementById("cert-error-text").textContent =
        t("cert.load_failed", { error: err.message || err });
      document.getElementById("cert-error").hidden = false;
    });
  }

  function pollRenew(taskId) {
    var statusEl = document.getElementById("cert-renew-status");
    var outputEl = document.getElementById("cert-renew-output");
    document.getElementById("cert-renew-card").hidden = false;
    if (renewTimer) clearTimeout(renewTimer);
    MBot.api("/api/cert/renew/" + encodeURIComponent(taskId)).then(function (res) {
      var task = res.task || {};
      statusEl.textContent = task.error
        ? t("cert.renew_status_error", { status: task.status || "—", error: task.error })
        : t("cert.renew_status", { status: task.status || "—" });
      outputEl.textContent = task.output || "";
      if (task.status === "running") {
        renewTimer = setTimeout(function () { pollRenew(taskId); }, 2000);
      } else if (task.status === "done") {
        MBot.toast(t("cert.renew_success"), "success");
        loadCert();
      } else {
        MBot.toast(t("cert.renew_failed", { error: task.error || t("cert.unknown_error") }), "error");
      }
    }).catch(function (err) {
      statusEl.textContent = t("cert.poll_failed", { error: err.message || err });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    loadCert();
    // Re-render dynamic text after a language switch. 语言切换后重渲染动态文案。
    window.addEventListener("mbot-lang-change", function () { loadCert(); });
    document.getElementById("btn-refresh-cert").addEventListener("click", loadCert);
    document.getElementById("btn-renew-cert").addEventListener("click", async function () {
      if (!currentDomain) return;
      var ok = await MBot.confirmDialog(
        t("cert.renew"),
        t("cert.renew_confirm_body", { domain: MBot.escapeHtml(currentDomain) }),
        t("cert.renew_confirm_btn"), false);
      if (!ok) return;
      try {
        var res = await MBot.api("/api/cert/renew", {
          method: "POST",
          body: { domain: currentDomain, confirm: true },
        });
        MBot.toast(t("cert.renew_submitted"), "info");
        pollRenew(res.taskId);
      } catch (err) {
        MBot.toast(t("cert.renew_submit_failed", { error: err.message }), "error");
      }
    });
  });
})();
