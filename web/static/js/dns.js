/* DNS 管理页：Zone 选择、记录表格、添加/编辑/删除、代理状态切换。
 * 记录内容一律用 textContent 渲染（防 XSS），错误用 MBot.toast 提示。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var zones = [];
  var records = [];
  var currentZoneId = "";

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function ttlText(ttl) {
    return ttl === 1 ? t("dns.ttl_auto") : String(ttl);
  }

  /* ---------- Zone 下拉 ---------- */

  function renderZones() {
    var select = document.getElementById("zone-select");
    select.innerHTML = "";
    if (zones.length === 0) {
      select.appendChild(el("option", t("dns.no_zones"), null));
      select.options[0].value = "";
      currentZoneId = "";
      renderRecords();
      return;
    }
    zones.forEach(function (zone) {
      var opt = document.createElement("option");
      opt.value = zone.id;
      opt.textContent = zone.name + (zone.status === "active" ? "" : "（" + (zone.status || t("dns.unknown")) + "）");
      select.appendChild(opt);
    });
    // Keep the last selected Zone (do not jump back to the first one after a refresh). 保持上次选中的 Zone（刷新后不跳回第一个）。
    if (currentZoneId && zones.some(function (z) { return z.id === currentZoneId; })) {
      select.value = currentZoneId;
    } else {
      currentZoneId = select.value;
    }
    loadRecords();
  }

  function loadZones() {
    MBot.api("/api/dns/zones").then(function (res) {
      zones = res.zones || [];
      renderZones();
    }).catch(function (err) {
      MBot.toast(t("dns.load_zones_failed", { error: err.message || err }), "error");
    });
  }

  /* ---------- 记录表格 ---------- */

  function renderRecords() {
    var tbody = document.getElementById("dns-tbody");
    var empty = document.getElementById("dns-empty");
    tbody.innerHTML = "";
    empty.hidden = records.length !== 0;
    if (records.length === 0) {
      var row = document.createElement("tr");
      var cell = el("td", currentZoneId ? t("dns.no_matching_records") : t("dns.select_zone_first"), null);
      cell.colSpan = 6;
      cell.style.textAlign = "center";
      cell.style.color = "var(--text-muted)";
      row.appendChild(cell);
      tbody.appendChild(row);
      return;
    }
    records.forEach(function (rec) {
      var tr = document.createElement("tr");
      tr.appendChild(el("td", rec.type || "—", "mono"));

      var nameCell = document.createElement("td");
      nameCell.appendChild(el("b", rec.name || "—"));
      if (rec.bound_instance) {
        nameCell.appendChild(document.createElement("br"));
        nameCell.appendChild(el("span", t("dns.bound_to_instance", { instance: rec.bound_instance }), "badge badge-green"));
      }
      tr.appendChild(nameCell);

      // Render content with textContent, never innerHTML, to prevent XSS. 内容用 textContent 渲染，不走 innerHTML，防 XSS。
      tr.appendChild(el("td", rec.content || "—", "mono dns-content"));

      var proxiedCell = document.createElement("td");
      var proxiedBtn = document.createElement("button");
      proxiedBtn.type = "button";
      proxiedBtn.className = "btn btn-sm " + (rec.proxied ? "proxied-on" : "proxied-off");
      proxiedBtn.textContent = rec.proxied ? t("dns.proxied_on") : t("dns.proxied_off");
      proxiedBtn.title = t("dns.toggle_proxied_title");
      proxiedBtn.addEventListener("click", function () { toggleProxied(rec); });
      proxiedCell.appendChild(proxiedBtn);
      tr.appendChild(proxiedCell);

      tr.appendChild(el("td", ttlText(rec.ttl)));

      var actCell = document.createElement("td");
      var actions = document.createElement("div");
      actions.className = "row-actions";
      var editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "btn btn-sm";
      editBtn.textContent = t("dns.edit");
      editBtn.addEventListener("click", function () { openForm(rec); });
      var delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-sm btn-danger";
      delBtn.textContent = t("dns.delete");
      delBtn.addEventListener("click", function () { deleteRecord(rec); });
      actions.appendChild(editBtn);
      actions.appendChild(delBtn);
      actCell.appendChild(actions);
      tr.appendChild(actCell);

      tbody.appendChild(tr);
    });
  }

  function loadRecords() {
    if (!currentZoneId) {
      records = [];
      renderRecords();
      return;
    }
    var type = document.getElementById("filter-type").value;
    var name = document.getElementById("filter-name").value.trim();
    var url = "/api/dns/zones/" + encodeURIComponent(currentZoneId) + "/records";
    var params = [];
    if (type) params.push("type=" + encodeURIComponent(type));
    if (name) params.push("name=" + encodeURIComponent(name));
    if (params.length) url += "?" + params.join("&");
    MBot.api(url).then(function (res) {
      records = res.records || [];
      renderRecords();
    }).catch(function (err) {
      MBot.toast(t("dns.load_records_failed", { error: err.message || err }), "error");
    });
  }

  /* ---------- 添加 / 编辑表单 ---------- */

  function openForm(rec) {
    document.getElementById("record-id").value = rec ? rec.id : "";
    document.getElementById("record-modal-title").textContent =
      rec ? t("dns.edit_record") : t("dns.add_record_title");
    document.getElementById("record-type").value = rec ? rec.type : "A";
    document.getElementById("record-name").value = rec ? rec.name : "";
    document.getElementById("record-content").value = rec ? rec.content : "";
    document.getElementById("record-ttl").value = rec && rec.ttl != null ? rec.ttl : 1;
    document.getElementById("record-proxied").checked = !!(rec && rec.proxied);
    MBot.openModal("record-modal");
  }

  function saveRecord() {
    if (!currentZoneId) {
      MBot.toast(t("dns.select_zone_first"), "error");
      return;
    }
    var recordId = document.getElementById("record-id").value;
    var body = {
      type: document.getElementById("record-type").value,
      name: document.getElementById("record-name").value.trim(),
      content: document.getElementById("record-content").value.trim(),
      proxied: document.getElementById("record-proxied").checked,
      ttl: parseInt(document.getElementById("record-ttl").value, 10) || 1,
    };
    if (!body.name || !body.content) {
      MBot.toast(t("dns.name_content_required"), "error");
      return;
    }
    var url = "/api/dns/zones/" + encodeURIComponent(currentZoneId) + "/records";
    var method = "POST";
    if (recordId) {
      url += "/" + encodeURIComponent(recordId);
      method = "PUT";
    }
    MBot.api(url, { method: method, body: body }).then(function () {
      MBot.closeModal("record-modal");
      MBot.toast(recordId ? t("dns.record_updated") : t("dns.record_added"), "success");
      loadRecords();
    }).catch(function (err) {
      MBot.toast(t("dns.save_failed", { error: err.message || err }), "error");
    });
  }

  /* ---------- 删除 / 代理切换 ---------- */

  function deleteRecord(rec) {
    var warning = "";
    if (rec.bound_instance) {
      warning = t("dns.delete_warn_bound", { instance: MBot.escapeHtml(rec.bound_instance) });
    } else if (["MX", "TXT", "CNAME"].indexOf(rec.type) !== -1) {
      warning = t("dns.delete_warn_type", { type: MBot.escapeHtml(rec.type) });
    }
    MBot.confirmDialog(
      t("dns.delete_title"),
      t("dns.delete_confirm", { record: MBot.escapeHtml(rec.type + " " + rec.name) }) + warning,
      t("dns.delete_confirm_btn"), true
    ).then(function (ok) {
      if (!ok) return;
      var url = "/api/dns/zones/" + encodeURIComponent(currentZoneId) +
        "/records/" + encodeURIComponent(rec.id);
      return MBot.api(url, { method: "DELETE" }).then(function () {
        MBot.toast(t("dns.record_deleted"), "success");
        loadRecords();
      }).catch(function (err) {
        MBot.toast(t("dns.delete_failed", { error: err.message || err }), "error");
      });
    });
  }

  function toggleProxied(rec) {
    var url = "/api/dns/zones/" + encodeURIComponent(currentZoneId) +
      "/records/" + encodeURIComponent(rec.id) + "/proxied";
    MBot.api(url, { method: "POST", body: { proxied: !rec.proxied } })
      .then(function () {
        MBot.toast(rec.proxied ? t("dns.proxied_disabled") : t("dns.proxied_enabled"), "success");
        loadRecords();
      }).catch(function (err) {
        MBot.toast(t("dns.toggle_proxied_failed", { error: err.message || err }), "error");
      });
  }

  /* ---------- Cloudflare 凭据（v1.26.0） ---------- */

  var cfProfile = "";
  var cfRegion = "";

  function renderCfStatus(res) {
    var status = document.getElementById("cf-status");
    var delBtn = document.getElementById("btn-cf-delete");
    if (!res.configured) {
      status.textContent = t("dns.cf_not_configured");
      delBtn.hidden = true;
      return;
    }
    var whereMap = {"file": "dns.cf_where_file",
                    "oci_config": "dns.cf_where_oci_config",
                    "env": "dns.cf_where_env"};
    var where = whereMap[res.source] ? t(whereMap[res.source]) : t("dns.cf_where_env");
    var mode = res.auth_mode === "token" ? "API Token" : "Global API Key";
    status.textContent = t("dns.cf_configured", {
      where: where,
      mode: mode,
      email: res.email_masked ? t("dns.email_suffix", { email: res.email_masked }) : ""
    });
    delBtn.hidden = res.source !== "file";
  }

  function loadCfStatus() {
    MBot.api("/api/dns/credentials").then(renderCfStatus).catch(function (err) {
      document.getElementById("cf-status").textContent =
        t("dns.cf_status_failed", { error: err.message || err });
    });
  }

  function loadCfInstances() {
    var select = document.getElementById("cf-extract-instance");
    MBot.api("/api/instances").then(function (res) {
      cfProfile = res.profile || "";
      cfRegion = res.region || "";
      var list = (res.instances || []).filter(function (inst) { return inst.publicIp; });
      select.innerHTML = "";
      if (list.length === 0) {
        select.appendChild(el("option", t("dns.no_running_instances"), null));
        select.options[0].value = "";
        return;
      }
      var ipList = document.getElementById("dns-instance-ips");
      if (ipList) ipList.innerHTML = "";
      list.forEach(function (inst) {
        var opt = document.createElement("option");
        opt.value = inst.id;
        opt.textContent = (inst.displayName || inst.id) + "（" + inst.publicIp + "）";
        select.appendChild(opt);
        if (ipList) {
          var ipOpt = document.createElement("option");
          ipOpt.value = inst.publicIp;
          ipOpt.label = inst.displayName || inst.id;
          ipList.appendChild(ipOpt);
        }
      });
    }).catch(function () {
      select.innerHTML = "";
      select.appendChild(el("option", t("dns.instances_load_failed"), null));
      select.options[0].value = "";
    });
  }

  function toggleCfMode() {
    var mode = document.getElementById("cf-mode").value;
    document.getElementById("cf-token-wrap").hidden = mode !== "token";
    document.getElementById("cf-key-wrap").hidden = mode !== "key";
    document.getElementById("cf-email-wrap").hidden = mode !== "key";
  }

  function saveCfCredentials() {
    var mode = document.getElementById("cf-mode").value;
    var body = { mode: mode };
    if (mode === "token") {
      body.api_token = document.getElementById("cf-token").value.trim();
      if (!body.api_token) { MBot.toast(t("dns.enter_token"), "error"); return; }
    } else {
      body.api_key = document.getElementById("cf-key").value.trim();
      body.email = document.getElementById("cf-email").value.trim();
      if (!body.api_key || !body.email) { MBot.toast(t("dns.enter_key_email"), "error"); return; }
    }
    MBot.api("/api/dns/credentials", { method: "POST", body: body }).then(function (res) {
      document.getElementById("cf-token").value = "";
      document.getElementById("cf-key").value = "";
      document.getElementById("cf-email").value = "";
      MBot.toast(t("dns.cf_saved", { zones: res.zones || 0 }), "success");
      loadCfStatus();
      loadZones();
    }).catch(function (err) {
      MBot.toast(t("dns.cf_save_failed", { error: err.message || err }), "error");
    });
  }

  function extractCfCredentials() {
    var instanceId = document.getElementById("cf-extract-instance").value;
    if (!instanceId) { MBot.toast(t("dns.select_instance_first"), "error"); return; }
    MBot.api("/api/dns/credentials/extract", {
      method: "POST",
      body: { instance_id: instanceId, profile: cfProfile || null, region: cfRegion || null }
    }).then(function (res) {
      MBot.toast(t("dns.cf_extracted", {
        zones: res.zones || 0,
        email: res.email_masked ? t("dns.email_suffix", { email: res.email_masked }) : ""
      }), "success");
      loadCfStatus();
      loadZones();
    }).catch(function (err) {
      MBot.toast(t("dns.cf_extract_failed", { error: err.message || err }), "error");
    });
  }

  function deleteCfCredentials() {
    if (!window.confirm(t("dns.confirm_delete_cf"))) return;
    MBot.api("/api/dns/credentials", { method: "DELETE" }).then(function () {
      MBot.toast(t("dns.cf_deleted"), "success");
      loadCfStatus();
      loadZones();
    }).catch(function (err) {
      MBot.toast(t("dns.cf_delete_failed", { error: err.message || err }), "error");
    });
  }

  /* ---------- 初始化 ---------- */

  document.addEventListener("DOMContentLoaded", function () {
    loadZones();
    loadCfStatus();
    loadCfInstances();
    document.getElementById("cf-mode").addEventListener("change", toggleCfMode);
    document.getElementById("btn-cf-save").addEventListener("click", saveCfCredentials);
    document.getElementById("btn-cf-extract").addEventListener("click", extractCfCredentials);
    document.getElementById("btn-cf-delete").addEventListener("click", deleteCfCredentials);
    document.getElementById("zone-select").addEventListener("change", function (e) {
      currentZoneId = e.target.value;
      loadRecords();
    });
    document.getElementById("btn-refresh-dns").addEventListener("click", function () {
      loadZones();
    });
    document.getElementById("btn-filter").addEventListener("click", loadRecords);
    document.getElementById("filter-name").addEventListener("keydown", function (e) {
      if (e.key === "Enter") loadRecords();
    });
    document.getElementById("btn-add-record").addEventListener("click", function () {
      openForm(null);
    });
    document.getElementById("btn-add-record-empty").addEventListener("click", function () {
      openForm(null);
    });
    document.getElementById("btn-save-record").addEventListener("click", saveRecord);
    // Re-render dynamic text after a language switch. 语言切换后重渲染动态文案。
    window.addEventListener("mbot-lang-change", function () {
      loadZones();
      loadCfStatus();
      loadCfInstances();
    });
  });
})();
