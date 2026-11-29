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
    document.getElementById("btn-refresh-quota").addEventListener("click", function () { loadQuota(true); });

    // Re-render dynamic text after a language switch (quota bars, instance lists and health check go through the i18n dictionary; cachedApi keeps this cheap). 语言切换后重渲染动态文案（配额条、实例名单与体检走 i18n 字典；走缓存，不会多发请求）。
    window.addEventListener("mbot-lang-change", function () { loadQuota(); });
  });
})();
