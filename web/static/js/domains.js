/* 域名页（顶层入口，原实例详情「绑定域名」弹窗挪到这里）。
 * 数据：GET /api/domains/bindings?profile=&region=（实例 + 绑定
 * 一览；cf_status 非 ok 时绑定列显示「未知」并醒目提示，不假装
 * 未绑定）。新增复用 POST /api/instances/{id}/bind-domain
 * （Zone 来自 GET /api/dns/zones，冲突 409 确认覆盖）；解绑
 * DELETE /api/domains/bindings/{zone_id}/{record_id}?confirm=true
 * （MBot.confirmDialog 二次确认后才带 confirm）；修改 = 预填
 * 表单绑新域名，成功后自动解绑旧域名（旧解绑失败明确提示两
 * 个都还在）。?instance=<id>&profile=&region= 预选（实例详情
 * 「绑定域名」按钮跳转带）。二级域名校验与后端
 * tgbot.bind_domain.validate_subdomain 同规矩。 */
(function () {
  "use strict";

  var currentProfile = "DEFAULT";
  var currentRegion = null;
  var bindings = [];
  var cfStatus = "ok";
  var editingOld = null;  // {fqdn, zone_id, record_id} 修改中旧域名
  var preselectInstance = "";

  var SUBDOMAIN_RE = /^[A-Za-z0-9_.\-]+$/;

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

  function esc(value) {
    return MBot.escapeHtml(value == null ? "" : String(value));
  }

  function $(id) { return document.getElementById(id); }

  function validSubdomain(text) {
    var sub = (text || "").trim().toLowerCase().replace(/\.$/, "");
    if (sub === "@") return true;
    if (!sub || sub.length > 253) return false;
    if (!SUBDOMAIN_RE.test(sub)) return false;
    if (sub.charAt(0) === "-" || sub.charAt(0) === "." ||
        sub.charAt(sub.length - 1) === "-" ||
        sub.charAt(sub.length - 1) === ".") return false;
    if (sub.indexOf("..") !== -1) return false;
    var labels = sub.split(".");
    for (var i = 0; i < labels.length; i++) {
      if (!labels[i] || labels[i].length > 63) return false;
    }
    return true;
  }

  function showError(message) {
    $("domains-loading").hidden = true;
    $("domains-body").hidden = true;
    $("domains-error-text").textContent = message;
    $("domains-error").hidden = false;
  }

  function showBody() {
    $("domains-loading").hidden = true;
    $("domains-error").hidden = true;
    $("domains-body").hidden = false;
  }

  function renderWarning(warnings) {
    var box = $("domains-warning");
    if (warnings && warnings.length) {
      $("domains-warning-text").textContent =
        warnings.map(function (w) { return "⚠️ " + w; }).join("\n");
      box.hidden = false;
    } else {
      box.hidden = true;
    }
  }

  function domainCell(entry) {
    var domains = entry.domains || [];
    if (domains.length) {
      return domains.map(function (d) {
        var label = esc(d.fqdn) +
          (d.proxied
            ? "（" + esc(t("domains.proxied", "橙云代理")) + "）" : "");
        return "<div style=\"display:flex; gap:6px; align-items:center; " +
          "flex-wrap:wrap; margin:2px 0;\"><span class=\"mono\">" + label +
          "</span>" +
          "<button type=\"button\" class=\"btn btn-sm\" data-act=\"edit\" " +
          "data-zone-id=\"" + esc(d.zone_id) + "\" data-record-id=\"" +
          esc(d.record_id) + "\" data-fqdn=\"" + esc(d.fqdn) +
          "\" data-zone-name=\"" + esc(d.zone_name) +
          "\" data-content=\"" + esc(d.content || "") + "\">" +
          esc(t("domains.edit", "修改")) + "</button>" +
          "<button type=\"button\" class=\"btn btn-sm btn-danger\" " +
          "data-act=\"unbind\" data-zone-id=\"" + esc(d.zone_id) +
          "\" data-record-id=\"" + esc(d.record_id) +
          "\" data-fqdn=\"" + esc(d.fqdn) +
          "\" data-content=\"" + esc(d.content || "") + "\">" +
          esc(t("domains.unbind", "解绑")) + "</button></div>";
      }).join("");
    }
    if (!entry.instance.public_ip) {
      return "<span style=\"color: var(--text-muted);\">" +
        esc(t("domains.no_ip", "无公网 IP")) + "</span>";
    }
    if (cfStatus !== "ok" && cfStatus !== "partial") {
      return "<span style=\"color: var(--danger);\">" +
        esc(t("domains.unknown", "未知（查不到绑定关系）")) + "</span>";
    }
    return "<span style=\"color: var(--text-muted);\">" +
      esc(t("domains.unbound", "未绑定")) + "</span>";
  }

  function renderTable() {
    var tbody = $("domains-tbody");
    if (!bindings.length) {
      tbody.innerHTML = "<tr><td colspan=\"4\" style=\"color: " +
        "var(--text-muted);\">" +
        esc(t("domains.no_instances", "该账号该区域下没有实例。")) +
        "</td></tr>";
      return;
    }
    tbody.innerHTML = bindings.map(function (entry) {
      var inst = entry.instance;
      var highlight = preselectInstance &&
        String(inst.id) === String(preselectInstance);
      return "<tr data-instance-id=\"" + esc(inst.id) + "\"" +
        (highlight ? " style=\"outline: 2px solid var(--accent, #888);\""
                   : "") + ">" +
        "<td>" + esc(inst.name || inst.id) + "</td>" +
        "<td class=\"mono\">" + esc(inst.public_ip || "—") + "</td>" +
        "<td>" + esc(inst.state || "—") + "</td>" +
        "<td>" + domainCell(entry) + "</td></tr>";
    }).join("");
  }

  function renderInstanceOptions() {
    var select = $("domains-instance");
    var previous = select.value || preselectInstance;
    var options = "<option value=\"\">" +
      esc(t("domains.pick_instance", "— 先选择实例 —")) + "</option>";
    bindings.forEach(function (entry) {
      var inst = entry.instance;
      var label = inst.public_ip
        ? (inst.name || inst.id) + "（" + inst.public_ip + "）"
        : t("domains.no_ip_option", "{name}（无公网 IP）",
            { name: inst.name || inst.id });
      options += "<option value=\"" + esc(inst.id) + "\"" +
        (inst.public_ip ? "" : " disabled") + ">" + esc(label) +
        "</option>";
    });
    select.innerHTML = options;
    if (previous) select.value = previous;
  }

  function loadBindings() {
    // Invalidate the instance-card domain cache: bind/unbind here
    // must not leave cards showing stale bindings for 15 minutes.
    // 清实例卡片域名缓存：这里绑/解绑后卡片不能还显示旧绑定。
    if (MBot.cacheClear) MBot.cacheClear("dom:bindings:");
    var url = MBot.withProfile("/api/domains/bindings",
                               currentProfile, currentRegion);
    return MBot.api(url).then(function (data) {
      bindings = data.bindings || [];
      cfStatus = data.cf_status || "ok";
      renderWarning(data.warnings ||
                    (data.warning ? [data.warning] : []));
      renderTable();
      renderInstanceOptions();
      showBody();
    });
  }

  function loadZones() {
    var select = $("domains-zone");
    select.innerHTML = "<option value=\"\">" +
      esc(t("instances.bind_domain_loading_zones", "加载 Zone 中…")) +
      "</option>";
    return MBot.api("/api/dns/zones").then(function (data) {
      var zones = (data && data.zones) || [];
      select.innerHTML = zones.map(function (z) {
        return "<option value=\"" + esc(z.id) + "\">" + esc(z.name) +
          "</option>";
      }).join("");
      return zones;
    }).catch(function (err) {
      select.innerHTML = "";
      showBindResult(t("domains.zones_failed",
        "加载主域名（Zone）失败：{error}。Cloudflare 凭据未配置时" +
        "请先去 DNS 管理页配置。",
        { error: err && err.message ? err.message : err }), true);
    });
  }

  function showBindResult(text, isError) {
    var el = $("domains-bind-result");
    el.hidden = false;
    el.textContent = text;
    el.style.color = isError ? "var(--danger)" : "";
  }

  function clearEditing() {
    editingOld = null;
    $("domains-editing").hidden = true;
  }

  function unbindRecord(zoneId, recordId, fqdn, content) {
    var url = "/api/domains/bindings/" +
      encodeURIComponent(zoneId) + "/" +
      encodeURIComponent(recordId) + "?confirm=true" +
      "&expected_fqdn=" + encodeURIComponent(fqdn || "") +
      "&expected_content=" + encodeURIComponent(content || "");
    return MBot.api(MBot.withProfile(url, currentProfile,
                                     currentRegion),
                   { method: "DELETE" });
  }

  async function submitBind(overwrite) {
    var instanceId = $("domains-instance").value;
    var zoneId = $("domains-zone").value;
    var sub = ($("domains-subdomain").value || "").trim();
    if (!instanceId) {
      MBot.toast(t("domains.pick_first", "请先选择实例"), "error");
      return;
    }
    if (!zoneId) return;
    if (!validSubdomain(sub)) {
      MBot.toast(t("instances.bind_domain_invalid",
        "二级域名格式不对：只允许字母、数字、-、_、.，或单独一个 @。"),
        "error");
      return;
    }
    var submitBtn = $("domains-bind-submit");
    submitBtn.disabled = true;
    try {
      var url = MBot.withProfile(
        "/api/instances/" + encodeURIComponent(instanceId) +
          "/bind-domain",
        currentProfile, currentRegion);
      var res = await MBot.api(url, {
        method: "POST",
        body: { zone_id: zoneId, subdomain: sub,
                overwrite: !!overwrite },
      });
      var doneKey = res.action === "updated"
        ? "instances.bind_domain_updated"
        : (res.action === "exists_same"
          ? "instances.bind_domain_exists_same"
          : "instances.bind_domain_done");
      showBindResult(t(doneKey, "✅ 已绑定：{fqdn} → {ip}。",
                       { fqdn: res.fqdn, ip: res.ip, old_ip: "" }),
                     false);
      $("domains-exists").hidden = true;
      $("domains-overwrite-btn").hidden = true;
      // 修改流程：新域名绑好后自动解绑旧域名（同一域名不用解）。
      if (editingOld && editingOld.fqdn !== res.fqdn) {
        var old = editingOld;
        clearEditing();
        try {
          await unbindRecord(old.zone_id, old.record_id, old.fqdn, old.content);
          MBot.toast(t("domains.unbind_done",
            "✅ 已解绑：{fqdn} 的 A 记录已删除。",
            { fqdn: old.fqdn }), "success");
        } catch (err) {
          MBot.toast(t("domains.edit_old_unbind_failed",
            "新域名已绑定，但旧域名 {fqdn} 解绑失败（{error}），" +
            "现在两个域名都指向这台实例，请手动解绑旧的。",
            { fqdn: old.fqdn,
              error: err && err.message ? err.message : err }),
            "error");
        }
      } else {
        clearEditing();
      }
      await loadBindings();
    } catch (err) {
      var data = (err && err.data) || {};
      if (err && err.status === 409 && data.exists) {
        var entry = bindings.filter(function (e) {
          return String(e.instance.id) === String(instanceId);
        })[0];
        var existsEl = $("domains-exists");
        existsEl.hidden = false;
        existsEl.textContent = t("instances.bind_domain_exists",
          "{fqdn} 已有一条 A 记录指向 {old_ip}，确认要改成指向 " +
          "{ip} 吗？",
          { fqdn: data.fqdn,
            old_ip: (data.existing && data.existing.content) || "?",
            ip: entry ? entry.instance.public_ip : "" });
        $("domains-overwrite-btn").hidden = false;
        return;
      }
      MBot.toast(err && err.message ? err.message : err, "error");
    } finally {
      submitBtn.disabled = false;
    }
  }

  function startEdit(btn, instanceId) {
    var fqdn = btn.getAttribute("data-fqdn") || "";
    var zoneName = btn.getAttribute("data-zone-name") || "";
    editingOld = {
      fqdn: fqdn,
      zone_id: btn.getAttribute("data-zone-id"),
      record_id: btn.getAttribute("data-record-id"),
      content: btn.getAttribute("data-content"),
    };
    $("domains-instance").value = instanceId;
    var zoneSelect = $("domains-zone");
    if (editingOld.zone_id) zoneSelect.value = editingOld.zone_id;
    var sub = fqdn === zoneName ? "@"
      : (zoneName && fqdn.slice(-(zoneName.length + 1)) ===
           "." + zoneName
         ? fqdn.slice(0, -(zoneName.length + 1)) : fqdn);
    $("domains-subdomain").value = sub;
    $("domains-editing-text").textContent = t("domains.editing",
      "正在修改 {fqdn}：填好新域名点「确认绑定」，绑定成功后会" +
      "自动解绑旧域名。", { fqdn: fqdn });
    $("domains-editing").hidden = false;
    $("domains-bind-form").scrollIntoView({ behavior: "smooth" });
    $("domains-subdomain").focus();
  }

  function confirmUnbind(btn, entry) {
    var fqdn = btn.getAttribute("data-fqdn") || "";
    var body = "<p>" + esc(t("domains.unbind_confirm",
      "确认解绑 {fqdn}？将删除它指向实例「{name}」（{ip}）的 " +
      "A 记录，删除后该域名不再解析到这台实例。",
      { fqdn: fqdn, name: entry.instance.name || entry.instance.id,
        ip: entry.instance.public_ip || "" })) + "</p>";
    return MBot.confirmDialog(
      t("domains.unbind_title", "确认解绑"), body,
      t("domains.unbind_btn", "确认解绑"), true
    ).then(function (ok) {
      if (!ok) return null;
      return unbindRecord(btn.getAttribute("data-zone-id"),
                          btn.getAttribute("data-record-id"),
                          btn.getAttribute("data-fqdn"),
                          btn.getAttribute("data-content"));
    }).then(function (res) {
      if (!res) return;
      MBot.toast(t("domains.unbind_done",
        "✅ 已解绑：{fqdn} 的 A 记录已删除。", { fqdn: fqdn }),
        "success");
      return loadBindings();
    }).catch(function (err) {
      MBot.toast(t("domains.unbind_failed", "解绑失败：{error}",
        { error: err && err.message ? err.message : err }), "error");
    });
  }

  function loadAll() {
    return Promise.all([loadBindings(), loadZones()]).catch(
      function (err) {
        showError(t("domains.load_failed",
          "加载绑定一览失败：{error}",
          { error: err && err.message ? err.message : err }));
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var params = new URLSearchParams(window.location.search);
    preselectInstance = params.get("instance") || "";
    var paramProfile = params.get("profile") || "";
    var paramRegion = params.get("region") || "";
    var profileSelect = $("profile-select");
    var regionSelect = $("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile || "DEFAULT";
      if (paramProfile &&
          profileSelect.querySelector(
            "option[value=\"" + CSS.escape(paramProfile) + "\"]")) {
        currentProfile = paramProfile;
        profileSelect.value = paramProfile;
        MBot.setProfile(paramProfile);
      }
      currentRegion = MBot.fillRegionSelect(regionSelect,
                                            currentProfile);
      if (paramRegion &&
          regionSelect.querySelector(
            "option[value=\"" + CSS.escape(paramRegion) + "\"]")) {
        currentRegion = paramRegion;
        regionSelect.value = paramRegion;
        MBot.setRegion(paramRegion);
      }
      loadAll();
    });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect,
                                            currentProfile);
      preselectInstance = "";
      clearEditing();
      loadAll();
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      preselectInstance = "";
      clearEditing();
      loadAll();
    });
    $("btn-refresh-domains").addEventListener("click", loadAll);
    $("domains-bind-form").addEventListener("submit", function (e) {
      e.preventDefault();
      submitBind(false);
    });
    $("domains-overwrite-btn").addEventListener("click", function () {
      submitBind(true);
    });
    $("domains-edit-cancel").addEventListener("click", clearEditing);
    $("domains-tbody").addEventListener("click", function (e) {
      var btn = e.target.closest("button[data-act]");
      if (!btn) return;
      var row = btn.closest("tr[data-instance-id]");
      var instanceId = row ? row.getAttribute("data-instance-id") : "";
      var entry = bindings.filter(function (item) {
        return String(item.instance.id) === String(instanceId);
      })[0];
      if (!entry) return;
      if (btn.getAttribute("data-act") === "edit") {
        startEdit(btn, instanceId);
      } else if (btn.getAttribute("data-act") === "unbind") {
        confirmUnbind(btn, entry);
      }
    });
  });
})();
