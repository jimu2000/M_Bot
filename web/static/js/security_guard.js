/* 安全防护页（顶层入口）：给已运行实例单独安装 / 重装加固。
 * 数据：GET /api/instances?profile=&region=&state=running（实例下拉）、
 * GET /api/security-guard/status（只读探测）、
 * POST /api/security-guard/install（两步确认：先不带 confirmed 拿
 * 预览，MBot.confirmDialog 展示目标 / 文件 / 警告，受保护实例
 * 醒目提示；确认后带 confirmed=true 同步执行，apt 装包可能数
 * 分钟，期间按钮禁用，完成后日志尾部回显）。
 */
(function () {
  "use strict";

  var currentProfile = "DEFAULT";
  var currentRegion = null;
  var currentInstanceId = "";
  var installing = false;

  function t(key, fallback, vars) {
    if (window.MBotI18n && window.MBotI18n.t) {
      var text = window.MBotI18n.t(key, vars);
      if (text && text !== key) return text;
    }
    var out = fallback || key;
    if (vars) {
      Object.keys(vars).forEach(function (k) {
        out = out.split("{" + k + "}").join(String(vars[k]));
      });
    }
    return out;
  }

  function esc(value) { return MBot.escapeHtml(value == null ? "" : String(value)); }

  function showError(message) {
    document.getElementById("sg-loading").hidden = true;
    document.getElementById("sg-body").hidden = true;
    document.getElementById("sg-error-text").textContent = message;
    document.getElementById("sg-error").hidden = false;
  }

  function showBody() {
    document.getElementById("sg-loading").hidden = true;
    document.getElementById("sg-error").hidden = true;
    document.getElementById("sg-body").hidden = false;
  }

  function yesNo(value) {
    return value ? t("security_guard.yes", "是") : t("security_guard.no", "否");
  }

  function renderStatus(data) {
    var checks = data.checks || {};
    var files = checks.guard_files || {};
    var fileLines = Object.keys(files).map(function (path) {
      return (files[path] ? "✅ " : "❌ ") + path;
    }).join("<br>");
    var baselines = checks.baselines || {};
    var baselineLines = Object.keys(baselines).map(function (name) {
      return (baselines[name] ? "✅ " : "❌ ") + name;
    }).join(" · ");
    var html = "<p><strong>" + esc(data.installed
      ? t("security_guard.installed", "✅ 已安装")
      : t("security_guard.not_installed", "⚠️ 未装全")) + "</strong></p>";
    if (data.protected) {
      html += "<p style=\"color: var(--danger); font-weight: bold;\">" +
        esc(t("security_guard.protected", "⚠️ 受保护实例")) + "</p>";
    }
    html += "<p>" + esc(data.host || "") +
      (data.ssh_port ? ":" + esc(data.ssh_port) : "") + "</p>";
    html += "<ul>" +
      "<li>" + esc(t("security_guard.check_done", "完成标记")) + "：" +
        esc(yesNo(checks.done_marker)) + "</li>" +
      "<li>" + esc(t("security_guard.check_failed", "失败标记")) + "：" +
        esc(yesNo(checks.failed_marker)) + "</li>" +
      "<li>" + esc(t("security_guard.check_cron", "cron")) + "：" +
        esc(yesNo(checks.cron_vps_security_guard)) + "</li>" +
      "<li>" + esc(t("security_guard.check_files", "guard 文件")) +
        "：<br>" + fileLines + "</li>" +
      "<li>" + esc(t("security_guard.check_baselines", "持久化基线")) +
        "：" + baselineLines + "</li></ul>";
    document.getElementById("sg-status").innerHTML = html;
  }

  function setLog(text) {
    document.getElementById("sg-log").textContent = text || "";
  }

  function loadInstances() {
    var select = document.getElementById("sg-instance-select");
    var params = "?profile=" + encodeURIComponent(currentProfile) +
      (currentRegion ? "&region=" + encodeURIComponent(currentRegion) : "") +
      "&state=running";
    return MBot.api("/api/instances" + params).then(function (data) {
      var instances = data.instances || data.items || [];
      var options = "<option value=\"\">" +
        esc(t("security_guard.pick_placeholder", "— 先选择实例 —")) + "</option>";
      instances.forEach(function (inst) {
        options += "<option value=\"" + esc(inst.id) + "\">" +
          esc((inst["display-name"] || inst.id) +
            (inst["public-ip"] ? "（" + inst["public-ip"] + "）" : "")) +
          "</option>";
      });
      select.innerHTML = options;
      if (currentInstanceId) select.value = currentInstanceId;
    });
  }

  function loadAll() {
    showBody();
    return loadInstances().catch(function (err) {
      showError(t("security_guard.load_failed", "加载实例失败：{error}",
        { error: err && err.message ? err.message : err }));
    });
  }

  function probe() {
    if (!currentInstanceId) {
      MBot.toast(t("security_guard.pick_first", "请先选择实例"), "error");
      return Promise.resolve();
    }
    var params = "?instance_id=" + encodeURIComponent(currentInstanceId) +
      "&profile=" + encodeURIComponent(currentProfile) +
      (currentRegion ? "&region=" + encodeURIComponent(currentRegion) : "");
    return MBot.api("/api/security-guard/status" + params)
      .then(renderStatus)
      .catch(function (err) {
        MBot.toast(t("security_guard.probe_failed", "探测失败：{error}",
          { error: err && err.message ? err.message : err }), "error");
        if (err && err.data && err.data.checks) {
          renderStatus({ installed: false, checks: err.data.checks });
        }
      });
  }

  function confirmBody(preview) {
    var html = "<p>" + esc(t("security_guard.preview_target",
      "目标：{host}（端口试探顺序 {ports}）",
      { host: preview.host || "",
        ports: (preview.ports_to_try || []).join(" → ") })) + "</p>";
    html += "<p>" + esc(t("security_guard.preview_files",
      "将安装文件：{files}",
      { files: (preview.files || []).join("、") })) + "</p>";
    (preview.warnings || []).forEach(function (warning) {
      var style = preview.protected
        ? " style=\"color: var(--danger); font-weight: bold;\"" : "";
      html += "<p" + style + ">" + esc(warning) + "</p>";
    });
    return html;
  }

  function install() {
    if (!currentInstanceId) {
      MBot.toast(t("security_guard.pick_first", "请先选择实例"), "error");
      return;
    }
    if (installing) return;
    var body = {
      instance_id: currentInstanceId,
      profile: currentProfile,
      region: currentRegion
    };
    MBot.api("/api/security-guard/install", { method: "POST", body: body })
      .then(function (res) {
        if (!res.needs_confirm) return res;
        return MBot.confirmDialog(
          t("security_guard.confirm_title", "确认安装安全防护"),
          confirmBody(res.preview || {}),
          t("security_guard.confirm_btn", "确认安装"), true
        ).then(function (ok) {
          if (!ok) return null;
          installing = true;
          var btn = document.getElementById("btn-install-sg");
          btn.disabled = true;
          setLog(t("security_guard.installing", "安装中…"));
          return MBot.api("/api/security-guard/install", {
            method: "POST",
            body: Object.assign({}, body, { confirmed: true })
          }).then(function (result) {
            installing = false;
            btn.disabled = false;
            return result;
          }, function (err) {
            installing = false;
            btn.disabled = false;
            throw err;
          });
        });
      })
      .then(function (res) {
        if (!res) {
          MBot.toast(t("security_guard.cancelled", "已取消"), "info");
          return;
        }
        setLog(res.log_tail || "");
        MBot.toast(t("security_guard.install_ok",
          "✅ 安全防护安装完成（SSH 端口 {port} 保持不变）",
          { port: res.ssh_port || "" }), "success");
        if (res.checks) {
          renderStatus({ installed: true, host: res.host,
            ssh_port: res.ssh_port, protected: res.protected,
            checks: res.checks });
        }
      })
      .catch(function (err) {
        if (err && err.data && err.data.log_tail) setLog(err.data.log_tail);
        if (err && err.data && err.data.checks) {
          renderStatus({ installed: false, checks: err.data.checks });
        }
        MBot.toast(t("security_guard.install_failed", "安装失败：{error}",
          { error: err && err.message ? err.message : err }), "error");
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var profileSelect = document.getElementById("profile-select");
    var regionSelect = document.getElementById("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile || "DEFAULT";
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadAll();
    });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      currentInstanceId = "";
      loadAll();
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      currentInstanceId = "";
      loadAll();
    });
    document.getElementById("btn-refresh-sg").addEventListener(
      "click", loadAll);
    document.getElementById("sg-instance-select").addEventListener(
      "change", function (e) { currentInstanceId = e.target.value; });
    document.getElementById("btn-probe-sg").addEventListener(
      "click", probe);
    document.getElementById("btn-install-sg").addEventListener(
      "click", install);
  });
})();
