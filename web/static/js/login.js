/* 登录页逻辑：密码登录（含可选图形验证码）+ Telegram 验证码登录（一键登录链接）+ 429 锁定倒计时 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }
  var lockoutTimer = null;
  var captchaId = null;  // Current captcha id (only exists when the backend enables captchas). 当前图形验证码 id（后端开启验证码时才有）。
  var captchaEnabled = false;
  var tgCodeId = null;  // Current Telegram code id. 当前 Telegram 验证码 id。
  var tgCooldownTimer = null;

  // Lockout countdown: unlocked after `seconds` seconds; the login button is disabled meanwhile. 锁定倒计时：seconds 秒后解除，期间禁用登录按钮。
  function startLockoutCountdown(seconds) {
    var info = document.getElementById("lockout-info");
    var countEl = document.getElementById("lockout-countdown");
    var btn = document.getElementById("login-btn");
    if (!info || !countEl) return;
    info.hidden = false;
    if (btn) btn.disabled = true;
    if (lockoutTimer) clearInterval(lockoutTimer);
    var remaining = Math.max(1, Math.floor(seconds));
    function tick() {
      var m = Math.floor(remaining / 60);
      var s = remaining % 60;
      countEl.textContent = String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
      if (remaining <= 0) {
        clearInterval(lockoutTimer);
        info.hidden = true;
        if (btn) btn.disabled = false;
        return;
      }
      remaining -= 1;
    }
    tick();
    lockoutTimer = setInterval(tick, 1000);
  }

  function showError(msg) {
    var el = document.getElementById("login-error");
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
  }
  function hideError() {
    var el = document.getElementById("login-error");
    if (el) el.hidden = true;
  }

  // Captcha: fetch /api/auth/captcha; show the image and input when enabled. 图形验证码：拉取 /api/auth/captcha，开启时显示图片与输入框。
  async function loadCaptcha() {
    var block = document.getElementById("captcha-block");
    var img = document.getElementById("captcha-image");
    var input = document.getElementById("captcha-answer");
    if (!block || !img) return;
    try {
      var res = await MBot.api("/api/auth/captcha", { noRedirect: true });
      if (res.enabled) {
        captchaEnabled = true;
        captchaId = res.captchaId;
        img.src = res.image;
        block.hidden = false;
        if (input) input.value = "";
      } else {
        captchaEnabled = false;
        captchaId = null;
        block.hidden = true;
      }
    } catch (err) {
      // Treat a fetch failure as disabled (the endpoint still returns enabled=false when the backend has captchas off). 拉取失败时当作未开启（后端关闭验证码时该接口仍返回 enabled=false）。
      captchaEnabled = false;
      block.hidden = true;
    }
  }

  // Telegram code cooldown countdown (the backend cools down for 60s; shown in sync here). Telegram 发码冷却倒计时（后端 60 秒冷却，这里同步显示）。
  function startTgCooldown(seconds) {
    var btn = document.getElementById("tg-send-btn");
    if (!btn) return;
    btn.disabled = true;
    if (tgCooldownTimer) clearInterval(tgCooldownTimer);
    var remaining = Math.max(1, Math.floor(seconds));
    function tick() {
      btn.textContent = t("login.resend_in", { n: remaining });
      if (remaining <= 0) {
        clearInterval(tgCooldownTimer);
        btn.disabled = false;
        btn.textContent = t("login.tg_send");
        return;
      }
      remaining -= 1;
    }
    tick();
    tgCooldownTimer = setInterval(tick, 1000);
  }

  function switchTab(which) {
    var tabPassword = document.getElementById("tab-password");
    var tabTelegram = document.getElementById("tab-telegram");
    var form = document.getElementById("login-form");
    var tgForm = document.getElementById("telegram-form");
    var isTg = which === "telegram";
    if (tabPassword) {
      tabPassword.classList.toggle("active", !isTg);
      tabPassword.setAttribute("aria-selected", String(!isTg));
    }
    if (tabTelegram) {
      tabTelegram.classList.toggle("active", isTg);
      tabTelegram.setAttribute("aria-selected", String(isTg));
    }
    if (form) form.hidden = isTg;
    if (tgForm) tgForm.hidden = !isTg;
    hideError();
  }

  // One-click login link: the link in the /login#token=... message; opening it logs in directly. 一键登录链接：/login#token=... 消息里带的链接，点开即登录。
  // C-20c: the token rides in the URL fragment, so it is never sent to the server in a request line and never lands in the nginx access_log; the frontend reads it from location.hash and consumes it with a POST. token 放 URL fragment，请求行里不带它、nginx access_log 里不记它；前端从 location.hash 读出来再 POST 消费。
  // First wipe the token from the address bar with replaceState (so it never enters browser history), then consume it. 先用 replaceState 把 token 从地址栏抹掉（不进浏览器历史），再消费。
  async function tryMagicLogin() {
    var hash = window.location.hash || "";
    var params = new URLSearchParams(hash.charAt(0) === "#" ? hash.slice(1) : hash);
    var token = params.get("token");
    if (!token) return;
    window.history.replaceState(null, "", window.location.pathname);
    try {
      await MBot.api("/api/auth/telegram/magic-login", {
        method: "POST",
        body: { token: token },
        noRedirect: true,
      });
      window.location.href = "/overview";
    } catch (err) {
      switchTab("telegram");
      showError(err.message || t("login.magic_expired"));
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.getElementById("login-form");
    var btn = document.getElementById("login-btn");
    var tgForm = document.getElementById("telegram-form");
    var tabTelegram = document.getElementById("tab-telegram");
    var tabPassword = document.getElementById("tab-password");

    loadCaptcha();
    tryMagicLogin();

    var captchaImg = document.getElementById("captcha-image");
    if (captchaImg) captchaImg.addEventListener("click", loadCaptcha);

    // Forgot password: the panel has no self-service recovery; prompt to reset via the Telegram bot /raninfo. 忘记密码：面板没有自助找回，提示用 Telegram 机器人 /raninfo 重置。
    var forgotLink = document.getElementById("forgot-password-link");
    if (forgotLink) {
      forgotLink.addEventListener("click", function (e) {
        e.preventDefault();
        MBot.toast(t("login.forgot_hint"), "info");
      });
    }

    if (tabTelegram) tabTelegram.addEventListener("click", function () { switchTab("telegram"); });
    if (tabPassword) tabPassword.addEventListener("click", function () { switchTab("password"); });

    var tgSendBtn = document.getElementById("tg-send-btn");
    if (tgSendBtn) {
      tgSendBtn.addEventListener("click", async function () {
        hideError();
        tgSendBtn.disabled = true;
        tgSendBtn.textContent = t("login.sending");
        try {
          var res = await MBot.api("/api/auth/telegram/send-code", {
            method: "POST",
            body: {},
            noRedirect: true,
          });
          tgCodeId = res.codeId;
          MBot.toast(t("login.code_sent"), "success");
          startTgCooldown(60);
          var codeInput = document.getElementById("tg-code");
          if (codeInput) codeInput.focus();
        } catch (err) {
          tgSendBtn.disabled = false;
          tgSendBtn.textContent = t("login.tg_send");
          if (err.status === 429) {
            var seconds = (err.data && err.data.retry_after_seconds) || 60;
            showError(err.message || t("login.too_frequent"));
            startTgCooldown(seconds);
          } else {
            showError(err.message || t("login.send_failed"));
          }
        }
      });
    }

    if (tgForm) {
      tgForm.addEventListener("submit", async function (e) {
        e.preventDefault();
        hideError();
        var code = document.getElementById("tg-code").value.trim();
        if (!tgCodeId || !code) {
          showError(t("login.need_code_first"));
          return;
        }
        var tgBtn = document.getElementById("tg-login-btn");
        tgBtn.disabled = true;
        tgBtn.textContent = t("login.logging_in");
        try {
          await MBot.api("/api/auth/telegram/verify", {
            method: "POST",
            body: { code_id: tgCodeId, code: code },
            noRedirect: true,
          });
          window.location.href = "/overview";
        } catch (err) {
          showError(err.message || t("login.code_wrong"));
        } finally {
          tgBtn.disabled = false;
          tgBtn.textContent = t("login.tg_submit");
        }
      });
    }

    if (!form) return;
    form.addEventListener("submit", async function (e) {
      e.preventDefault();
      hideError();
      var username = document.getElementById("username").value.trim();
      var password = document.getElementById("password").value;
      if (!username || !password) {
        showError(t("login.need_credentials"));
        return;
      }
      var body = { username: username, password: password };
      var rememberBox = document.getElementById("remember-me");
      if (rememberBox && rememberBox.checked) body.remember = true;
      if (captchaEnabled) {
        var answer = document.getElementById("captcha-answer").value.trim();
        if (!answer || !captchaId) {
          showError(t("login.need_captcha"));
          return;
        }
        body.captcha_id = captchaId;
        body.captcha_answer = answer;
      }
      btn.disabled = true;
      btn.textContent = t("login.logging_in");
      try {
        // noRedirect: the login page handles 401/429 itself instead of bouncing back to the login page. noRedirect：登录页自己处理 401/429，不跳回登录页。
        await MBot.api("/api/auth/login", {
          method: "POST",
          body: body,
          noRedirect: true,
        });
        window.location.href = "/overview";
      } catch (err) {
        if (err.status === 429) {
          // Lockout: the backend returns remaining_seconds; other common key names are accepted as fallback, defaulting to 30 minutes when missing. 锁定：后端返回 remaining_seconds；兼容其他常见键名，缺失时默认 30 分钟。
          var seconds = (err.data && (err.data.remaining_seconds || err.data.retry_after_seconds || err.data.retry_after)) || 1800;
          var msg = err.data && (err.data.detail || err.data.message);
          if (msg) showError(msg);
          startLockoutCountdown(seconds);
        } else {
          showError(err.message || t("login.login_failed"));
          // On a captcha error, fetch a fresh one (the old one is single-use and already void). 验证码错误时刷新一张新的（旧的已一次性作废）。
          if (captchaEnabled) loadCaptcha();
        }
      } finally {
        btn.disabled = false;
        btn.textContent = t("login.submit");
      }
    });
  });
})();
