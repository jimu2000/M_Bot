/* 流量看门狗设置页。
 * 数据：GET /api/monitor/rules 的 trafficGuard；保存：PUT /api/monitor/traffic-guard。
 * 与机器人菜单 37 共用 traffic_guard.json。超限只通知/阻断/限速，不关机。
 */
(function () {
  "use strict";
  var I18n = window.MBotI18n;
  var currentProfile = null;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  function showError(message) {
    document.getElementById("monitor-loading").hidden = true;
    document.getElementById("monitor-body").hidden = true;
    document.getElementById("monitor-error-text").textContent = message;
    document.getElementById("monitor-error").hidden = false;
  }
  function updateHints() {
    var action = document.getElementById("guard-action").value || "notify";
    document.getElementById("guard-action-hint").textContent =
      t("monitor.action_hint_" + action);
    var threshold = Number(document.getElementById("guard-threshold").value);
    document.querySelectorAll(".guard-preset").forEach(function (btn) {
      var active = Number(btn.dataset.threshold) === threshold &&
        btn.dataset.action === action;
      btn.classList.toggle("btn-primary", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }
  function render(guard) {
    guard = guard || {};
    document.getElementById("monitor-loading").hidden = true;
    document.getElementById("monitor-error").hidden = true;
    document.getElementById("monitor-body").hidden = false;
    document.getElementById("guard-enabled").checked = !!guard.enabled;
    document.getElementById("guard-threshold").value =
      guard.threshold_gb != null ? guard.threshold_gb : 200;
    document.getElementById("guard-action").value = guard.action || "notify";
    document.getElementById("guard-notify").checked =
      guard.notify_enabled !== false;
    document.getElementById("guard-instances").value =
      (guard.instance_ids || []).join("\n");
    document.getElementById("guard-last").textContent = guard.last_triggered
      ? t("monitor.last_triggered", { time: String(guard.last_triggered).slice(0, 19).replace("T", " ") })
      : "";
    updateHints();
  }
  function esc(x) { return String(x == null ? "" : x).replace(/[&<>"']/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]; }); }
  async function loadInstances(guard) {
    var box = document.getElementById("guard-instances-status");
    try {
      var data = await MBot.api("/api/instances?profile=" + encodeURIComponent(currentProfile || ""));
      var instances = data.instances || [];
      if (!instances.length) { box.textContent = t("monitor.instances_empty"); return; }
      var rows = await Promise.all(instances.map(async function (inst) {
        var res = {};
        try { res = await MBot.api("/api/instances/" + encodeURIComponent(inst.id) + "/watchdog?profile=" + encodeURIComponent(currentProfile || "")); } catch (e) { res = { label: String(e && e.message || e) }; }
        return { inst: inst, res: res, wd: res.watchdog || null };
      }));
      var on = rows.filter(function (r) { return r.wd && r.wd.enabled; }).length;
      document.getElementById("guard-summary").textContent = t("monitor.summary", {
        state: t(guard.enabled ? "monitor.state_on" : "monitor.state_off"),
        threshold: guard.threshold_gb, action: t("monitor.action_" + (guard.action || "notify")),
        on: on, total: rows.length });
      var html = '<table style="width:100%;border-collapse:collapse;"><thead><tr>' +
        ["col_scope","col_instance","col_status","col_mode","col_threshold","col_used"].map(function(k){return '<th style="text-align:left;padding:6px;">'+esc(t("monitor."+k))+"</th>";}).join("") + "</tr></thead><tbody>";
      rows.forEach(function (r) {
        var wd = r.wd || {};
        var mode = wd.mode === 0 ? t("monitor.mode_block") : wd.mode === 1 ? t("monitor.mode_limit") : t("monitor.unknown");
        var label = (window.MBotI18n && MBotI18n.getLang && MBotI18n.getLang() === "en" ? r.res.label_en : r.res.label_zh) || r.res.label || (r.inst.watchdog && r.inst.watchdog.label_zh) || t("monitor.unknown");
        var scopeIds = (guard.instance_ids || []);
        var checked = !scopeIds.length || scopeIds.indexOf(r.inst.id) >= 0;
        html += "<tr><td style=\"padding:6px;\"><input type=\"checkbox\" class=\"guard-scope-check\" data-id=\"" + esc(r.inst.id) + "\"" + (checked ? " checked" : "") + "></td><td style=\"padding:6px;\">" + esc(r.inst.name || r.inst.id) + "<br><small>" + esc(r.inst.publicIp || "") + "</small></td>" +
          "<td style=\"padding:6px;\">" + esc(label) + "</td><td style=\"padding:6px;\">" + esc(mode) + "</td>" +
          "<td style=\"padding:6px;\">" + esc(wd.threshold_gb != null ? wd.threshold_gb + "GB" : "—") + "</td>" +
          "<td style=\"padding:6px;\">" + esc(wd.used_gb != null ? Number(wd.used_gb).toFixed(2) + "GB" : "—") + "</td></tr>";
      });
      box.innerHTML = html + "</tbody></table>";
      box.querySelectorAll(".guard-scope-check").forEach(function (cb) {
        cb.addEventListener("change", function () {
          var all = box.querySelectorAll(".guard-scope-check");
          var picked = Array.prototype.filter.call(all, function (x) { return x.checked; })
            .map(function (x) { return x.dataset.id; });
          // 全选 = 全部实例（留空）；部分勾选 = 指定范围，如实回显到文本框。
          document.getElementById("guard-instances").value =
            picked.length === all.length ? "" : picked.join("\n");
        });
      });
    } catch (err) { box.textContent = t("monitor.instances_error", { error: err && err.message ? err.message : String(err) }); }
  }
  async function load() {
    try {
      var data = await MBot.api("/api/monitor/rules?profile=" + encodeURIComponent(currentProfile || ""));
      render(data.trafficGuard);
      loadInstances(data.trafficGuard || {});
    } catch (err) { showError(err && err.message ? err.message : String(err)); }
  }
  async function save() {
    var threshold = Number(document.getElementById("guard-threshold").value);
    if (!threshold || threshold <= 0) {
      window.alert(t("monitor.threshold_required")); return;
    }
    var ids = document.getElementById("guard-instances").value
      .split(/[\n,]+/).map(function (x) { return x.trim(); })
      .filter(function (x) { return x; });
    try {
      var data = await MBot.api("/api/monitor/traffic-guard", {
        method: "PUT",
        body: {
          enabled: document.getElementById("guard-enabled").checked,
          threshold_gb: threshold,
          action: document.getElementById("guard-action").value,
          notify_enabled: document.getElementById("guard-notify").checked,
          instance_ids: ids,
          profile: currentProfile,
        },
      });
      render(data.trafficGuard);
      var g = data.trafficGuard || {};
      var savedEl = document.getElementById("guard-saved");
      savedEl.textContent = t("monitor.saved_echo", {
        state: t(g.enabled ? "monitor.state_on" : "monitor.state_off"),
        threshold: g.threshold_gb,
        action: t("monitor.action_" + (g.action || "notify")),
        scope: (g.instance_ids || []).length
          ? (g.instance_ids.length + "") : t("monitor.all_instances") });
      savedEl.hidden = false;
      loadInstances(g);
    } catch (err) { window.alert(err && err.message ? err.message : String(err)); }
  }
  document.querySelectorAll(".guard-preset").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.getElementById("guard-threshold").value = btn.dataset.threshold;
      document.getElementById("guard-action").value = btn.dataset.action;
      updateHints();
    });
  });
  document.getElementById("guard-action").addEventListener("change", updateHints);
  document.getElementById("guard-threshold").addEventListener("input", updateHints);
  document.getElementById("btn-refresh-monitor").addEventListener("click", load);
  document.getElementById("btn-save-guard").addEventListener("click", save);
  document.getElementById("btn-apply-all").addEventListener("click", async function () {
    var threshold = Number(document.getElementById("guard-threshold").value);
    if (!threshold || threshold <= 0) { window.alert(t("monitor.threshold_required")); return; }
    var box = document.getElementById("guard-apply-results");
    box.textContent = t("monitor.applying");
    try {
      var data = await MBot.api("/api/monitor/traffic-guard/apply-all", {
        method: "POST",
        body: { enabled: document.getElementById("guard-enabled").checked,
          threshold_gb: threshold,
          action: document.getElementById("guard-action").value,
          notify_enabled: document.getElementById("guard-notify").checked,
          instance_ids: [], profile: currentProfile },
      });
      var lines = (data.results || []).map(function (r) {
        return (r.ok ? "✅ " : "❌ ") + r.profile + " / " +
          (r.instance || "-") + "：" + r.message;
      });
      box.innerHTML = "<p>" + esc(t("monitor.apply_done",
        { ok: data.succeeded, fail: data.failed })) + "</p><pre>" +
        esc(lines.join("\n")) + "</pre>";
      load();
    } catch (err) { box.textContent = err && err.message ? err.message : String(err); }
  });
  var profileSelect = document.getElementById("profile-select");
  MBot.fillProfileSelect(profileSelect).then(function (profile) {
    currentProfile = profile; load();
  }).catch(function () { load(); });
  profileSelect.addEventListener("change", function (e) {
    currentProfile = e.target.value;
    if (MBot.setProfile) MBot.setProfile(currentProfile);
    load();
  });
})();
