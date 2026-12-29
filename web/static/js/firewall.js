/* 防火墙页：安全列表 / NSG 规则增删 + 一键放行（v2.43.13）。
 * 数据：GET /api/instances?profile=&region=（实例下拉）、
 * GET /api/firewall/instances/{id}（该实例子网的安全列表 / NSG 与入方向规则）。
 * 操作：POST /api/firewall/rules（加规则）、POST /api/firewall/rules/delete
 * （删规则）、POST /api/firewall/allow（一键放行）。
 * 三个写接口都是两步确认：先不带 confirmed 拿预览（确切规则 + 共享警告），
 * 用 MBot.confirmDialog 展示给用户，点了确认才带 confirmed=true 再调一次。
 * 没有任何后台自动开端口的逻辑。
 */
(function () {
  "use strict";

  var currentProfile = "DEFAULT";
  var currentRegion = null;  // Current working region, restored by fillRegionSelect (only multi-region accounts have the second dropdown). 当前工作区域，由 fillRegionSelect 恢复（多区账号才有二级下拉）。
  var currentInstanceId = "";
  var firewallData = null;  // Last GET /api/firewall/instances/{id} response. 上次防火墙列表响应。
  var instances = [];

  function esc(value) { return MBot.escapeHtml(value == null ? "" : String(value)); }

  function showError(message) {
    document.getElementById("fw-loading").hidden = true;
    document.getElementById("fw-body").hidden = true;
    var box = document.getElementById("fw-error");
    document.getElementById("fw-error-text").textContent = message;
    box.hidden = false;
  }

  function showBody() {
    document.getElementById("fw-loading").hidden = true;
    document.getElementById("fw-error").hidden = true;
    document.getElementById("fw-body").hidden = false;
  }

  function portText(rule) {
    if (rule.protocol === "icmp") {
      var detail = "";
      if (rule.icmp_type != null) {
        detail = "类型 " + rule.icmp_type;
        if (rule.icmp_code != null) detail += " 代码 " + rule.icmp_code;
      }
      return detail || "—";
    }
    if (rule.protocol === "all") return "全部";
    if (rule.port_min == null) return "全部";
    if (rule.port_min === rule.port_max) return String(rule.port_min);
    return rule.port_min + "-" + rule.port_max;
  }

  /* 确认框正文：确切规则 + 全网放行警告（选“全部”时）+ 共享安全组警告（每次必展示）。 */
  function confirmBody(summary, sharedWarning, wideOpenWarning) {
    var html = "<p><strong>将要执行的规则：</strong></p>" +
      "<p>" + esc(summary) + "</p>";
    if (wideOpenWarning) {
      html += "<p style=\"color: var(--danger); font-weight: bold;\">" +
        esc(wideOpenWarning) + "</p>";
    }
    return html +
      "<p style=\"color: var(--danger);\">" + esc(sharedWarning || "") + "</p>";
  }

  function renderLists() {
    var wrap = document.getElementById("fw-lists");
    var html = "";
    var targets = [];
    (firewallData.security_lists || []).forEach(function (sl) {
      targets.push({ type: "security_list", id: sl.id, name: sl["display_name"] });
      html += renderTarget("安全列表", sl);
    });
    (firewallData.nsgs || []).forEach(function (nsg) {
      targets.push({ type: "nsg", id: nsg.id, name: nsg["display_name"] });
      html += renderTarget("NSG", nsg);
    });
    if (!targets.length) {
      html += "<div class=\"card fw-card\"><div class=\"card-body\"><p class=\"fw-muted\">该实例所在子网未关联安全列表或 NSG，请人工检查。</p></div></div>";
    }
    wrap.innerHTML = html;
    // Add-rule target dropdown follows the listed targets. 添加规则的目标下拉跟随已列出的目标。
    var targetSelect = document.getElementById("fw-add-target");
    targetSelect.innerHTML = targets.map(function (t) {
      return "<option value=\"" + esc(t.type + "|" + t.id) + "\">" +
        esc((t.type === "security_list" ? "安全列表" : "NSG") + "：" + t.name) + "</option>";
    }).join("");
    var hint = document.getElementById("fw-subnet-hint");
    hint.textContent = firewallData.subnet_id ?
      ("子网：" + firewallData.subnet_id) : "";
  }

  function renderTarget(kindLabel, target) {
    var rules = target["ingress_rules"] || [];
    var html = "<section class=\"card fw-card\"><h2 class=\"card-title\">" + esc(kindLabel) + "：" + esc(target["display_name"]) + "</h2><div class=\"card-body\">";
    if (!rules.length) {
      html += "<p class=\"fw-muted\">暂无入方向规则。</p></div></section>";
      return html;
    }
    html += "<div class=\"table-wrap\"><table class=\"data\"><thead><tr><th>协议</th><th>端口</th><th>来源</th><th>描述</th><th>无状态</th><th>操作</th></tr></thead><tbody>";
    rules.forEach(function (rule) {
      html += "<tr><td>" + esc(rule.protocol.toUpperCase()) + "</td>" +
        "<td>" + esc(portText(rule)) + "</td>" +
        "<td>" + esc(rule.source) + "</td>" +
        "<td>" + esc(rule.description || "—") + "</td>" +
        "<td>" + (rule.is_stateless ? "是" : "否") + "</td>" +
        "<td><button type=\"button\" class=\"btn btn-sm btn-danger\" data-delete-rule " +
        "data-target-type=\"" + esc(target._type) + "\" data-target-id=\"" + esc(target.id) + "\" " +
        "data-rule='" + esc(JSON.stringify(rule)) + "'>删除</button></td></tr>";
    });
    html += "</tbody></table></div></div></section>";
    return html;
  }

  function loadInstances() {
    var select = document.getElementById("fw-instance-select");
    var params = "?profile=" + encodeURIComponent(currentProfile) +
      (currentRegion ? "&region=" + encodeURIComponent(currentRegion) : "") +
      "&state=running";
    return MBot.api("/api/instances" + params).then(function (data) {
      instances = data.instances || data.items || [];
      var options = "<option value=\"\">— 先选择实例 —</option>";
      instances.forEach(function (inst) {
        options += "<option value=\"" + esc(inst.id) + "\">" +
          esc((inst["display-name"] || inst.id) +
            (inst["public-ip"] ? "（" + inst["public-ip"] + "）" : "")) + "</option>";
      });
      select.innerHTML = options;
      var ipList = document.getElementById("fw-instance-ips");
      if (ipList) {
        ipList.innerHTML = '<option value="0.0.0.0/0" label="全部来源"></option>';
        instances.forEach(function (inst) {
          var ip = inst["public-ip"] || inst.publicIp;
          if (!ip) return;
          var o = document.createElement("option");
          o.value = ip + "/32"; o.label = inst["display-name"] || inst.displayName || inst.id;
          ipList.appendChild(o);
        });
      }
      if (currentInstanceId) select.value = currentInstanceId;
    });
  }

  function loadFirewall() {
    if (!currentInstanceId) {
      MBot.toast("请先选择实例", "error");
      return Promise.resolve();
    }
    var params = "?profile=" + encodeURIComponent(currentProfile) +
      (currentRegion ? "&region=" + encodeURIComponent(currentRegion) : "");
    document.getElementById("fw-loading").hidden = false;
    document.getElementById("fw-targets").hidden = true;
    return MBot.api("/api/firewall/instances/" + encodeURIComponent(currentInstanceId) + params)
      .then(function (data) {
        firewallData = data;
        // Tag each target with its type for the delete buttons. 给每个目标打上类型，供删除按钮用。
        (firewallData.security_lists || []).forEach(function (t) { t._type = "security_list"; });
        (firewallData.nsgs || []).forEach(function (t) { t._type = "nsg"; });
        var warning = document.getElementById("fw-shared-warning");
        if (data.shared_warning) {
          warning.querySelector("span").textContent = data.shared_warning;
        }
        document.getElementById("fw-loading").hidden = true;
        document.getElementById("fw-targets").hidden = false;
        renderLists();
      })
      .catch(function (err) {
        showError("加载防火墙失败：" + (err && err.message ? err.message : err));
      });
  }

  function loadAll(refresh) {
    showBody();
    return loadInstances().catch(function (err) {
      showError("加载实例失败：" + (err && err.message ? err.message : err));
    });
  }

  function readInt(id) {
    var value = document.getElementById(id).value.trim();
    if (value === "") return null;
    var num = Number(value);
    return Number.isInteger(num) ? num : NaN;
  }

  /* 两步确认通用流程：先拿预览，弹框展示确切规则 + 共享警告，
     用户确认后带 confirmed=true 再调一次。 */
  function confirmedPost(url, body, title, confirmText) {
    return MBot.api(url, { method: "POST", body: body }).then(function (res) {
      if (!res.needs_confirm) return res;
      var preview = res.preview || {};
      return MBot.confirmDialog(
        title,
        confirmBody(preview.summary || "", preview.shared_warning || res.shared_warning, preview.wide_open_warning || res.wide_open_warning),
        confirmText, true
      ).then(function (ok) {
        if (!ok) return null;
        return MBot.api(url, {
          method: "POST",
          body: Object.assign({}, body, { confirmed: true })
        });
      });
    });
  }

  function onAddRule() {
    if (!firewallData) return;
    var targetValue = document.getElementById("fw-add-target").value;
    if (!targetValue) { MBot.toast("没有可添加规则的目标", "error"); return; }
    var parts = targetValue.split("|");
    var protocol = document.getElementById("fw-add-protocol").value;
    var body = {
      target_type: parts[0],
      target_id: parts.slice(1).join("|"),
      protocol: protocol,
      source: document.getElementById("fw-add-source").value.trim(),
      description: document.getElementById("fw-add-desc").value.trim(),
      profile: currentProfile,
      region: currentRegion
    };
    if (protocol === "tcp" || protocol === "udp") {
      body.port_min = readInt("fw-add-port-min");
      body.port_max = readInt("fw-add-port-max");
    } else if (protocol === "icmp") {
      body.icmp_type = readInt("fw-add-icmp-type");
      body.icmp_code = readInt("fw-add-icmp-code");
    }
    confirmedPost("/api/firewall/rules", body, "确认添加规则", "确认添加")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        MBot.toast("规则已添加：" + (res.summary || ""), "success");
        loadFirewall();
      })
      .catch(function (err) {
        MBot.toast("添加规则失败：" + (err && err.message ? err.message : err), "error");
      });
  }

  function onDeleteRule(button) {
    var rule;
    try {
      rule = JSON.parse(button.getAttribute("data-rule"));
    } catch (e) {
      MBot.toast("规则数据解析失败", "error");
      return;
    }
    var targetType = button.getAttribute("data-target-type");
    var targetId = button.getAttribute("data-target-id");
    var body = {
      target_type: targetType,
      target_id: targetId,
      rule: rule,
      profile: currentProfile,
      region: currentRegion
    };
    if (targetType === "nsg" && rule.id) body.rule_id = rule.id;
    confirmedPost("/api/firewall/rules/delete", body, "确认删除规则", "确认删除")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        MBot.toast("规则已删除：" + (res.summary || ""), "success");
        loadFirewall();
      })
      .catch(function (err) {
        MBot.toast("删除规则失败：" + (err && err.message ? err.message : err), "error");
      });
  }

  function onAllowPort() {
    if (!currentInstanceId) { MBot.toast("请先选择实例", "error"); return; }
    var port = readInt("fw-allow-port");
    if (port == null || isNaN(port)) { MBot.toast("请填写要放行的端口", "error"); return; }
    var kind = document.getElementById("fw-allow-source-kind").value;
    var source = null;
    if (kind === "custom") {
      source = document.getElementById("fw-allow-source").value.trim();
      if (!source) { MBot.toast("IP 段自定义时请填写来源 CIDR", "error"); return; }
    }
    var body = {
      instance_id: currentInstanceId,
      port: port,
      source_kind: kind,
      source: source,
      profile: currentProfile,
      region: currentRegion
    };
    confirmedPost("/api/firewall/allow", body, "确认一键放行", "确认放行")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        if (res.already_allowed) {
          MBot.toast("该端口已放行，无需重复操作", "success");
        } else {
          MBot.toast("已放行：" + (res.summary || ""), "success");
        }
        loadFirewall();
      })
      .catch(function (err) {
        MBot.toast("一键放行失败：" + (err && err.message ? err.message : err), "error");
      });
  }


  /* ---- 本机防火墙（UFW）：独立于云账号加载 ---- */
  var localData = null;
  /* 规则分类分组：放行 / 手动少量默认展开，SSH 白名单 / Fail2Ban
     封禁动辄上百条默认折叠，只显示计数，点开才看明细。分类口径
     与后端 web/local_ufw.py 的 classify_rule 一致（后端已给
     category 时直接用，旧数据才在前端兜底判定）。 */
  var LOCAL_GROUPS = [
    { key: "allow", label: "放行", open: true },
    { key: "manual", label: "手动", open: true },
    { key: "ssh_whitelist", label: "SSH 白名单", open: false },
    { key: "fail2ban", label: "Fail2Ban 封禁", open: false }
  ];
  function localCategory(r) {
    if (r.category) return r.category;
    var low = (r.comment || "").toLowerCase();
    if (low.indexOf("fail2ban") !== -1) return "fail2ban";
    if (low.indexOf("ssh-whitelist") !== -1 ||
        low.indexOf("ssh whitelist") !== -1) return "ssh_whitelist";
    if (r.action === "ALLOW" || r.action === "LIMIT") return "allow";
    return "manual";
  }
  function localGroups(data) {
    var byKey = {};
    LOCAL_GROUPS.forEach(function (g) { byKey[g.key] = []; });
    (data.rules || []).forEach(function (r) {
      var key = localCategory(r);
      if (!byKey[key]) byKey[key] = [];
      byKey[key].push(r);
    });
    return LOCAL_GROUPS.map(function (g) {
      return { key: g.key, label: g.label, open: g.open, rules: byKey[g.key] || [] };
    });
  }
  function renderLocalRule(r) {
    var del = r.deletable
      ? "<button type=\"button\" class=\"btn btn-sm fw-del\" data-delete-local data-spec='" +
        esc(JSON.stringify(r.spec)) + "'>删除</button>"
      : "<span class=\"badge badge-gray\">命令行管理</span>";
    var title = r.comment ? " title=\"" + esc(r.comment) + "\"" : "";
    return "<div class=\"fw-rule\" data-search=\"" +
      esc((r.action + " " + r.to + " " + r.from + " " + (r.comment || "")).toLowerCase()) +
      "\"" + title + "><span class=\"badge fw-badge " +
      (r.action === "ALLOW" || r.action === "LIMIT" ? "badge-green" : "badge-red") +
      "\">" + esc(r.action) + " " + esc(r.direction) + "</span>" +
      "<span class=\"fw-rule-main\"><strong>" + esc(r.to) + "</strong> ← " + esc(r.from) +
      (r.comment ? "<small>" + esc(r.comment) + "</small>" : "") +
      "</span>" + del + "</div>";
  }
  function renderLocal(data) {
    localData = data;
    var badge = document.getElementById("fw-local-badge");
    var meta = document.getElementById("fw-local-meta");
    var errBox = document.getElementById("fw-local-error");
    var body = document.getElementById("fw-local-body");
    errBox.hidden = true;
    if (!data.installed) {
      badge.textContent = "未安装";
      badge.className = "badge badge-amber";
      meta.textContent = "面板所在机器未安装 UFW，本机层不拦截；云防火墙仍生效。";
      body.hidden = true;
      return;
    }
    badge.textContent = data.active ? "已启用" : "未启用";
    badge.className = "badge " + (data.active ? "badge-green" : "badge-amber");
    var groups = localGroups(data);
    meta.textContent = "面板所在机器的系统层防火墙。默认入站 " +
      (data.default_in || "未知") + "、出站 " + (data.default_out || "未知") +
      "，共 " + (data.rules || []).length + " 条规则（" +
      groups.map(function (g) { return g.label + " " + g.rules.length; }).join(" · ") +
      "）。";
    body.hidden = false;
    var toggle = document.getElementById("btn-local-toggle");
    toggle.hidden = false;
    toggle.textContent = data.active ? "停用 UFW" : "启用 UFW";
    toggle.className = "btn" + (data.active ? " btn-danger" : " btn-primary");
    var wrap = document.getElementById("fw-local-rules");
    if (!(data.rules || []).length) {
      wrap.innerHTML = "<p class=\"fw-muted\">暂无本机规则。</p>";
      return;
    }
    wrap.innerHTML = groups.filter(function (g) { return g.rules.length; })
      .map(function (g) {
        return "<details class=\"fw-group\" data-group=\"" + esc(g.key) + "\"" +
          " data-default-open=\"" + (g.open ? "1" : "") + "\"" +
          (g.open ? " open" : "") + ">" +
          "<summary class=\"fw-group-head\"><span class=\"fw-group-name\">" +
          esc(g.label) + "</span>" +
          "<span class=\"badge badge-gray fw-group-count\" data-total=\"" +
          g.rules.length + "\">" + g.rules.length + " 条</span></summary>" +
          "<div class=\"fw-rule-list\">" +
          g.rules.map(renderLocalRule).join("") + "</div></details>";
      }).join("");
  }
  function loadLocal() {
    return MBot.api("/api/firewall/local").then(renderLocal).catch(function (err) {
      var errBox = document.getElementById("fw-local-error");
      errBox.textContent = "读取本机 UFW 失败：" + (err && err.message ? err.message : err);
      errBox.hidden = false;
      document.getElementById("fw-local-badge").textContent = "读取失败";
    });
  }
  function onLocalAdd() {
    var port = readInt("fw-local-port");
    if (port == null || isNaN(port)) { MBot.toast("请填写端口", "error"); return; }
    var body = {
      action: document.getElementById("fw-local-action").value,
      port: port,
      protocol: document.getElementById("fw-local-protocol").value,
      source: document.getElementById("fw-local-source").value.trim(),
      comment: document.getElementById("fw-local-comment").value.trim()
    };
    confirmedPost("/api/firewall/local/rules", body, "确认添加本机规则", "确认添加")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        MBot.toast("已添加：" + (res.summary || ""), "success");
        renderLocal(res);
      }).catch(function (err) {
        MBot.toast("添加失败：" + (err && err.message ? err.message : err), "error");
      });
  }
  function onLocalDelete(button) {
    var spec;
    try { spec = JSON.parse(button.getAttribute("data-spec")); }
    catch (e) { MBot.toast("规则数据解析失败", "error"); return; }
    confirmedPost("/api/firewall/local/rules/delete", { spec: spec },
      "确认删除本机规则", "确认删除")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        MBot.toast("已删除：" + (res.summary || ""), "success");
        renderLocal(res);
      }).catch(function (err) {
        MBot.toast("删除失败：" + (err && err.message ? err.message : err), "error");
      });
  }
  function onLocalToggle() {
    if (!localData) return;
    confirmedPost("/api/firewall/local/state", { enabled: !localData.active },
      localData.active ? "确认停用 UFW" : "确认启用 UFW", "确认")
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        MBot.toast(res.summary || "已更新", "success");
        renderLocal(res);
      }).catch(function (err) {
        MBot.toast("操作失败：" + (err && err.message ? err.message : err), "error");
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
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      currentInstanceId = "";
      firewallData = null;
      document.getElementById("fw-targets").hidden = true;
      loadAll(true);
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      currentInstanceId = "";
      firewallData = null;
      document.getElementById("fw-targets").hidden = true;
      loadAll(true);
    });
    document.getElementById("btn-refresh-firewall").addEventListener("click", function () {
      loadLocal();
      loadAll(true);
      if (currentInstanceId) loadFirewall();
    });
    document.getElementById("fw-instance-select").addEventListener("change", function (e) {
      currentInstanceId = e.target.value;
    });
    document.getElementById("btn-load-firewall").addEventListener("click", loadFirewall);
    document.getElementById("fw-add-protocol").addEventListener("change", function (e) {
      var protocol = e.target.value;
      document.getElementById("fw-add-ports-wrap").hidden =
        !(protocol === "tcp" || protocol === "udp");
      document.getElementById("fw-add-icmp-wrap").hidden = protocol !== "icmp";
    });
    document.getElementById("btn-add-rule").addEventListener("click", onAddRule);
    document.getElementById("btn-allow-port").addEventListener("click", onAllowPort);
    // 来源种类切换：只有“IP 段自定义”才显示 CIDR 输入框。
    document.getElementById("fw-allow-source-kind").addEventListener("change", function (e) {
      document.getElementById("fw-allow-source-wrap").hidden = e.target.value !== "custom";
    });
    // Delete buttons are rendered dynamically: delegate from the lists container. 删除按钮是动态渲染的：从列表容器委托。
    document.getElementById("fw-lists").addEventListener("click", function (e) {
      var button = e.target.closest("[data-delete-rule]");
      if (button) onDeleteRule(button);
    });
    loadLocal();
    document.getElementById("btn-local-refresh").addEventListener("click", loadLocal);
    document.getElementById("fw-local-filter").addEventListener("input", function (e) {
      var q = e.target.value.trim().toLowerCase();
      document.querySelectorAll("#fw-local-rules .fw-group").forEach(function (group) {
        var shown = 0;
        group.querySelectorAll(".fw-rule").forEach(function (el) {
          var hit = !q || el.getAttribute("data-search").indexOf(q) !== -1;
          el.hidden = !hit;
          if (hit) shown += 1;
        });
        group.hidden = shown === 0;
        var count = group.querySelector(".fw-group-count");
        if (count) {
          count.textContent = q
            ? shown + " / " + count.getAttribute("data-total") + " 条"
            : count.getAttribute("data-total") + " 条";
        }
        // 筛选时自动展开有命中的组，清空恢复默认折叠状态。
        group.open = q ? shown > 0 : !!group.getAttribute("data-default-open");
      });
    });
    document.getElementById("btn-local-add").addEventListener("click", onLocalAdd);
    document.getElementById("btn-local-toggle").addEventListener("click", onLocalToggle);
    document.getElementById("fw-local-rules").addEventListener("click", function (e) {
      var button = e.target.closest("[data-delete-local]");
      if (button) onLocalDelete(button);
    });
  });
})();
