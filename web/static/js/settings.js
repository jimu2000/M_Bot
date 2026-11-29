/* 设置：顶栏齿轮下拉菜单（修改面板密码 / 重启面板）+ 改密码弹窗提交。
   The gear button toggles the menu; the two items open the change-password
   modal or restart the panel (POST /api/system/restart). The restart call
   returns before the services actually restart, so the page reloads on a
   timer after the toast. */
(function () {
  "use strict";
  var MBot = window.MBot;

  function t(key, fallback) {
    if (window.MBotI18n && typeof window.MBotI18n.t === "function") {
      var v = window.MBotI18n.t(key);
      if (v && v !== key) return v;
    }
    return fallback;
  }

  function closeMenu() {
    var menu = document.getElementById("settings-menu");
    if (menu) menu.hidden = true;
  }

  async function restartPanel() {
    try {
      var data = await MBot.api("/api/system/restart", {
        method: "POST",
        body: {},
      });
      MBot.toast(data.message || t("settings.restarting", "正在重启面板…"), "success");
    } catch (err) {
      MBot.toast(t("settings.restart_failed", "重启失败：") + err.message, "error");
      return;
    }
    // The services restart ~1s after the response; give the new process
    // time to come back before reloading. 服务在响应约 1 秒后才重启，
    // 等新进程起来再刷新页面。
    setTimeout(function () { window.location.reload(); }, 4000);
  }

  document.addEventListener("DOMContentLoaded", function () {
    var settingsBtn = document.getElementById("settings-btn");
    var menu = document.getElementById("settings-menu");
    if (settingsBtn && menu) {
      settingsBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        menu.hidden = !menu.hidden;
      });
      document.addEventListener("click", function (e) {
        if (!menu.hidden && !menu.contains(e.target)) closeMenu();
      });
      menu.addEventListener("click", function (e) {
        var btn = e.target.closest("[data-settings-action]");
        if (!btn) return;
        closeMenu();
        if (btn.getAttribute("data-settings-action") === "change-password") {
          // The change-password modal lives in base.html; pages without that
          // modal, like the login page, keep the original prompt. 改密码弹窗
          // 在 base.html 里；登录页等没有该弹窗的页面保持原提示。
          var modal = document.getElementById("change-password-modal");
          if (modal) MBot.openModal("change-password-modal");
          else MBot.toast(t("settings.not_implemented", "设置页面暂未实现"), "info");
        } else if (btn.getAttribute("data-settings-action") === "restart-panel") {
          restartPanel();
        }
      });
    }

    var form = document.getElementById("change-password-form");
    if (!form) return;  // Pages without the change-password modal, like the login page, skip this directly. 登录页等没有改密码弹窗的页面直接跳过。
    form.addEventListener("submit", async function (e) {
      e.preventDefault();
      var oldPassword = document.getElementById("cp-old-password").value;
      var newPassword = document.getElementById("cp-new-password").value;
      var confirmPassword = document.getElementById("cp-confirm-password").value;
      if (newPassword !== confirmPassword) {
        MBot.toast("两次输入的新密码不一致", "error");
        return;
      }
      if (newPassword.length < 8) {
        MBot.toast("新密码至少 8 位", "error");
        return;
      }
      if (!/[A-Za-z]/.test(newPassword) || !/[0-9]/.test(newPassword)) {
        MBot.toast("新密码必须同时包含字母和数字", "error");
        return;
      }
      try {
        var data = await MBot.api("/api/auth/change-password", {
          method: "POST",
          body: { old_password: oldPassword, new_password: newPassword },
        });
        MBot.toast(data.message || "密码已更新，重启 Web 面板服务后生效", "success");
        MBot.closeModal("change-password-modal");
        form.reset();
      } catch (err) {
        MBot.toast("修改失败：" + err.message, "error");
      }
    });
  });
})();
