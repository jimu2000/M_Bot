/* 收信邮箱页（Cloudflare Worker 临时邮箱）。
 * 数据：GET/POST /api/mailbox/config（密码永不返回，留空保持）、
 * POST /api/mailbox/test、POST/GET/DELETE /api/mailbox/addresses、
 * GET/DELETE /api/mailbox/mails。
 * 邮件字段（主题/发件人/正文预览等）全部经 escapeHtml 纯文本渲染，
 * 防邮件内容 XSS；验证码高亮 + 一键复制。地址/验证码旁附
 * 二维码图（GET /api/mailbox/qr?text=...，扫码复制）。
 */
(function () {
  "use strict";

  var I18n = window.MBotI18n;

  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var configData = null;
  var addressesData = [];
  var mailsData = [];
  var generatedAddress = "";
  var domainsData = [];
  var selectedDomain = "";
  var selectedAddress = "";
  var mailOffset = 0;
  var MAIL_PAGE = 50;
  var addressOffset = 0;
  var ADDRESS_PAGE = 50;
  try {
    selectedDomain = (sessionStorage.getItem("mailbox-domain") || "")
      .toLowerCase();
    selectedAddress = sessionStorage.getItem("mailbox-address") || "";
  } catch (err) { /* sessionStorage 不可用时不保留选择 */ }

  function persistSelection() {
    try {
      sessionStorage.setItem("mailbox-domain",
                             selectedDomain.toLowerCase());
      sessionStorage.setItem("mailbox-address", selectedAddress);
    } catch (err) { /* 忽略 */ }
  }

  function el(id) { return document.getElementById(id); }

  function showError(message) {
    el("mailbox-loading").hidden = true;
    el("mailbox-body").hidden = true;
    el("mailbox-error-text").textContent = message;
    el("mailbox-error").hidden = false;
  }

  function addressText(item) {
    if (typeof item === "string") return item;
    return (item && (item.address || item.email || item.name)) || "";
  }

  function addressId(item) {
    if (typeof item === "string") return item;
    if (!item) return "";
    if (item.id != null) return item.id;
    if (item.address_id != null) return item.address_id;
    return addressText(item);
  }

  function renderConfig() {
    if (!configData) return;
    el("mailbox-loading").hidden = true;
    el("mailbox-error").hidden = true;
    el("mailbox-body").hidden = false;
    el("mailbox-worker-url").value = configData.worker_url || "";
    el("mailbox-admin-password").value = "";
    el("mailbox-admin-password").placeholder = configData.password_set
      ? t("mailbox.admin_password_ph_set")
      : t("mailbox.admin_password_ph_unset");
    el("mailbox-domains").value = (configData.domains || []).join(", ");
    // 上下关联：已绑定域名（CF/收信）下拉提示，不手填域名。
    MBot.api("/api/email/bound-domains").then(function (b) {
      var dl = el("mailbox-bound-domains");
      if (!dl) return;
      dl.innerHTML = "";
      (b.domains || []).forEach(function (d) {
        var o = document.createElement("option");
        o.value = d.name || d; o.label = (d.sources || []).join("/");
        dl.appendChild(o);
      });
    }).catch(function () {});
    // 上下关联：已绑定域名（CF/收信）下拉提示，不手填域名。
    MBot.api("/api/email/bound-domains").then(function (b) {
      var dl = el("mailbox-bound-domains");
      if (!dl) return;
      dl.innerHTML = "";
      (b.domains || []).forEach(function (d) {
        var o = document.createElement("option");
        o.value = d.name || d; o.label = (d.sources || []).join("/");
        dl.appendChild(o);
      });
    }).catch(function () {});
    el("mailbox-notify").checked = !!configData.notify_enabled;
    el("mailbox-config-status").textContent = configData.configured
      ? t("mailbox.configured_hint")
      : t("mailbox.not_configured_hint");
    var guide = el("mailbox-setup-guide");
    if (guide) guide.hidden = !!configData.configured;
    el("btn-gen-mailbox-address").disabled = !configData.configured;
    var select = el("mailbox-gen-domain");
    var current = select.value;
    select.innerHTML = "";
    (configData.domains || []).forEach(function (domain) {
      var opt = document.createElement("option");
      opt.value = domain;
      opt.textContent = domain;
      select.appendChild(opt);
    });
    if (current && (configData.domains || []).indexOf(current) >= 0) {
      select.value = current;
    }
    renderGenerated();
  }

  function qrUrl(text) {
    return "/api/mailbox/qr?text=" + encodeURIComponent(text);
  }

  function renderGenerated() {
    var box = el("mailbox-generated");
    if (!generatedAddress) { box.hidden = true; return; }
    el("mailbox-generated-address").textContent = generatedAddress;
    var qr = el("mailbox-generated-qr");
    qr.src = qrUrl(generatedAddress);
    qr.alt = t("mailbox.qr_address_alt");
    box.hidden = false;
  }

  function renderAddresses() {
    var dl = el("mailbox-known-addresses");
    if (dl) {
      dl.innerHTML = "";
      addressesData.forEach(function (item) {
        var o = document.createElement("option");
        o.value = addressText(item);
        dl.appendChild(o);
      });
    }
    var box = el("mailbox-addresses");
    if (configData && !configData.configured) {
      box.innerHTML = '<p style="color: var(--text-muted);">'
        + MBot.escapeHtml(t("mailbox.not_configured_hint")) + "</p>";
      return;
    }
    if (!addressesData.length) {
      box.innerHTML = '<p style="color: var(--text-muted);">'
        + MBot.escapeHtml(t("mailbox.addresses_empty")) + "</p>";
      return;
    }
    var visible = addressesData
      .map(function (item, idx) { return { item: item, idx: idx }; })
      .filter(function (entry) {
        return !selectedDomain
          || addressText(entry.item).toLowerCase()
               .endsWith("@" + selectedDomain.toLowerCase());
      });
    if (!visible.length) {
      box.innerHTML = '<p style="color: var(--text-muted);">'
        + MBot.escapeHtml(t("mailbox.addresses_empty")) + "</p>";
      return;
    }
    box.innerHTML = visible.map(function (entry) {
      var item = entry.item, idx = entry.idx;
      var created = (item && item.created_at) || "";
      var mailCount = (item && item.mail_count != null)
        ? t("mailbox.mail_count", { count: item.mail_count }) : "";
      return '<div style="display: flex; gap: 8px; flex-wrap: wrap;'
        + ' align-items: center; padding: 6px 0;'
        + ' border-bottom: 1px solid var(--border);">'
        + '<code style="word-break: break-all;">'
        + MBot.escapeHtml(addressText(item)) + "</code>"
        + (mailCount ? '<span style="color: var(--text-muted);">'
            + MBot.escapeHtml(mailCount) + "</span>" : "")
        + (created ? '<span style="color: var(--text-muted);">'
            + MBot.escapeHtml(created) + "</span>" : "")
        + '<span class="spacer"></span>'
        + '<button type="button" class="btn btn-sm" data-act="view-address"'
        + ' data-idx="' + idx + '">'
        + MBot.escapeHtml(t("mailbox.view_mails")) + "</button>"
        + '<button type="button" class="btn btn-sm" data-act="copy-address"'
        + ' data-idx="' + idx + '">'
        + MBot.escapeHtml(t("mailbox.copy")) + "</button>"
        + '<button type="button" class="btn btn-sm" data-act="delete-address"'
        + ' data-idx="' + idx + '">'
        + MBot.escapeHtml(t("mailbox.delete")) + "</button>"
        + "</div>";
    }).join("");
  }

  function renderMails() {
    var box = el("mailbox-mails");
    if (configData && !configData.configured) {
      box.innerHTML = '<p style="color: var(--text-muted);">'
        + MBot.escapeHtml(t("mailbox.not_configured_hint")) + "</p>";
      return;
    }
    if (!mailsData.length) {
      box.innerHTML = '<p style="color: var(--text-muted);">'
        + MBot.escapeHtml(t("mailbox.mails_empty")) + "</p>";
      return;
    }
    box.innerHTML = mailsData.map(function (mail, idx) {
      var html = '<div style="padding: 12px; margin-bottom: 10px;'
        + ' border: 1px solid var(--border); border-radius: 10px;">';
      if (mail.code) {
        html += '<div style="display: flex; gap: 8px; flex-wrap: wrap;'
          + ' align-items: center; margin-bottom: 6px;">'
          + '<span style="color: var(--text-muted);">'
          + MBot.escapeHtml(t("mailbox.code_label")) + "</span>"
          + '<strong style="font-size: 1.4em; letter-spacing: 2px;'
          + ' color: var(--accent);">' + MBot.escapeHtml(mail.code)
          + "</strong>"
          + '<button type="button" class="btn btn-sm" data-act="copy-code"'
          + ' data-idx="' + idx + '">'
          + MBot.escapeHtml(t("mailbox.copy_code")) + "</button>"
          + '<img width="96" height="96" src="'
          + MBot.escapeHtml(qrUrl(mail.code)) + '" alt="'
          + MBot.escapeHtml(t("mailbox.qr_code_alt")) + '" title="'
          + MBot.escapeHtml(t("mailbox.qr_alt")) + '"'
          + ' style="background: #fff; border: 1px solid var(--border);'
          + ' border-radius: 8px;"></div>';
      }
      html += '<div><button type="button" class="btn btn-sm"'
        + ' data-act="view-mail" data-idx="' + idx + '"><strong>'
        + MBot.escapeHtml(mail.subject || t("mailbox.no_subject"))
        + "</strong></button></div>"
        + '<div style="color: var(--text-muted); font-size: 0.9em;">'
        + MBot.escapeHtml(t("mailbox.from_label")) + " "
        + MBot.escapeHtml(mail.source || "")
        + " · " + MBot.escapeHtml(t("mailbox.to_label")) + " "
        + MBot.escapeHtml(mail.address || "")
        + (mail.created_at ? " · " + MBot.escapeHtml(mail.created_at) : "")
        + "</div>";
      if (mail.body_preview) {
        // 正文纯文本渲染（escapeHtml 后进 <pre>），绝不注入 HTML。
        html += '<pre style="white-space: pre-wrap; word-break: break-word;'
          + ' color: var(--text-muted); margin: 6px 0;">'
          + MBot.escapeHtml(mail.body_preview) + "</pre>";
      }
      html += '<div id="mailbox-mail-detail-' + idx + '" hidden></div>'
        + '<button type="button" class="btn btn-sm" data-act="delete-mail"'
        + ' data-idx="' + idx + '">'
        + MBot.escapeHtml(t("mailbox.delete")) + "</button></div>";
      return html;
    }).join("");
  }

  function renderLists() {
    renderAddresses();
    renderMails();
  }

  function mailQuery(offset, full) {
    var q = "/api/mailbox/mails?limit=" + MAIL_PAGE + "&offset=" + offset;
    if (selectedAddress) {
      q += "&address=" + encodeURIComponent(selectedAddress);
    } else if (selectedDomain) {
      q += "&domain=" + encodeURIComponent(selectedDomain.toLowerCase());
    }
    if (full) q += "&full=true";
    return q;
  }

  function renderDomainFilter() {
    var select = el("mailbox-history-domain");
    if (!select) return;
    select.innerHTML = '<option value="">'
      + MBot.escapeHtml(t("mailbox.all_domains")) + "</option>"
      + domainsData.map(function (domain) {
          return '<option value="'
            + MBot.escapeHtml(String(domain).toLowerCase()) + '">'
            + MBot.escapeHtml(domain) + "</option>";
        }).join("");
    select.value = selectedDomain.toLowerCase();
    el("mailbox-selected-address").textContent = selectedAddress
      ? t("mailbox.selected_address", { address: selectedAddress }) : "";
  }

  async function loadMails(reset) {
    if (reset) mailOffset = 0;
    var mails = await MBot.api(mailQuery(mailOffset, false));
    var rows = mails.results || [];
    mailsData = reset ? rows : mailsData.concat(rows);
    mailOffset += rows.length;
    el("btn-load-more-mails").hidden = !mails.has_more;
    renderMails();
  }

  async function loadAddresses(reset) {
    if (reset) addressOffset = 0;
    var q = "/api/mailbox/addresses?limit=" + ADDRESS_PAGE
      + "&offset=" + addressOffset;
    if (selectedDomain) {
      q += "&domain=" + encodeURIComponent(selectedDomain.toLowerCase());
    }
    var addr = await MBot.api(q);
    var rows = addr.results || [];
    addressesData = reset ? rows : addressesData.concat(rows);
    addressOffset += rows.length;
    el("btn-load-more-addresses").hidden = !addr.has_more;
    renderAddresses();
  }

  async function loadLists() {
    try {
      var domains = await MBot.api("/api/mailbox/domains");
      domainsData = (domains.results || []).map(function (domain) {
        return String(domain).toLowerCase();
      });
    } catch (err) {
      domainsData = ((configData && configData.domains) || [])
        .map(function (domain) {
          return String(domain).toLowerCase();
        });
    }
    if (selectedDomain
        && domainsData.indexOf(selectedDomain.toLowerCase()) < 0) {
      selectedDomain = "";
    }
    renderDomainFilter();
    if (selectedAddress) {
      el("mailbox-history-address").value = selectedAddress;
    }
    await loadAddresses(true);
    await loadMails(true);
  }

  async function viewAddress(idx) {
    selectedAddress = addressText(addressesData[idx]);
    el("mailbox-history-address").value = selectedAddress;
    persistSelection();
    renderDomainFilter();
    await loadMails(true);
  }

  async function viewMail(idx) {
    var mail = mailsData[idx];
    var box = el("mailbox-mail-detail-" + idx);
    if (!mail || !box) return;
    if (!box.hidden) { box.hidden = true; return; }
    // 详情端点：服务端扫描定位同 id 全文（不受列表分页深度限）。
    var q = "/api/mailbox/mails/" + encodeURIComponent(mail.id)
      + (mail.address
         ? "?address=" + encodeURIComponent(mail.address) : "");
    var data = await MBot.api(q);
    var full = data.mail || mail;
    if (full.body_full) {
      box.innerHTML = '<pre style="white-space: pre-wrap;'
        + ' word-break: break-word;">'
        + MBot.escapeHtml(full.body_full) + "</pre>";
    } else if (full.html_sanitized) {
      // 服务端已消毒 + 空 sandbox：禁脚本/外链自动加载。
      box.innerHTML = '<iframe sandbox="" title="mail"'
        + ' style="width: 100%; min-height: 240px; border: 0;" srcdoc="'
        + MBot.escapeHtml(full.html_sanitized) + '"></iframe>';
    } else {
      box.innerHTML = '<pre style="white-space: pre-wrap;">'
        + MBot.escapeHtml(full.body_preview || "") + "</pre>";
    }
    box.hidden = false;
  }

  async function load() {
    try {
      configData = await MBot.api("/api/mailbox/config");
      renderConfig();
      await loadLists();
    } catch (err) {
      showError(t("mailbox.load_failed", { error: err.message }));
    }
  }

  async function saveConfig() {
    var body = {
      worker_url: el("mailbox-worker-url").value.trim(),
      admin_password: el("mailbox-admin-password").value,
      domains: el("mailbox-domains").value.trim(),
      notify_enabled: el("mailbox-notify").checked,
    };
    try {
      configData = await MBot.api("/api/mailbox/config", {
        method: "POST", body: body,
      });
      MBot.toast(t("mailbox.saved"), "success");
      renderConfig();
      await loadLists();
    } catch (err) {
      MBot.toast(t("mailbox.save_failed", { error: err.message }), "error");
    }
  }

  async function testConnection() {
    try {
      var result = await MBot.api("/api/mailbox/test", {
        method: "POST", body: {},
      });
      var domains = (result.domains || []).join(", ");
      MBot.toast(domains
        ? t("mailbox.test_ok_domains", { domains: domains })
        : t("mailbox.test_ok"), "success");
    } catch (err) {
      MBot.toast(t("mailbox.test_failed", { error: err.message }), "error");
    }
  }

  async function generateAddress() {
    var body = {
      name: el("mailbox-gen-name").value.trim(),
      domain: el("mailbox-gen-domain").value || "",
    };
    try {
      var result = await MBot.api("/api/mailbox/addresses", {
        method: "POST", body: body,
      });
      generatedAddress = result.address || "";
      renderGenerated();
      MBot.toast(t("mailbox.generated"), "success");
      await loadLists();
    } catch (err) {
      MBot.toast(t("mailbox.generate_failed", { error: err.message }),
                 "error");
    }
  }

  async function deleteAddress(idx) {
    var item = addressesData[idx];
    if (!item) return;
    var ok = await MBot.confirmDialog(
      t("mailbox.delete_address_title"),
      "<p>" + MBot.escapeHtml(t("mailbox.delete_address_body",
        { address: addressText(item) })) + "</p>",
      t("mailbox.delete"), true);
    if (!ok) return;
    try {
      await MBot.api("/api/mailbox/addresses/"
        + encodeURIComponent(addressId(item)), { method: "DELETE" });
      MBot.toast(t("mailbox.deleted"), "success");
      await loadLists();
    } catch (err) {
      MBot.toast(t("mailbox.delete_failed", { error: err.message }),
                 "error");
    }
  }

  async function deleteMail(idx) {
    var mail = mailsData[idx];
    if (!mail) return;
    var ok = await MBot.confirmDialog(
      t("mailbox.delete_mail_title"),
      "<p>" + MBot.escapeHtml(t("mailbox.delete_mail_body",
        { subject: mail.subject || t("mailbox.no_subject") })) + "</p>",
      t("mailbox.delete"), true);
    if (!ok) return;
    try {
      await MBot.api("/api/mailbox/mails/"
        + encodeURIComponent(mail.id), { method: "DELETE" });
      MBot.toast(t("mailbox.deleted"), "success");
      await loadLists();
    } catch (err) {
      MBot.toast(t("mailbox.delete_failed", { error: err.message }),
                 "error");
    }
  }

  function onListClick(event) {
    var btn = event.target.closest("[data-act]");
    if (!btn) return;
    var idx = parseInt(btn.getAttribute("data-idx"), 10);
    var act = btn.getAttribute("data-act");
    if (act === "copy-address") {
      MBot.copyText(addressText(addressesData[idx]),
                    t("mailbox.address_label"));
    } else if (act === "view-address") {
      viewAddress(idx).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    } else if (act === "view-mail") {
      viewMail(idx).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    } else if (act === "delete-address") {
      deleteAddress(idx);
    } else if (act === "copy-code") {
      MBot.copyText(mailsData[idx].code, t("mailbox.code_label"));
    } else if (act === "delete-mail") {
      deleteMail(idx);
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    el("btn-refresh-mailbox").addEventListener("click", load);
    el("btn-save-mailbox-config").addEventListener("click", saveConfig);
    el("btn-test-mailbox").addEventListener("click", testConnection);
    el("btn-gen-mailbox-address").addEventListener("click", generateAddress);
    el("btn-copy-generated").addEventListener("click", function () {
      if (generatedAddress) {
        MBot.copyText(generatedAddress, t("mailbox.address_label"));
      }
    });
    el("btn-refresh-mails").addEventListener("click", function () {
      loadLists().catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }),
                   "error");
      });
    });
    el("mailbox-history-domain").addEventListener("change", function () {
      selectedDomain = this.value.toLowerCase();
      selectedAddress = "";
      el("mailbox-history-address").value = "";
      persistSelection();
      renderDomainFilter();
      loadAddresses(true).then(function () {
        return loadMails(true);
      }).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    });
    el("btn-load-more-addresses").addEventListener("click", function () {
      loadAddresses(false).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    });
    el("btn-history-address").addEventListener("click", function () {
      selectedAddress = el("mailbox-history-address").value.trim();
      persistSelection();
      renderDomainFilter();
      loadMails(true).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    });
    el("btn-history-clear").addEventListener("click", function () {
      selectedAddress = "";
      el("mailbox-history-address").value = "";
      persistSelection();
      renderDomainFilter();
      loadMails(true).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    });
    el("btn-load-more-mails").addEventListener("click", function () {
      loadMails(false).catch(function (err) {
        MBot.toast(t("mailbox.load_failed", { error: err.message }), "error");
      });
    });
    el("mailbox-addresses").addEventListener("click", onListClick);
    el("mailbox-mails").addEventListener("click", onListClick);
    // 语言切换后重渲染动态文案（配置输入框内容保留，只更新占位/状态）。
    window.addEventListener("mbot-lang-change", function () {
      if (configData) {
        el("mailbox-admin-password").placeholder = configData.password_set
          ? t("mailbox.admin_password_ph_set")
          : t("mailbox.admin_password_ph_unset");
        el("mailbox-config-status").textContent = configData.configured
          ? t("mailbox.configured_hint")
          : t("mailbox.not_configured_hint");
      }
      renderGenerated();
      renderDomainFilter();
      renderLists();
    });
    load();
  });
})();
