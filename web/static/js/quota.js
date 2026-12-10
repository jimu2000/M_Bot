/* 配额页：调 GET /api/quota 渲染 A1 / E2 / 启动盘三项免费额度。 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }

  // List separator for instance / volume names: "、" in Chinese, ", " in English. 实例/启动盘名单的分隔符：中文“、”，英文“, ”。
  function listSep() {
    return I18n && I18n.getLang && I18n.getLang() === "en" ? ", " : "、";
  }

  var currentProfile = null;  // Current account (profile), restored by fillProfileSelect. 当前账号（profile），由 fillProfileSelect 恢复。
  var currentRegion = null;  // Current working region, restored by fillRegionSelect (only multi-region accounts have the second dropdown). 当前工作区域，由 fillRegionSelect 恢复（多区账号才有二级下拉）。
  function setBar(fillId, textId, used, limit, unit) {
    var fill = document.getElementById(fillId);
    var text = document.getElementById(textId);
    var pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
    fill.style.width = pct + "%";
    fill.classList.toggle("full", pct >= 100);
    fill.classList.toggle("warn", pct >= 80 && pct < 100);
    text.textContent = t("quota.bar", {
      used: used, limit: limit, unit: unit,
      remaining: Math.max(0, limit - used),
    });
  }

  // Instance / boot-volume lists arrive as objects ({id, display_name, ...}); join() on objects prints "[object Object]", so map to display_name first (a plain string passes through). Items without any name are dropped (return "" and let the filter remove them) instead of returning the raw object, which join() would print as "[object Object]". 实例/启动盘列表是对象（{id, display_name, ...}），直接 join 会打出 "[object Object]"，先取 display_name 再拼（本来就是字符串的原样通过）。没有名字的项返回空串由过滤去掉，不返回原对象（否则 join 会打出 "[object Object]"）。
  function names(list) {
    return (list || []).map(function (item) {
      if (!item) return "";
      if (typeof item === "string") return item;
      return item.display_name || item.name || "";
    }).filter(function (name) { return !!name; });
  }

  // Load the quota summary (through the frontend cache; force=true skips the cache and re-fetches). 加载配额汇总（走前端缓存；force=true 时跳过缓存重新拉取）。
  function loadQuota(force) {
    var prof = (currentProfile || "DEFAULT") + ":" + (currentRegion || "");
    document.getElementById("quota-loading").hidden = false;
    document.getElementById("quota-error").hidden = true;
    document.getElementById("quota-cards").hidden = true;
    MBot.cachedApi("quota:summary:" + prof,
      MBot.withProfile("/api/quota", currentProfile, currentRegion), !!force).then(function (res) {
      var s = res.summary;
      document.getElementById("quota-profile").textContent = res.profileLabel || res.profile || "—";
      document.getElementById("quota-overall").textContent = s.overall_ok
        ? t("quota.overall_ok")
        : t("quota.overall_over");
      setBar("a1-ocpu-fill", "a1-ocpu-text", s.a1.ocpu_used, s.a1.ocpu_limit, t("quota.unit_cores"));
      setBar("a1-mem-fill", "a1-mem-text", s.a1.memory_used_gb, s.a1.memory_limit_gb, t("quota.unit_gb"));
      setBar("e2-fill", "e2-text", s.e2.count, s.e2.limit, t("quota.unit_instances"));
      setBar("boot-fill", "boot-text", s.boot_volume.used_gb, s.boot_volume.limit_gb, t("quota.unit_gb"));
      document.getElementById("a1-instances").textContent =
        t("quota.instances_list", {names: names(s.a1.instances).join(listSep()) || t("quota.none")});
      document.getElementById("e2-instances").textContent =
        t("quota.instances_list", {names: names(s.e2.instances).join(listSep()) || t("quota.none")});
      document.getElementById("boot-volumes").textContent =
        t("quota.boot_list", {names: names(s.boot_volume.volumes).join(listSep()) || t("quota.none")});
      document.getElementById("quota-loading").hidden = true;
      document.getElementById("quota-cards").hidden = false;
      loadA1Health(force);
      loadA1Quota(force);
    }).catch(function (err) {
      document.getElementById("quota-loading").hidden = true;
      document.getElementById("quota-error-text").textContent =
        t("quota.load_failed", {error: err.message || err});
      document.getElementById("quota-error").hidden = false;
    });
  }

  // A1 quota (panel shape): call GET /api/quota/a1; when over the limit, append a warning to the A1 card. A1 配额（面板形状）：调 GET /api/quota/a1，超限时在 A1 卡片追加警告。
  function loadA1Quota(force) {
    var el = document.getElementById("a1-over-warning");
    if (!el) return;
    MBot.cachedApi("quota:a1:" + (currentProfile || "DEFAULT") + ":" + (currentRegion || ""),
      MBot.withProfile("/api/quota/a1", currentProfile, currentRegion), !!force).then(function (res) {
      var a1 = res.a1 || {};
      if (a1.over) {
        var parts = [];
        if (a1.overOcpu > 0) parts.push(t("quota.over_ocpu", {n: a1.overOcpu}));
        if (a1.overMem > 0) parts.push(t("quota.over_mem", {n: a1.overMem}));
        el.textContent = t("quota.over_warn", {parts: parts.join(listSep())});
        el.hidden = false;
      } else {
        el.hidden = true;
      }
    }).catch(function () { el.hidden = true; });
  }

  // A1 config health check: call GET /api/quota/a1-health and render suggestions color-coded by severity. A1 配置体检：调 GET /api/quota/a1-health，按 severity 标色渲染建议。
  var SEVERITY_MARK = { error: "❌", warning: "⚠️", info: "💡", ok: "✅" };
  var SEVERITY_COLOR = {
    error: "var(--danger)",
    warning: "var(--warning, #eab308)",
    info: "var(--text-muted)",
    ok: "var(--success, #22c55e)",
  };

  function loadA1Health(force) {
    var statusEl = document.getElementById("a1-health-status");
    var listEl = document.getElementById("a1-health-list");
    statusEl.textContent = t("quota.loading");
    listEl.innerHTML = "";
    MBot.cachedApi("quota:health:" + (currentProfile || "DEFAULT") + ":" + (currentRegion || ""),
      MBot.withProfile("/api/quota/a1-health", currentProfile, currentRegion), !!force).then(function (res) {
      var health = res.health || {};
      var suggestions = health.suggestions || [];
      statusEl.textContent = health.overall_ok
        ? t("quota.health_ok")
        : t("quota.health_issues");
      listEl.innerHTML = suggestions.map(function (item) {
        var mark = SEVERITY_MARK[item.severity] || "•";
        var color = SEVERITY_COLOR[item.severity] || "inherit";
        return '<li style="color: ' + color + '; margin: 4px 0;">' +
          mark + " " + MBot.escapeHtml(item.message || "") + "</li>";
      }).join("");
    }).catch(function (err) {
      statusEl.textContent = t("quota.health_failed", {error: err.message || err});
    });
  }

  // A1 cross-account audit: call GET /api/quota/a1-audit and render the summary + per-account detail; over-provisioned accounts get target inputs + a batch-downscale button (explicit confirm; downscale only, never deletes; running instances restart). A1 跨账号体检：调 GET /api/quota/a1-audit，渲染汇总 + 逐账号明细；超配账号给目标输入框 + 批量降配按钮（要点确认；只降配、不删除；运行中实例会重启）。
  function renderA1Audit(res) {
    var statusEl = document.getElementById("a1-audit-status");
    var resultEl = document.getElementById("a1-audit-result");
    var summary = res.summary || {};
    var accounts = res.accounts || [];
    statusEl.textContent = t("quota.audit_summary", {
      n: summary.total_accounts || 0,
      over: summary.over_accounts || 0,
    });
    resultEl.innerHTML = accounts.map(function (acct) {
      var label = MBot.escapeHtml(acct.profileLabel || acct.profile || "?");
      if (!acct.ok) {
        return "<p>❌ " + label + "：" +
          MBot.escapeHtml(acct.error || t("quota.audit_failed")) + "</p>";
      }
      var head = "• " + label + "（" + MBot.escapeHtml(acct.region || "") + "）：" +
        t("quota.audit_usage", {
          usedOcpu: acct.usedOcpu, capOcpu: acct.capOcpu,
          usedMem: acct.usedMem, capMem: acct.capMem,
        });
      if (acct.over) {
        var parts = [];
        if (acct.overOcpu > 0) parts.push(t("quota.over_ocpu", {n: acct.overOcpu}));
        if (acct.overMem > 0) parts.push(t("quota.over_mem", {n: acct.overMem}));
        head += " <b style=\"color: var(--danger);\">" +
          t("quota.audit_over", {parts: parts.join(listSep())}) + "</b>";
      }
      var instNames = names(acct.instances).join(listSep()) || t("quota.none");
      var html = "<div style=\"margin: 12px 0; padding: 10px; border: 1px solid var(--hatch-widget-border, #ddd); border-radius: 8px;\">" +
        "<p style=\"margin: 0 0 4px;\">" + head + "</p>" +
        "<p class=\"quota-instances\" style=\"margin: 0 0 8px;\">" +
        t("quota.instances_list", {names: MBot.escapeHtml(instNames)}) + "</p>";
      if (acct.over) {
        var prof = MBot.escapeHtml(acct.profile || "");
        html += "<label>" + t("quota.audit_target_ocpu") +
          " <input type=\"number\" min=\"1\" max=\"24\" value=\"4\" style=\"width: 64px;\" data-audit-target-ocpu=\"" + prof + "\"></label> " +
          "<label>" + t("quota.audit_target_mem") +
          " <input type=\"number\" min=\"1\" max=\"144\" value=\"24\" style=\"width: 64px;\" data-audit-target-mem=\"" + prof + "\"> GB</label> " +
          "<button type=\"button\" class=\"btn\" data-audit-downscale=\"" + prof + "\">" +
          t("quota.audit_downscale") + "</button>" +
          "<span data-audit-task=\"" + prof + "\" style=\"color: var(--text-muted);\"></span>";
      }
      return html + "</div>";
    }).join("");
  }

  function loadA1Audit(force) {
    var statusEl = document.getElementById("a1-audit-status");
    var resultEl = document.getElementById("a1-audit-result");
    statusEl.textContent = t("quota.loading");
    resultEl.innerHTML = "";
    MBot.cachedApi("quota:a1-audit", "/api/quota/a1-audit", !!force).then(function (res) {
      renderA1Audit(res);
    }).catch(function (err) {
      statusEl.textContent = t("quota.audit_load_failed", {error: err.message || err});
    });
  }

  // Batch downscale for one account: read the target inputs, ask for explicit confirmation (live instances will restart), POST, then poll the task until it finishes. 单账号批量降配：读目标输入框，弹确认（会重启运行中实例），POST 后轮询任务直到结束。
  function pollA1DownscaleTask(taskId, profile) {
    var taskEl = document.querySelector("[data-audit-task=\"" + profile + "\"]");
    if (!taskEl) return;
    MBot.api("/api/tasks/" + encodeURIComponent(taskId)).then(function (res) {
      var task = res.task || {};
      var status = task.status || "";
      taskEl.textContent = t("quota.audit_task_status", {status: status});
      if (status === "done" || status === "failed" || status === "cancelled") {
        var result = task.result || {};
        taskEl.textContent = t("quota.audit_task_done", {
          ok: result.success_count || 0,
          fail: result.fail_count || 0,
          skip: result.skipped_count || 0,
        });
        MBot.cacheClear("quota:");
        loadA1Audit(true);
        return;
      }
      setTimeout(function () { pollA1DownscaleTask(taskId, profile); }, 5000);
    }).catch(function (err) {
      taskEl.textContent = t("quota.audit_task_failed", {error: err.message || err});
    });
  }

  function startA1Downscale(profile) {
    var ocpuInput = document.querySelector("[data-audit-target-ocpu=\"" + profile + "\"]");
    var memInput = document.querySelector("[data-audit-target-mem=\"" + profile + "\"]");
    var taskEl = document.querySelector("[data-audit-task=\"" + profile + "\"]");
    var targetOcpu = ocpuInput ? parseInt(ocpuInput.value, 10) : 4;
    var targetMem = memInput ? parseInt(memInput.value, 10) : 24;
    if (!targetOcpu || targetOcpu < 1 || !targetMem || targetMem < 1) {
      if (taskEl) taskEl.textContent = t("quota.audit_target_invalid");
      return;
    }
    if (!window.confirm(t("quota.audit_downscale_confirm", {
      profile: profile, ocpu: targetOcpu, mem: targetMem,
    }))) return;
    if (taskEl) taskEl.textContent = t("quota.audit_starting");
    MBot.api("/api/quota/a1-batch-downscale", {
      method: "POST",
      body: {profile: profile, target_ocpu: targetOcpu, target_memory_gb: targetMem, confirm: true},
    }).then(function (res) {
      if (!res.task_id) {
        if (taskEl) taskEl.textContent = res.message || t("quota.audit_noop");
        return;
      }
      if (taskEl) taskEl.textContent = res.message || t("quota.audit_started");
      pollA1DownscaleTask(res.task_id, profile);
    }).catch(function (err) {
      if (taskEl) taskEl.textContent = t("quota.audit_start_failed", {error: err.message || err});
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Fill the profile dropdown first (restoring the last choice), then the region dropdown (only for multi-region accounts), then load the quota for the current account + region; when the profiles API fails, still load with the default account so the page is never blank. 先填 profile 下拉（恢复上次选择），再填区域下拉（多区账号才显示），最后按当前账号 + 区域加载配额；profiles 接口失败时仍按默认账号加载，不让页面空白。
    var profileSelect = document.getElementById("profile-select");
    var regionSelect = document.getElementById("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile;
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadQuota();
    }).catch(function () {
      loadQuota();
    });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      // Switching accounts resets the region to the new account's home region (same as the bot). 切账号时区域重置为新账号的主区（与机器人端一致）。
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadQuota();
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      loadQuota();
    });
    document.getElementById("btn-refresh-quota").addEventListener("click", function () { loadQuota(true); loadA1Audit(true); });
    document.getElementById("btn-a1-audit").addEventListener("click", function () { loadA1Audit(true); });
    document.getElementById("a1-audit-result").addEventListener("click", function (e) {
      var btn = e.target && e.target.closest ? e.target.closest("[data-audit-downscale]") : null;
      if (btn) startA1Downscale(btn.getAttribute("data-audit-downscale"));
    });

    // Re-render dynamic text after a language switch (quota bars, instance lists and health check go through the i18n dictionary; cachedApi keeps this cheap). 语言切换后重渲染动态文案（配额条、实例名单与体检走 i18n 字典；走缓存，不会多发请求）。
    window.addEventListener("mbot-lang-change", function () { loadQuota(); });
  });
})();
