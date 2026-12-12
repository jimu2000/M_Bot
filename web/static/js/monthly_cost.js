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

  // Bar-chart height (px) for the tallest bar; bars scale linearly with
  // the day's cost over the month's max single-day cost. A non-zero bar
  // is at least 6px so it stays visible; a zero-cost bar is 0px. The
  // tallest-to-smallest visible ratio is therefore at most 120:6 = 20:1,
  // so one huge bar never squeezes the rest invisible. The y-axis ticks
  // and the amount labels on top of the bars always show the real values.
  // 柱状图高度：最高柱 120px，柱高 = 当天费用 / 本月最大单日费用 × 120px，
  // 线性；费用 > 0 的柱最少 6px（再小也看得见），费用 = 0 的柱高 0；
  // 最高与最小可见柱的视觉比最多 20:1，不会出现一根巨柱、其余全看不见。
  // 纵轴刻度与柱顶金额标签都写真实值，不因限高改数字。
  var DAILY_CHART_MAX_PX = 120;
  var DAILY_CHART_MIN_PX = 6;

  // Render the per-day cost bar chart for one account card: one vertical
  // bar per day from the 1st to today (date as MM-DD under each bar, the
  // month is in the page header); the exact amount sits on top of each
  // bar (a zero-cost bar is 0px tall and only labelled 0.00); a y-axis
  // on the left shows 0, half of max and max (only 0 when everything is
  // zero, with just the baseline drawn). Pure HTML/CSS divs, no chart
  // library. No chart at all when daily is empty.
  // 单账号卡片的每日明细柱状图：1 号到今天每天一根竖柱（柱下是 MM-DD，
  // 月份在页头已有）；柱顶标当天精确金额（0 元柱高 0、只标 0.00）；
  // 左侧纵轴标 0、最大值一半、最大值（全是 0 时只标 0、只画基线）。
  // 纯 HTML/CSS div 实现，不引图表库；daily 为空时不渲染。
  function renderDailyChart(acct) {
    var daily = acct.daily || [];
    if (!daily.length) { return ""; }
    var max = 0;
    daily.forEach(function (d) {
      var a = Number(d.amount) || 0;
      if (a > max) { max = a; }
    });
    var yLabels;
    var yClass = "monthly-cost-yaxis-scale";
    if (max > 0) {
      yLabels = "<span>" + MBot.escapeHtml(max.toFixed(2)) + "</span>" +
        "<span>" + MBot.escapeHtml((max / 2).toFixed(2)) + "</span>" +
        "<span>0.00</span>";
    } else {
      yLabels = "<span>0.00</span>";
      yClass += " monthly-cost-yaxis-zero";
    }
    var cols = daily.map(function (d) {
      var mmdd = (d.date || "").slice(5);
      var amt = Number(d.amount) || 0;
      var h = 0;
      if (amt > 0 && max > 0) {
        h = Math.max(DAILY_CHART_MIN_PX,
                     Math.round(amt / max * DAILY_CHART_MAX_PX));
      }
      return "<div class=\"monthly-cost-bar-col\">" +
        "<div class=\"monthly-cost-bar-value\">" +
        MBot.escapeHtml(amt.toFixed(2)) + "</div>" +
        "<div class=\"monthly-cost-bar-area\">" +
        "<div class=\"monthly-cost-bar\" style=\"height: " + h + "px;\"></div>" +
        "</div>" +
        "<div class=\"monthly-cost-bar-date\">" + MBot.escapeHtml(mmdd) + "</div>" +
        "</div>";
    }).join("");
    return "<h3 class=\"monthly-cost-daily-title\">" +
      MBot.escapeHtml(t("monthly_cost.daily_title")) + "</h3>" +
      "<div class=\"monthly-cost-chart\">" +
      "<div class=\"monthly-cost-yaxis\">" +
      "<div class=\"monthly-cost-yaxis-top\"></div>" +
      "<div class=\"" + yClass + "\">" + yLabels + "</div>" +
      "<div class=\"monthly-cost-yaxis-bottom\"></div>" +
      "</div>" +
      "<div class=\"monthly-cost-bars-scroll\"><div class=\"monthly-cost-bars\">" +
      cols +
      "</div></div>" +
      "</div>";
  }

  // Render the invoices section for one account card: date, number,
  // amount, status; unpaid rows are red with a warning mark. When the
  // invoice API is unavailable, show a muted hint instead of an error;
  // when there are no invoices, show "no invoices". Read-only display.
  // 单账号卡片的发票区：日期、编号、金额、状态；未缴的行标红加 ⚠️；
  // 发票接口不可用时显示 muted 提示、不报错；无发票显示“暂无发票记录”。
  // 只读展示，不触发缴费。
  function renderInvoices(acct) {
    var title = "<h3 class=\"monthly-cost-daily-title\">" +
      MBot.escapeHtml(t("monthly_cost.invoice_title")) + "</h3>";
    if (acct.invoices_available === false) {
      return title + "<p class=\"monthly-cost-meta\">" +
        MBot.escapeHtml(t("monthly_cost.invoice_unavailable")) + "</p>";
    }
    var invs = acct.invoices || [];
    if (!invs.length) {
      return title + "<p class=\"monthly-cost-meta\">" +
        MBot.escapeHtml(t("monthly_cost.invoice_none")) + "</p>";
    }
    var rows = invs.map(function (inv) {
      var unpaid = !!inv.unpaid;
      var cls = unpaid ? " class=\"monthly-cost-invoice-unpaid\"" : "";
      var statusText = unpaid ? "⚠️ " + t("monthly_cost.invoice_unpaid")
                             : MBot.escapeHtml(inv.status || "—");
      return "<tr" + cls + "><td>" + MBot.escapeHtml(inv.date || "") + "</td><td>" +
        MBot.escapeHtml(inv.invoice_number || "") + "</td><td>" +
        MBot.escapeHtml(fmtMoney(inv.total_amount, inv.currency)) + "</td><td>" +
        statusText + "</td></tr>";
    }).join("");
    return title +
      "<table class=\"monthly-cost-invoices\"><tbody>" + rows + "</tbody></table>";
  }

  // Current month (UTC) as YYYY-MM, the default for the month picker.
  // 当月（UTC，YYYY-MM），月份选择器的默认值。
  function currentMonth() {
    var d = new Date();
    return d.getUTCFullYear() + "-" + String(d.getUTCMonth() + 1).padStart(2, "0");
  }

  // Month selected in the picker (default: current month).
  // 选择器里选的月份（默认当月）。
  function selectedMonth() {
    var input = document.getElementById("monthly-cost-month-input");
    return (input && input.value) || currentMonth();
  }

  // Load month-to-date costs for all accounts (through the frontend cache; force=true skips the cache and re-fetches). 加载全部账号本月消费（走前端缓存；force=true 时跳过缓存重新拉取）。
  function loadMonthlyCost(force) {
    var month = selectedMonth();
    document.getElementById("monthly-cost-loading").hidden = false;
    document.getElementById("monthly-cost-error").hidden = true;
    document.getElementById("monthly-cost-cards").hidden = true;
    MBot.cachedApi("monthly-cost:" + month, "/api/monthly-cost?month=" + month, !!force).then(function (res) {
      var resMonth = res.month || month;
      document.getElementById("monthly-cost-month").textContent =
        resMonth ? "(" + resMonth + ")" : "";
      var monthInput = document.getElementById("monthly-cost-month-input");
      if (monthInput && res.month) { monthInput.value = res.month; }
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
          renderDailyChart(acct) +
          renderInvoices(acct) +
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
    loadBillingReport();
    loadDailyReport();
  });

  document.getElementById("monthly-cost-month-input").addEventListener("change", function () {
    loadMonthlyCost(false);
  });

  (function initMonthPicker() {
    var input = document.getElementById("monthly-cost-month-input");
    if (input && !input.value) { input.value = currentMonth(); }
  })();


  /* ---- 成本熔断（金额止损）---- */
  var costGuardData = null;

  function renderCostGuard(data) {
    costGuardData = data;
    document.getElementById("cg-enabled").checked = !!data.enabled;
    document.getElementById("cg-interval").value =
      String(data.check_interval_hours || 1);
    document.getElementById("cg-action").value = data.action || "alert_stop";
    document.getElementById("cg-scope").value = data.scope || "paid_only";
    document.getElementById("cg-stop-order").value =
      data.stop_order || "downscale_delete";
    document.getElementById("cg-protected-last-downscale").checked =
      data.protected_last_downscale !== false;
    document.getElementById("cg-release-ips").checked =
      !!data.release_unbound_ips;
    document.getElementById("cg-delete-volumes").checked =
      !!data.delete_excess_volumes;
    document.getElementById("cost-guard-status").textContent = data.enabled
      ? t("cost_guard.status_on",
          {time: data.last_checked_at || t("cost_guard.never")})
      : t("cost_guard.status_off");
    var th = document.getElementById("cg-thresholds");
    th.innerHTML = (data.profiles || []).map(function (prof) {
      return "<label class=\"cg-threshold\"><span>" + MBot.escapeHtml(
        t("cost_guard.threshold_for", {label: prof.label || prof.name})) +
        "</span><input type=\"number\" min=\"0.01\" step=\"0.01\" " +
        "data-cg-threshold=\"" + MBot.escapeHtml(prof.name) +
        "\" value=\"" + MBot.escapeHtml(String(prof.threshold)) +
        "\"></label>";
    }).join("");
    document.getElementById("cg-protected").value =
      (data.protected || []).join("\n");
    var envProtected = data.env_protected || [];
    document.getElementById("cg-env-protected").innerHTML =
      envProtected.length
        ? "<span class=\"cg-chip-label\">" +
          MBot.escapeHtml(t("cost_guard.env_protected")) + "</span>" +
          envProtected.map(function (item) {
            var label = item.name
              ? item.name + " · " + item.ip : item.ip;
            return "<span class=\"cg-chip\">" +
              MBot.escapeHtml(label) + "</span>";
          }).join("")
        : "";
    var records = data.records || [];
    // Record detail lines: name, region and classification reason
    // (cross-region paid reason included), bilingual via reason_en.
    // 记录明细行：名字、区域与判定理由（含跨区付费原因），
    // 英文用 reason_en。
    function recordDetails(r) {
      var en = I18n && I18n.getLang && I18n.getLang() === "en";
      var groups = [
        [r.action === "alert_only" ? r.targets : [],
         en ? "eligible target (cross-region paid first)"
            : "合格目标（跨区付费优先）"],
        [r.downscaled, en ? "downscaled" : "已降配"],
        [r.protected_downscaled, en ? "protected downscaled" : "保护机已降配"],
        [r.stopped, en ? "stopped" : "已停机"],
        [r.terminated, en ? "deleted" : "已删除"],
        [r.skipped_protected, en ? "protected, untouched" : "保护跳过"],
        [r.uncertain, en ? "unclear, alert only" : "判定不明只报警"]
      ];
      var lines = [];
      groups.forEach(function (group) {
        (group[0] || []).forEach(function (item) {
          var reason = en ? (item.reason_en || item.reason || "")
                          : (item.reason || "");
          lines.push(group[1] + ": " + (item.name || "?") +
            " (" + (item.shape || "") + ", " + (item.region || "") + ")" +
            (reason ? " — " + reason : ""));
        });
      });
      return lines.map(function (line) {
        return "<div class=\"cost-guard-record-detail\">" +
          MBot.escapeHtml(line) + "</div>";
      }).join("");
    }
    document.getElementById("cg-records").innerHTML = records.length
      ? records.map(function (r) {
          return "<div class=\"cost-guard-record\">" + MBot.escapeHtml(
            t("cost_guard.record_line", {
              time: String(r.at || "").slice(0, 19).replace("T", " "),
              label: r.label || r.profile || "",
              cost: Number(r.cost || 0).toFixed(2),
              currency: r.currency || "SGD",
              threshold: Number(r.threshold || 0).toFixed(2),
              order: r.stop_order || "downscale_delete",
              downscaled: (r.downscaled || []).length +
                (r.protected_downscaled || []).length,
              stopped: (r.stopped || []).length,
              terminated: (r.terminated || []).length,
              skipped: (r.skipped_protected || []).length,
              uncertain: (r.uncertain || []).length
            })) + recordDetails(r) + "</div>";
        }).join("")
      : MBot.escapeHtml(t("cost_guard.no_records"));
    var checkLog = (data.check_log || []).slice(0, 30);
    if (checkLog.length) {
      document.getElementById("cg-records").innerHTML +=
        "<div class=\"cost-guard-record-detail\">" +
        MBot.escapeHtml(t("cost_guard.check_log")) + "</div>" +
        checkLog.map(function (e) {
          return "<div class=\"cost-guard-record-detail\">" +
            MBot.escapeHtml(t("cost_guard.check_log_line", {
              time: String(e.at || "").slice(0, 19).replace("T", " "),
              profile: e.profile || "",
              cost: e.cost == null ? "-" : Number(e.cost).toFixed(4),
              currency: e.currency || "SGD",
              threshold: Number(e.threshold || 0).toFixed(4),
              result: e.result || "",
              action: e.action || ""
            })) + "</div>";
        }).join("");
    }
  }

  function loadCostGuard() {
    MBot.api("/api/cost-guard").then(renderCostGuard).catch(function (err) {
      document.getElementById("cost-guard-status").textContent =
        t("cost_guard.load_failed", {error: err.message || err});
    });
  }

  async function saveCostGuard() {
    var prev = costGuardData || {};
    var payload = {
      enabled: document.getElementById("cg-enabled").checked,
      check_interval_hours: Number(
        document.getElementById("cg-interval").value),
      action: document.getElementById("cg-action").value,
      scope: document.getElementById("cg-scope").value,
      stop_order: document.getElementById("cg-stop-order").value,
      protected_last_downscale:
        document.getElementById("cg-protected-last-downscale").checked,
      release_unbound_ips:
        document.getElementById("cg-release-ips").checked,
      delete_excess_volumes:
        document.getElementById("cg-delete-volumes").checked,
      thresholds: {},
      protected: document.getElementById("cg-protected").value
        .split("\n").map(function (x) { return x.trim(); })
        .filter(function (x) { return x; })
    };
    document.querySelectorAll("[data-cg-threshold]").forEach(function (el) {
      payload.thresholds[el.getAttribute("data-cg-threshold")] =
        Number(el.value);
    });
    // 二次确认：开启 / 默认删机顺序 / 含免费范围 / 释放 IP / 删盘
    // 分别确认，确认标记随请求发给后端，后端再校验（零确认零写入）。
    var turningOn = payload.enabled && !prev.enabled;
    if (turningOn) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_enable")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_enable = true;
    }
    if (payload.enabled && payload.stop_order === "downscale_delete" &&
        (turningOn || prev.stop_order !== "downscale_delete")) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_delete_instances")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_delete_instances = true;
    }
    if (payload.enabled && payload.protected_last_downscale &&
        (turningOn || !prev.protected_last_downscale)) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_protected_downscale")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_protected_downscale = true;
    }
    if (payload.scope === "include_free" &&
        (prev.scope !== "include_free" || turningOn)) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_capacity")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_capacity_risk = true;
    }
    if (payload.release_unbound_ips &&
        (!prev.release_unbound_ips || turningOn)) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_release")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_release_ips = true;
    }
    if (payload.delete_excess_volumes &&
        (!prev.delete_excess_volumes || turningOn)) {
      if (!await MBot.confirmDialog(t("cost_guard.title"),
          MBot.escapeHtml(t("cost_guard.confirm_delete_vol")),
          t("cost_guard.save"), true)) { return; }
      payload.acknowledged_delete_volumes = true;
    }
    try {
      var res = await MBot.api("/api/cost-guard",
                               {method: "PUT", body: payload});
      renderCostGuard(res);
      MBot.toast(t("cost_guard.saved"), "success");
    } catch (err) {
      MBot.toast(t("cost_guard.save_failed",
                   {error: err.message || err}), "error");
    }
  }

  async function checkCostGuardNow() {
    try {
      var res = await MBot.api("/api/cost-guard/check",
                               {method: "POST", body: {}});
      renderCostGuard(res);
      if (!res.checked) {
        MBot.toast(t("cost_guard.check_skipped",
                     {reason: res.skipped || ""}), "error");
      } else {
        MBot.toast(t("cost_guard.check_done",
                     {n: (res.triggered || []).length}), "success");
      }
    } catch (err) {
      MBot.toast(t("cost_guard.save_failed",
                   {error: err.message || err}), "error");
    }
  }

  document.getElementById("cg-save").addEventListener("click", saveCostGuard);
  document.getElementById("cg-check").addEventListener(
    "click", checkCostGuardNow);
  loadCostGuard();

  /* ---- 账单预警 ---- */
  function fmtBillingMoney(amount, currency) {
    if (amount === null || amount === undefined) {
      return t("billing_report.unknown");
    }
    return Number(amount).toFixed(4) + " " + (currency || "SGD");
  }

  function fmtReportTime(value) {
    return value ? String(value).slice(0, 19).replace("T", " ")
      : t("billing_report.never");
  }

  function renderBillingReport(data) {
    document.getElementById("billing-report-status").textContent =
      t("billing_report.status", {
        time: fmtReportTime(data.last_checked_at),
        schedule: data.schedule_time || "08:00"
      });
    document.getElementById("billing-report-accounts").innerHTML =
      (data.accounts || []).map(function (acct) {
        var delta = acct.delta === null || acct.delta === undefined
          ? t("billing_report.delta_unknown")
          : t("billing_report.delta", {
              delta: (Number(acct.delta) > 0 ? "+" : "") +
                Number(acct.delta).toFixed(4),
              currency: acct.currency || "SGD"
            });
        var statusKey = "billing_report.state_" + (acct.status || "unknown");
        var statusClass = acct.status === "ok"
          ? "monthly-cost-status-ok" : "monthly-cost-status-over";
        var details = [];
        if (acct.error) {
          details.push(t("billing_report.error", {error: acct.error}));
        }
        (acct.alerts || []).forEach(function (msg) { details.push(msg); });
        (acct.free_over || []).forEach(function (msg) {
          if ((acct.alerts || []).indexOf(msg) < 0) { details.push(msg); }
        });
        return "<div class=\"billing-report-account\">" +
          "<div class=\"monthly-cost-row\">" +
          "<strong>" + MBot.escapeHtml(acct.label || acct.profile || "") +
          "</strong>" +
          "<span class=\"monthly-cost-amount\">" + MBot.escapeHtml(
            fmtBillingMoney(acct.mtd_cost, acct.currency)) + "</span>" +
          "<span class=\"monthly-cost-meta\">" + MBot.escapeHtml(delta) +
          "</span>" +
          "<span class=\"monthly-cost-meta\">" + MBot.escapeHtml(
            t("billing_report.budget", {
              budget: Number(acct.budget || 0).toFixed(2),
              currency: acct.currency || "SGD"
            })) + "</span>" +
          "<span class=\"" + statusClass + "\">" +
          MBot.escapeHtml(t(statusKey)) + "</span></div>" +
          (details.length
            ? "<div class=\"monthly-cost-meta\">" + details.map(function (msg) {
                return MBot.escapeHtml(msg);
              }).join("<br>") + "</div>"
            : "") +
          "</div>";
      }).join("");
    var records = data.alerts || [];
    document.getElementById("billing-report-records").innerHTML =
      records.length
        ? records.map(function (r) {
            return "<div class=\"billing-report-record\">" +
              MBot.escapeHtml(fmtReportTime(r.at) + " · " +
                (r.message || "")) + "</div>";
          }).join("")
        : MBot.escapeHtml(t("billing_report.no_records"));
  }

  function loadBillingReport() {
    MBot.api("/api/billing-report").then(renderBillingReport)
      .catch(function (err) {
        document.getElementById("billing-report-status").textContent =
          t("billing_report.load_failed", {error: err.message || err});
      });
  }

  async function checkBillingReportNow() {
    var btn = document.getElementById("billing-report-check");
    btn.disabled = true;
    try {
      var res = await MBot.api("/api/billing-report/check",
                               {method: "POST", body: {}});
      renderBillingReport(res);
      MBot.toast((res.alerts || []).length
        ? t("billing_report.check_alerts", {n: res.alerts.length})
        : t("billing_report.check_clean"), "success");
    } catch (err) {
      MBot.toast(t("billing_report.check_failed",
                   {error: err.message || err}), "error");
    } finally {
      btn.disabled = false;
    }
  }

  /* ---- 每日报告（与机器人菜单 29 同一份开关）---- */
  function renderDailyReport(data) {
    document.getElementById("daily-report-enabled").checked = !!data.on;
    var parts = [data.on ? t("daily_report.status_on", {
      time: data.schedule_time || "08:00"
    }) : t("daily_report.status_off")];
    if (data.on && !data.has_chat_id) {
      parts.push(t("daily_report.no_target"));
    }
    if (data.last_sent_at) {
      parts.push(t("daily_report.last_sent",
                   {time: fmtReportTime(data.last_sent_at)}));
    }
    if (data.last_error) {
      parts.push(t("daily_report.last_error", {error: data.last_error}));
    }
    document.getElementById("daily-report-status").textContent =
      parts.join(" · ");
    document.getElementById("daily-report-preview").textContent =
      data.preview || t("daily_report.no_preview");
  }

  function loadDailyReport() {
    MBot.api("/api/daily-report").then(renderDailyReport)
      .catch(function (err) {
        document.getElementById("daily-report-status").textContent =
          t("daily_report.load_failed", {error: err.message || err});
      });
  }

  async function toggleDailyReport() {
    var box = document.getElementById("daily-report-enabled");
    box.disabled = true;
    try {
      var res = await MBot.api("/api/daily-report",
                               {method: "PUT", body: {on: box.checked}});
      renderDailyReport(res);
      MBot.toast(res.on ? t("daily_report.turned_on")
                        : t("daily_report.turned_off"), "success");
    } catch (err) {
      MBot.toast(t("daily_report.save_failed",
                   {error: err.message || err}), "error");
      loadDailyReport();
    } finally {
      box.disabled = false;
    }
  }

  async function previewDailyReport() {
    var btn = document.getElementById("daily-report-preview-btn");
    btn.disabled = true;
    try {
      var res = await MBot.api("/api/daily-report/preview",
                               {method: "POST", body: {}});
      renderDailyReport(res);
      MBot.toast(t("daily_report.preview_done"), "success");
    } catch (err) {
      MBot.toast(t("daily_report.preview_failed",
                   {error: err.message || err}), "error");
      loadDailyReport();
    } finally {
      btn.disabled = false;
    }
  }

  document.getElementById("billing-report-check").addEventListener(
    "click", checkBillingReportNow);
  document.getElementById("daily-report-enabled").addEventListener(
    "change", toggleDailyReport);
  document.getElementById("daily-report-preview-btn").addEventListener(
    "click", previewDailyReport);
  loadBillingReport();
  loadDailyReport();

  loadMonthlyCost(false);
})();
