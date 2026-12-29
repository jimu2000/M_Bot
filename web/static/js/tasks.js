/* 任务管理逻辑：任务列表、点行展开日志、取消运行中的任务
 *
 * 任务字段兼容多种键名（后端字段尚未最终定稿）：
 * 状态 status/state、类型 type/kind、开始时间 started_at/created_at、
 * 进度消息 message/progress/last_message、日志 logs/log_lines。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  var tasks = [];
  var currentFilter = "running";
  var expandedId = null;
  var pollTimer = null;
  var filterButtons = null;
  var lastRenderKey = "";
  var TASK_FILTERS = ["running", "failed", "success", "all"];

  function normalizeTaskFilter(value) {
    return TASK_FILTERS.indexOf(value) >= 0 ? value : "running";
  }

  function backendStatus(t) {
    return (t.status || t.state || "").toLowerCase();
  }

  function filterTasks(list, taskFilter) {
    taskFilter = normalizeTaskFilter(taskFilter);
    if (taskFilter === "all") return list;
    if (taskFilter === "failed") {
      return list.filter(function (task) { return backendStatus(task) === "failed"; });
    }
    if (taskFilter === "success") {
      return list.filter(function (task) { return backendStatus(task) === "done"; });
    }
    return list.filter(function (task) {
      var status = backendStatus(task);
      return status === "pending" || status === "running";
    });
  }

  function taskStatus(t) {
    return (t.status || t.state || "UNKNOWN").toUpperCase();
  }
  function isRunningStatus(status) {
    return status === "RUNNING" || status === "PENDING" || status === "IN_PROGRESS";
  }
  function taskMessage(t) {
    if (t.message) return t.message;
    if (t.progress && typeof t.progress === "string") return t.progress;
    if (t.last_message) return t.last_message;
    if (Array.isArray(t.logs) && t.logs.length) return t.logs[t.logs.length - 1];
    return "—";
  }
  function isRunning(t) {
    return isRunningStatus(taskStatus(t));
  }

  function statusBadge(t, s) {
    var label = window.MBotI18n ? window.MBotI18n.taskStatusLabel(s) : s;
    if (isRunningStatus(s)) return '<span class="badge badge-blue">' + MBot.escapeHtml(label) + "</span>";
    if (s === "SUCCESS" || s === "COMPLETED" || s === "DONE") return '<span class="badge badge-green">' + MBot.escapeHtml(label) + "</span>";
    if (s === "FAILED" || s === "ERROR") return '<span class="badge badge-red">' + MBot.escapeHtml(label) + "</span>";
    if (s === "CANCELLED" || s === "CANCELED") return '<span class="badge badge-gray">' + MBot.escapeHtml(label) + "</span>";
    return '<span class="badge badge-gray">' + MBot.escapeHtml(label) + "</span>";
  }

  function getFilterButtons() {
    if (!filterButtons) {
      filterButtons = Array.prototype.slice.call(
        document.querySelectorAll("#task-filters [data-filter]"));
    }
    return filterButtons;
  }

  function renderFilterButtons() {
    Array.prototype.forEach.call(getFilterButtons(), function (button) {
      button.classList.toggle("btn-primary",
        button.getAttribute("data-filter") === currentFilter);
    });
  }

  function renderKey() {
    var langMode = I18n && I18n.getMode ? I18n.getMode() : "";
    return currentFilter + "\n" + expandedId + "\n" + langMode + "\n" +
      JSON.stringify(tasks);
  }

  function renderEmptyTitle() {
    var title = document.getElementById("task-empty-title");
    if (title) title.textContent = t("tasks.empty_" + currentFilter);
  }

  function render() {
    var key = renderKey();
    if (key === lastRenderKey) return;
    lastRenderKey = key;

    var tbody = document.getElementById("task-tbody");
    var empty = document.getElementById("task-empty");
    var visible = filterTasks(tasks, currentFilter);
    empty.hidden = visible.length !== 0;
    renderFilterButtons();
    renderEmptyTitle();
    if (visible.length === 0) {
      tbody.innerHTML = "";
      return;
    }
    tbody.innerHTML = visible.map(function (task) {
      var esc = MBot.escapeHtml;
      var id = String(task.id);
      var expanded = expandedId === id;
      var status = taskStatus(task);
      var running = isRunningStatus(status);
      var cancelBtn = running
        ? '<button type="button" class="btn btn-sm btn-danger" data-act="cancel">' + t("common.cancel") + "</button>"
        : "";
      var deleteBtn = running
        ? ""
        : '<button type="button" class="btn btn-sm btn-danger" data-act="delete">' + t("tasks.delete") + "</button>";
      // Backend task fields: label (display text, e.g. "抢机：xxx" or shape + instance name) / kind (type; falls back to this when an old task has no label) / detail (description) / status (pending/running/done/failed/cancelled) / created_at (second-level timestamp). 后端任务字段：label（显示说明，如“抢机：xxx”或规格·实例名）/ kind（类型，旧任务无 label 时退回它）/ detail（说明）/ status（pending/running/done/failed/cancelled）/ created_at（秒级时间戳）。
      var sub = task.detail || task.display_name || "";
      var row =
        '<tr class="task-row' + (expanded ? " expanded" : "") + '" data-task-id="' + esc(id) + '">' +
          "<td><b>" + esc(task.label || task.type || task.kind || "—") + "</b>" +
            (sub ? "<br><span style=\"color: var(--text-muted); font-size: 12px;\">" + esc(sub) + "</span>" : "") + "</td>" +
          "<td>" + statusBadge(task, status) + "</td>" +
          "<td>" + esc(MBot.formatTime(task.started_at || task.created_at)) + "</td>" +
          "<td>" + esc(taskMessage(task)) + "</td>" +
          '<td><div class="row-actions">' + cancelBtn + deleteBtn + "</div></td>" +
        "</tr>";
      if (expanded) {
        row += '<tr class="task-detail-row"><td colspan="5">' +
          '<pre class="task-logs" id="task-logs-' + esc(id) + '">' + t("tasks.loading_logs") + "</pre></td></tr>";
      }
      return row;
    }).join("");
    if (expandedId) loadLogs(expandedId);
  }

  async function loadTasks() {
    try {
      /* 摘要列表（无 logs/result，含 last_message）；日志点开走详情接口。 */
      var data = await MBot.api("/api/tasks?limit=100");
      tasks = data.tasks || [];
      render();
      // Auto-poll only while a task is running; stop polling otherwise. 有运行中的任务时自动轮询，否则停掉轮询。
      var anyRunning = tasks.some(isRunning);
      if (anyRunning && !pollTimer) {
        pollTimer = setInterval(loadTasks, 5000);
      } else if (!anyRunning && pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    } catch (err) {
      document.getElementById("task-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--danger);">' +
        t("tasks.load_failed", {error: MBot.escapeHtml(err.message)}) + "</td></tr>";
    }
  }

  async function loadLogs(id) {
    var pre = document.getElementById("task-logs-" + id);
    if (!pre) return;
    try {
      var data = await MBot.api("/api/tasks/" + encodeURIComponent(id));
      var task = data.task || data;
      var logs = task.logs || task.log_lines || [];
      if (typeof logs === "string") {
        pre.textContent = logs;
      } else if (Array.isArray(logs) && logs.length) {
        pre.textContent = logs.map(function (line) {
          return typeof line === "string" ? line : JSON.stringify(line);
        }).join("\n");
      } else if (task.message) {
        pre.textContent = task.message;
      } else {
        pre.textContent = t("tasks.no_logs");
      }
    } catch (err) {
      pre.textContent = t("tasks.logs_failed", {error: err.message});
    }
  }

  async function cancelTask(id) {
    var ok = await MBot.confirmDialog(
      t("tasks.cancel_title"),
      "<p>" + t("tasks.cancel_body") + "</p>",
      t("tasks.cancel_confirm"), true
    );
    if (!ok) return;
    try {
      await MBot.api("/api/tasks/" + encodeURIComponent(id) + "/cancel", { method: "POST" });
      MBot.toast(t("tasks.cancelled"), "success");
      await loadTasks();
    } catch (err) {
      MBot.toast(t("tasks.cancel_failed", {error: err.message}), "error");
    }
  }

  async function deleteTask(id) {
    var ok = await MBot.confirmDialog(
      t("tasks.delete_title"),
      "<p>" + t("tasks.delete_body") + "</p>",
      t("tasks.delete_confirm"), true
    );
    if (!ok) return;
    try {
      await MBot.api("/api/tasks/" + encodeURIComponent(id), { method: "DELETE" });
      MBot.toast(t("tasks.deleted"), "success");
      if (expandedId === id) expandedId = null;
      await loadTasks();
    } catch (err) {
      MBot.toast(t("tasks.delete_failed", {error: err.message}), "error");
    }
  }

  /* ---------- 抢机计划 ---------- */
  var plans = [];

  function renderPlans() {
    var tbody = document.getElementById("plan-tbody");
    if (plans.length === 0) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted);">' + t("tasks.no_plans") + "</td></tr>";
      return;
    }
    tbody.innerHTML = plans.map(function (p) {
      var esc = MBot.escapeHtml;
      var shape = (p.shape || "").replace("VM.Standard.", "");
      var badge = p.enabled
        ? '<span class="badge badge-green">' + t("tasks.plan_enabled") + "</span>"
        : '<span class="badge badge-gray">' + t("tasks.plan_disabled") + "</span>";
      var toggleText = p.enabled ? t("tasks.plan_disable") : t("tasks.plan_enable");
      return (
        '<tr data-plan-id="' + esc(p.id) + '">' +
          "<td><b>" + esc(p.id) + "</b></td>" +
          '<td><span class="mono">' + esc(p.cron) + "</span></td>" +
          "<td>" + esc(shape) + t("tasks.plan_shape_detail", {ocpus: p.ocpus, memory_gb: p.memory_gb}) + "</td>" +
          "<td>" + badge + "</td>" +
          '<td><div class="row-actions">' +
            '<button type="button" class="btn btn-sm" data-act="toggle">' + toggleText + "</button>" +
            '<button type="button" class="btn btn-sm btn-danger" data-act="delete">' + t("tasks.delete") + "</button>" +
          "</div></td>" +
        "</tr>"
      );
    }).join("");
  }

  async function loadPlans() {
    try {
      var data = await MBot.api("/api/plans");
      plans = data.plans || [];
    } catch (err) {
      document.getElementById("plan-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--danger);">' +
        t("tasks.load_failed", {error: MBot.escapeHtml(err.message)}) + "</td></tr>";
      return;
    }
    renderPlans();
  }

  async function togglePlan(id, enabled) {
    try {
      await MBot.api("/api/plans/" + encodeURIComponent(id) + "/toggle", {
        method: "POST",
        body: { enabled: enabled },
      });
      MBot.toast(enabled ? t("tasks.plan_enabled_toast") : t("tasks.plan_disabled_toast"), "success");
      await loadPlans();
    } catch (err) {
      MBot.toast(t("tasks.op_failed", {error: err.message}), "error");
    }
  }

  async function deletePlan(id) {
    var ok = await MBot.confirmDialog(
      t("tasks.delete_plan_title"),
      "<p>" + t("tasks.delete_plan_body", {id: MBot.escapeHtml(id)}) + "</p>",
      t("tasks.delete_confirm"), true
    );
    if (!ok) return;
    try {
      await MBot.api("/api/plans/" + encodeURIComponent(id), { method: "DELETE" });
      MBot.toast(t("tasks.plan_deleted"), "success");
      await loadPlans();
    } catch (err) {
      MBot.toast(t("tasks.delete_failed", {error: err.message}), "error");
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    MBot.fillProfileSelect(document.getElementById("plan-profile")).catch(function () {});
    loadTasks();
    loadPlans();
    document.getElementById("btn-refresh-tasks").addEventListener("click", function () {
      loadTasks();
      loadPlans();
    });
    document.getElementById("task-filters").addEventListener("click", function (e) {
      var button = e.target.closest("[data-filter]");
      if (!button) return;
      currentFilter = normalizeTaskFilter(button.getAttribute("data-filter"));
      render();
    });

    // Re-render dynamic text after a language switch (task rows, plan rows and toasts go through the i18n dictionary). 语言切换后重渲染动态文案（任务行、计划行走 i18n 字典）。
    window.addEventListener("mbot-lang-change", function () {
      loadTasks();
      loadPlans();
    });

    document.getElementById("task-tbody").addEventListener("click", function (e) {
      var cancelBtn = e.target.closest('[data-act="cancel"]');
      if (cancelBtn) {
        e.stopPropagation();
        var row = cancelBtn.closest("[data-task-id]");
        cancelTask(row.getAttribute("data-task-id"));
        return;
      }
      var deleteBtn = e.target.closest('[data-act="delete"]');
      if (deleteBtn) {
        e.stopPropagation();
        var row = deleteBtn.closest("[data-task-id]");
        deleteTask(row.getAttribute("data-task-id"));
        return;
      }
      var rowEl = e.target.closest(".task-row");
      if (!rowEl) return;
      var id = rowEl.getAttribute("data-task-id");
      expandedId = expandedId === id ? null : id;
      render();
    });

    document.getElementById("plan-tbody").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-act]");
      if (!btn) return;
      var row = btn.closest("[data-plan-id]");
      var planId = row.getAttribute("data-plan-id");
      var plan = plans.find(function (p) { return String(p.id) === planId; });
      if (!plan) return;
      if (btn.getAttribute("data-act") === "toggle") {
        togglePlan(planId, !plan.enabled);
      } else if (btn.getAttribute("data-act") === "delete") {
        deletePlan(planId);
      }
    });

    document.getElementById("add-plan-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var cron = document.getElementById("plan-cron").value.trim();
      var shape = document.getElementById("plan-shape").value;
      var ocpus = parseInt(document.getElementById("plan-ocpus").value, 10);
      var memoryGb = parseInt(document.getElementById("plan-memory").value, 10);
      if (!cron) {
        MBot.toast(t("tasks.cron_required"), "error");
        return;
      }
      if (!ocpus || ocpus < 1 || ocpus > 4 || !memoryGb || memoryGb < 1 || memoryGb > 24) {
        MBot.toast(t("tasks.plan_range_error"), "error");
        return;
      }
      try {
        await MBot.api("/api/plans", {
          method: "POST",
          body: { cron: cron, shape: shape, ocpus: ocpus, memory_gb: memoryGb, profile: document.getElementById("plan-profile").value || null },
        });
        MBot.toast(t("tasks.plan_added"), "success");
        document.getElementById("add-plan-form").reset();
        document.getElementById("plan-ocpus").value = 1;
        document.getElementById("plan-memory").value = 6;
        await loadPlans();
      } catch (err) {
        MBot.toast(t("tasks.add_failed", {error: err.message}), "error");
      }
    });
  });
})();
