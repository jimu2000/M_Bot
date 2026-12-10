/* M_Bot Oracle开源管理面板 · 通用工具
 * api() / toast() / copyText() / 主题切换 / 资源栏轮询 / 弹窗工具
 * 各页面脚本都依赖这里的 MBot 全局对象。 */
(function () {
  "use strict";

  /* i18n: dictionary lookup with a Chinese fallback (i18n.js loads before
   * app.js, so the dictionary is normally present; when a key is missing the
   * Chinese fallback is used instead of showing the raw key).
   * 翻译：字典取值 + 中文兜底（i18n.js 比 app.js 先加载，字典通常在；
   * 键缺失时用中文兜底，不直接显示键名）。 */
  function t(key, fallback, vars) {
    if (window.MBotI18n && window.MBotI18n.t) {
      var text = window.MBotI18n.t(key, vars);
      if (text !== key) return text;
    }
    var out = fallback || key;
    if (vars) {
      Object.keys(vars).forEach(function (k) {
        out = out.split("{" + k + "}").join(String(vars[k]));
      });
    }
    return out;
  }

  /* ---------- API 封装 ---------- */
  // api("/api/hosts") -> parsed JSON; on failure throws an Error (with status and data). api("/api/hosts") -> 解析后的 JSON；失败抛 Error（带 status 与 data）。
  // 401 redirects to the login page by default; pass { noRedirect: true } to handle it yourself (e.g. the login page). 401 默认跳登录页；传 { noRedirect: true } 可自行处理（如登录页）。
  /* CSRF: state-changing /api/* requests must carry X-CSRF-Token (HMAC of
   * the session token, see web/security.py). The token is fetched lazily
   * from GET /api/auth/csrf-token and cached in page memory; on a 403
   * csrf_token response the token is refetched once and the request retried.
   * CSRF：写接口须带 X-CSRF-Token（会话 token 的 HMAC，见 web/security.py）；
   * 首次写请求时从 GET /api/auth/csrf-token 懒取并缓存在页面内存；若返回
   * 403 csrf_token 则重新取一次 token 并重试一次。
   * NOTE: raw fetch() write calls outside MBot.api (accounts.js, create.js,
   * objectstorage.js, terminal.js) must add MBot.csrfHeaders() themselves.
   * 注意：app.js 之外的裸 fetch 写请求（accounts.js、create.js、
   * objectstorage.js、terminal.js）须自行带 MBot.csrfHeaders()。 */
  var _csrfToken = null;
  var _csrfFetching = null;
  async function csrfToken(force) {
    if (_csrfToken && !force) return _csrfToken;
    if (_csrfFetching && !force) return _csrfFetching;
    _csrfFetching = fetch("/api/auth/csrf-token", { credentials: "same-origin" })
      .then(function (res) { return res.json(); })
      .then(function (data) {
        // The endpoint returns {"csrfToken": ...} (camelCase).
        _csrfToken = (data && (data.csrfToken || data.csrf_token)) || null;
        _csrfFetching = null;
        return _csrfToken;
      })
      .catch(function () { _csrfFetching = null; return null; });
    return _csrfFetching;
  }
  function csrfHeaders() {
    return _csrfToken ? { "X-CSRF-Token": _csrfToken } : {};
  }

  async function api(url, options) {
    options = options || {};
    var method = (options.method || "GET").toUpperCase();
    var headers = { "Content-Type": "application/json" };
    if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
      var token = await csrfToken();
      if (token) headers["X-CSRF-Token"] = token;
    }
    // Body is normally a plain object (stringified once here). A caller
    // that already stringified it passes a string: send it as-is instead
    // of stringifying again, or the server receives a JSON string rather
    // than an object and Pydantic rejects the body (v2.37.0 rescue.js
    // did exactly this on the SFTP / console / safe-restore buttons).
    // Body 通常是普通对象（这里一次性 stringify）。已经 stringify 过
    // 的调用方传进来的是字符串：直接原样发送，不要再包一层，否则服务
    // 端收到的是 JSON 字符串而不是对象，Pydantic 会拒收（v2.37.0 的
    // rescue.js 在 SFTP / 控制台 / 安全恢复按钮上就是这么坏的）。
    var requestBody = options.body == null ? undefined :
      (typeof options.body === "string" ? options.body :
        JSON.stringify(options.body));
    var res = await fetch(url, {
      method: method,
      headers: headers,
      credentials: "same-origin",
      body: requestBody,
    });
    if (res.status === 403 && method !== "GET") {
      // Token may have rotated (re-login in another tab): refetch once and retry.
      // token 可能已轮换（另一标签页重登录）：重新取一次并重试一次。
      try {
        var errData = await res.clone().json();
        if (errData && errData.code === "csrf_token") {
          var fresh = await csrfToken(true);
          if (fresh) {
            headers["X-CSRF-Token"] = fresh;
            res = await fetch(url, {
              method: method,
              headers: headers,
              credentials: "same-origin",
              body: requestBody,
            });
          }
        }
      } catch (e) { /* 非 JSON 响应时跳过重试 */ }
    }
    var data = null;
    try { data = await res.json(); } catch (e) { /* 非 JSON 响应时 data 保持 null */ }
    if (res.status === 401 && !options.noRedirect) {
      window.location.href = "/login";
      throw new Error(t("app.not_logged_in", "未登录"));
    }
    if (!res.ok || (data && data.ok === false)) {
      var err = new Error(
        (data && (data.detail || data.message || data.error)) ||
        t("app.request_failed", "请求失败（HTTP " + res.status + "）", { status: res.status })
      );
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  /* ---------- 前端缓存（Map + TTL + 按前缀清除） ---------- */
  // CloudCache model: in-memory Map, default 15-minute TTL, keys split by resource + profile (e.g. "inst:DEFAULT", "vol:list:DEFAULT"), and writes clear the cache by prefix. It lives in page memory and dies on refresh; the server has another cache layer (instances 30s, cloud report 60s), so the two stack. CloudCache 模型：内存 Map，默认 15 分钟 TTL，键按资源 + profile 区分（如 "inst:DEFAULT"、"vol:list:DEFAULT"），写操作后按前缀清缓存。页面内存里的缓存，刷新页面即失效；服务端还有一层缓存（实例 30 秒、云报告 60 秒），两层叠加。
  var CACHE_DEFAULT_TTL_MS = 15 * 60 * 1000;
  var _cache = new Map();

  function cacheGet(key) {
    var entry = _cache.get(key);
    if (!entry) return null;
    if (Date.now() > entry.expires) {
      _cache.delete(key);
      return null;
    }
    return entry.value;
  }

  function cacheSet(key, value, ttlMs) {
    _cache.set(key, {
      value: value,
      expires: Date.now() + (ttlMs || CACHE_DEFAULT_TTL_MS),
    });
  }

  // Clear by prefix (clears everything when no prefix is given). Call after a successful write so lists do not show stale data. 按前缀清除（不传前缀时清全部）。写操作成功后调用，避免列表显示旧数据。
  function cacheClear(prefix) {
    if (prefix == null) {
      _cache.clear();
      return;
    }
    _cache.forEach(function (_, key) {
      if (key.indexOf(prefix) === 0) _cache.delete(key);
    });
  }

  // Cached GET: return the cache on a hit; force=true skips the cache read, re-requests, and refreshes the cache (used by frontend refresh buttons). 带缓存的 GET：命中时直接返回缓存；force=true 时跳过缓存读，重新请求并刷新缓存（前端刷新按钮用）。
  async function cachedApi(key, url, force) {
    if (!force) {
      var hit = cacheGet(key);
      if (hit !== null) return hit;
    }
    var data = await api(url);
    cacheSet(key, data);
    return data;
  }

  /* ---------- 账号（profile）切换 ---------- */
  // One profile = one account; accounts with multi-region subscriptions also have a second-level region menu (see the "working region" section below); a region is only a display field in the dropdown. Current-choice priority: memory -> localStorage -> default profile -> first. 一个 profile = 一个账号；多区订阅的账号还有二级区域菜单（见下面“工作区域”一节），区域只是下拉里的显示字段。当前选择优先级：内存 -> localStorage -> 默认 profile -> 第一个。
  var PROFILE_KEY = "cloud_active_profile";
  var _profiles = null;
  var _profilesDefault = null;
  var _currentProfile = null;

  function getProfile() {
    if (_currentProfile) return _currentProfile;
    try {
      _currentProfile = window.localStorage.getItem(PROFILE_KEY) || null;
    } catch (e) { /* 隐私模式下 localStorage 不可用 */ }
    return _currentProfile;
  }

  function setProfile(name) {
    _currentProfile = name;
    try {
      window.localStorage.setItem(PROFILE_KEY, name);
    } catch (e) { /* 隐私模式下 localStorage 不可用 */ }
  }

  async function loadProfiles() {
    if (_profiles) return _profiles;
    var res = await api("/api/profiles");
    _profiles = res.profiles || [];
    _profilesDefault = res.default || null;
    return _profiles;
  }

  // Fill the profile dropdown: options show displayName (home-region display name, with a region count suffix for multi-region accounts, e.g. "新加坡（3 个区）", matching the bot's switch menu; when the old API has no displayName, fall back to "name · region display name"); restore the saved choice and return the selected name (null when the list is empty; the caller loads with the default account). 填充 profile 下拉：选项显示 displayName（主区中文名，多区账号后缀区数，如“新加坡（3 个区）”，与机器人切换菜单一致；旧接口没有 displayName 时回退到“名字 · 区域中文名”）；恢复保存的选择，返回选中的名字（列表为空时返回 null，调用方按默认账号加载）。
  async function fillProfileSelect(selectEl) {
    var profiles = await loadProfiles();
    selectEl.innerHTML = "";
    profiles.forEach(function (p) {
      var opt = document.createElement("option");
      opt.value = p.name;
      opt.textContent = p.displayName ||
        (p.name + " · " + (p.regionLabel || p.region || ""));
      selectEl.appendChild(opt);
    });
    var saved = getProfile();
    var names = profiles.map(function (p) { return p.name; });
    var selected = null;
    if (saved && names.indexOf(saved) !== -1) selected = saved;
    else if (_profilesDefault && names.indexOf(_profilesDefault) !== -1) selected = _profilesDefault;
    else if (names.length > 0) selected = names[0];
    if (selected) {
      selectEl.value = selected;
      setProfile(selected);
    }
    bindSelectOptionClick(selectEl);
    return selected;
  }

  // Option clicks on native selects: a real user click already updates select.value before this handler runs, and the native change event then does the switch — so this handler only acts when the browser did NOT apply the click (synthetic / automation clicks that dispatch a click on the <option> without a following change event). It sets the value and dispatches change itself; the guard (select.value !== option value) is false once the browser applied the click, so a real click is never handled twice. 下拉选项点击处理：真实用户点击时浏览器已先更新 select.value，随后的原生 change 事件会处理切换；只有浏览器未应用点击（合成/自动化点击，只派发 option 上的 click、没有随后的 change）时才自己设值并派发 change。守卫条件（select.value 与选项值不同）保证浏览器已应用时不重复触发。
  // Default backup name "<base>-backup-YYYYMMDD-HHMM" (local time), mirroring the backend default (which uses Beijing time). The dialog passes this as the pre-filled name; an empty name still lets the server generate one. 默认备份名“<名字>-backup-年月日-时分”（本地时间，与后端默认名同格式，后端用北京时间）；确认框里预填这个，留空仍由后端自动生成。
  function defaultBackupName(base) {
    var d = new Date();
    function p(n) { return (n < 10 ? "0" : "") + n; }
    var stamp = d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "-" + p(d.getHours()) + p(d.getMinutes());
    return ((base || "").trim() || "boot-volume") + "-backup-" + stamp;
  }

  function bindSelectOptionClick(selectEl) {
    if (!selectEl || selectEl._mbotOptionClickBound) return;
    selectEl._mbotOptionClickBound = true;
    selectEl.addEventListener("click", function (e) {
      var t = e.target;
      if (!t || (t.tagName || "").toUpperCase() !== "OPTION") return;
      var value = t.value;
      if (value == null || value === "") return;
      if (selectEl.value !== value) {
        selectEl.value = value;
        var evt;
        try {
          evt = new Event("change", { bubbles: true });
        } catch (err) {
          evt = document.createEvent("Event");
          evt.initEvent("change", true, true);
        }
        selectEl.dispatchEvent(evt);
      }
    });
  }

  // Append ?profile= and ?region= to a URL (using & when a query string already exists). 给 URL 拼 ?profile= 与 ?region= 参数（已有查询串时用 & 拼接）。
  // When region is not passed, only profile is appended (the backend uses that account's home region). region 不传时只拼 profile（后端用该账号的主区）。
  function withProfile(url, profile, region) {
    if (profile) {
      var sep = url.indexOf("?") === -1 ? "?" : "&";
      url = url + sep + "profile=" + encodeURIComponent(profile);
    }
    if (region) {
      var sep2 = url.indexOf("?") === -1 ? "?" : "&";
      url = url + sep2 + "region=" + encodeURIComponent(region);
    }
    return url;
  }

  /* ---------- 工作区域（region）切换 ---------- */
  // Accounts with multi-region subscriptions get a second-level region menu: the region dropdown only shows when the selected account subscribes to multiple regions (single-region accounts hide it, same as the bot). Region is bound to the account: switching accounts calls setRegion(null) first, then fillRegionSelect, resetting the region to the new account's home region; a saved choice outside the account's subscription list also falls back to the home region. 多区订阅的账号有二级区域菜单：区域下拉只在所选账号订阅了多个区域时显示（单区账号不显示，与机器人端一致）。区域与账号绑定：切账号时页面先 setRegion(null) 再调 fillRegionSelect，区域重置为新账号的主区；保存的选择不在该账号订阅列表里时也回落到主区。
  var REGION_KEY = "cloud_active_region";
  var _currentRegion = null; // 内存中的当前选择（区域代码，如 ap-seoul-1）

  function getRegion() {
    if (_currentRegion) return _currentRegion;
    try {
      _currentRegion = window.localStorage.getItem(REGION_KEY) || null;
    } catch (e) { /* 隐私模式下 localStorage 不可用 */ }
    return _currentRegion;
  }

  function setRegion(code) {
    _currentRegion = code;
    try {
      if (code) window.localStorage.setItem(REGION_KEY, code);
      else window.localStorage.removeItem(REGION_KEY);
    } catch (e) { /* 隐私模式下 localStorage 不可用 */ }
  }

  // An account's subscribed region list ([{code, label, isHome}]), from loadProfiles' cache; null when not loaded or the account has no regions. 某账号的订阅区域列表（[{code, label, isHome}]），来自 loadProfiles 的缓存；未加载或该账号无 regions 时返回 null。
  function profileRegions(profile) {
    if (!_profiles) return null;
    for (var i = 0; i < _profiles.length; i++) {
      if (_profiles[i].name === profile) return _profiles[i].regions || null;
    }
    return null;
  }

  // Fill the region dropdown: multi-region accounts show the dropdown and restore the saved choice (falling back to the home region when it is outside the subscription list); single-region accounts hide the dropdown (the select and its #region-wrap wrapper hide together). Return the selected region code (null when the subscription list is unknown; the caller treats it as the home region). 填充区域下拉：多区账号显示下拉并恢复保存的选择（不在订阅列表里时回落主区），单区账号隐藏下拉（select 与 #region-wrap 包裹层一起隐藏）。返回选中的区域代码（订阅列表未知时返回 null，调用方按主区处理）。
  function fillRegionSelect(selectEl, profile) {
    // No region dropdown on this page (or the element is missing): return null and let the caller use the home region instead of throwing on selectEl.closest. 页面没有区域下拉（或元素缺失）时直接返回 null，调用方按主区处理，不要在 selectEl.closest 上抛错。
    if (!selectEl) return null;
    var regions = profileRegions(profile);
    var wrap = selectEl.closest ? selectEl.closest("#region-wrap") : null;
    var show = !!(regions && regions.length > 1);
    if (wrap) wrap.hidden = !show;
    selectEl.hidden = !show;
    selectEl.innerHTML = "";
    if (!regions || regions.length === 0) return null;
    regions.forEach(function (r) {
      var opt = document.createElement("option");
      opt.value = r.code;
      opt.textContent = r.label + (r.isHome ? t("app.home_region", "（主区）") : "");
      selectEl.appendChild(opt);
    });
    bindSelectOptionClick(selectEl);
    var home = null;
    regions.forEach(function (r) { if (r.isHome) home = r.code; });
    if (!home) home = regions[0].code;
    var saved = getRegion();
    var codes = regions.map(function (r) { return r.code; });
    var selected = (saved && codes.indexOf(saved) !== -1) ? saved : home;
    selectEl.value = selected;
    setRegion(selected);
    return selected;
  }

  /* ---------- Toast 提示 ---------- */
  function toast(message, type) {
    type = type || "info";
    var container = document.getElementById("toast-container");
    if (!container) return;
    var el = document.createElement("div");
    el.className = "toast " + type;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(function () { el.remove(); }, 4000);
  }

  /* ---------- 一键复制 ---------- */
  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      // Fall back to the legacy method when the clipboard API is unavailable (e.g. non-secure contexts). clipboard API 不可用时（如非安全上下文）退回传统方式。
      var ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    toast(t("app.copied", (label || t("app.content", "内容")) + "已复制",
              { label: label || t("app.content", "内容") }), "success");
  }

  /* ---------- HTML 转义（渲染后端数据时防 XSS） ---------- */
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /* ---------- 时间格式化 ---------- */
  // Locale for toLocaleString / toLocaleDateString: English UI uses en-US,
  // otherwise zh-CN. 日期本地化：英文界面用 en-US，其余用 zh-CN。
  function locale() {
    return (window.MBotI18n && window.MBotI18n.getLang &&
            window.MBotI18n.getLang() === "en") ? "en-US" : "zh-CN";
  }

  function timeAgo(iso) {
    if (!iso) return "—";
    var ts = new Date(iso).getTime();
    if (isNaN(ts)) return "—";
    var diff = Date.now() - ts;
    if (diff < 0) diff = 0;
    var min = Math.floor(diff / 60000);
    if (min < 1) return t("app.just_now", "刚刚");
    if (min < 60) return t("app.minutes_ago", min + "分钟前", { min: min });
    var hour = Math.floor(min / 60);
    if (hour < 24) return t("app.hours_ago", hour + "小时前", { hour: hour });
    var day = Math.floor(hour / 24);
    if (day < 30) return t("app.days_ago", day + "天前", { day: day });
    return new Date(ts).toLocaleDateString(locale());
  }

  // Time -> local "2026/11/23 02:30:00". 时间 -> 本地 "2026/11/23 02:30:00"。
  // Accepts an ISO string or a Unix timestamp (seconds or milliseconds; backend tasks use second-level timestamps). 接受 ISO 字符串，也接受 Unix 时间戳（秒或毫秒，后端任务用秒级时间戳）。
  function formatTime(value) {
    if (value == null || value === "") return "—";
    var d;
    if (typeof value === "number") {
      d = new Date(value < 1e12 ? value * 1000 : value);
    } else {
      d = new Date(value);
    }
    return isNaN(d.getTime()) ? String(value) : d.toLocaleString(locale());
  }

  function formatRate(kbps) {
    if (kbps == null || isNaN(kbps)) return "--";
    if (kbps >= 1024) return (kbps / 1024).toFixed(1) + " MB/s";
    return Math.round(kbps) + " KB/s";
  }

  function formatBytesRate(bytesPerSec) {
    if (bytesPerSec == null || isNaN(bytesPerSec)) return "--";
    if (bytesPerSec >= 1024 * 1024) return (bytesPerSec / (1024 * 1024)).toFixed(1) + " MB/s";
    if (bytesPerSec >= 1024) return (bytesPerSec / 1024).toFixed(1) + " KB/s";
    return Math.round(bytesPerSec) + " B/s";
  }

  /* ---------- 弹窗工具 ---------- */
  function openModal(id) {
    var el = document.getElementById(id);
    if (el) el.hidden = false;
  }
  function closeModal(id) {
    var el = document.getElementById(id);
    if (el) el.hidden = true;
  }
  // blocking=true 时：阻塞式弹框，只留一个确认按钮，没有取消、
  // 没有 ×、点遮罩没用、Esc 没用；不点确认，后面的操作一步也走不了。
  // 主机密钥确认（v2.43.11）用阻塞式，其他确认保持原来的可取消行为。
  function confirmDialog(title, bodyHtml, confirmText, danger, blocking) {
    return new Promise(function (resolve) {
      var root = document.getElementById("modal-root");
      var overlay = document.createElement("div");
      overlay.className = "modal-overlay" + (blocking ? " modal-blocking" : "");
      overlay.innerHTML =
        '<div class="modal-box">' +
          '<div class="modal-head"><span>' + escapeHtml(title) + '</span>' +
          (blocking ? "" : '<button type="button" class="modal-close" aria-label="' + escapeHtml(t("app.close", "关闭")) + '">×</button>') + '</div>' +
          '<div class="modal-body">' + bodyHtml + "</div>" +
          '<div class="modal-foot">' +
            (blocking ? "" : '<button type="button" class="btn" data-act="cancel">' + escapeHtml(t("app.cancel", "取消")) + '</button>') +
            '<button type="button" class="btn ' + (danger ? "btn-danger" : "btn-primary") + '" data-act="ok">' +
              escapeHtml(confirmText || t("app.confirm", "确认")) + "</button>" +
          "</div></div>";
      root.appendChild(overlay);
      function done(value) { overlay.remove(); resolve(value); }
      overlay.querySelector('[data-act="ok"]').addEventListener("click", function () { done(true); });
      if (!blocking) {
        overlay.querySelector('[data-act="cancel"]').addEventListener("click", function () { done(false); });
        overlay.querySelector(".modal-close").addEventListener("click", function () { done(false); });
        overlay.addEventListener("click", function (e) { if (e.target === overlay) done(false); });
        overlay.addEventListener("keydown", function (e) {
          if (e.key === "Escape") { e.preventDefault(); done(false); }
        });
      }
      // 阻塞式弹框：Esc / 点遮罩都不关；确认按钮聚焦，方便直接确认。
      // focus 可能不存在（DOM 桩 / 旧浏览器），先判类型再调，否则
      // 一次未处理异常会把整条确认链打断（v2.43.11 修）。
      var okBtn = overlay.querySelector('[data-act="ok"]');
      if (okBtn && typeof okBtn.focus === "function") okBtn.focus();
    });
  }

  /* ---------- 主机密钥指纹确认（TOFU，v2.31.1） ---------- */
  // Shared host-key fingerprint confirmation (trust on first use): the
  // backend refuses unknown/changed host keys with 409 (code
  // unknown_host_key / host_key_changed, with host/port/fingerprint)
  // and never auto-trusts them. This helper shows the fingerprint for
  // the user to verify, posts it to /api/ssh/known-hosts/confirm, and
  // returns true when the key is confirmed (the caller then retries the
  // connect once). Returns false when the error is not a host-key
  // error, the fingerprint is missing, the user cancels, or the confirm
  // call fails. 共享的主机密钥指纹确认（首次信任）：后端对未知/变更的
  // 主机密钥返回 409（code 为 unknown_host_key / host_key_changed，带
  // host/port/指纹），绝不自动信任。本函数弹框让用户核对指纹，确认后
  // 调 /api/ssh/known-hosts/confirm 入库，返回 true（调用方再重连一
  // 次）；不是主机密钥错误、没有指纹、用户取消或确认失败时返回 false。
  async function confirmHostKey(errData) {
    if (!errData || !errData.fingerprint ||
        (errData.code !== "unknown_host_key" &&
         errData.code !== "host_key_changed")) return false;
    var changed = errData.code === "host_key_changed";
    var host = errData.host || "";
    var port = errData.port || 22;
    // 不一致的具体原因：后端 409 里带 mismatch_reasons，原样列出；
    // 没有时（老版本后端）用原来的通用提示兜底。
    var reasonsHtml = "";
    if (changed && errData.mismatch_reasons && errData.mismatch_reasons.length) {
      reasonsHtml = "<p>" + escapeHtml(t("app.host_key_mismatch_reasons_title", "可能的原因：")) + "</p><ul>" +
        errData.mismatch_reasons.map(function (r) {
          return "<li>" + escapeHtml(r.zh || r.en || r.code || "") + "</li>";
        }).join("") + "</ul>" +
        "<p>" + escapeHtml(t("app.host_key_mismatch_warning", "如果你没有重装、没有换机，不要点确认，直接关掉这个页面。")) + "</p>";
    }
    var bodyHtml =
      "<p>" + escapeHtml(t(changed ? "app.host_key_changed_hint" : "app.host_key_unknown_hint",
        changed ? "该主机的密钥与已保存的不一致。重装系统或更换主机会导致密钥变化；如果不是你自己操作的，请不要确认。"
                : "首次连接到该主机，密钥尚未保存。请核对下面的指纹，确认是你自己的主机后再继续。")) + "</p>" +
      "<p>" + escapeHtml(t("app.host_key_host", "主机：{host}:{port}", { host: host, port: port })) + "<br>" +
      escapeHtml(t("app.host_key_type", "类型：{keyType}", { keyType: errData.key_type || "" })) + "<br>" +
      escapeHtml(t("app.host_key_fingerprint", "指纹：{fingerprint}", { fingerprint: errData.fingerprint })) +
      (changed && errData.expected_fingerprint ?
        "<br>" + escapeHtml(t("app.host_key_expected", "原指纹：{fingerprint}", { fingerprint: errData.expected_fingerprint })) : "") +
      "</p>" + reasonsHtml;
    // 阻塞式：只留一个“确认并连接”，没有取消/×/点遮罩/Esc；
    // 不点确认，下一步操作走不了（调用方收到 false 即停）。
    var ok = await confirmDialog(
      t(changed ? "app.host_key_changed_title" : "app.host_key_unknown_title",
        changed ? "主机密钥已变更" : "确认主机密钥"),
      bodyHtml,
      t("app.host_key_confirm", "确认并连接"),
      changed,
      true);
    if (!ok) return false;
    try {
      await api("/api/ssh/known-hosts/confirm", {
        method: "POST",
        body: {
          host: host, port: port,
          fingerprint: errData.fingerprint,
          force: changed,
        },
      });
      return true;
    } catch (e) {
      toast(t("app.host_key_confirm_failed", "确认主机密钥失败：{error}", { error: e.message }), "error");
      return false;
    }
  }

  /* ---------- 重新认证弹框（v2.43.7，敏感操作二次确认） ---------- */
  // Shared password prompt (same modal-root pattern as confirmHostKey):
  // resolves the password string on confirm, null on cancel / close /
  // overlay click / Esc; Enter confirms. The password lives only in
  // memory for the reauth call — never logged, never written anywhere
  // else. 共享密码输入框（与 confirmHostKey 同款 modal-root 弹框）：
  // 确认返回密码字符串，取消/关闭/点遮罩/Esc 返回 null，回车确认。
  // 密码只放内存传重新认证接口，不记日志、不写别处。
  function promptPassword(title, bodyHtml, confirmText) {
    return new Promise(function (resolve) {
      var root = document.getElementById("modal-root");
      var overlay = document.createElement("div");
      overlay.className = "modal-overlay";
      overlay.innerHTML =
        '<div class="modal-box">' +
          '<div class="modal-head"><span>' + escapeHtml(title) + '</span>' +
          '<button type="button" class="modal-close" aria-label="' + escapeHtml(t("app.close", "关闭")) + '">×</button></div>' +
          '<div class="modal-body">' + bodyHtml +
            '<div class="form-group"><input type="password" class="reauth-password-input" autocomplete="current-password" placeholder="' +
            escapeHtml(t("app.reauth_password_ph", "登录密码")) + '"></div>' +
          '</div>' +
          '<div class="modal-foot">' +
            '<button type="button" class="btn" data-act="cancel">' + escapeHtml(t("app.cancel", "取消")) + '</button>' +
            '<button type="button" class="btn btn-primary" data-act="ok">' +
              escapeHtml(confirmText || t("app.reauth_confirm", "确认")) + '</button>' +
          '</div></div>';
      root.appendChild(overlay);
      var input = overlay.querySelector(".reauth-password-input");
      function done(value) { overlay.remove(); resolve(value); }
      function confirm() {
        done(input ? input.value : "");
      }
      overlay.querySelector('[data-act="cancel"]').addEventListener("click", function () { done(null); });
      overlay.querySelector('[data-act="ok"]').addEventListener("click", confirm);
      overlay.querySelector(".modal-close").addEventListener("click", function () { done(null); });
      overlay.addEventListener("click", function (e) { if (e.target === overlay) done(null); });
      overlay.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); confirm(); }
        else if (e.key === "Escape") { e.preventDefault(); done(null); }
      });
      if (input) input.focus();
    });
  }

  // Re-authenticate the current session: prompt for the login password
  // and POST /api/auth/reauth. Returns true on success, false on
  // cancel / wrong password / lockout (the backend's error text is
  // toasted verbatim, never swallowed silently). noRedirect:true is
  // required — a wrong password returns 401 and must not bounce the
  // user to /login. 重新认证当前会话：弹密码框，调
  // POST /api/auth/reauth。成功返回 true；取消/密码错/锁定返回
  // false（后端返回的 error 原文 toast 出来，不静默吞掉）。
  // 必须带 noRedirect:true——密码错返 401，不带会跳登录页。
  async function reauthenticate() {
    var password = await promptPassword(
      t("app.reauth_title", "重新认证"),
      "<p>" + escapeHtml(t("app.reauth_hint", "该操作比较敏感，请重新输入登录密码确认身份。")) + "</p>",
      t("app.reauth_confirm", "确认"));
    if (password === null) return false;
    if (!password) {
      toast(t("app.reauth_empty", "请输入登录密码"), "error");
      return false;
    }
    try {
      await api("/api/auth/reauth", {
        method: "POST",
        body: { password: password },
        noRedirect: true,
      });
      return true;
    } catch (e) {
      toast(t("app.reauth_failed", "重新认证失败：{error}", { error: e.message }), "error");
      return false;
    }
  }

  // Run a sensitive call, retrying once after re-authentication when
  // the backend demands it (403 + code=reauth_required; a 403 whose
  // error text mentions re-authentication is also accepted, for
  // backends predating the code). Anything else, or a cancelled /
  // failed re-authentication, rethrows the original error.
  // 跑一次敏感调用：后端要求重新认证时（403 + code=reauth_required；
  // 403 且 error 文本含“重新认证”也认，防后端旧版）弹密码框认证，
  // 成功后重试一次；其他错误、或用户取消/认证失败时抛原错。
  async function withReauth(fn) {
    try {
      return await fn();
    } catch (err) {
      var data = (err && err.data) || null;
      var isReauth = err && err.status === 403 &&
        ((data && data.code === "reauth_required") ||
         (err.message && err.message.indexOf("重新认证") !== -1));
      if (!isReauth) throw err;
      var ok = await reauthenticate();
      if (!ok) throw err;
      return await fn();
    }
  }

  /* ---------- 创建备份确认框（实例详情与启动盘页共用） ---------- */
  // Shared create-backup dialog (instance detail + volumes page): name input (empty = the server generates "<volume>-backup-YYYYMMDD-HHMM") + type select (FULL / INCREMENTAL); resolves {name, type} on confirm, null on cancel / close / overlay click. 创建备份确认框（实例详情与启动盘页共用）：名字输入（留空后端自动生成）+ 类型选择（FULL/增量）；确认返回 {name, type}，取消/关闭/点遮罩返回 null。
  function createBackupDialog(defaultName) {
    return new Promise(function (resolve) {
      var root = document.getElementById("modal-root");
      var overlay = document.createElement("div");
      overlay.className = "modal-overlay";
      overlay.innerHTML =
        '<div class="modal-box">' +
          '<div class="modal-head"><span>' + escapeHtml(t("instances.create_backup")) + '</span>' +
          '<button type="button" class="modal-close" aria-label="' + escapeHtml(t("app.close", "关闭")) + '">×</button></div>' +
          '<div class="modal-body">' +
            '<div class="form-group"><label>' + escapeHtml(t("instances.create_backup_name")) + '</label>' +
            '<input type="text" class="backup-name-input" value="' + escapeHtml(defaultName || "") + '"></div>' +
            '<div class="form-group"><label>' + escapeHtml(t("instances.create_backup_type")) + '</label>' +
            '<select class="backup-type-select">' +
            '<option value="FULL">' + escapeHtml(t("instances.create_backup_type_full")) + '</option>' +
            '<option value="INCREMENTAL">' + escapeHtml(t("instances.create_backup_type_incr")) + '</option>' +
            '</select></div>' +
            '<p class="hint">' + escapeHtml(t("instances.create_backup_hint")) + '</p>' +
          '</div>' +
          '<div class="modal-foot">' +
            '<button type="button" class="btn" data-act="cancel">' + escapeHtml(t("common.cancel")) + '</button>' +
            '<button type="button" class="btn btn-primary" data-act="ok">' + escapeHtml(t("instances.create_backup_confirm")) + '</button>' +
          '</div></div>';
      root.appendChild(overlay);
      function done(value) { overlay.remove(); resolve(value); }
      overlay.querySelector('[data-act="cancel"]').addEventListener("click", function () { done(null); });
      overlay.querySelector('[data-act="ok"]').addEventListener("click", function () {
        var nameInput = overlay.querySelector(".backup-name-input");
        var typeSelect = overlay.querySelector(".backup-type-select");
        done({
          name: nameInput ? nameInput.value.trim() : "",
          type: typeSelect ? typeSelect.value : "FULL",
        });
      });
      overlay.querySelector(".modal-close").addEventListener("click", function () { done(null); });
      overlay.addEventListener("click", function (e) { if (e.target === overlay) done(null); });
    });
  }

  /* ---------- 启动卷备份（启动盘页与实例卡片弹窗共用） ---------- */
  // Create-backup flow (a core user requirement): 创建备份流程（核心用户要求）：
  //   1. Check the quota API first; create directly when not full. 1. 先调配额接口；未满直接创建。
  //   2. When full, pop a dialog showing the earliest backup; "delete earliest and continue" makes the backend delete the earliest backup first, then create; cancel does nothing. 2. 已满则弹窗提示最早备份，点“删除最早备份并继续”时后端先删最早备份再创建；点取消什么都不做。
  // Returns the backup object on success, null on failure/cancel; the caller refreshes the list after a success. 成功返回备份对象，失败/取消返回 null；调用方成功后自行刷新列表。
  // opts: {display_name?, type?} — the create-backup dialog's answers (name empty = server-generated, type FULL/INCREMENTAL); callers open createBackupDialog first and pass its result here. opts：{display_name?, type?}——创建备份确认框的答案（名字留空后端自动生成，类型 FULL/增量）；调用方先弹确认框再把结果传进来。
  async function backupBootVolume(volumeId, profile, opts) {
    // Paid accounts have no 5-backup cap: create directly; on a free account the server auto-deletes the earliest backup and creates (no confirmation wait), and the response carries deleted_oldest saying which was deleted. The frontend no longer pre-checks the quota or pops a confirm dialog. 付费账号不限 5 个，直接创建；免费账号满了服务端自动删最早备份再建（不用等确认），响应里带 deleted_oldest 说明删了哪个。前端不再预查配额、不再弹窗确认。
    var prof = profile || getProfile();
    var o = opts || {};
    var body = { boot_volume_id: volumeId, delete_oldest: true };
    if (o.display_name) body.display_name = o.display_name;
    if (o.type) body.type = o.type;
    try {
      var res = await api(withProfile("/api/boot-backups", prof), {
        method: "POST",
        body: body,
      });
      var name = (res.backup && (res.backup.displayName || res.backup["display-name"])) || "";
      var deleted = res.deleted_oldest;
      toast(deleted
        ? t("app.backup_creating_pruned", "免费备份已满，已自动删除最早备份「" + deleted.name + "」，备份「" + name + "」创建中（几分钟后可用）。", { deleted: deleted.name, name: name })
        : t("app.backup_creating", "备份「" + name + "」创建中（几分钟后可用）。", { name: name }), "success");
      cacheClear("bb:");
      return res.backup || null;
    } catch (e) {
      toast(t("app.backup_create_failed", "创建备份失败：" + (e && e.message ? e.message : e), { error: (e && e.message ? e.message : e) }), "error");
      return null;
    }
  }

  /* ---------- 主题切换 ---------- */
  /* Fixed themes and their forced mode (only classic follows the light/dark switch). 固定明暗的主题（只有经典主题跟随明暗切换）。 */
  var FIXED_THEME_MODE = { starry: "dark", forest: "dark", ocean: "dark", obsidian: "dark", sunset: "light", sakura: "light", mint: "light", ice: "light", desert: "light" };
  function applyTheme(theme, mode) {
    var root = document.documentElement;
    root.setAttribute("data-theme", theme);
    root.setAttribute("data-mode", FIXED_THEME_MODE[theme] || mode);
    try {
      localStorage.setItem("mbot-theme", theme);
      localStorage.setItem("mbot-mode", mode);
    } catch (e) { /* 忽略存储失败 */ }
    var sel = document.getElementById("theme-select");
    if (sel) sel.value = theme;
    updateModeIcon();
  }
  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") || "classic";
  }
  function currentMode() {
    return document.documentElement.getAttribute("data-mode") || "light";
  }
  function updateModeIcon() {
    var dark = currentMode() === "dark";
    var moon = document.getElementById("icon-moon");
    var sun = document.getElementById("icon-sun");
    if (moon) moon.hidden = dark;
    if (sun) sun.hidden = !dark;
  }

  /* ---------- 资源栏轮询（每 5 秒 GET /api/system） ---------- */
  function setGauge(id, textId, pct) {
    var gauge = document.getElementById(id);
    var text = document.getElementById(textId);
    if (!gauge || !text) return;
    var p = Math.max(0, Math.min(100, Math.round(pct || 0)));
    gauge.style.setProperty("--p", p);
    gauge.classList.toggle("warn", p >= 70 && p < 90);
    gauge.classList.toggle("danger", p >= 90);
    text.textContent = p + "%";
  }
  async function refreshSystem() {
    try {
      var data = await api("/api/system");
      // Compatible with two response formats: 兼容两种返回格式：
      // nested (what the backend actually returns): {cpu:{percent}, memory:{percent}, disk:{percent}, network:{rx_bytes_per_sec, tx_bytes_per_sec}} 嵌套（后端实际）：{cpu:{percent}, memory:{percent}, disk:{percent}, network:{rx_bytes_per_sec, tx_bytes_per_sec}}
      // flat (the draft contract): {cpu_percent, mem_percent, disk_percent, net_down_kbps, net_up_kbps} 扁平（契约草案）：{cpu_percent, mem_percent, disk_percent, net_down_kbps, net_up_kbps}
      var cpu = data.cpu_percent != null ? data.cpu_percent : (data.cpu && data.cpu.percent);
      var mem = data.mem_percent != null ? data.mem_percent : (data.memory && data.memory.percent);
      var disk = data.disk_percent != null ? data.disk_percent : (data.disk && data.disk.percent);
      setGauge("gauge-cpu", "gauge-cpu-text", cpu);
      setGauge("gauge-mem", "gauge-mem-text", mem);
      setGauge("gauge-disk", "gauge-disk-text", disk);
      var down = document.getElementById("net-down");
      var up = document.getElementById("net-up");
      if (data.network) {
        if (down) down.textContent = formatBytesRate(data.network.rx_bytes_per_sec);
        if (up) up.textContent = formatBytesRate(data.network.tx_bytes_per_sec);
      } else {
        if (down) down.textContent = formatRate(data.net_down_kbps);
        if (up) up.textContent = formatRate(data.net_up_kbps);
      }
    } catch (e) {
      // Resource bar failures do not bother the user; silently wait for the next poll. 资源栏失败不打扰用户，静默等待下次轮询。
    }
  }

  function highlightSidebar() {
    var sidebar = document.querySelector(".sidebar");
    if (!sidebar) return;
    if (sidebar.querySelector("a.active")) return;
    var path = window.location.pathname.replace(/\/$/, "") || "/overview";
    var page = path.replace(/^\//, "");
    if (page === "") page = "overview";
    var link = sidebar.querySelector('[data-page="' + page + '"]');
    if (link) link.classList.add("active");
  }

  // Username fallback: when the template did not pass a username, call /api/auth/me to fill it in. 用户名兜底：模板没传 username 时调 /api/auth/me 补填。
  async function fillUsername() {
    var el = document.getElementById("res-username");
    if (!el || el.textContent.trim()) return;
    try {
      var data = await api("/api/auth/me");
      if (data.username) el.textContent = data.username;
    } catch (e) { /* 未登录等情况静默跳过 */ }
  }

  /* ---------- 退出登录 ---------- */
  async function logout() {
    try { await api("/api/auth/logout", { method: "POST" }); } catch (e) { /* 忽略登出失败 */ }
    window.location.href = "/login";
  }

  /* ---------- 初始化 ---------- */
  document.addEventListener("DOMContentLoaded", function () {
    var themeSel = document.getElementById("theme-select");
    if (themeSel) {
      themeSel.value = currentTheme();
      themeSel.addEventListener("change", function () {
        applyTheme(themeSel.value, currentMode());
      });
    }
    var modeBtn = document.getElementById("mode-toggle");
    if (modeBtn) {
      updateModeIcon();
      modeBtn.addEventListener("click", function () {
        var fixed = FIXED_THEME_MODE[currentTheme()];
        if (fixed) {
          toast(fixed === "dark" ? t("app.theme_fixed_dark", "该主题固定为暗色") : t("app.theme_fixed_light", "该主题固定为亮色"), "info");
          return;
        }
        applyTheme(currentTheme(), currentMode() === "dark" ? "light" : "dark");
      });
    }
    // Narrow screens: move the language/theme dropdowns into the settings
    // menu so the top bar fits (hamburger + logo + icons + logout); move
    // them back to the top bar on wider screens. The change handlers stay
    // attached to the select elements themselves, so moving the nodes is
    // enough. 窄屏时语言/主题下拉移进设置菜单，让顶栏放得下；宽屏时移回
    // 顶栏。切换监听挂在 select 元素本身上，移动节点不影响。
    var langSel = document.getElementById("lang-select");
    var settingsSelects = document.getElementById("settings-selects");
    var slotLang = document.getElementById("slot-lang-select");
    var slotTheme = document.getElementById("slot-theme-select");
    function placeTopbarSelects() {
      if (!langSel || !themeSel || !settingsSelects) return;
      // matchMedia is missing in the JS test harness (and very old browsers);
      // fall back to innerWidth so the page never throws here. 测试用的
      // JS 沙箱没有 matchMedia（极老浏览器也没有），用 innerWidth 兜底，
      // 这里绝不能抛错。
      var narrow = (typeof window.matchMedia === "function")
        ? window.matchMedia("(max-width: 640px)").matches
        : (typeof window.innerWidth === "number" && window.innerWidth <= 640);
      if (narrow) {
        if (slotLang && langSel.parentNode !== slotLang) slotLang.appendChild(langSel);
        if (slotTheme && themeSel.parentNode !== slotTheme) slotTheme.appendChild(themeSel);
        settingsSelects.hidden = false;
      } else {
        if (modeBtn && langSel.parentNode !== modeBtn.parentNode) {
          modeBtn.parentNode.insertBefore(langSel, modeBtn);
          modeBtn.parentNode.insertBefore(themeSel, modeBtn);
        }
        settingsSelects.hidden = true;
      }
    }
    placeTopbarSelects();
    window.addEventListener("resize", placeTopbarSelects);
    // The settings gear menu (change password / restart panel) lives in settings.js. 设置齿轮下拉菜单（改密码 / 重启面板）在 settings.js 里。
    var logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) logoutBtn.addEventListener("click", logout);

    // Global refresh button (pinned in the resourcebar, right before the username): reloads the current page. 全局刷新按钮（资源栏固定在用户名前面）：重载当前页。
    var refreshBtn = document.getElementById("global-refresh-btn");
    if (refreshBtn) refreshBtn.addEventListener("click", function () { window.location.reload(); });

    // Mobile nav drawer: the hamburger button toggles the sidebar; tapping the backdrop or a nav link closes it (on desktop .nav-toggle is display: none and unreachable, so this does nothing). 手机端导航抽屉：汉堡按钮开关侧边栏，点遮罩或导航链接关闭（桌面端 .nav-toggle 是 display: none，点不到，这段不生效）。
    var navToggle = document.getElementById("nav-toggle");
    var navSidebar = document.querySelector(".sidebar");
    var navBackdrop = document.getElementById("sidebar-backdrop");
    function closeNavDrawer() {
      if (navSidebar) navSidebar.classList.remove("open");
      if (navBackdrop) navBackdrop.hidden = true;
      if (navToggle) navToggle.setAttribute("aria-expanded", "false");
    }
    if (navToggle && navSidebar) {
      navToggle.addEventListener("click", function () {
        var open = navSidebar.classList.toggle("open");
        if (navBackdrop) navBackdrop.hidden = !open;
        navToggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
    }
    if (navBackdrop) navBackdrop.addEventListener("click", closeNavDrawer);
    if (navSidebar) {
      navSidebar.querySelectorAll("a").forEach(function (a) {
        a.addEventListener("click", closeNavDrawer);
      });
    }
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeNavDrawer();
    });

    document.querySelectorAll("[data-close-modal]").forEach(function (btn) {
      btn.addEventListener("click", function () { closeModal(btn.getAttribute("data-close-modal")); });
    });
    document.querySelectorAll(".modal-overlay").forEach(function (overlay) {
      overlay.addEventListener("click", function (e) {
        if (e.target === overlay) overlay.hidden = true;
      });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        document.querySelectorAll(".modal-overlay").forEach(function (o) { o.hidden = true; });
      }
    });

    highlightSidebar();
    fillUsername();

    if (document.getElementById("gauge-cpu")) {
      refreshSystem();
      setInterval(refreshSystem, 5000);
    }
  });

  /* 暴露给各页面脚本 */
  window.MBot = {
    api: api,
    csrfToken: csrfToken,
    csrfHeaders: csrfHeaders,
    toast: toast,
    copyText: copyText,
    escapeHtml: escapeHtml,
    timeAgo: timeAgo,
    formatTime: formatTime,
    formatRate: formatRate,
    formatBytesRate: formatBytesRate,
    openModal: openModal,
    closeModal: closeModal,
    confirmDialog: confirmDialog,
    confirmHostKey: confirmHostKey,
    promptPassword: promptPassword,
    reauthenticate: reauthenticate,
    withReauth: withReauth,
    createBackupDialog: createBackupDialog,
    defaultBackupName: defaultBackupName,
    backupBootVolume: backupBootVolume,
    logout: logout,
    // 前端缓存（Map + TTL + 按前缀清除）
    cacheGet: cacheGet,
    cacheSet: cacheSet,
    cacheClear: cacheClear,
    cachedApi: cachedApi,
    CACHE_DEFAULT_TTL_MS: CACHE_DEFAULT_TTL_MS,
    // 账号（profile）切换
    PROFILE_KEY: PROFILE_KEY,
    getProfile: getProfile,
    setProfile: setProfile,
    loadProfiles: loadProfiles,
    fillProfileSelect: fillProfileSelect,
    withProfile: withProfile,
    // 工作区域（region）切换（多区订阅账号的二级菜单）
    REGION_KEY: REGION_KEY,
    getRegion: getRegion,
    setRegion: setRegion,
    profileRegions: profileRegions,
    fillRegionSelect: fillRegionSelect,
  };
})();
