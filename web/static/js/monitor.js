/* 云监控规则页。
 * 数据：GET /api/monitor/rules（流量守护 / 停机保活是 TG 侧配置的投影，
 * 自动关机 / 停机通知是 monitor_rules.json 里的持久化规则）。
 * 操作：POST /api/monitor/rules（新增）、PUT（修改，未用）、
 * DELETE /api/monitor/rules/{id}（删除持久化规则）、
 * POST /api/monitor/rules/{id}/toggle（开关）。
 * 自动关机默认关闭：开启时必须勾选“已阅读容量风险警告”，否则后端
 * 400 拒绝；页面上开启前还会再弹一次警告确认。
 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var rulesData = null;

  function showError(message) {
    document.getElementById("monitor-loading").hidden = true;
    document.getElementById("monitor-body").hidden = true;
    var box = document.getElementById("monitor-error");
    document.getElementById("monitor-error-text").textContent = message;
    box.hidden = false;
  }

  function shortTarget(rule) {
    if (!rule.instance_id) return t("monitor.all_instances");
    return "…" + rule.instance_id.slice(-4);
  }

  function thresholdText(rule) {
    if (rule.kind === "traffic_guard") {
      var parts = [];
      if (rule.threshold_gb !== null && rule.threshold_gb !== undefined) {
        parts.push(String(rule.threshold_gb) + "GB");
      }
      if (rule.action_label) parts.push(rule.action_label);
      return parts.join(" / ") || "—";
    }
    if (rule.kind === "auto_stop") {
      return rule.action_label || "—";
    }
    return "—";
  }

  function render() {
    if (!rulesData) return;
    document.getElementById("monitor-loading").hidden = true;
    document.getElementById("monitor-error").hidden = true;
    document.getElementById("monitor-body").hidden = false;
    document.getElementById("monitor-warning-text").textContent =
      rulesData.autoStopWarning || "";
    var body = document.getElementById("monitor-rules-body");
    body.innerHTML = "";
    var rules = rulesData.rules || [];
    document.getElementById("monitor-empty").hidden = rules.length !== 0;
    rules.forEach(function (rule) {
      var tr = document.createElement("tr");
      var nameTd = document.createElement("td");
      nameTd.textContent = rule.name || rule.id;
      if (rule.warning) {
        var warn = document.createElement("div");
        warn.style.cssText = "color: var(--danger); font-size: 12px;";
        warn.textContent = t("monitor.auto_stop_risk_short");
        nameTd.appendChild(warn);
      }
      tr.appendChild(nameTd);
      var kindTd = document.createElement("td");
      kindTd.textContent = rule.kind_label || rule.kind;
      tr.appendChild(kindTd);
      var targetTd = document.createElement("td");
      targetTd.textContent = shortTarget(rule);
      tr.appendChild(targetTd);
      var thresholdTd = document.createElement("td");
      thresholdTd.textContent = thresholdText(rule);
      tr.appendChild(thresholdTd);
      var statusTd = document.createElement("td");
      statusTd.textContent = rule.enabled
        ? t("monitor.enabled_on") : t("monitor.enabled_off");
      tr.appendChild(statusTd);
      var opsTd = document.createElement("td");
      var toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "btn";
      toggleBtn.textContent = rule.enabled
        ? t("monitor.disable") : t("monitor.enable");
      toggleBtn.addEventListener("click", function () {
        toggleRule(rule);
      });
      opsTd.appendChild(toggleBtn);
      if (rule.source === "rules") {
        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn";
        delBtn.style.marginLeft = "8px";
        delBtn.textContent = t("monitor.delete");
        delBtn.addEventListener("click", function () {
          deleteRule(rule);
        });
        opsTd.appendChild(delBtn);
      }
      tr.appendChild(opsTd);
      body.appendChild(tr);
    });
  }

  async function load() {
    try {
      rulesData = await MBot.api("/api/monitor/rules");
      render();
    } catch (err) {
      showError(err && err.message ? err.message : String(err));
    }
  }

  async function toggleRule(rule) {
    var next = !rule.enabled;
    if (next && rule.kind === "auto_stop") {
      if (!window.confirm(
        (rulesData.autoStopWarning || "") + "\n\n" +
        t("monitor.enable_auto_stop_confirm"))) {
        return;
      }
    }
    try {
      var payload = { enabled: next };
      if (next && rule.kind === "auto_stop") {
        payload.acknowledged_capacity_risk = true;
      }
      await MBot.api(
        "/api/monitor/rules/" + encodeURIComponent(rule.id) + "/toggle",
        { method: "POST", body: payload });
      await load();
    } catch (err) {
      window.alert(err && err.message ? err.message : String(err));
    }
  }

  async function deleteRule(rule) {
    if (!window.confirm(t("monitor.delete_confirm", { name: rule.name }))) {
      return;
    }
    try {
      await MBot.api(
        "/api/monitor/rules/" + encodeURIComponent(rule.id),
        { method: "DELETE" });
      await load();
    } catch (err) {
      window.alert(err && err.message ? err.message : String(err));
    }
  }

  function syncCreateForm() {
    var kind = document.getElementById("monitor-kind").value;
    var enabled = document.getElementById("monitor-enabled").checked;
    document.getElementById("monitor-threshold-group").hidden =
      kind !== "auto_stop";
    document.getElementById("monitor-ack-group").hidden =
      !(kind === "auto_stop" && enabled);
  }

  async function createRule() {
    var kind = document.getElementById("monitor-kind").value;
    var enabled = document.getElementById("monitor-enabled").checked;
    var ack = document.getElementById("monitor-ack").checked;
    var threshold = null;
    if (kind === "auto_stop") {
      threshold = Number(
        document.getElementById("monitor-threshold").value);
      if (!threshold || threshold <= 0) {
        window.alert(t("monitor.threshold_required"));
        return;
      }
    }
    if (kind === "auto_stop" && enabled && !ack) {
      window.alert(t("monitor.ack_required"));
      return;
    }
    var instanceId = document.getElementById("monitor-instance").value.trim();
    try {
      await MBot.api("/api/monitor/rules", {
        method: "POST",
        body: {
          kind: kind,
          name: document.getElementById("monitor-name").value.trim() || null,
          instance_id: instanceId || null,
          threshold_gb: threshold,
          enabled: enabled,
          acknowledged_capacity_risk: ack,
        },
      });
      document.getElementById("monitor-name").value = "";
      document.getElementById("monitor-instance").value = "";
      document.getElementById("monitor-enabled").checked = false;
      document.getElementById("monitor-ack").checked = false;
      syncCreateForm();
      await load();
    } catch (err) {
      window.alert(err && err.message ? err.message : String(err));
    }
  }

  document.getElementById("btn-refresh-monitor")
    .addEventListener("click", load);
  document.getElementById("btn-create-monitor")
    .addEventListener("click", createRule);
  document.getElementById("monitor-kind")
    .addEventListener("change", syncCreateForm);
  document.getElementById("monitor-enabled")
    .addEventListener("change", syncCreateForm);
  syncCreateForm();
  load();
})();
