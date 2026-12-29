/* Email Delivery 逻辑：发件人列表/创建、SMTP 凭据生成（只显示一次） */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  var senders = [];
  var users = [];
  var domains = [];
  var boundDomains = [];
  var wizardTask = null;
  var dkimDomainId = null;

  function renderRecords(records) {
    if (!records || records.length === 0) return "";
    var rows = records.map(function (r) {
      var esc = MBot.escapeHtml;
      return "<tr><td><b>" + esc(r.type) + "</b></td><td>" + esc(r.name) +
        "</td><td style=\"word-break: break-all;\">" + esc(r.content) +
        "</td><td>" + esc(r.required ? t("email.record_required") : t("email.record_optional")) +
        "</td></tr>";
    }).join("");
    return '<div class="table-wrap"><table class="data"><thead><tr><th>' +
      MBot.escapeHtml(t("email.th_record_type")) + "</th><th>" +
      MBot.escapeHtml(t("email.th_record_name")) + "</th><th>" +
      MBot.escapeHtml(t("email.th_record_content")) + "</th><th>" +
      MBot.escapeHtml(t("email.th_record_required")) + "</th></tr></thead><tbody>" +
      rows + "</tbody></table></div>";
  }


  function domainValue(selectId, customId) {
    var sel = document.getElementById(selectId);
    if (sel.value === "__custom__") {
      return document.getElementById(customId).value.trim();
    }
    return sel.value.trim();
  }

  function renderBoundDomains() {
    [["wizard-domain", "wizard-domain-custom"],
     ["domain-name", "domain-name-custom"]].forEach(function (pair) {
      var sel = document.getElementById(pair[0]);
      var custom = document.getElementById(pair[1]);
      var prev = sel.value;
      var opts = boundDomains.map(function (d) {
        var src = (d.sources || []).map(function (x) {
          return t("email.source_" + x);
        }).join(" · ");
        return '<option value="' + MBot.escapeHtml(d.name) + '">' +
          MBot.escapeHtml(d.name + (src ? "（" + src + "）" : "")) + "</option>";
      });
      if (opts.length === 0) {
        opts.push('<option value="__custom__">' +
          MBot.escapeHtml(t("email.bound_domain_none")) + "</option>");
      } else {
        opts.push('<option value="__custom__">' +
          MBot.escapeHtml(t("email.bound_domain_custom")) + "</option>");
      }
      sel.innerHTML = opts.join("");
      if (prev && sel.querySelector('option[value="' + prev + '"]')) {
        sel.value = prev;
      }
      custom.hidden = sel.value !== "__custom__";
      custom.required = sel.value === "__custom__";
      sel.onchange = function () {
        custom.hidden = sel.value !== "__custom__";
        custom.required = sel.value === "__custom__";
        if (!custom.hidden) custom.focus();
      };
    });
  }

  function renderDomains() {
    var tbody = document.getElementById("domain-tbody");
    if (domains.length === 0) {
      tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-muted);">' + MBot.escapeHtml(t("email.no_domains")) + "</td></tr>";
      return;
    }
    tbody.innerHTML = domains.map(function (d) {
      var esc = MBot.escapeHtml;
      var state = d["lifecycle-state"] || d.lifecycle_state || "";
      var verif = d["domain-verification-status"] || d.domain_verification_status || "—";
      return (
        "<tr><td><b>" + esc(d.name || "—") + "</b></td>" +
        "<td>" + stateBadge(state) + "</td>" +
        "<td>" + esc(verif) + "</td>" +
        "<td>" + esc(MBot.formatTime(d["time-created"] || d.time_created)) + "</td>" +
        '<td><button type="button" class="btn btn-sm" data-domain-dkim="' + esc(d.id) + '">' + esc(t("email.dkim_title")) + "</button> " +
        '<button type="button" class="btn btn-sm" data-domain-delete="' + esc(d.id) + '">' + esc(t("email.delete_domain")) + "</button></td></tr>"
      );
    }).join("");
    tbody.querySelectorAll("[data-domain-dkim]").forEach(function (btn) {
      btn.addEventListener("click", function () { showDkim(btn.getAttribute("data-domain-dkim")); });
    });
    tbody.querySelectorAll("[data-domain-delete]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        var id = btn.getAttribute("data-domain-delete");
        var ok = await MBot.confirmDialog(t("email.delete_domain_title"),
          "<p>" + t("email.delete_domain_body") + "</p>", t("email.confirm_delete"), false);
        if (!ok) return;
        try {
          await MBot.api("/api/email/domains/" + encodeURIComponent(id), { method: "DELETE" });
          MBot.toast(t("email.domain_deleted"), "success");
          await loadAll();
        } catch (err) {
          MBot.toast(t("email.delete_failed", { error: err.message }), "error");
        }
      });
    });
  }

  async function showDkim(domainId) {
    dkimDomainId = domainId;
    var panel = document.getElementById("dkim-panel");
    var bodyEl = document.getElementById("dkim-panel-body");
    document.getElementById("dns-records-panel").innerHTML = "";
    panel.hidden = false;
    try {
      var data = await MBot.api("/api/email/domains/" + encodeURIComponent(domainId) + "/dkim");
      var dkims = data.dkims || [];
      var active = data.active_dkim;
      var html = "<p><b>" + MBot.escapeHtml((data.domain || {}).name || "") + "</b> — " +
        MBot.escapeHtml(t("email.dkim_count", { count: dkims.length })) + "</p>";
      if (active) {
        html += "<p>" + MBot.escapeHtml(t("email.dkim_active", { selector: active.name || "", state: active["lifecycle-state"] || "" })) + "</p>";
      } else {
        html += "<p>" + MBot.escapeHtml(t("email.dkim_none_active")) + "</p>";
      }
      html += dkims.map(function (k) {
        return "<p>" + MBot.escapeHtml((k.name || "") + " · " + (k["lifecycle-state"] || "")) + "</p>";
      }).join("");
      bodyEl.innerHTML = html;
    } catch (err) {
      bodyEl.innerHTML = '<p style="color: var(--danger);">' + MBot.escapeHtml(t("email.load_failed", { error: err.message })) + "</p>";
    }
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function wizardStepLabel(step) {
    var steps = ["dkim_records", "dns", "verify", "test_send", "done"];
    var names = {
      dkim_records: t("email.wizard_step_dkim"),
      dns: t("email.wizard_step_dns"),
      verify: t("email.wizard_step_verify"),
      test_send: t("email.wizard_step_test"),
      done: t("email.wizard_step_done"),
    };
    var current = steps.indexOf(step);
    return steps.map(function (s, i) {
      var mark = i < current ? "✓ " : (i === current ? "➜ " : "· ");
      return mark + names[s];
    }).join("  →  ");
  }

  function renderWizard() {
    if (!wizardTask) return;
    var panel = document.getElementById("wizard-panel");
    panel.hidden = false;
    document.getElementById("wizard-steps").textContent = wizardStepLabel(wizardTask.step);
    var statusEl = document.getElementById("wizard-status");
    var nextBtn = document.getElementById("btn-wizard-next");
    var autoBtn = document.getElementById("btn-wizard-dns-auto");
    document.getElementById("wizard-test-send").hidden = wizardTask.step !== "test_send";
    autoBtn.hidden = !(wizardTask.step === "dns" && wizardTask.cf_configured);
    if (wizardTask.step === "done") {
      statusEl.textContent = t("email.wizard_done");
      nextBtn.hidden = true;
      autoBtn.hidden = true;
    } else {
      nextBtn.hidden = false;
      nextBtn.textContent = wizardTask.step === "test_send" ? t("email.test_send") : t("email.wizard_next");
      statusEl.textContent = "";
    }
    if (wizardTask.dns_records && wizardTask.dns_records.length) {
      document.getElementById("wizard-records").innerHTML =
        "<h4>" + MBot.escapeHtml(t("email.dns_records_title")) + "</h4>" + renderRecords(wizardTask.dns_records);
    }
  }

  async function wizardContinue(mode) {
    if (!wizardTask) return;
    var body = { mode: mode || "manual" };
    if (wizardTask.step === "test_send") {
      body.sender = document.getElementById("wizard-sender").value.trim();
      body.recipient = document.getElementById("wizard-recipient").value.trim();
      body.smtp_username = document.getElementById("wizard-smtp-user").value.trim();
      body.smtp_password = document.getElementById("wizard-smtp-pass").value;
      if (!body.sender || !body.recipient || !body.smtp_username || !body.smtp_password) {
        MBot.toast(t("email.test_send_fill_all"), "error");
        return;
      }
    }
    try {
      var data = await MBot.api("/api/email/setup/" + encodeURIComponent(wizardTask.task_id) + "/continue",
        { method: "POST", body: body });
      wizardTask = data.task;
      if (data.dns_records) wizardTask.dns_records = data.dns_records;
      if (data.message) document.getElementById("wizard-status").textContent = data.message;
      // Clear the SMTP password from the page as soon as the test mail is sent. 测试邮件发完立即清掉页面上的密码。
      document.getElementById("wizard-smtp-pass").value = "";
      if (wizardTask.step === "done") MBot.toast(t("email.wizard_done"), "success");
      renderWizard();
      await loadAll();
    } catch (err) {
      MBot.toast(t("email.wizard_failed", { error: err.message }), "error");
    }
  }

  function stateBadge(state) {
    var s = (state || "").toUpperCase();
    var label = window.MBotI18n ? window.MBotI18n.volumeStateLabel(state) : (state || "—");
    if (s === "ACTIVE") return '<span class="badge badge-green">' + MBot.escapeHtml(label) + "</span>";
    if (s === "CREATING") return '<span class="badge badge-amber">' + MBot.escapeHtml(label) + "</span>";
    if (s === "INACTIVE" || s === "DELETED") return '<span class="badge badge-red">' + MBot.escapeHtml(label) + "</span>";
    return '<span class="badge badge-gray">' + MBot.escapeHtml(label) + "</span>";
  }

  function renderSenders() {
    var dl = document.getElementById("email-known-senders");
    if (dl) {
      dl.innerHTML = "";
      senders.forEach(function (s) {
        var email = s["email-address"] || s.email_address;
        if (!email) return;
        var o = document.createElement("option");
        o.value = email; o.label = s["lifecycle-state"] || s.lifecycle_state || "";
        dl.appendChild(o);
      });
      boundDomains.forEach(function (d) {
        var o = document.createElement("option");
        o.value = "noreply@" + (d.name || d); o.label = "已绑定域名";
        dl.appendChild(o);
      });
    }
    var tbody = document.getElementById("sender-tbody");
    if (senders.length === 0) {
      tbody.innerHTML = '<tr><td colspan="3" style="text-align: center; color: var(--text-muted);">' + MBot.escapeHtml(t("email.no_senders")) + "</td></tr>";
      return;
    }
    tbody.innerHTML = senders.map(function (s) {
      var esc = MBot.escapeHtml;
      var email = s["email-address"] || s.email_address || "—";
      var state = s["lifecycle-state"] || s.lifecycle_state || "";
      return (
        "<tr><td><b>" + esc(email) + "</b></td>" +
        "<td>" + stateBadge(state) + "</td>" +
        "<td>" + esc(MBot.formatTime(s["time-created"] || s.time_created)) + "</td></tr>"
      );
    }).join("");
  }

  function renderUsers() {
    var select = document.getElementById("smtp-user");
    if (users.length === 0) {
      select.innerHTML = '<option value="">' + MBot.escapeHtml(t("email.no_users")) + "</option>";
      return;
    }
    select.innerHTML = users.map(function (u) {
      var esc = MBot.escapeHtml;
      var label = u.name || u.id;
      if (u.email) label += "（" + u.email + "）";
      return '<option value="' + esc(u.id) + '">' + esc(label) + "</option>";
    }).join("");
  }

  // Clear the credential result area (after closing, the password no longer stays on the page). 清掉凭据结果区（关闭后密码不再留在页面上）。
  function clearSmtpResult() {
    document.getElementById("smtp-username-result").value = "";
    document.getElementById("smtp-password-result").value = "";
    document.getElementById("smtp-result").hidden = true;
  }

  async function loadAll() {
    try {
      var data = await MBot.api("/api/email/senders");
      senders = data.senders || [];
    } catch (err) {
      document.getElementById("sender-tbody").innerHTML =
        '<tr><td colspan="3" style="text-align: center; color: var(--danger);">' +
        MBot.escapeHtml(t("email.load_failed", { error: err.message })) + "</td></tr>";
    }
    try {
      var u = await MBot.api("/api/email/users");
      users = u.users || [];
    } catch (err) {
      document.getElementById("smtp-user").innerHTML =
        '<option value="">' + MBot.escapeHtml(t("email.users_load_failed")) + "</option>";
    }
    try {
      var d = await MBot.api("/api/email/domains");
      domains = d.domains || [];
    } catch (err) {
      document.getElementById("domain-tbody").innerHTML =
        '<tr><td colspan="5" style="text-align: center; color: var(--danger);">' +
        MBot.escapeHtml(t("email.load_failed", { error: err.message })) + "</td></tr>";
    }
    try {
      var b = await MBot.api("/api/email/bound-domains");
      boundDomains = b.domains || [];
    } catch (err) {
      boundDomains = [];
    }
    renderSenders();
    renderUsers();
    renderDomains();
    renderBoundDomains();
    renderSenders();
  }

  document.addEventListener("DOMContentLoaded", function () {
    loadAll();
    window.addEventListener("mbot-lang-change", function () { loadAll(); });
    document.getElementById("btn-refresh-email").addEventListener("click", loadAll);

    document.getElementById("create-sender-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var email = document.getElementById("sender-email").value.trim();
      if (!email) return;
      try {
        await MBot.api("/api/email/senders", {
          method: "POST",
          body: { email_address: email },
        });
        MBot.toast(t("email.sender_created"), "success");
        document.getElementById("create-sender-form").reset();
        await loadAll();
      } catch (err) {
        MBot.toast(t("email.create_failed", { error: err.message }), "error");
      }
    });

    // Generate SMTP credentials (the password is shown only once). 生成 SMTP 凭据（密码只显示一次）。
    document.getElementById("create-smtp-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var userId = document.getElementById("smtp-user").value;
      var description = document.getElementById("smtp-description").value.trim();
      if (!userId) {
        MBot.toast(t("email.select_user_first"), "error");
        return;
      }
      var ok = await MBot.confirmDialog(
        t("email.smtp_confirm_title"),
        "<p>" + t("email.smtp_confirm_body1") + "</p>" +
        "<p>" + t("email.smtp_confirm_body2") + "</p>",
        t("email.confirm_generate"), false
      );
      if (!ok) return;
      try {
        var data = await MBot.api("/api/email/smtp-credentials", {
          method: "POST",
          body: { user_id: userId, description: description || "mbot" },
        });
        var cred = data.credential || {};
        document.getElementById("smtp-username-result").value = cred.username || "";
        document.getElementById("smtp-password-result").value = cred.password || "";
        document.getElementById("smtp-result").hidden = false;
        MBot.toast(t("email.smtp_generated"), "success");
      } catch (err) {
        MBot.toast(t("email.generate_failed", { error: err.message }), "error");
      }
    });

    document.getElementById("btn-copy-smtp").addEventListener("click", async function () {
      var username = document.getElementById("smtp-username-result").value;
      var password = document.getElementById("smtp-password-result").value;
      await MBot.copyText(
        t("email.copy_text", { username: username, password: password }),
        t("email.copy_label"));
    });

    // Close the credential result area (clearing the password from the page at the same time). 关闭凭据结果区（同时清掉页面上的密码）。
    document.getElementById("btn-close-smtp").addEventListener("click", clearSmtpResult);

    // Create an email domain. 创建发件人域名。
    document.getElementById("create-domain-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var name = domainValue("domain-name", "domain-name-custom");
      if (!name) return;
      try {
        await MBot.api("/api/email/domains", {
          method: "POST",
          body: { name: name },
        });
        MBot.toast(t("email.domain_created"), "success");
        document.getElementById("create-domain-form").reset();
        await loadAll();
      } catch (err) {
        MBot.toast(t("email.create_failed", { error: err.message }), "error");
      }
    });

    // DKIM panel: show DNS records / repair DKIM. DKIM 面板：查看 DNS 记录 / 修复 DKIM。
    document.getElementById("btn-dkim-records").addEventListener("click", async function () {
      if (!dkimDomainId) return;
      try {
        var data = await MBot.api("/api/email/domains/" + encodeURIComponent(dkimDomainId) + "/dns-records");
        document.getElementById("dns-records-panel").innerHTML =
          "<h4>" + MBot.escapeHtml(t("email.dns_records_title")) + "</h4>" + renderRecords(data.dns_records || []);
      } catch (err) {
        MBot.toast(t("email.load_failed", { error: err.message }), "error");
      }
    });
    document.getElementById("btn-dkim-repair").addEventListener("click", async function () {
      if (!dkimDomainId) return;
      var ok = await MBot.confirmDialog(t("email.dkim_repair_title"),
        "<p>" + t("email.dkim_repair_body") + "</p>", t("email.confirm_repair"), false);
      if (!ok) return;
      try {
        var data = await MBot.api("/api/email/domains/" + encodeURIComponent(dkimDomainId) + "/dkim/repair",
          { method: "POST", body: {} });
        document.getElementById("dns-records-panel").innerHTML =
          "<h4>" + MBot.escapeHtml(t("email.dns_records_title")) + "</h4>" + renderRecords(data.dns_records || []);
        MBot.toast(t("email.dkim_repaired"), "success");
        await showDkim(dkimDomainId);
      } catch (err) {
        MBot.toast(t("email.repair_failed", { error: err.message }), "error");
      }
    });

    // Test-send: send one test email through the SMTP credentials. 测试发送：用 SMTP 凭据发一封测试邮件。
    document.getElementById("test-send-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var payload = {
        sender: document.getElementById("test-sender").value.trim(),
        recipient: document.getElementById("test-recipient").value.trim(),
        smtp_username: document.getElementById("test-smtp-user").value.trim(),
        smtp_password: document.getElementById("test-smtp-pass").value,
      };
      try {
        await MBot.api("/api/email/test-send", { method: "POST", body: payload });
        MBot.toast(t("email.test_sent"), "success");
      } catch (err) {
        MBot.toast(t("email.test_send_failed", { error: err.message }), "error");
      } finally {
        // Clear the password from the page right after the attempt. 试完立即清掉页面上的密码。
        document.getElementById("test-smtp-pass").value = "";
      }
    });

    // Setup wizard: start + advance one step at a time. 搭建向导：开始 + 一步步推进。
    document.getElementById("wizard-start-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      var domain = domainValue("wizard-domain", "wizard-domain-custom");
      if (!domain) return;
      try {
        var data = await MBot.api("/api/email/setup/start", {
          method: "POST",
          body: { domain: domain },
        });
        wizardTask = data.task;
        var senderEl = document.getElementById("wizard-sender");
        if (!senderEl.value) senderEl.value = "noreply@" + domain;
        renderWizard();
        MBot.toast(t("email.wizard_started"), "success");
      } catch (err) {
        MBot.toast(t("email.wizard_failed", { error: err.message }), "error");
      }
    });
    document.getElementById("btn-wizard-next").addEventListener("click", function () { wizardContinue("manual"); });
    document.getElementById("btn-wizard-dns-auto").addEventListener("click", function () { wizardContinue("auto"); });
  });
})();
