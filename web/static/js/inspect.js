/* 巡检计划页：计划增删 + 立即巡检 + 最近报告列表。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  var schedules = [];

  function renderSchedules() {
    var tbody = document.getElementById("inspect-tbody");
    var empty = document.getElementById("inspect-empty");
    empty.hidden = schedules.length !== 0;
    if (schedules.length === 0) {
      tbody.innerHTML = "";
      return;
    }
    tbody.innerHTML = schedules.map(function (s) {
      var esc = MBot.escapeHtml;
      var targets = (s.targets || []).join("、");
      if (targets.length > 60) targets = targets.slice(0, 60) + "…";
      return (
        "<tr data-schedule-id=\"" + esc(s.id) + "\">" +
          "<td class=\"mono\">" + esc(s.id) + "</td>" +
          "<td class=\"mono\">" + esc(s.cron) + "</td>" +
          "<td class=\"mono\" title=\"" + esc((s.targets || []).join("\n")) + "\">" + esc(targets) + "</td>" +
          "<td>" + (s.enabled
            ? '<span class="badge badge-green">' + esc(t("inspect.enabled")) + "</span>"
            : '<span class="badge badge-gray">' + esc(t("inspect.disabled")) + "</span>") + "</td>" +
          '<td><div class="row-actions">' +
            '<button type="button" class="btn btn-sm btn-primary" data-act="run">' + esc(t("inspect.run_now")) + "</button>" +
            '<button type="button" class="btn btn-sm btn-danger" data-act="delete">' + esc(t("inspect.delete")) + "</button>" +
          "</div></td>" +
        "</tr>"
      );
    }).join("");
  }

  function renderReports(reports) {
    var tbody = document.getElementById("report-tbody");
    if (!reports || reports.length === 0) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted);">' + MBot.escapeHtml(t("inspect.no_reports")) + "</td></tr>";
      return;
    }
    tbody.innerHTML = reports.map(function (r) {
      var esc = MBot.escapeHtml;
      var instances = r.instances || [];
      var running = instances.filter(function (i) { return i.state === "RUNNING"; }).length;
      var volumes = r.volumes || {};
      var errors = (r.errors || []).join("；");
      return (
        "<tr>" +
          "<td class=\"mono\">" + esc(r.scheduleId || "—") + "</td>" +
          "<td>" + esc(r.startedAt ? MBot.formatTime(r.startedAt) : "—") + "</td>" +
          "<td>" + esc(t("inspect.instances_summary", { total: instances.length, running: running })) + "</td>" +
          "<td>" + esc(t("inspect.volumes_summary", { count: volumes.count || 0, gb: volumes.totalGB || 0 })) + "</td>" +
          "<td>" + (r.ok
            ? '<span class="badge badge-green">' + esc(t("inspect.result_ok")) + "</span>"
            : '<span class="badge badge-red" title="' + esc(errors) + '">' + esc(t("inspect.result_issue")) + "</span>") + "</td>" +
        "</tr>"
      );
    }).join("");
  }

  async function loadAll() {
    try {
      var data = await MBot.api("/api/inspect-schedules");
      schedules = data.schedules || [];
      renderSchedules();
    } catch (err) {
      document.getElementById("inspect-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--danger);">' +
        MBot.escapeHtml(t("inspect.load_failed", { error: err.message })) + "</td></tr>";
    }
    try {
      var rep = await MBot.api("/api/inspect-reports");
      renderReports(rep.reports || []);
    } catch (err) {
      document.getElementById("report-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--text-muted);">' +
        MBot.escapeHtml(t("inspect.reports_load_failed")) + "</td></tr>";
    }
  }

  async function loadTargetInstances() {
    var sel = document.getElementById("inspect-targets");
    try {
      var res = await MBot.api("/api/instances");
      (res.instances || []).forEach(function (inst) {
        var opt = document.createElement("option");
        opt.value = inst.id;
        opt.textContent = (inst.displayName || inst["display-name"] || inst.id) + (inst.publicIp || inst["public-ip"] ? "（" + (inst.publicIp || inst["public-ip"]) + "）" : "");
        sel.appendChild(opt);
      });
    } catch (e) { /* 实例拉不到时保留全部/手动 */ }
    var manual = document.createElement("option");
    manual.value = "__manual__"; manual.textContent = "手动输入 OCID…";
    sel.appendChild(manual);
    sel.addEventListener("change", function () {
      document.getElementById("inspect-targets-custom").hidden = sel.value !== "__manual__";
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    loadAll(); loadTargetInstances();
    window.addEventListener("mbot-lang-change", function () { loadAll(); });
    document.getElementById("btn-refresh-inspect").addEventListener("click", loadAll);

    document.getElementById("inspect-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var cron = document.getElementById("inspect-cron").value.trim();
      var selVal = document.getElementById("inspect-targets").value;
      var targetsRaw = selVal === "__manual__" ? document.getElementById("inspect-targets-custom").value.trim() : selVal;
      if (!cron || !targetsRaw) {
        MBot.toast(t("inspect.cron_targets_required"), "error");
        return;
      }
      var targets = targetsRaw.split(",").map(function (t) { return t.trim(); })
        .filter(function (t) { return t.length > 0; });
      try {
        await MBot.api("/api/inspect-schedules", {
          method: "POST",
          body: { cron: cron, targets: targets, enabled: true },
        });
        MBot.toast(t("inspect.schedule_added"), "success");
        document.getElementById("inspect-cron").value = "";
        await loadAll();
      } catch (err) {
        MBot.toast(t("inspect.add_failed", { error: err.message }), "error");
      }
    });

    document.getElementById("inspect-tbody").addEventListener("click", async function (e) {
      var btn = e.target.closest("[data-act]");
      if (!btn) return;
      var row = btn.closest("[data-schedule-id]");
      var id = row.getAttribute("data-schedule-id");
      var act = btn.getAttribute("data-act");
      if (act === "run") {
        try {
          await MBot.api("/api/inspect-schedules/" + encodeURIComponent(id) + "/run", { method: "POST" });
          MBot.toast(t("inspect.run_submitted"), "success");
          setTimeout(loadAll, 3000);
        } catch (err) {
          MBot.toast(t("inspect.run_failed", { error: err.message }), "error");
        }
      } else if (act === "delete") {
        var ok = await MBot.confirmDialog(
          t("inspect.delete_title"), t("inspect.delete_confirm", { id: MBot.escapeHtml(id) }),
          t("inspect.confirm_delete"), true);
        if (!ok) return;
        try {
          await MBot.api("/api/inspect-schedules/" + encodeURIComponent(id), { method: "DELETE" });
          MBot.toast(t("inspect.schedule_deleted"), "success");
          await loadAll();
        } catch (err) {
          MBot.toast(t("inspect.delete_failed", { error: err.message }), "error");
        }
      }
    });
  });
})();
