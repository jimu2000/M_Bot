/* 云账户页：已配置账号列表、添加租户（解析 config、上传 pem、确认添加）。
 * 服务端返回内容一律用 textContent 渲染（防 XSS），错误用 MBot.toast 提示。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var pendingId = "";
  var pendingProfiles = [];

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }

  function apiError(data, fallback) {
    return (data && data.error) || fallback || t("accounts.request_failed");
  }

  /* ---------- 已配置账号 ---------- */

  /* CSRF: all requests in this file go through _apiFetch, which attaches
   * X-CSRF-Token to state-changing requests (see MBot.csrfToken in app.js).
   * CSRF：本文件请求统一走 _apiFetch，写请求自动带 X-CSRF-Token（见 app.js）。 */
  async function _apiFetch(url, opts) {
    opts = opts || {};
    var method = (opts.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
      var token = await MBot.csrfToken();
      if (token) opts.headers = Object.assign({}, opts.headers, { "X-CSRF-Token": token });
    }
    return fetch(url, opts);
  }

  /* 刷新：重读 /root/M_bot_config.conf 并重生成 OCI 配置，不用重启面板；
   * 账号有增减时机器人仍需重启才生效（响应里会提示）。 */
  async function refreshAccounts() {
    var btn = document.getElementById("btn-refresh-accounts");
    btn.disabled = true;
    try {
      var res = await _apiFetch("/api/profiles/refresh",
        { method: "POST", credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.refresh_failed")));
      loadAccounts();
      var msg = t("accounts.refreshed_count", { count: data.count });
      if (data.added && data.added.length > 0) {
        msg += t("accounts.refreshed_added", { names: data.added.join("、") });
      }
      if (data.removed && data.removed.length > 0) {
        msg += t("accounts.refreshed_removed", { names: data.removed.join("、") });
      }
      if (data.bot_restart_needed) {
        msg += t("accounts.refreshed_bot_restart");
      } else {
        msg += t("accounts.period");
      }
      MBot.toast(msg);
    } catch (err) {
      MBot.toast(t("accounts.refresh_failed_with_error", { error: err.message || err }));
    } finally {
      btn.disabled = false;
    }
  }

  async function loadAccounts() {
    var box = document.getElementById("accounts-list");
    box.textContent = t("accounts.loading");
    try {
      var res = await _apiFetch("/api/profiles", { credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.load_accounts_failed")));
      box.innerHTML = "";
      if (!data.profiles || data.profiles.length === 0) {
        box.textContent = t("accounts.no_accounts");
        return;
      }
      var table = el("table", null, "table");
      var head = document.createElement("thead");
      var headRow = document.createElement("tr");
      [t("accounts.th_account"), t("accounts.th_main_region"), t("accounts.th_region_count"), t("accounts.th_display_name"), t("accounts.th_key_status"), t("accounts.th_upload_key"), t("accounts.th_actions")].forEach(function (h) {
        headRow.appendChild(el("th", h, null));
      });
      head.appendChild(headRow);
      table.appendChild(head);
      var body = document.createElement("tbody");
      data.profiles.forEach(function (p) {
        var row = document.createElement("tr");
        row.appendChild(el("td", p.name, null));
        row.appendChild(el("td", p.regionLabel || p.region, null));
        row.appendChild(el("td", p.regionCount == null ? "—" : String(p.regionCount), null));
        row.appendChild(el("td", p.displayName || p.name, null));
        row.appendChild(el("td", p.key_ready ? t("accounts.key_ready")
          : (p.key_file ? t("accounts.key_missing") : t("accounts.key_not_configured")), null));
        var uploadCell = document.createElement("td");
        if (p.key_file) {
          var input = document.createElement("input");
          input.type = "file";
          input.id = "key-" + p.name;
          input.accept = ".pem";
          uploadCell.appendChild(input);
          var btn = el("button", p.key_ready ? t("accounts.replace") : t("accounts.upload"), "btn");
          btn.type = "button";
          btn.addEventListener("click", function () {
            uploadProfileKey(p.name, p.key_ready);
          });
          uploadCell.appendChild(btn);
        } else {
          uploadCell.textContent = "—";
        }
        row.appendChild(uploadCell);
        var opCell = document.createElement("td");
        if (data.profiles.length > 1 && p.name !== data.default) {
          var delBtn = el("button", t("accounts.delete"), "btn");
          delBtn.type = "button";
          delBtn.addEventListener("click", function () {
            deleteProfile(p.name);
          });
          opCell.appendChild(delBtn);
        } else {
          opCell.textContent = "—";
        }
        row.appendChild(opCell);
        body.appendChild(row);
      });
      table.appendChild(body);
      /* 手机上 7 列表格超出卡片宽：包进 .table-wrap 横向滚动，不再把页面撑宽。 */
      var wrap = document.createElement("div");
      wrap.className = "table-wrap";
      wrap.appendChild(table);
      box.appendChild(wrap);
    } catch (err) {
      box.textContent = t("accounts.load_failed", { error: err.message || err });
    }
  }

  /* 给已配置的账号补传/替换私钥：文件写到该账号配置里的 key_file 路径。 */
  async function uploadProfileKey(profile, keyReady) {
    var input = document.getElementById("key-" + profile);
    if (!input || !input.files || input.files.length === 0) {
      MBot.toast(t("accounts.select_pem_first"));
      return;
    }
    if (keyReady && !window.confirm(t("accounts.confirm_replace_key"))) {
      return;
    }
    var formData = new FormData();
    formData.append("key_file", input.files[0]);
    try {
      var res = await _apiFetch("/api/profiles/" + encodeURIComponent(profile) + "/key",
        { method: "POST", body: formData, credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.upload_key_failed")));
      MBot.toast(t("accounts.key_saved", { file: data.key_file }));
      loadAccounts();
    } catch (err) {
      MBot.toast(t("accounts.upload_failed", { error: err.message || err }));
    }
  }

  /* 删除已配置的账号：删配置段 + compartment 变量；私钥无共用时一并删除。 */
  async function deleteProfile(profile) {
    if (!window.confirm(t("accounts.confirm_delete_profile", { profile: profile }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/profiles/" + encodeURIComponent(profile),
        { method: "DELETE", credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.delete_failed")));
      MBot.toast(data.key_removed
        ? t("accounts.deleted_profile_key", { profile: profile })
        : t("accounts.deleted_profile", { profile: profile }));
      loadAccounts();
    } catch (err) {
      MBot.toast(t("accounts.delete_failed_with_error", { error: err.message || err }));
    }
  }

  /* ---------- 解析配置 ---------- */

  function resetParse() {
    pendingId = "";
    pendingProfiles = [];
    document.getElementById("parse-result").hidden = true;
    document.getElementById("parse-rows").innerHTML = "";
    document.getElementById("parse-notes").innerHTML = "";
  }

  function renderParse(data) {
    pendingId = data.pending_id;
    pendingProfiles = data.profiles || [];
    var notes = document.getElementById("parse-notes");
    notes.innerHTML = "";
    if (data.skipped && data.skipped.length > 0) {
      notes.appendChild(el("div", t("accounts.parse_skipped", { names: data.skipped.join("、") }), null));
    }
    if (data.renamed && data.renamed.length > 0) {
      data.renamed.forEach(function (r) {
        notes.appendChild(el("div", t("accounts.parse_renamed", { from: r.from, to: r.to }), null));
      });
    }
    if (data.cloudflare && data.cloudflare.present) {
      var cfText = t("accounts.parse_cf_present")
        + (data.cloudflare.has_token ? t("accounts.parse_cf_token") : "")
        + (data.cloudflare.email_masked ? t("accounts.parse_cf_email", { email: data.cloudflare.email_masked }) : "")
        + t("accounts.period");
      notes.appendChild(el("div", cfText, null));
    }
    if (pendingProfiles.length === 0) {
      notes.appendChild(el("div", t("accounts.parse_no_new"), null));
    }
    var rows = document.getElementById("parse-rows");
    rows.innerHTML = "";
    pendingProfiles.forEach(function (p) {
      var row = document.createElement("tr");
      row.appendChild(el("td", p.profile, null));
      row.appendChild(el("td", p.regionLabel || p.region, null));
      var keyCell = el("td", p.key_file, null);
      keyCell.style.fontFamily = "monospace";
      keyCell.style.wordBreak = "break-all";
      row.appendChild(keyCell);
      row.appendChild(el("td", p.key_ready ? t("accounts.key_ready") : t("accounts.parse_key_needed"), null));
      var upCell = document.createElement("td");
      if (!p.key_ready) {
        var input = document.createElement("input");
        input.type = "file";
        input.id = "pem-" + p.profile;
        input.accept = ".pem";
        upCell.appendChild(input);
      } else {
        upCell.textContent = "—";
      }
      row.appendChild(upCell);
      rows.appendChild(row);
    });
    document.getElementById("parse-result").hidden = false;
    document.getElementById("commit-result").hidden = true;
  }

  async function onParse() {
    var text = document.getElementById("cfg-text").value;
    var fileInput = document.getElementById("cfg-file");
    var file = fileInput.files && fileInput.files[0];
    if (!text.trim() && !file) {
      MBot.toast(t("accounts.parse_input_needed"), "error");
      return;
    }
    var formData = new FormData();
    formData.append("config_text", text);
    if (file) formData.append("config_file", file);
    try {
      var res = await _apiFetch("/api/profiles/parse", {
        method: "POST",
        credentials: "same-origin",
        body: formData,
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.parse_failed")));
      renderParse(data);
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  /* ---------- 确认添加 ---------- */

  function renderCommit(data) {
    var box = document.getElementById("commit-result");
    box.innerHTML = "";
    box.hidden = false;
    if (data.added && data.added.length > 0) {
      box.appendChild(el("div", t("accounts.commit_added", { names: data.added.join("、") }), null));
    }
    (data.keys || []).forEach(function (k) {
      var line = k.key_ready
        ? t("accounts.commit_key_ready", { profile: k.profile, file: k.key_file })
        : t("accounts.commit_key_missing", { profile: k.profile, file: k.key_file });
      box.appendChild(el("div", line, null));
    });
    if (data.pem_failed && data.pem_failed.length > 0) {
      box.appendChild(el("div", t("accounts.commit_pem_failed", { names: data.pem_failed.join("、") }), null));
    }
    if (data.cloudflare === "saved") {
      box.appendChild(el("div", t("accounts.commit_cf_saved"), null));
    } else if (data.cloudflare === "exists") {
      box.appendChild(el("div", t("accounts.commit_cf_exists"), null));
    }
    if (data.restart_needed) {
      box.appendChild(el("div", t("accounts.commit_restart_needed"), null));
    }
    MBot.toast(t("accounts.commit_success"), "success");
  }

  async function onCommit() {
    if (!pendingId) {
      MBot.toast(t("accounts.parse_first"), "error");
      return;
    }
    var formData = new FormData();
    formData.append("pending_id", pendingId);
    pendingProfiles.forEach(function (p) {
      var input = document.getElementById("pem-" + p.profile);
      if (input && input.files && input.files[0]) {
        formData.append("pem_" + p.profile, input.files[0]);
      }
    });
    try {
      var res = await _apiFetch("/api/profiles/commit", {
        method: "POST",
        credentials: "same-origin",
        body: formData,
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.commit_failed")));
      resetParse();
      renderCommit(data);
      loadAccounts();
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  /* ---------- IAM 用户管理 ---------- */

  var iamProfile = "";
  /* 当前账号的能力快照（GET /api/iam/capability）：role /
   * is_admin_profile / can_manage_users / can_manage_admins /
   * capability_known。前端隐藏/禁用只是体验层——后端每个写入口
   * 仍会重新识别并拒绝（见 web/routes/iam.py）。 */
  var iamCapability = null;

  function iamCanManageUsers() {
    return !!(iamCapability && iamCapability.can_manage_users);
  }

  function iamCanManageAdmins() {
    return !!(iamCapability && iamCapability.can_manage_admins);
  }

  /* 按能力快照隐藏/禁用管理员入口：低权账号下创建高级管理员按钮
   * 直接隐藏；无管用户权限时新增用户 / 创建 Bot 用户 / 卡片上的
   * 管理操作全部禁用（卡片按钮在 loadIamUsers 渲染时按同一快照
   * 设置 disabled）。识别失败（capability_known=false）时按低权
   * 处理（fail closed），只提示、不放行。 */
  function applyIamCapability() {
    var cap = iamCapability || {};
    var adminBtn = document.getElementById("btn-iam-admin");
    var addBtn = document.getElementById("btn-iam-add");
    var botBtn = document.getElementById("btn-iam-bot");
    var note = document.getElementById("iam-capability-note");
    var canManage = iamCanManageUsers();
    var canAdmin = iamCanManageAdmins();
    if (adminBtn) adminBtn.style.display = canAdmin ? "" : "none";
    [addBtn, botBtn].forEach(function (btn) {
      if (!btn) return;
      btn.disabled = !canManage;
      btn.title = canManage ? "" : t("accounts.iam_low_priv_manage_disabled");
    });
    if (!note) return;
    if (!cap.capability_known) {
      note.textContent = t("accounts.iam_capability_unknown");
      note.hidden = false;
    } else if (!canManage) {
      note.textContent = t("accounts.iam_low_priv_manage_disabled");
      note.hidden = false;
    } else if (!canAdmin) {
      note.textContent = t("accounts.iam_low_priv_admin_hidden");
      note.hidden = false;
    } else {
      note.textContent = "";
      note.hidden = true;
    }
  }

  async function loadIamCapability() {
    try {
      var res = await _apiFetch("/api/iam/capability?profile=" + encodeURIComponent(iamProfile),
        { credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, ""));
      iamCapability = data;
    } catch (_err) {
      /* 识别失败按低权处理（fail closed）：管理员入口隐藏。 */
      iamCapability = { can_manage_users: false, can_manage_admins: false,
        capability_known: false, role: "" };
    }
    applyIamCapability();
  }

  async function refreshIamCapabilityAndUsers() {
    await loadIamCapability();
    loadIamUsers();
  }

  function iamOnceHtml() {
    var box = document.getElementById("iam-once");
    box.innerHTML = "";
    box.hidden = false;
    return box;
  }

  function downloadText(filename, text) {
    var blob = new Blob([text], { type: "text/plain" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function showOnceSecrets(items) {
    // 一个操作可能同时返回私钥 PEM 与 OCI config。必须一次性渲染，
    // 不能连续调用 showOnceSecret()，否则第二次会清空并覆盖第一个文件。
    var box = iamOnceHtml();
    var intro = el("div", t("accounts.secret_once_hint"), null);
    intro.className = "iam-secret-intro";
    box.appendChild(intro);
    (items || []).forEach(function (item) {
      if (!item || !item.value) return;
      var section = document.createElement("section");
      section.className = "iam-secret-item";
      var heading = el("div", item.title || item.filename, null);
      heading.className = "iam-secret-title";
      section.appendChild(heading);
      var ta = document.createElement("textarea");
      ta.rows = item.filename && item.filename.toLowerCase().endsWith(".pem") ? 8 : 6;
      ta.readOnly = true;
      ta.value = item.value;
      ta.setAttribute("aria-label", item.title || item.filename);
      ta.className = "iam-secret-value";
      section.appendChild(ta);
      var row = document.createElement("div");
      row.className = "iam-secret-actions";
      var dl = el("button", t("accounts.download_file", { filename: item.filename }), "btn btn-primary");
      dl.type = "button";
      dl.addEventListener("click", function () {
        downloadText(item.filename, item.value);
      });
      row.appendChild(dl);
      var cp = el("button", t("accounts.copy"), "btn");
      cp.type = "button";
      cp.addEventListener("click", function () {
        ta.focus();
        ta.select();
        var copied = false;
        try { copied = document.execCommand("copy"); } catch (_err) {}
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(item.value).then(function () {
            MBot.toast(t("accounts.copied"));
          }).catch(function () {
            MBot.toast(copied ? t("accounts.copied") : t("accounts.copy_failed"), copied ? "success" : "error");
          });
        } else {
          MBot.toast(copied ? t("accounts.copied") : t("accounts.copy_failed"), copied ? "success" : "error");
        }
      });
      row.appendChild(cp);
      section.appendChild(row);
      box.appendChild(section);
    });
    var hide = el("button", t("accounts.hide_all"), "btn");
    hide.type = "button";
    hide.className = "btn iam-secret-hide";
    hide.addEventListener("click", function () {
      box.innerHTML = "";
      box.hidden = true;
    });
    box.appendChild(hide);
  }

  function showOnceSecret(title, value, filename) {
    showOnceSecrets([{ title: title, value: value, filename: filename }]);
  }

  async function loadIamProfiles() {
    var sel = document.getElementById("iam-profile");
    try {
      var res = await _apiFetch("/api/profiles", { credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.load_accounts_failed")));
      sel.innerHTML = "";
      (data.profiles || []).forEach(function (p) {
        var opt = document.createElement("option");
        opt.value = p.name;
        opt.textContent = p.displayName || p.name;
        if (p.name === data.default) opt.selected = true;
        sel.appendChild(opt);
      });
      iamProfile = sel.value || data.default || "";
      refreshIamCapabilityAndUsers();
    } catch (err) {
      document.getElementById("iam-users").textContent = t("accounts.load_failed", { error: err.message || err });
    }
  }

  async function loadIamUsers() {
    var box = document.getElementById("iam-users");
    box.textContent = t("accounts.loading");
    try {
      var res = await _apiFetch("/api/iam/users?profile=" + encodeURIComponent(iamProfile),
        { credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.load_users_failed")));
      box.innerHTML = "";
      var users = data.users || [];
      if (users.length === 0) {
        box.textContent = t("accounts.no_iam_users");
        return;
      }
      // Mobile-first IAM user cards: header (name + state badge),
      // email, then a 3-button grid. Subtle tinted buttons keep the
      // card readable on narrow screens without wrapping.
      var list = el("div", null, "iam-user-list");
      users.forEach(function (u) {
        var card = el("article", null, "iam-user-card");
        var header = el("div", null, "iam-user-header");
        header.appendChild(el("div", u.name || t("accounts.unknown_user"), "iam-user-name"));
        var state = (u["lifecycle-state"] || u.lifecycle_state || "UNKNOWN").toUpperCase();
        header.appendChild(el("span", state, "iam-user-badge" + (state === "ACTIVE" ? " is-active" : "")));
        card.appendChild(header);
        card.appendChild(el("div", u.email || t("accounts.no_email"), "iam-user-email"));
        var actions = el("div", null, "iam-user-actions");
        var keyBtn = el("button", t("accounts.keys_manage"), "btn-subtle");
        keyBtn.type = "button";
        keyBtn.disabled = !iamCanManageUsers();
        keyBtn.addEventListener("click", function () { showUserKeys(u.id, u.name); });
        actions.appendChild(keyBtn);
        var pwdBtn = el("button", t("accounts.reset_password"), "btn-subtle btn-subtle-primary");
        pwdBtn.type = "button";
        pwdBtn.disabled = !iamCanManageUsers();
        pwdBtn.addEventListener("click", function () { resetIamPassword(u.id, u.name); });
        actions.appendChild(pwdBtn);
        var delBtn = el("button", t("accounts.delete"), "btn-subtle btn-subtle-danger");
        delBtn.type = "button";
        delBtn.disabled = !iamCanManageUsers();
        delBtn.addEventListener("click", function () { deleteIamUser(u.id, u.name); });
        actions.appendChild(delBtn);
        card.appendChild(actions);
        list.appendChild(card);
      });
      box.appendChild(list);
    } catch (err) {
      box.textContent = t("accounts.load_failed", { error: err.message || err });
    }
  }

  async function addIamUser() {
    var name = document.getElementById("iam-new-name").value.trim();
    var email = document.getElementById("iam-new-email").value.trim();
    var desc = document.getElementById("iam-new-desc").value.trim();
    if (!name || !email) {
      MBot.toast(t("accounts.fill_name_email"));
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: iamProfile, name: name, email: email, description: desc }),
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.add_user_failed")));
      if (data.group_error) {
        MBot.toast(t("accounts.add_user_group_failed", { name: name, error: data.group_error }), "error");
      } else {
        MBot.toast(t("accounts.add_user_success", { name: name }));
      }
      document.getElementById("iam-new-name").value = "";
      document.getElementById("iam-new-email").value = "";
      document.getElementById("iam-new-desc").value = "";
      loadIamUsers();
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  /* 新建高级管理员（独立入口 POST /api/iam/users/admin）：建完直接
   * 加进 Administrators 组（租户最高管理权限）。普通入口
   * POST /api/iam/users 只建不加组的普通用户，绝不再建管理员。
   * 三重门都在后端：统一授权 create_admin（仅超级管理员）+
   * 显式确认 confirm=true + 管理员 profile 能力识别；低权账号
   * 点这个按钮时后端直接拒绝，前端按能力快照平时就把按钮隐藏。 */
  async function createAdminUser() {
    var name = document.getElementById("iam-new-name").value.trim();
    var email = document.getElementById("iam-new-email").value.trim();
    var desc = document.getElementById("iam-new-desc").value.trim();
    if (!name || !email) {
      MBot.toast(t("accounts.fill_name_email"));
      return;
    }
    if (!window.confirm(t("accounts.iam_admin_confirm", { name: name, profile: iamProfile }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users/admin", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: iamProfile, name: name, email: email, description: desc, confirm: true }),
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.add_user_failed")));
      if (data.group_error) {
        MBot.toast(t("accounts.add_user_group_failed", { name: name, error: data.group_error }), "error");
      } else {
        MBot.toast(t("accounts.iam_admin_created", { name: name }));
      }
      document.getElementById("iam-new-name").value = "";
      document.getElementById("iam-new-email").value = "";
      document.getElementById("iam-new-desc").value = "";
      loadIamUsers();
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  async function createBotUser() {
    if (!window.confirm(t("accounts.bot_user_confirm", { profile: iamProfile }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users/bot", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: iamProfile }),
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.create_bot_failed")));
      MBot.toast(t("accounts.bot_user_created"));
      loadIamUsers();
      showOnceSecrets([
        data.private_key_pem ? {
          title: t("accounts.bot_key_title"),
          value: data.private_key_pem,
          filename: "oci_api_key.pem"
        } : null,
        data.oci_config ? {
          title: t("accounts.oci_config_title"),
          value: data.oci_config,
          filename: "oci_config.txt"
        } : null
      ]);
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  async function showUserKeys(userId, userName) {
    var box = iamOnceHtml();
    box.appendChild(el("div", t("accounts.user_keys_title", { name: userName }), null));
    try {
      var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "/keys?profile=" + encodeURIComponent(iamProfile),
        { credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.load_keys_failed")));
      var keys = data.keys || [];
      if (keys.length === 0) {
        box.appendChild(el("div", t("accounts.no_keys"), null));
      } else {
        keys.forEach(function (k) {
          var line = document.createElement("div");
          line.style.marginTop = "8px";
          line.style.fontFamily = "monospace";
          line.style.wordBreak = "break-all";
          line.textContent = (k.fingerprint || "?") + "（" + (k["lifecycle-state"] || k.lifecycle_state || "") + "）";
          var del = el("button", t("accounts.delete"), "btn");
          del.type = "button";
          del.style.marginLeft = "8px";
          del.addEventListener("click", function () { deleteUserKey(userId, userName, k.fingerprint); });
          line.appendChild(del);
          box.appendChild(line);
        });
      }
      var addBtn = el("button", t("accounts.add_key"), "btn btn-primary");
      addBtn.type = "button";
      addBtn.style.marginTop = "12px";
      addBtn.addEventListener("click", function () { addUserKey(userId, userName); });
      box.appendChild(addBtn);
      var uploadBtn = el("button", t("accounts.upload_key_btn"), "btn");
      uploadBtn.type = "button";
      uploadBtn.style.marginTop = "12px";
      uploadBtn.style.marginLeft = "8px";
      uploadBtn.addEventListener("click", function () { uploadUserKey(userId, userName); });
      box.appendChild(uploadBtn);
    } catch (err) {
      box.appendChild(el("div", t("accounts.load_failed", { error: err.message || err }), null));
    }
  }

  /* 粘贴公钥 / 选择公钥文件添加 API Key（不生成新密钥对）。 */
  function uploadUserKey(userId, userName) {
    var box = iamOnceHtml();
    box.appendChild(el("div", t("accounts.upload_key_intro", { name: userName }), null));
    var ta = document.createElement("textarea");
    ta.rows = 6;
    ta.style.width = "100%";
    ta.style.marginTop = "8px";
    ta.style.fontFamily = "monospace";
    ta.placeholder = "-----BEGIN PUBLIC KEY-----\n……\n-----END PUBLIC KEY-----";
    box.appendChild(ta);
    var fileRow = document.createElement("div");
    fileRow.style.marginTop = "8px";
    var fileLabel = el("span", t("accounts.or_select_key_file"), null);
    fileRow.appendChild(fileLabel);
    var fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".pem,.pub,.txt";
    fileInput.style.marginLeft = "8px";
    fileInput.addEventListener("change", function () {
      var f = fileInput.files && fileInput.files[0];
      if (!f) return;
      var reader = new FileReader();
      reader.onload = function () { ta.value = reader.result || ""; };
      reader.readAsText(f);
    });
    fileRow.appendChild(fileInput);
    box.appendChild(fileRow);
    var okBtn = el("button", t("accounts.upload_pubkey"), "btn btn-primary");
    okBtn.type = "button";
    okBtn.style.marginTop = "12px";
    okBtn.addEventListener("click", async function () {
      var pem = ta.value.trim();
      if (!pem) {
        MBot.toast(t("accounts.pubkey_needed"));
        return;
      }
      try {
        var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "/keys/upload", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ profile: iamProfile, public_key: pem }),
        });
        var data = await res.json();
        if (!data.ok) throw new Error(apiError(data, t("accounts.add_key_failed")));
        MBot.toast(t("accounts.key_added", { fp: (data.key && data.key.fingerprint) || "?" }));
        showUserKeys(userId, userName);
      } catch (err) {
        MBot.toast(err.message || err, "error");
      }
    });
    box.appendChild(okBtn);
  }

  async function addUserKey(userId, userName) {
    try {
      var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "/keys", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: iamProfile }),
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.add_key_failed")));
      MBot.toast(t("accounts.key_created"));
      showOnceSecrets([
        data.private_key_pem ? {
          title: t("accounts.new_key_title", { name: userName }),
          value: data.private_key_pem,
          filename: "oci_api_key.pem"
        } : null,
        data.oci_config ? {
          title: t("accounts.oci_config_title"),
          value: data.oci_config,
          filename: "oci_config.txt"
        } : null
      ]);
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  async function deleteUserKey(userId, userName, fingerprint) {
    if (!window.confirm(t("accounts.confirm_delete_key", { name: userName, fp: fingerprint }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "/keys/" + encodeURIComponent(fingerprint) + "?profile=" + encodeURIComponent(iamProfile),
        { method: "DELETE", credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.delete_key_failed")));
      MBot.toast(t("accounts.key_deleted"));
      showUserKeys(userId, userName);
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  async function resetIamPassword(userId, userName) {
    if (!window.confirm(t("accounts.confirm_reset_password", { name: userName }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "/reset-password", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile: iamProfile }),
      });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.reset_password_failed")));
      if (data.password) {
        showOnceSecret(t("accounts.temp_password_title", { name: userName }), data.password, "temp_password.txt");
      } else {
        MBot.toast(t("accounts.password_reset_no_return"));
      }
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  async function deleteIamUser(userId, userName) {
    if (!window.confirm(t("accounts.confirm_delete_user", { name: userName }))) {
      return;
    }
    try {
      var res = await _apiFetch("/api/iam/users/" + encodeURIComponent(userId) + "?profile=" + encodeURIComponent(iamProfile),
        { method: "DELETE", credentials: "same-origin" });
      var data = await res.json();
      if (!data.ok) throw new Error(apiError(data, t("accounts.delete_user_failed")));
      MBot.toast(t("accounts.user_deleted", { name: userName }));
      loadIamUsers();
    } catch (err) {
      MBot.toast(err.message || err, "error");
    }
  }

  /* ---------- 初始化 ---------- */

  document.getElementById("btn-refresh-accounts").addEventListener("click", refreshAccounts);
  document.getElementById("iam-profile").addEventListener("change", function (e) {
    iamProfile = e.target.value;
    refreshIamCapabilityAndUsers();
  });
  document.getElementById("btn-refresh-iam").addEventListener("click", loadIamUsers);
  document.getElementById("btn-iam-add").addEventListener("click", addIamUser);
  document.getElementById("btn-iam-admin").addEventListener("click", createAdminUser);
  document.getElementById("btn-iam-bot").addEventListener("click", createBotUser);
  loadAccounts();
  loadIamProfiles();
  document.getElementById("btn-parse").addEventListener("click", onParse);
  document.getElementById("btn-commit").addEventListener("click", onCommit);
  document.getElementById("btn-cancel-parse").addEventListener("click", resetParse);
  /* 语言切换后重渲染动态文案（账号表与 IAM 用户卡片走 i18n 字典）。
   * 本文件无 DOMContentLoaded（脚本在 body 末尾加载），直接监听。 */
  window.addEventListener("mbot-lang-change", function () {
    loadAccounts();
    if (iamProfile) refreshIamCapabilityAndUsers();
  });
})();
