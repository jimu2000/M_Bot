/* GFW 自动换 IP 页（菜单 16 的网页版）。
 * 数据：GET /api/gfw/status（Key 状态 + 已开启 + 上次检查）、
 * GET /api/gfw/instances?profile=&region=（当前账号当前区域的 RUNNING 实例）。
 * 操作：POST /api/gfw/key（保存 Key）、POST /api/gfw/toggle（开关）、
 * POST /api/gfw/check-now（后台立即检查，完成后发通知）。
 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }

  var currentProfile = "DEFAULT";
  var currentRegion = null;  // Current working region, restored by fillRegionSelect (only multi-region accounts have the second dropdown). 当前工作区域，由 fillRegionSelect 恢复（多区账号才有二级下拉）。
  var statusData = null;
  var instances = [];

  function statusMark(status) {
    var marks = {
      healthy: t("gfw.status_healthy"),
      recovered: t("gfw.status_recovered"),
      exhausted: t("gfw.status_exhausted"),
      unknown: t("gfw.status_unknown"),
      error: t("gfw.status_error"),
      skipped: t("gfw.status_skipped")
    };
    return marks[status] || status || "—";
  }

  function showError(message) {
    document.getElementById("gfw-loading").hidden = true;
    document.getElementById("gfw-body").hidden = true;
    var box = document.getElementById("gfw-error");
    document.getElementById("gfw-error-text").textContent = message;
    box.hidden = false;
  }

  function lastCheckText(instanceId) {
    if (!statusData || !statusData.last_check) return "—";
    var entry = statusData.last_check[instanceId];
    if (!entry) return "—";
    var mark = statusMark(entry.status);
    var at = (entry.at || "").slice(0, 16).replace("T", " ");
    return mark + (at ? t("gfw.last_check_at", { at: at }) : "") +
      (entry.detail ? " " + entry.detail : "");
  }

  function render() {
    var statusEl = document.getElementById("gfw-key-status");
    if (statusData.configured) {
      statusEl.textContent = t("gfw.key_set", { key: statusData.key_masked });
    } else {
      statusEl.textContent = t("gfw.key_not_set");
    }
    var enabled = statusData.enabled || {};
    var enabledCount = Object.keys(enabled).length;
    document.getElementById("gfw-enabled-count").textContent =
      t("gfw.enabled_count", { count: enabledCount, minutes: statusData.interval_minutes || 30 });
    document.getElementById("btn-gfw-check-now").disabled =
      !(statusData.configured && enabledCount > 0);

    var tbody = document.getElementById("gfw-tbody");
    if (!instances.length) {
      tbody.innerHTML = "<tr><td colspan=\"4\" style=\"color: var(--text-muted);\">" +
        MBot.escapeHtml(t("gfw.no_instances")) + "</td></tr>";
      return;
    }
    var html = "";
    instances.forEach(function (inst) {
      var on = !!enabled[inst.id];
      html += "<tr>" +
        "<td>" + MBot.escapeHtml(inst["display-name"] || "?") + "</td>" +
        "<td>" + MBot.escapeHtml(inst["public-ip"] || "—") + "</td>" +
        "<td><button type=\"button\" class=\"btn\" data-gfw-toggle=\"" +
        MBot.escapeHtml(inst.id) + "\" data-enabled=\"" + (on ? "1" : "0") +
        "\">" + MBot.escapeHtml(on ? t("gfw.toggle_on") : t("gfw.toggle_off")) + "</button></td>" +
        "<td>" + MBot.escapeHtml(lastCheckText(inst.id)) + "</td>" +
        "</tr>";
    });
    tbody.innerHTML = html;
    tbody.querySelectorAll("[data-gfw-toggle]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        toggleInstance(btn.getAttribute("data-gfw-toggle"),
                       btn.getAttribute("data-enabled") !== "1");
      });
    });
  }

  function loadAll(force) {
    document.getElementById("gfw-loading").hidden = false;
    document.getElementById("gfw-error").hidden = true;
    document.getElementById("gfw-body").hidden = true;
    Promise.all([
      MBot.api("/api/gfw/status"),
      MBot.cachedApi("gfw:instances:" + currentProfile + ":" + (currentRegion || ""),
        MBot.withProfile("/api/gfw/instances", currentProfile, currentRegion), !!force)
    ]).then(function (results) {
      statusData = results[0];
      instances = (results[1] && results[1].instances) || [];
      document.getElementById("gfw-loading").hidden = true;
      document.getElementById("gfw-body").hidden = false;
      render();
    }).catch(function (err) {
      showError(t("gfw.load_failed", { error: err && err.message ? err.message : err }));
    });
  }

  function toggleInstance(instanceId, enable) {
    var inst = null;
    instances.forEach(function (item) {
      if (item.id === instanceId) inst = item;
    });
    MBot.api("/api/gfw/toggle", {
      method: "POST",
      body: JSON.stringify({
        instance_id: instanceId,
        enabled: enable,
        profile: currentProfile,
        region: currentRegion,
        name: inst ? inst["display-name"] : "",
        ip: inst ? inst["public-ip"] : ""
      })
    }).then(function () {
      MBot.toast(enable ? t("gfw.monitor_enabled") : t("gfw.monitor_disabled"), "success");
      loadAll(true);
    }).catch(function (err) {
      MBot.toast(t("gfw.toggle_failed", { error: err && err.message ? err.message : err }), "error");
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var profileSelect = document.getElementById("profile-select");
    var regionSelect = document.getElementById("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile || "DEFAULT";
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadAll(false);
    });
    // Re-render dynamic text after a language switch (status badges, toggle buttons, etc. go through the i18n dictionary). 语言切换后重渲染动态文案（状态徽标、开关按钮等走 i18n 字典）。
    window.addEventListener("mbot-lang-change", function () { loadAll(false); });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      // Switching accounts resets the region to the new account's home region (same as the bot). 切账号时区域重置为新账号的主区（与机器人端一致）。
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadAll(true);
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      loadAll(true);
    });
    document.getElementById("btn-refresh-gfw").addEventListener("click", function () {
      loadAll(true);
    });
    document.getElementById("btn-save-gfw-key").addEventListener("click", function () {
      var input = document.getElementById("gfw-key-input");
      var key = (input.value || "").trim();
      if (!key) {
        MBot.toast(t("gfw.paste_key_first"), "error");
        return;
      }
      MBot.api("/api/gfw/key", {
        method: "POST",
        body: JSON.stringify({ key: key })
      }).then(function (res) {
        input.value = "";
        MBot.toast(t("gfw.key_saved", { key: res.key_masked }), "success");
        loadAll(true);
      }).catch(function (err) {
        MBot.toast(t("gfw.save_failed", { error: err && err.message ? err.message : err }), "error");
      });
    });
    document.getElementById("btn-gfw-check-now").addEventListener("click", function () {
      MBot.api("/api/gfw/check-now", { method: "POST" }).then(function () {
        MBot.toast(t("gfw.check_started"), "success");
      }).catch(function (err) {
        MBot.toast(t("gfw.check_failed", { error: err && err.message ? err.message : err }), "error");
      });
    });
  });
})();
