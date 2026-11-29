/* Email Delivery 逻辑：发件人列表/创建、SMTP 凭据生成（只显示一次） */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }
  var senders = [];
  var users = [];

  function stateBadge(state) {
    var s = (state || "").toUpperCase();
    var label = window.MBotI18n ? window.MBotI18n.volumeStateLabel(state) : (state || "—");
    if (s === "ACTIVE") return '<span class="badge badge-green">' + MBot.escapeHtml(label) + "</span>";
    if (s === "CREATING") return '<span class="badge badge-amber">' + MBot.escapeHtml(label) + "</span>";
    if (s === "INACTIVE" || s === "DELETED") return '<span class="badge badge-red">' + MBot.escapeHtml(label) + "</span>";
    return '<span class="badge badge-gray">' + MBot.escapeHtml(label) + "</span>";
  }

  function renderSenders() {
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
    renderSenders();
    renderUsers();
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
  });
})();
