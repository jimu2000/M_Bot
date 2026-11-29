/* Bark 通知设置页（菜单 43 的网页版）。
 * 数据：GET /api/bark/status（开关、是否配齐、地址脱敏、Key 是否已设）。
 * 操作：POST /api/bark/config（保存地址/Key）、POST /api/bark/toggle
 * （开关）、POST /api/bark/test（测试推送，不依赖开关）、
 * POST /api/bark/generate-key（自动生成 32 位 Key，返回 Key 原文 +
 * 二维码，只显示一次；生成后旧 Key 立即失效）。
 * 与机器人端共用 tgbot/data/bark.json，两边改的配置互相可见。
 * Key 与地址原文绝不在页面上显示（自动生成的 Key 例外：生成后
 * 必须同步到 Bark App，所以弹窗显示一次 + 二维码扫码添加）。
 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var statusData = null;

  function showError(message) {
    document.getElementById("bark-loading").hidden = true;
    document.getElementById("bark-body").hidden = true;
    var box = document.getElementById("bark-error");
    document.getElementById("bark-error-text").textContent = message;
    box.hidden = false;
  }

  function render() {
    if (!statusData) return;
    document.getElementById("bark-loading").hidden = true;
    document.getElementById("bark-error").hidden = true;
    document.getElementById("bark-body").hidden = false;
    document.getElementById("bark-enabled-status").textContent =
      statusData.enabled ? t("bark.enabled_on") : t("bark.enabled_off");
    document.getElementById("bark-url-masked").textContent =
      statusData.url_masked || t("bark.not_set");
    document.getElementById("bark-key-status").textContent =
      statusData.key_set ? t("bark.key_set") : t("bark.key_not_set");
    var hint = document.getElementById("bark-hint");
    if (!statusData.configured) {
      hint.textContent = t("bark.hint_setup");
    } else if (!statusData.enabled) {
      hint.textContent = t("bark.hint_ready");
    } else {
      hint.textContent = t("bark.hint_enabled");
    }
    var toggleBtn = document.getElementById("btn-bark-toggle");
    toggleBtn.textContent = statusData.enabled ? t("bark.disable_push") : t("bark.enable_push");
    toggleBtn.disabled = !statusData.configured && !statusData.enabled;
    document.getElementById("btn-bark-test").disabled =
      !statusData.configured;
  }

  async function load() {
    try {
      statusData = await MBot.api("/api/bark/status");
      render();
    } catch (err) {
      showError(t("bark.load_failed", { error: err.message }));
    }
  }

  async function saveConfig() {
    var url = document.getElementById("bark-url-input").value.trim();
    var key = document.getElementById("bark-key-input").value.trim();
    if (!url && !key) {
      MBot.toast(t("bark.fill_url_or_key"), "error");
      return;
    }
    try {
      statusData = await MBot.api("/api/bark/config", {
        method: "POST", body: { url: url, key: key },
      });
      document.getElementById("bark-url-input").value = "";
      document.getElementById("bark-key-input").value = "";
      MBot.toast(t("bark.saved"), "success");
      render();
    } catch (err) {
      MBot.toast(t("bark.save_failed", { error: err.message }), "error");
    }
  }

  async function toggle() {
    if (!statusData) return;
    var target = !statusData.enabled;
    try {
      statusData = await MBot.api("/api/bark/toggle", {
        method: "POST", body: { enabled: target },
      });
      MBot.toast(target ? t("bark.push_enabled") : t("bark.push_disabled"), "success");
      render();
    } catch (err) {
      MBot.toast(t("bark.op_failed", { error: err.message }), "error");
    }
  }

  async function testPush() {
    try {
      await MBot.api("/api/bark/test", { method: "POST", body: {} });
      MBot.toast(t("bark.test_sent"), "success");
    } catch (err) {
      MBot.toast(t("bark.test_failed", { error: err.message }), "error");
    }
  }

  async function generateKey() {
    var ok = await MBot.confirmDialog(
      t("bark.gen_confirm_title"),
      t("bark.gen_confirm_body"),
      t("bark.gen_confirm_btn"), true);
    if (!ok) return;
    try {
      var result = await MBot.api("/api/bark/generate-key", { method: "POST", body: {} });
      statusData = result;
      render();
      // The Key is shown only this once (after the backend saves it, it can no longer be looked up; it must be synced into the Bark App). Key 只显示这一次（后端保存后不再可查；必须同步到 Bark App）。
      var body = t("bark.gen_result_body");
      if (result.qr_png) {
        body += "<p style=\"text-align: center;\"><img src=\"" + result.qr_png +
          "\" alt=\"" + t("bark.gen_qr_alt") + "\" style=\"width: 180px; height: 180px;\"></p>";
      }
      body += "<p><code>" + MBot.escapeHtml(result.key) + "</code></p>" +
        t("bark.gen_result_note");
      await MBot.confirmDialog(t("bark.gen_result_title"), body, t("bark.gen_result_btn"));
    } catch (err) {
      MBot.toast(t("bark.gen_failed", { error: err.message }), "error");
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.getElementById("btn-refresh-bark").addEventListener("click", load);
    document.getElementById("btn-save-bark-config").addEventListener("click", saveConfig);
    document.getElementById("btn-bark-toggle").addEventListener("click", toggle);
    document.getElementById("btn-bark-test").addEventListener("click", testPush);
    document.getElementById("btn-gen-bark-key").addEventListener("click", generateKey);
    // Re-render dynamic text after a language switch. 语言切换后重渲染动态文案。
    window.addEventListener("mbot-lang-change", function () { render(); });
    load();
  });
})();
