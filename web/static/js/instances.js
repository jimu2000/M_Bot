/* 实例管理逻辑：M_Bot 风格卡片布局（每台实例一张卡片）、启动/停止/重启/
   终止（含保留启动盘）、批量操作、改名、重装、串行控制台、IP 管理弹窗
   （换 IP / 附加 IPv6 / 删除 IPv6）、启动盘弹窗（详情 + 扩容）、
   升降配、尝试修复、实例详情弹窗 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var instances = [];
  var volumesByInstance = {};  // Boot volumes: instance id -> /api/volumes entry (used by card rendering). 启动盘：实例 id -> /api/volumes 条目（卡片显示用）。
  var domainsByInstance = {};  // Bound domains by instance id -> [{fqdn, proxied}] (card domain row under the public IP). 绑定域名：实例 id -> [{fqdn, proxied}]（卡片公网 IP 下方域名行）。
  var domainCfStatus = "loading";  // loading | ok | partial | not_configured | error: unknown must never render as unbound. 域名查询状态：查不到（非 ok/partial）显示未知，绝不假装未绑定。
  var selected = {};
  var currentProfile = null;
  var currentRegion = null;  // Current working region, restored by fillRegionSelect (only multi-region accounts have the second dropdown). 当前工作区域，由 fillRegionSelect 恢复（多区账号才有二级下拉）。
  var loading = true;  // While loading, the card area shows placeholders instead of flashing stale data. 加载中时卡片区显示占位，不闪旧数据。
  var terminateTarget = null;
  var terminatePreserve = false;
  var renameTarget = null;
  var ddTarget = null;
  var changeIpTarget = null;
  var ipTarget = null;
  var bootVolumeTarget = null;  // Boot-volume modal's current instance {instance, volumeId, size}. 启动盘弹窗当前实例 {instance, volumeId, size}。
  var resizeTarget = null;
  var detailTarget = null;  // Detail modal's current instance {id, name, state}. 详情弹窗当前实例 {id, name, state}。
  var bootswapTarget = null;
  var bootswapSelected = null;
  var bootBackupDelTarget = null;
  var detailLoadSeq = 0;  // Detail-load sequence: guards against out-of-order responses when the user opens another instance's detail while one is still loading. 详情加载序号：用户快速连点两个实例时，旧请求的回包不再覆盖新弹窗。
  // S2（2026-11-29 审计）：详情/卡片不再持有明文密码——GET 密码接口只返回
  // has_root_password 布尔；密码只在创建当次显示一次，之后靠服务端凭据库直连。
  var cardPasswords = {};  // Has-root-password by instance id (true = saved, null = none saved, absent = not yet fetched). 卡片密码是否已存（true = 已存，null = 未存，没有这项 = 还没查）。密码明文绝不进前端内存。
  var pwEditing = {};  // Card password edit mode by instance id (true while the cell shows an input instead of ••••••••/未保存). 卡片密码编辑态（true 时格子显示输入框而不是 ••••••••/未保存）。
  var pwDraft = {};    // Draft password text typed in the card input, kept across re-renders so a list refresh does not wipe what the user typed. 卡片密码草稿（重渲染也不丢已输入的文字）。
  var cpuRefreshTimer = null;  // Timer for the delayed CPU-model refetch (at most one refetch per load round). CPU 型号延迟补拉的定时器（每轮只补拉一次）。
  var consoleCommand = "";
  var consoleTarget = null;
  var changeIpTasks = {};  // instance id -> { taskId: string|null, status: "pending"|"running" } for in-card change-IP badges. 换 IP 运行态：实例 ID -> 任务 ID/状态，用于卡片徽章和停止入口。
  var changeIpStopToasted = {};  // task id -> true：同一个 stopped 终态只 toast 一次（弹框确认流程与任务轮询都可能看到它）。

  // Short i18n lookup with a Chinese fallback (used for card buttons and action toasts, which are built in JS and must follow the language switch). 简短 i18n 取值（中文兜底；卡片按钮与操作提示在 JS 里拼，必须跟随语言切换）。
  function tr(key, fallback, vars) {
    return window.MBotI18n ? window.MBotI18n.t(key, vars) : fallback;
  }

  // True when the UI is in English (for language-aware punctuation: enumeration/colon separators). 界面是英文时为真（语言相关标点：枚举/冒号分隔符）。
  function isEn() {
    return !!(window.MBotI18n && window.MBotI18n.getLang && window.MBotI18n.getLang() === "en");
  }

  function batchLabel(action) {
    if (action === "start") return tr("instances.batch_start", "▶️ 批量开机");
    if (action === "stop") return tr("instances.batch_stop", "⏹️ 批量停止");
    if (action === "restart") return tr("instances.batch_restart", "🔄 批量重启");
    if (action === "terminate") return tr("instances.batch_terminate", "🗑️ 批量删除");
    return action;
  }

  // Field normalization: the backend returns panel shapes (camelCase) {id, name, publicIp, shape, state, ocpus, memoryInGBs, region, timeCreated}; during the transition both old and new fields are written, and new fields win here with old ones as fallback. 字段归一化：后端返回面板形状（camelCase）{id, name, publicIp, shape, state, ocpus, memoryInGBs, region, timeCreated}，过渡期同时双写旧字段，这里优先认新字段，旧字段作兜底。
  // Note: the list only contains RUNNING instances. 注意：列表只含 RUNNING 实例。
  function norm(inst) {
    return {
      id: inst.id,
      name: inst.name || inst["display-name"] || inst.display_name || "—",
      shape: inst.shape || "—",
      state: inst.state || inst["lifecycle-state"] || "",
      ocpus: inst.ocpus != null ? inst.ocpus
        : (inst["shape-config"] && inst["shape-config"].ocpus),
      memory_gb: inst.memoryInGBs != null ? inst.memoryInGBs
        : (inst.memory_gb != null ? inst.memory_gb
        : (inst["shape-config"] && inst["shape-config"]["memory-in-gbs"])),
      public_ip: inst.publicIp || inst["public-ip"] || inst.public_ip || null,
      created: inst.timeCreated || inst["time-created"] || inst.time_created || null,
      cpuModel: inst.cpuModel || inst.cpu_model || inst["cpu-model"] || null,
      cpuModelError: inst.cpuModelError || inst.cpu_model_error || null,
      osVersion: inst.osVersion || inst.os_version || null,
      sshPort: inst.sshPort != null ? inst.sshPort : null,
      watchdog: inst.watchdog || null,
    };
  }

  // State badge: always the OCI state code (STOPPED / STOPPING / RUNNING …) in both languages, so the card matches the OCI-style states shown elsewhere on the panel. The cloud report keeps its Chinese labels (v2.0 decision); only the instance cards use raw codes. 状态徽标：中英文都显示 OCI 原始状态码（STOPPED / STOPPING / RUNNING…），与面板其他英文状态一致；云报告仍用中文（v2.0 决定），只有实例卡片用原始码。
  function stateBadge(state) {
    var s = (state || "").toUpperCase();
    var label = s || "—";
    if (s === "RUNNING") return '<span class="badge badge-green">' + MBot.escapeHtml(label) + "</span>";
    if (s === "STOPPED") return '<span class="badge badge-gray">' + MBot.escapeHtml(label) + "</span>";
    if (s === "TERMINATED") return '<span class="badge badge-red">' + MBot.escapeHtml(label) + "</span>";
    return '<span class="badge badge-amber">' + MBot.escapeHtml(label || "—") + "</span>";
  }

  function changeIpInstanceId(task) {
    var detail = String(task.detail || "");
    var match = detail.match(/实例\s+(\S+)\s+换公网 IP/);
    if (match) return match[1];
    var label = String(task.label || "");
    match = label.match(/换 IP ·\s*(\S+)/);
    return match ? match[1] : null;
  }

  function changeIpBadge(instId) {
    var entry = changeIpTasks[String(instId)];
    if (!entry) return "";
    var esc = MBot.escapeHtml;
    var label = tr("instances.change_ip_running", "正在更换…");
    var stopButton = entry.taskId
      ? '<button type="button" class="btn btn-sm" data-act="stop-change-ip">' + esc(tr("instances.change_ip_stop", "停止更换")) + "</button>"
      : "";
    return '<span class="badge badge-amber change-ip-badge"><span class="spinner" aria-hidden="true"></span> ' + esc(label) + " " + stopButton + "</span>";
  }

  function clearChangeIp(instId) {
    delete changeIpTasks[String(instId)];
    render();
  }

  // "已停止更换" toast 只报一次：弹框确认流程与任务轮询都可能看到
  // 同一个 stopped 终态，用 taskId 去重，避免重复 toast。
  function toastStoppedOnce(taskId, ip, count) {
    var key = String(taskId || "");
    if (!key || changeIpStopToasted[key]) return;
    changeIpStopToasted[key] = true;
    MBot.toast(tr("instances.change_ip_stopped", "已停止更换，当前 IP 是 " + (ip || "—") + "（已尝试 " + (count || 0) + " 次）", { ip: ip || "—", count: count || 0 }), "info");
  }

  async function stopChangeIp(instId) {
    var entry = changeIpTasks[String(instId)];
    if (!entry) return;
    if (!entry.taskId) {
      // 任务 ID 还在定位（主请求刚发出、任务记录还没查到）：停止按钮
      // 是摆设，明确告诉用户稍后再点，不要含糊地报“正在更换”。
      MBot.toast(tr("instances.change_ip_locating", "正在定位换 IP 任务，请稍后再点…"), "info");
      return;
    }
    try {
      await MBot.api("/api/tasks/" + encodeURIComponent(entry.taskId) + "/cancel", { method: "POST" });
      // 不在这里 toast：循环还没停（只置了停止信号），等任务真正
      // 变 cancelled 后由轮询 / 确认流程统一报一次。
    } catch (err) {
      var msg = String((err && err.message) || "");
      if (msg.indexOf("已结束") !== -1) {
        MBot.toast(tr("instances.change_ip_not_running", "没有正在进行的换 IP，无需停止。"), "info");
      } else {
        MBot.toast(tr("instances.change_ip_stop_failed", "停止失败：" + msg, { error: msg }), "error");
      }
    }
  }

  async function pollChangeIpTask(instId, taskId) {
    var entry = changeIpTasks[String(instId)];
    if (!entry || entry.taskId !== taskId) return;
    var task;
    try {
      var data = await MBot.api("/api/tasks/" + encodeURIComponent(taskId));
      task = data.task || data;
    } catch (err) {
      setTimeout(function () { pollChangeIpTask(instId, taskId); }, 1500);
      return;
    }
    var status = task.status;
    entry.status = status;
    if (status === "pending" || status === "running") {
      setTimeout(function () { pollChangeIpTask(instId, taskId); }, 1500);
      return;
    }
    clearChangeIp(instId);
    MBot.cacheClear("inst:");
    await loadInstances();
    if (status === "cancelled") {
      var result = task.result || {};
      toastStoppedOnce(taskId, result.new_ip || result.current_ip, result.attempts);
    } else if (status === "failed") {
      MBot.toast(tr("instances.ip_change_failed", "换 IP 任务失败"), "error");
    }
  }

  async function loadActiveChangeIpTasks() {
    var data;
    try {
      /* 摘要列表：运行中任务全回，只需 kind/status/detail/label。 */
      data = await MBot.api("/api/tasks?limit=100");
    } catch (err) {
      return;
    }
    var tasks = data.tasks || [];
    var next = {};
    tasks.forEach(function (task) {
      if (task.kind !== "change-ip") return;
      if (task.status !== "pending" && task.status !== "running") return;
      var instId = changeIpInstanceId(task);
      if (!instId) return;
      next[String(instId)] = { taskId: task.id, status: task.status };
      pollChangeIpTask(String(instId), task.id);
    });
    changeIpTasks = next;
    render();
  }

  async function resolvePendingChangeIpTask(instId) {
    for (var attempt = 0; attempt < 10; attempt += 1) {
      var entry = changeIpTasks[String(instId)];
      if (!entry || entry.taskId) return;
      await new Promise(function (resolve) { setTimeout(resolve, 500); });
      try {
        var data = await MBot.api("/api/tasks?limit=100");
        var tasks = data.tasks || [];
        var match = tasks.find(function (task) {
          return task.kind === "change-ip"
            && (task.status === "pending" || task.status === "running")
            && changeIpInstanceId(task) === instId;
        });
        if (match) {
          entry = changeIpTasks[String(instId)];
          if (entry && !entry.taskId) {
            entry.taskId = match.id;
            render();
            var stopBtn = document.getElementById("btn-stop-change-ip");
            if (stopBtn && changeIpTarget && String(changeIpTarget.id) === String(instId)) stopBtn.disabled = false;
            pollChangeIpTask(instId, match.id);
          }
          return;
        }
      } catch (err) {
        // 任务列表暂时不可用时继续等待，直到主请求返回后清理本地态。
      }
    }
  }

  function resetChangeIpModal() {
    var status = document.getElementById("change-ip-status");
    var note = document.getElementById("change-ip-close-note");
    var stopBtn = document.getElementById("btn-stop-change-ip");
    var confirmBtn = document.getElementById("btn-confirm-change-ip");
    if (status) status.hidden = true;
    if (note) note.hidden = true;
    if (stopBtn) { stopBtn.hidden = true; stopBtn.disabled = true; }
    if (confirmBtn) {
      confirmBtn.disabled = false;
      confirmBtn.textContent = tr("instances.confirm_change_ip", "确认换 IP");
    }
  }

  function showChangeIpRunning(instId) {
    var status = document.getElementById("change-ip-status");
    var note = document.getElementById("change-ip-close-note");
    var stopBtn = document.getElementById("btn-stop-change-ip");
    var confirmBtn = document.getElementById("btn-confirm-change-ip");
    var entry = changeIpTasks[String(instId)];
    if (status) status.hidden = false;
    if (note) note.hidden = false;
    if (stopBtn) {
      stopBtn.hidden = false;
      stopBtn.disabled = !(entry && entry.taskId);
    }
    if (confirmBtn) confirmBtn.disabled = true;
  }

  // E2.1.Micro is followed by "永久免费" (permanently free). E2.1.Micro 后面加“永久免费”。
  function fmtShape(shape) {
    if (shape === "VM.Standard.E2.1.Micro" || shape === "E2.1.Micro") {
      return shape + tr("instances.e2_free", "永久免费");
    }
    return shape;
  }

  // CPU model display: A1 always shows the free-tier label (the chip is Ampere Altra on every A1, so the quota note is what matters); any other shape shows the measured model, and "未检测" when not yet measured. Never assume a model: an unverified E2 may be 7742/7551 (the grabber keeps unverified machines instead of releasing them), so a hardcoded "AMD EPYC 7J13" fallback would display a wrong model. CPU 型号显示：A1 一律显示免费额度标注（A1 的芯片都是 Ampere Altra，重要的是配额信息）；其他形状显示实测型号，没测到显示“未检测”。绝不假设型号：没验明的 E2 可能是 7742/7551（抢机时查不到型号会暂留而不是释放），写死回落 “AMD EPYC 7J13” 会显示错误的型号。A1 形状用精确匹配（VM.STANDARD.A1 或裸 "A1"），不含 "A1" 子串的形状不算 A1；型号先过 normalizeCpuModel，脏数据（空白、Unknown、N/A 等）一律按未检测处理。
  function normalizeCpuModel(model) {
    if (typeof model !== "string") return null;
    var value = model.trim();
    if (!value) return null;
    var invalid = ["unknown", "n/a", "na", "none", "null", "undefined",
                   "not detected", "未检测"];
    if (invalid.indexOf(value.toLowerCase()) !== -1) return null;
    return value;
  }

  function isA1Shape(shape) {
    var s = String(shape || "").trim().toUpperCase();
    return s === "A1" || /^VM\.STANDARD\.A1(?:\.|$)/.test(s);
  }

  function cpuModelLabel(model, shape, error) {
    var normalized = normalizeCpuModel(model);
    if (normalized) {
      return isA1Shape(shape)
        ? normalized + " (" + tr("instances.cpu_a1_free", "A1配额内免费") + ")"
        : normalized;
    }
    if (error) {
      return (isEn() ? "Detection failed (" : "检测失败（") + error + ")";
    }
    if (isA1Shape(shape)) return tr("instances.cpu_a1_free", "A1配额内免费");
    return tr("instances.not_detected", "未检测");
  }

  function bootVolumeCell(inst) {
    var esc = MBot.escapeHtml;
    var vol = volumesByInstance[String(inst.id)];
    if (!vol) return "—";
    var size = vol.sizeInGBs != null ? vol.sizeInGBs + " GB" : "—";
    var vpu = vol.vpusPerGB != null ? " · VPU " + vol.vpusPerGB : "";
    var state = (vol.lifecycleState || vol["lifecycle-state"] || "").toUpperCase();
    var stateHtml = "";
    if (state === "AVAILABLE") {
      var availLabel = window.MBotI18n ? window.MBotI18n.volumeStateLabel(state) : state;
      stateHtml = '<span class="badge badge-green">' + esc(availLabel) + "</span>";
    } else if (state) {
      var otherLabel = window.MBotI18n ? window.MBotI18n.volumeStateLabel(state) : state;
      stateHtml = '<span class="badge badge-amber">' + esc(otherLabel) + "</span>";
    }
    var attachedHtml = vol.attached
      ? '<span class="badge badge-blue">' + esc(tr("instances.attached", "已附加")) + "</span>" : "";
    return '<span class="tag-chip">' + esc(size + vpu) + "</span> "
      + stateHtml + " " + attachedHtml;
  }

  function selectedIds() {
    return Object.keys(selected);
  }

  function selectedInstances() {
    return instances.filter(function (raw) {
      return Object.prototype.hasOwnProperty.call(selected, String(raw.id));
    });
  }

  function updateBatchBar() {
    var count = selectedIds().length;
    var batchEl = document.getElementById("batch-count");
    batchEl.textContent = window.MBotI18n
      ? window.MBotI18n.t("instances.selected", { n: count })
      : "已选 " + count + " 台";
    var buttons = document.querySelectorAll("[data-batch]");
    buttons.forEach(function (btn) { btn.disabled = count === 0; });
    var selectAll = document.getElementById("select-all");
    if (selectAll) {
      selectAll.checked = instances.length > 0 && count === instances.length;
    }
  }


  // Card domain row (right under the public IP): bound domains all
  // listed as links with a copy button; unbound shows 未绑定 plus a
  // bind entry jumping to /domains preselecting this instance;
  // unknown (CF not configured / query failed) is shown as unknown,
  // never as unbound. 卡片域名行（公网 IP 正下方）：已绑定全列
  // （可点开 + 复制），未绑定显示「未绑定」+「绑定域名」入口跳
  // /domains 预选本实例；查不到明确显示未知，不假装未绑定。
  function domainCell(inst) {
    var esc = MBot.escapeHtml;
    if (!inst.public_ip) return "—";
    var domains = domainsByInstance[String(inst.id)] || [];
    if (domains.length) {
      var html = domains.map(function (d) {
        var fqdn = String(d.fqdn || "");
        // Only linkify a well-formed hostname; anything else from the
        // DNS data renders as plain text (no href injection).
        // 只给合法主机名做链接，DNS 数据里其他形状只当纯文本显示。
        var label = fqdn.length <= 253 && /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/i.test(fqdn)
          ? '<a class="mono" href="https://' + esc(fqdn) +
            '" target="_blank" rel="noopener noreferrer">' + esc(fqdn) +
            "</a>"
          : '<span class="mono">' + esc(fqdn) + "</span>";
        return '<span class="instance-domain-item">' + label +
          '<button type="button" class="copy-btn" data-copy="' +
          esc(fqdn) + '" data-copy-label="' +
          esc(tr("instances.detail_domain", "域名")) + '" title="' +
          esc(tr("instances.domain_copy", "复制域名")) + '">⧉</button>' +
          "</span>";
      }).join("");
      if (domainCfStatus === "partial") {
        html += '<span class="instance-domain-note">' +
          esc(tr("instances.domain_partial",
                 "（部分 Zone 查询失败，可能不完整）")) + "</span>";
      }
      return html;
    }
    if (domainCfStatus === "loading") {
      return '<span class="instance-domain-note">' +
        esc(tr("instances.domain_loading", "查询中…")) + "</span>";
    }
    if (domainCfStatus !== "ok" && domainCfStatus !== "partial") {
      return '<span class="instance-domain-unknown">' +
        esc(tr("instances.domain_unknown", "未知（查不到绑定关系）")) +
        "</span>";
    }
    var href = "/domains?instance=" + encodeURIComponent(inst.id) +
      (currentProfile ? "&profile=" +
        encodeURIComponent(currentProfile) : "") +
      (currentRegion ? "&region=" +
        encodeURIComponent(currentRegion) : "");
    return '<span class="instance-domain-note">' +
      esc(tr("instances.domain_unbound", "未绑定")) + "</span>" +
      '<a class="btn btn-sm" href="' + esc(href) + '">' +
      esc(tr("instances.domain_bind_btn", "绑定域名")) + "</a>";
  }

  // Domain bindings for the cards: one batch request reusing the
  // /domains overview backend, fired after the list renders so it
  // never slows the list down; cachedApi keeps repeat visits cheap.
  // 卡片域名绑定：复用 /domains 一览后端一次批量拉，列表渲染后
  // 异步发，不堵列表加载；走前端缓存，重复进页不重复扫。
  async function loadDomainBindings(force) {
    var profileAtStart = currentProfile;
    var regionAtStart = currentRegion;
    try {
      var url = MBot.withProfile("/api/domains/bindings",
                                 currentProfile, currentRegion);
      var data = await MBot.cachedApi(
        "dom:bindings:" + (currentProfile || "DEFAULT") + ":" +
          (currentRegion || ""), url, !!force);
      if (profileAtStart !== currentProfile ||
          regionAtStart !== currentRegion) return;
      domainsByInstance = {};
      (data.bindings || []).forEach(function (entry) {
        var iid = entry.instance && entry.instance.id;
        if (iid) domainsByInstance[String(iid)] = entry.domains || [];
      });
      domainCfStatus = data.cf_status || "ok";
    } catch (err) {
      if (profileAtStart !== currentProfile ||
          regionAtStart !== currentRegion) return;
      domainCfStatus = "error";
    }
    if (!loading) render();
  }

  function render() {
    var esc = MBot.escapeHtml;
    var grid = document.getElementById("instance-grid");
    var empty = document.getElementById("instance-empty");
    if (loading) {
      grid.innerHTML = '<p class="instance-loading">' + esc(tr("instances.loading", "加载中…")) + "</p>";
      empty.hidden = true;
      updateBatchBar();
      return;
    }
    empty.hidden = instances.length !== 0;
    if (instances.length === 0) {
      grid.innerHTML = "";
      updateBatchBar();
      return;
    }
    grid.innerHTML = instances.map(function (raw) {
      var esc = MBot.escapeHtml;
      var inst = norm(raw);
      var state = (inst.state || "").toUpperCase();
      var running = state === "RUNNING";
      var stopped = state === "STOPPED";
      var ip = inst.public_ip || "—";
      var ipCell = inst.public_ip
        ? '<span class="mono">' + esc(ip) + '</span> ' +
          '<button type="button" class="copy-btn" data-copy="' + esc(ip) + '" title="' + esc(tr("instances.copy_ip", "复制 IP")) + '">⧉</button>'
        : "—";
      // Card password cell: cardPasswords holds only whether a password
      // is saved (true = saved, null = none, absent = not yet fetched).
      // The cell never shows the real password, only ••••••••.
      // In edit mode (pwEditing) the cell becomes an input + save/cancel so
      // an old machine without a saved password can be filled in, and a
      // saved one can be modified; the draft survives re-renders via pwDraft.
      // 卡片密码格：cardPasswords 按实例存（字符串 = 已存，null = 查过没存，
      // 没有这项 = 还没查）。格子永远不显示真密码，只显示 ••••••••。
      // 编辑态（pwEditing）时格子变输入框 + 保存/取消：没存密码的老机器可
      // 补填，已存的可修改；草稿放 pwDraft，重渲染也不丢。
      var pwState = cardPasswords[String(inst.id)];
      var pwEditingNow = !!pwEditing[String(inst.id)];
      // No password saved: show the input + Save directly (no extra click).
      // The saved password enables one-click SSH and rescue, so an old
      // machine without one should invite the user to fill it in right
      // here. 没存密码时直接显示输入框 + 保存，不用先点 ✎：填了密码才能
      // 直连 SSH 和救机，老机器没存密码就该在这里直接补填。
      var pwNoSaved = (pwState === null);
      var pwCell;
      if (pwEditingNow || pwNoSaved) {
        var pwDraftText = pwDraft[String(inst.id)] || "";
        // The input is never prefilled with the saved password: the real
        // password stays in memory only and must never appear in the DOM
        // (not even as an input value). Saved password -> placeholder asks
        // for a new one; no saved password -> placeholder asks to fill one in.
        // 输入框永不预填已存密码：真密码只放内存，绝不进 DOM（连 input 的
        // value 里都不能出现）。已存密码时占位提示输新密码，未存时提示补填。
        var pwPlaceholder = (pwState === true)
          ? tr("instances.password_new_placeholder", "输入新密码")
          : tr("instances.password_placeholder", "输入SSH连接密码");
        pwCell = '<input type="password" class="pw-input" data-password-input="' + esc(inst.id) + '" value="' + esc(pwDraftText) + '" placeholder="' + esc(pwPlaceholder) + '" autocomplete="off">' +
          '<button type="button" class="btn btn-sm btn-primary" data-act="save-password">' + esc(tr("instances.save_password", "保存")) + '</button>' +
          // Cancel only when editing a saved password (there is a display to
          // go back to); the no-password input has nothing to cancel to.
          // 只有改已存密码时才有取消（能回到掩码显示）；没存密码的输入框
          // 没有可回退的显示，就不放取消。
          (pwEditingNow ? '<button type="button" class="btn btn-sm" data-act="cancel-password">' + esc(tr("instances.cancel", "取消")) + '</button>' : '');
      } else {
        var pwText = (pwState === true) ? "••••••••" : "—";
        // Edit / delete buttons: show once the password was fetched
        // (saved = modify or delete the stored copy); hide while not yet
        // fetched. No-password machines already show the input above, so
        // they need no buttons here. The value row is flex-wrap, so the
        // two buttons sit after the mask on wide cards and wrap to the
        // next line on narrow ones.
        // 编辑/删除按钮：查到已存密码后显示（改或删存的那份）；还没查到时
        // 隐藏。没存密码的机器上面已经直接显示输入框，这里不需要按钮。
        // 密码格是 flex-wrap，宽卡按钮跟在掩码后面、窄卡自动换行。
        var pwBtnHidden = (pwState === undefined);
        // No copy button: the password is shown only once, at creation
        // (S2); the saved state is only a mask here.
        // 没有复制按钮：密码只在创建时显示一次（S2），这里只有掩码。
        pwCell = '<span class="mono">' + pwText + '</span>' +
          '<button type="button" class="btn btn-sm" data-act="edit-password"' + (pwBtnHidden ? " hidden" : "") + '>' + esc(tr("instances.edit_password_btn", "编辑密码")) + '</button>' +
          '<button type="button" class="btn btn-sm btn-danger" data-act="delete-password"' + (pwBtnHidden ? " hidden" : "") + '>' + esc(tr("instances.delete_password", "删除密码")) + '</button>';
      }
      var spec = (inst.ocpus != null && inst.memory_gb != null)
        ? inst.ocpus + " OCPU / " + inst.memory_gb + " GB" : "—";
      var created = inst.created ? esc(MBot.formatTime(inst.created)) : "—";
      // Button matrix (fixed order): power off/on, restart, SSH, rename, resize, repair, reset image, IP management, boot volume, delete, delete (keep boot volume). 按钮矩阵（固定顺序）：停止/启动、重启、SSH、重命名、升降级、修复、重置镜像、IP 管理、启动盘、删除、删除（保留启动盘）。串行控制台已挪到卡片顶部蓝条（ssh串行控制台），见下面的 instance-ssh 按钮。
      // Power/restart follow the instance state; resize only shows for A1.Flex. 启停/重启按状态显示；升降级只对 A1.Flex 显示。
      var actions = "";
      if (stopped) actions += '<button type="button" class="btn btn-sm btn-primary" data-act="start">' + esc(tr("instances.start", "启动")) + "</button>";
      if (running) {
        actions += '<button type="button" class="btn btn-sm" data-act="stop">' + esc(tr("instances.stop", "停止")) + "</button>";
        actions += '<button type="button" class="btn btn-sm" data-act="restart">' + esc(tr("instances.restart", "重启")) + "</button>";
      }
      actions += '<button type="button" class="btn btn-sm" data-act="ssh">SSH</button>';
      actions += '<button type="button" class="btn btn-sm" data-act="rename">' + esc(tr("instances.rename_btn", "重命名")) + "</button>";
      if (inst.shape === "VM.Standard.A1.Flex") {
        actions += '<button type="button" class="btn btn-sm" data-act="resize">' + esc(tr("instances.resize_btn", "升降级")) + "</button>";
      }
      actions += '<button type="button" class="btn btn-sm" data-act="repair">' + esc(tr("instances.repair_btn", "修复")) + "</button>";
      if (document.getElementById("dd-modal")) actions += '<button type="button" class="btn btn-sm" data-act="dd">' + esc(tr("instances.dd_btn", "一键DD")) + "</button>";
      actions += '<button type="button" class="btn btn-sm" data-act="ip-manage">' + esc(tr("instances.ip_manage", "IP 管理")) + "</button>";
      actions += '<button type="button" class="btn btn-sm" data-act="boot-volume">' + esc(tr("instances.boot_volume", "启动盘")) + "</button>";
      actions += '<button type="button" class="btn btn-sm btn-danger" data-act="terminate">' + esc(tr("instances.delete_btn", "删除")) + "</button>";
      actions += '<button type="button" class="btn btn-sm" data-act="terminate-keep">' + esc(tr("instances.delete_keep_btn", "删除（保留启动盘）")) + "</button>";
      var checked = Object.prototype.hasOwnProperty.call(selected, String(inst.id))
        ? " checked" : "";
      return (
        '<article class="card instance-card" data-instance-id="' + esc(inst.id) + '">' +
          '<div class="instance-card-head">' +
            '<input type="checkbox" class="row-select" data-select="' + esc(inst.id) + '"' + checked + ' aria-label="' + esc(tr("instances.select_instance", "选择实例")) + '">' +
            '<button type="button" class="name-btn instance-card-name" data-act="detail" title="' + esc(tr("instances.view_detail", "查看详情")) + '">' + esc(inst.name) + "</button>" +
            '<button type="button" class="instance-card-detail-link" data-act="detail" title="' + esc(tr("instances.view_detail", "查看详情")) + '">' + esc(tr("instances.view_detail_link", "(查看实例详情)")) + "</button>" +
            stateBadge(inst.state) +
            changeIpBadge(inst.id) +
          "</div>" +
          '<div class="instance-meta">' +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_public_ip", "公网 IP")) + '</span><span class="instance-meta-value">' + ipCell + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_domain", "域名")) + '</span><span class="instance-meta-value">' + domainCell(inst) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_root_password", "SSH连接密码")) + '</span><span class="instance-meta-value">' + pwCell + '</span></div>' +
            '<div class="instance-meta-row"><span class="instance-meta-label">Shape</span><span class="instance-meta-value mono">' + esc(fmtShape(inst.shape)) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_cpu", "CPU 型号")) + '</span><span class="instance-meta-value mono" data-cpu-model="1">' + esc(cpuModelLabel(inst.cpuModel, inst.shape, inst.cpuModelError)) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_os", "系统版本")) + '</span><span class="instance-meta-value mono">' + esc(inst.osVersion || tr("instances.not_detected", "未检测")) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_spec", "规格")) + '</span><span class="instance-meta-value">' + esc(spec) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.boot_volume", "启动盘")) + '</span><span class="instance-meta-value">' + bootVolumeCell(inst) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_ssh_port", "SSH 端口")) + '</span><span class="instance-meta-value mono">' + esc(inst.sshPort ? String(inst.sshPort) : tr("instances.ssh_port_unrecorded", "未记录（改过自定义端口请设置）")) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_watchdog", "流量看门狗")) + '</span><span class="instance-meta-value">' + esc(inst.watchdog ? (isEn() ? inst.watchdog.label_en : inst.watchdog.label_zh) : tr("instances.watchdog_not_checked", "看门狗：未检测")) + "</span></div>" +
            '<div class="instance-meta-row"><span class="instance-meta-label">' + esc(tr("instances.detail_created", "创建时间")) + '</span><span class="instance-meta-value">' + created + "</span></div>" +
          "</div>" +
          '<button type="button" class="btn btn-primary instance-ssh" data-act="console">' + esc(tr("instances.console_btn", "⌨️ ssh串行控制台")) + "</button>" +
          '<div class="instance-actions">' + actions + "</div>" +
        "</article>"
      );
    }).join("");
    updateBatchBar();
  }

  // Load the instance list (instance requests bypass the frontend cache and re-fetch on every page entry: the CPU model is only detected after the backend receives its first request, so a cached old empty value would leave cards stuck on "not detected"; the backend's 30s server cache is protection enough. force=true also sends refresh=1 to bypass the server cache). The backend fetches public IPs in parallel; the first load takes ~3-5s. 加载实例列表（实例请求不走前端缓存，每次进页重新拉：CPU 型号是后端收到第一次请求后才触发检测的，缓存里的旧空值会让卡片一直显示“未检测”；后端 30 秒服务端缓存已足够保护。force=true 时再带 refresh=1 绕过服务端缓存）。后端并行取公网 IP，首次约 3-5 秒。
  // The instance and boot-volume requests go out in parallel (boot volumes reuse the volumes page's "vol:list:" cache key) and volumes are joined onto cards by instanceId; a volume fetch failure degrades (cards show "—") without affecting the instance list. Results arriving while switching account/region are discarded, never overwriting new data. 实例与启动盘两个请求并行发（启动盘复用 volumes 页的 "vol:list:" 缓存键），启动盘按 instanceId 拼到卡片上；启动盘拉取失败时降级（卡片显示"—"），不影响实例列表。切账号/区域期间旧请求的结果直接丢弃，不覆盖新数据。
  async function loadInstances(force) {
    if (cpuRefreshTimer) {
      clearTimeout(cpuRefreshTimer);
      cpuRefreshTimer = null;
    }
    var profileAtStart = currentProfile;
    var regionAtStart = currentRegion;
    if (force) {
      loading = true;
      render();
    }
    try {
      var url = MBot.withProfile("/api/instances", currentProfile, currentRegion);
      url += (url.indexOf("?") === -1 ? "?" : "&") + "state=all";
      if (force) url += "&refresh=1";
      var volUrl = MBot.withProfile("/api/volumes", currentProfile, currentRegion);
      if (force) volUrl += (volUrl.indexOf("?") === -1 ? "?" : "&") + "refresh=1";
      var volPromise = MBot.cachedApi("vol:list:" + (currentProfile || "DEFAULT") + ":" + (currentRegion || ""), volUrl, !!force).catch(function () { return null; });
      var data = await MBot.api(url);
      if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
      instances = data.instances || [];
      var volData = await volPromise;
      if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
      volumesByInstance = {};
      if (volData) {
        (volData.volumes || []).forEach(function (v) {
          var iid = v.instanceId || v["instance-id"];
          if (iid && !volumesByInstance[String(iid)]) {
            volumesByInstance[String(iid)] = v;
          }
        });
      }
      var alive = {};
      instances.forEach(function (raw) { alive[String(raw.id)] = true; });
      Object.keys(selected).forEach(function (id) {
        if (!alive[id]) delete selected[id];
      });
      loading = false;
      render();
      loadDomainBindings(force);
      scheduleCpuRefresh();
      refreshCardPasswords();
      loadActiveChangeIpTasks();
    } catch (err) {
      if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
      loading = false;
      document.getElementById("instance-grid").innerHTML =
        '<p class="instance-error">' + MBot.escapeHtml(tr("instances.load_failed", "加载失败：")) +
        MBot.escapeHtml(err.message) + "</p>";
      document.getElementById("instance-empty").hidden = true;
    }
  }

  // Delayed CPU-model refetch: the backend only starts CPU detection (SSH /proc/cpuinfo, 1-3s) when it receives the first list request, so cpuModel is still empty then; refetch after 5s from the lightweight cache-only endpoint GET /api/instances/cpu-models (no OCI calls, <100ms) and update only the CPU text on cards, without a full re-render. Previously this re-fetched the whole instance list with refresh=1 (another full OCI round trip, 3-5s) on every page load. At most one refetch per load round (undetectable machines are not re-polled), and the old timer is cleared in loadInstances when switching account/region. CPU 型号延迟补拉：后端收到第一次列表请求时才触发 CPU 检测（SSH 查 /proc/cpuinfo，要 1-3 秒），当时返回的 cpuModel 还是空；5 秒后调轻量接口 GET /api/instances/cpu-models（只读缓存，不调 OCI，百毫秒内）补拉，只更新卡片上的 CPU 型号文字，不整页重绘。以前是带 refresh=1 重拉整个实例列表（又一轮 OCI 查询，3–5 秒），每进一次页面就多一次。每轮列表加载只补拉一次（检测不到的机器不再反复刷），切账号/区域后旧定时器在 loadInstances 里清掉。
  function scheduleCpuRefresh() {
    if (cpuRefreshTimer) return;
    var missing = instances.some(function (inst) { return !inst.cpuModel; });
    if (!missing) return;
    cpuRefreshTimer = setTimeout(function () {
      cpuRefreshTimer = null;
      refreshCpuModels();
    }, 5000);
  }

  async function refreshCpuModels() {
    var profileAtStart = currentProfile;
    var regionAtStart = currentRegion;
    try {
      var data = await MBot.api(MBot.withProfile("/api/instances/cpu-models", currentProfile, currentRegion));
      if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
      var models = data.cpu_models || {};
      Object.keys(models).forEach(function (id) {
        var model = models[id];
        if (!model) return;
        instances.forEach(function (inst) {
          if (String(inst.id) === String(id)) inst.cpuModel = model;
        });
        var card = document.querySelector('[data-instance-id="' + id + '"]');
        if (!card) return;
        var cell = card.querySelector("[data-cpu-model]");
        if (cell) {
          var fresh = instances.find(function (x) { return String(x.id) === String(id); });
          cell.textContent = cpuModelLabel(model, fresh ? fresh.shape : "");
        }
      });
    } catch (err) {
    }
  }

  // Card passwords: the list API never carries the SSH password
  // (it lives only in the server-side per-instance credential store), so
  // after the list renders, fetch it per visible instance from
  // GET /api/instances/{id}/password. A 404 means no password was saved
  // for that instance (booted before v2.23.0) and the card shows "未保存";
  // any other failure leaves the cell as "—". cardPasswords holds only a
  // boolean per instance (true = saved, null = not saved); the password
  // itself never reaches the browser (S2), the cell only shows ••••••••
  // and there is no copy button. After all fetches
  // settle, render() once so the cells show the fetched state (in-place
  // cell updates would not survive a later re-render, and the stub DOM in
  // tests cannot do them). Stale results (profile/region switched
  // mid-flight) are discarded.
  // 卡片密码：列表接口不带SSH连接密码（只在服务端凭据库），列表渲染后为
  // 每台可见实例调 GET /api/instances/{id}/password 单独拉一次。404 表示
  // 这台没存过密码（v2.23.0 之前开的），卡片显示“未保存”；其他失败保持
  // “—”。cardPasswords 只存布尔（true=已存、null=未存），密码本身不进
  // 浏览器（S2），格子只显示 ••••••••，没有复制按钮。全部拉完后 render()
  // 一次，让格子显示查到的状态
  // （就地改格子撑不过下一次重绘，测试桩 DOM 也做不了）。切账号/区域
  // 期间旧回包直接丢弃。
  async function refreshCardPasswords() {
    var profileAtStart = currentProfile;
    var regionAtStart = currentRegion;
    var ids = instances.map(function (inst) { return String(inst.id); });
    // Drop passwords for instances no longer in the list (account/region switched).
    // 清掉已不在列表里的实例密码（切账号/区域后）。
    Object.keys(cardPasswords).forEach(function (id) {
      if (ids.indexOf(id) === -1) delete cardPasswords[id];
    });
    if (ids.length === 0) return;
    var jobs = ids.map(function (id) {
      return MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(id) + "/password", currentProfile, currentRegion), { noRedirect: true }).then(function (res) {
        if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
        if (res && res.has_root_password) cardPasswords[id] = true;
        else cardPasswords[id] = null;
      }).catch(function (err) {
        if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
        // Failure degrades quietly to the dash (the endpoint no longer 404s).
        // 失败静默降级（该接口不再返回 404）。
        delete cardPasswords[id];
      });
    });
    await Promise.all(jobs);
    if (profileAtStart !== currentProfile || regionAtStart !== currentRegion) return;
    if (!loading) render();
  }

  async function instanceAction(id, action, label) {
    try {
      await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(id) + "/" + action, currentProfile, currentRegion), { method: "POST" });
      MBot.toast(tr("instances.action_sent", label + "指令已发送", { label: label }), "success");
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.action_failed", label + "失败：" + err.message, { label: label, error: err.message }), "error");
    }
  }

  // Save a card password the user filled in / modified inline: POST the new
  // password to the per-instance credential store, then keep it in memory so
  // the cell shows •••••••• and one-click SSH can use it. 保存卡片上填的/
  // 改的密码：POST 到服务端凭据库，成功后放进内存（格子显示 ••••••••，
  // 一键 SSH 就能用它）。
  async function saveCardPassword(id, value) {
    try {
      await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(id) + "/password", currentProfile, currentRegion), {
        method: "POST",
        body: { root_password: value },
      });
      cardPasswords[id] = true;
      delete pwEditing[id];
      delete pwDraft[id];
      MBot.toast(tr("instances.password_saved", "SSH连接密码已保存"), "success");
      render();
    } catch (err) {
      MBot.toast(tr("instances.password_save_failed", "保存密码失败：" + err.message, { error: err.message }), "error");
    }
  }

  // Delete a card password: confirm first. The delete only removes the
  // saved copy from the panel + bot credential store (they share one
  // file); the root password on the VPS itself is untouched and the
  // instance keeps running. After the delete the card goes back to the
  // fill-in input, and one-click SSH / rescue need the password again.
  // 删卡片密码：先确认。只删面板与机器人共用凭据库里的那份，VPS 上
  // 的 root 密码不动，机器本身也不动。删完卡片回到补填输入框，一键
  // SSH 与救机要重新填密码才行。
  async function deleteCardPassword(id) {
    var ok = await MBot.confirmDialog(
      tr("instances.delete_password_title", "删除SSH连接密码"),
      tr("instances.delete_password_confirm", "只删除面板和机器人里存的这份密码，VPS 上的 root 密码不会变，这台机器也不动。删后一键 SSH 与救机需要重新补填密码。"),
      tr("instances.confirm_delete", "确认删除"), true);
    if (!ok) return;
    try {
      await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(id) + "/password", currentProfile, currentRegion), {
        method: "DELETE",
      });
      // null = checked, no password saved: render() shows the fill-in
      // input again (delete the key and the cell would show "—" instead).
      // 设 null = 查过、没存密码：render() 显示补填输入框（直接删 key
      // 的话格子会显示“—”）。
      cardPasswords[id] = null;
      delete pwEditing[id];
      delete pwDraft[id];
      MBot.toast(tr("instances.password_deleted", "SSH连接密码已删除"), "success");
      render();
    } catch (err) {
      MBot.toast(tr("instances.password_delete_failed", "删除密码失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function showDetail(inst) {
    var instId = inst.id;
    var seq = ++detailLoadSeq;  // Guard against out-of-order responses when the user opens another instance's detail while this one is still loading. 详情加载序号：用户快速连点两个实例时，旧请求的回包不再覆盖新弹窗。
    // Immediate feedback: open the modal at once with loading placeholders, then fill it when the detail API returns — previously the modal only opened after the (slow) fetch, so the first click looked dead. 点开立即给反馈：先打开弹窗填“加载中…”，等详情接口回来再填数——以前要等接口回来才开弹窗，第一次点看起来像没反应。
    var loadingText = tr("instances.loading", "加载中…");
    detailTarget = {
      id: instId,
      name: norm(inst).name,
      state: "",
    };
    // Render what the list already knows at once, so a slow detail
    // API never leaves the whole modal on "loading".
    // 列表已知字段立即渲染，详情接口慢时整页不再全是“加载中…”。
    var known = norm(inst);
    document.getElementById("detail-name").textContent = detailTarget.name;
    document.getElementById("detail-shape").textContent = fmtShape(known.shape) || loadingText;
    document.getElementById("detail-cpu-model").textContent = cpuModelLabel(known.cpuModel, known.shape, known.cpuModelError);
    document.getElementById("detail-os-version").textContent = inst.osVersion || inst.os_version || tr("instances.not_detected", "未检测");
    document.getElementById("detail-spec").textContent =
      (known.ocpus != null ? known.ocpus + " OCPU / " + (known.memory_gb != null ? known.memory_gb : "—") + " GB" : loadingText);
    document.getElementById("detail-state").innerHTML = known.state ? stateBadge(known.state) : loadingText;
    document.getElementById("detail-public-ip").textContent = known.public_ip || loadingText;
    document.getElementById("detail-private-ip").textContent = loadingText;
    document.getElementById("detail-ipv6").textContent = loadingText;
    document.getElementById("detail-ad").textContent = loadingText;
    document.getElementById("detail-boot-volume").textContent = loadingText;
    document.getElementById("detail-created").textContent =
      known.created ? MBot.formatTime(known.created) : loadingText;
    // Reset the SSH-port cell too (it kept the previous instance's
    // value, e.g. a stale default-looking port) and load the recorded
    // port in parallel below; unrecorded renders empty + placeholder,
    // never a filled-in default.
    // SSH 端口格一并重置（旧值会串到下一台，看着像默认端口），记录
    // 端口并行加载；未记录显示空 + 占位，绝不误填默认值。
    document.getElementById("detail-ssh-port").textContent = loadingText;
    // Detail password cell is re-filled by loadDetailRootPassword once the detail API returns. the cell is re-filled by loadDetailRootPassword once the detail API returns. 丢掉上一台实例的密码；密码格由 loadDetailRootPassword 在详情接口回来后重填。
    var pwdCell = document.getElementById("detail-root-password");
    pwdCell.textContent = loadingText;
    pwdCell.title = "";
    pwdCell.style.cursor = "";
    document.getElementById("detail-watchdog").textContent = loadingText;
    document.getElementById("detail-modal").dataset.instanceId = instId;
    // 绑定域名在顶层「域名」页：按钮跳转并预选本实例（带当前
    // profile/region，域名页据此切账号区域并高亮这一行）。
    var bindDomainBtn = document.getElementById("detail-bind-domain-btn");
    bindDomainBtn.hidden = true;
    bindDomainBtn.href = "/domains?instance=" +
      encodeURIComponent(instId) +
      (currentProfile ? "&profile=" +
        encodeURIComponent(currentProfile) : "") +
      (currentRegion ? "&region=" +
        encodeURIComponent(currentRegion) : "");
    document.getElementById("detail-bootbackup-btn").hidden = true;
    document.getElementById("detail-bootswap-btn").hidden = true;
    document.getElementById("detail-bootbackup-del-btn").hidden = true;
    document.getElementById("detail-watchdog-btn").hidden = true;
    document.getElementById("detail-cpu-btn").hidden = true;
    MBot.openModal("detail-modal");
    loadDetailSshPort(instId, seq);
    loadDetailRootPassword(instId, seq);
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId), currentProfile, currentRegion));
      if (seq !== detailLoadSeq) return;  // A newer detail load started; discard this stale result. 已有更新的详情请求，丢弃这份旧回包。
      var inst2 = res.instance || {};
      var cfg = inst2["shape-config"] || {};
      document.getElementById("detail-name").textContent = inst2["display-name"] || "—";
      document.getElementById("detail-shape").textContent = fmtShape(inst2.shape) || "—";
      document.getElementById("detail-cpu-model").textContent = cpuModelLabel(res.cpu_model, inst2.shape, res.cpu_model_error);
      document.getElementById("detail-os-version").textContent = res.os_version || tr("instances.not_detected", "未检测");
      // Write detail-detected CPU/OS back into the card list data so
      // card and detail agree without waiting for a list reload.
      // 详情检测到的 CPU/OS 写回卡片列表数据，卡片与详情一致，
      // 不用等列表重拉。
      instances.forEach(function (card) {
        if (String(card.id) === String(instId)) {
          if (res.cpu_model) card.cpuModel = res.cpu_model;
          if (res.os_version) card.osVersion = res.os_version;
        }
      });
      render();
      document.getElementById("detail-spec").textContent =
        (cfg.ocpus != null ? cfg.ocpus + " OCPU / " + cfg["memory-in-gbs"] + " GB" : "—");
      document.getElementById("detail-state").innerHTML = stateBadge(inst2["lifecycle-state"]);
      document.getElementById("detail-public-ip").textContent = res.public_ip || "—";
      document.getElementById("detail-private-ip").textContent = res.private_ip || "—";
      var ipv6 = res.ipv6_addresses;
      document.getElementById("detail-ipv6").textContent =
        fmtIpv6Cell(ipv6, res.ipv6_disabled);
      document.getElementById("detail-ad").textContent = inst2["availability-domain"] || "—";
      var bootText = "—";
      if (res.boot_volume_size_gbs != null) {
        bootText = res.boot_volume_size_gbs + " GB";
        if (res.boot_volume_vpus_per_gb != null) {
          bootText += " · VPU " + res.boot_volume_vpus_per_gb;
        }
      }
      document.getElementById("detail-boot-volume").textContent = bootText;
      document.getElementById("detail-created").textContent =
        inst2["time-created"] ? MBot.formatTime(inst2["time-created"]) : "—";
      detailTarget = {
        id: instId,
        name: inst2["display-name"] || "—",
        state: inst2["lifecycle-state"] || "",
      };
      document.getElementById("detail-bind-domain-btn").hidden =
        !res.public_ip;
      // Boot-volume backup / restore / delete-old-backups are only available for RUNNING / STOPPED instances. 引导卷备份 / 恢复 / 删除历史备份只对运行中 / 已停止的实例可用。
      var bootButtonsOn = detailTarget.state === "RUNNING" || detailTarget.state === "STOPPED";
      document.getElementById("detail-bootbackup-btn").hidden = !bootButtonsOn;
      document.getElementById("detail-bootswap-btn").hidden = !bootButtonsOn;
      document.getElementById("detail-bootbackup-del-btn").hidden = !bootButtonsOn;
      // The watchdog is only available for RUNNING instances (it must SSH in to install its scripts). 看门狗只对运行中的实例可用（要 SSH 上去装脚本）。
      var watchdogOn = detailTarget.state === "RUNNING";
      document.getElementById("detail-watchdog").textContent = watchdogOn ? tr("instances.checking", "查询中…") : "—";
      document.getElementById("detail-watchdog-btn").hidden = true;
      // CPU re-detection is only available for RUNNING instances. CPU 重新检测也只对运行中的实例可用。
      document.getElementById("detail-cpu-btn").hidden = !watchdogOn;
      // SSH password is fetched separately for this one instance (the list/detail APIs never include it). SSH连接密码单独为这一台拉一次（列表与详情接口都不带密码）。
      if (watchdogOn) refreshWatchdog();
    } catch (err) {
      if (seq !== detailLoadSeq) return;
      // Keep the modal open with the list-known fields instead of
      // closing it; only the still-loading cells become dashes.
      // 详情失败不关弹窗：保留列表已知字段，仍在加载的格子变横线。
      ["detail-shape", "detail-spec", "detail-public-ip", "detail-private-ip",
       "detail-ipv6", "detail-ad", "detail-boot-volume", "detail-created",
       "detail-watchdog"].forEach(function (id) {
        var el = document.getElementById(id);
        if (el && el.textContent === loadingText) el.textContent = "—";
      });
      MBot.toast(tr("instances.detail_load_failed", "加载实例详情失败：" + err.message, { error: err.message }), "error");
    }
  }

  // Instance detail: whether an SSH password is saved (S2: the
  // endpoint only returns has_root_password; the password itself is never
  // shown again after creation).
  // No password saved: the cell shows an input + Save directly (same as the
  // card) so the user can fill it in without an extra click; the saved
  // password enables one-click SSH and rescue. 没存密码时格子里直接显示
  // 输入框 + 保存（跟卡片一样），不用先点别的；填了密码才能直连 SSH 和救机。
  function renderDetailPasswordInput(cell, instId) {
    cell.innerHTML = '<input type="password" class="pw-input" id="detail-password-input" data-detail-password-input placeholder="' + MBot.escapeHtml(tr("instances.password_placeholder", "输入SSH连接密码")) + '" autocomplete="off">' +
      '<button type="button" class="btn btn-sm btn-primary" id="detail-save-password-btn" data-act="save-detail-password">' + MBot.escapeHtml(tr("instances.save_password", "保存")) + '</button>';
    cell.title = "";
    cell.style.cursor = "";
    var btn = document.getElementById("detail-save-password-btn");
    if (btn) btn.addEventListener("click", function (e) {
      if (e.stopPropagation) e.stopPropagation();
      saveDetailPassword(instId);
    });
    var input = document.getElementById("detail-password-input");
    if (input) {
      input.addEventListener("click", function (e) { if (e.stopPropagation) e.stopPropagation(); });
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { if (e.preventDefault) e.preventDefault(); saveDetailPassword(instId); }
      });
      if (input.focus) input.focus();
    }
  }

  async function saveDetailPassword(instId) {
    var cell = document.getElementById("detail-root-password");
    if (!cell) return;
    var input = document.getElementById("detail-password-input");
    var newPw = input ? input.value.trim() : "";
    if (!newPw) {
      MBot.toast(tr("instances.password_empty", "密码不能为空"), "error");
      return;
    }
    try {
      await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId) + "/password", currentProfile, currentRegion), {
        method: "POST",
        body: { root_password: newPw },
      });
      cardPasswords[String(instId)] = true;
      MBot.toast(tr("instances.password_saved", "SSH连接密码已保存"), "success");
      cell.textContent = "已保存";
      cell.title = "";
      cell.style.cursor = "";
      render();
    } catch (err) {
      MBot.toast(tr("instances.password_save_failed", "保存密码失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function loadDetailRootPassword(instId, seq) {
    var cell = document.getElementById("detail-root-password");
    if (!cell) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId) + "/password", currentProfile, currentRegion), { noRedirect: true });
      if (seq !== detailLoadSeq) return;  // A newer detail load started; discard this stale result. 已有更新的详情请求，丢弃这份旧回包。
      if (res && res.has_root_password) {
        cell.textContent = "已保存";
        cell.title = "";
        cell.style.cursor = "";
      } else {
        renderDetailPasswordInput(cell, instId);
      }
    } catch (err) {
      if (seq !== detailLoadSeq) return;
      // Any failure degrades quietly to the dash so the detail view still works.
      cell.textContent = "—";
      cell.title = "";
      cell.style.cursor = "";
    }
  }

  async function loadDetailSshPort(instId, seq) {
    var cell = document.getElementById("detail-ssh-port");
    if (!cell) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId) + "/ssh-port", currentProfile, currentRegion), { noRedirect: true });
      if (seq !== detailLoadSeq) return;
      var current = res && res.ssh_port ? String(res.ssh_port) : "";
      cell.innerHTML = '<input type="number" class="pw-input" id="detail-ssh-port-input" min="1" max="65535" value="' + MBot.escapeHtml(current) + '" placeholder="' + MBot.escapeHtml(tr("instances.ssh_port_unrecorded", "未记录（改过自定义端口请设置）")) + '">' +
        '<button type="button" class="btn btn-sm btn-primary" id="detail-save-ssh-port-btn">' + MBot.escapeHtml(tr("instances.ssh_port_set", "设置")) + '</button>';
      var btn = document.getElementById("detail-save-ssh-port-btn");
      if (btn) btn.addEventListener("click", async function () {
        var input = document.getElementById("detail-ssh-port-input");
        var port = parseInt(input ? input.value : "", 10);
        if (!port || port < 1 || port > 65535) { MBot.toast("SSH port must be 1-65535", "error"); return; }
        try {
          await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId) + "/ssh-port", currentProfile, currentRegion), { method: "POST", body: { ssh_port: port } });
          MBot.toast(tr("instances.ssh_port_saved", "SSH 端口已记录"), "success");
          refreshWatchdog();
        } catch (err) { MBot.toast(err.message, "error"); }
      });
    } catch (err) { cell.textContent = "—"; }
  }

  // Watchdog status is fetched separately after the detail modal opens (the SSH probe is slow and must not block the detail itself). 看门狗状态：详情弹窗打开后单独查（SSH 探针慢，不阻塞详情本身）。
  var watchdogState = null;
  async function refreshWatchdog() {
    var labelEl = document.getElementById("detail-watchdog");
    var btn = document.getElementById("detail-watchdog-btn");
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(detailTarget.id) + "/watchdog",
        currentProfile, currentRegion));
      watchdogState = res.watchdog || (res.can_toggle ? { enabled: false } : null);
      var wdLabel = (isEn() ? res.label_en : res.label_zh) || res.label || "—";
      if (res.guard_key) {
        wdLabel += "；" + (isEn() ? res.guard_key.label_en : res.guard_key.label_zh);
      }
      labelEl.textContent = wdLabel;
      var fixBtn = document.getElementById("detail-fix-network-btn");
      if (fixBtn) fixBtn.hidden = !(res.watchdog && res.watchdog.network_conflict);
      if (watchdogState) {
        btn.textContent = watchdogState.enabled ? tr("instances.watchdog_disable", "🛡️ 关闭看门狗") : tr("instances.watchdog_enable", "🛡️ 开启看门狗");
        btn.hidden = false;
      } else {
        btn.hidden = true;
      }
    } catch (err) {
      labelEl.textContent = tr("instances.query_failed", "查询失败：" + err.message, { error: err.message });
      btn.hidden = true;
    }
  }

  async function toggleWatchdog() {
    if (!detailTarget || !watchdogState) return;
    var enable = !watchdogState.enabled;
    var btn = document.getElementById("detail-watchdog-btn");
    var labelEl = document.getElementById("detail-watchdog");
    btn.disabled = true;
    labelEl.textContent = enable ? tr("instances.watchdog_installing", "正在安装看门狗…") : tr("instances.watchdog_removing", "正在关闭看门狗…");
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(detailTarget.id) + "/watchdog",
        currentProfile, currentRegion), {
        method: "POST",
        body: { enabled: enable },
      });
      MBot.toast(res.message || tr("instances.op_done", "操作完成"), "success");
      await refreshWatchdog();
    } catch (err) {
      MBot.toast(tr("instances.watchdog_failed", "看门狗操作失败：" + err.message, { error: err.message }), "error");
      await refreshWatchdog();
    } finally {
      btn.disabled = false;
    }
  }

  async function refreshCpuModel() {
    if (!detailTarget) return;
    var btn = document.getElementById("detail-cpu-btn");
    var cell = document.getElementById("detail-cpu-model");
    btn.disabled = true;
    cell.textContent = tr("instances.detecting", "检测中…");
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(detailTarget.id) + "/cpu-model",
        currentProfile, currentRegion), { method: "POST" });
      cell.textContent = cpuModelLabel(res.cpu_model, detailTarget.shape, res.cpu_model_error);
      MBot.toast(res.message || tr("instances.op_done", "操作完成"),
        res.cpu_model ? "success" : "error");
      if (res.cpu_model) loadInstances(false);
    } catch (err) {
      cell.textContent = cpuModelLabel(null, detailTarget.shape, null);
      MBot.toast(tr("instances.cpu_check_failed", "CPU 检测失败：" + err.message, { error: err.message }), "error");
    } finally {
      btn.disabled = false;
    }
  }

  async function showBootswap() {
    if (!detailTarget) return;
    bootswapTarget = detailTarget;
    bootswapSelected = null;
    document.getElementById("bootswap-name").textContent = bootswapTarget.name;
    document.getElementById("bootswap-confirm-btn").disabled = true;
    var listEl = document.getElementById("bootswap-list");
    listEl.textContent = tr("instances.loading", "加载中…");
    MBot.closeModal("detail-modal");
    MBot.openModal("bootswap-modal");
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(bootswapTarget.id) + "/boot-backups",
        currentProfile, currentRegion));
      var backups = res.backups || [];
      if (!backups.length) {
        var msg = tr("instances.bootswap_no_backup", "这台实例的启动盘还没有可用备份（AVAILABLE）。请先在启动盘页面创建备份，几分钟后可用。");
        if (res.other_available_count) {
          msg += tr("instances.bootswap_other_note", "注：账号里还有 " + res.other_available_count + " 个其他启动盘的可用备份（比如换盘前旧盘的备份），删盘不会删备份；原地恢复只列当前启动盘的备份，旧备份可从备份页恢复成新实例。", { n: res.other_available_count });
        }
        listEl.textContent = msg;
        return;
      }
      listEl.innerHTML = "";
      backups.forEach(function (b) {
        var label = document.createElement("label");
        label.className = "radio-row";
        var radio = document.createElement("input");
        radio.type = "radio";
        radio.name = "bootswap-backup";
        radio.value = b.id;
        radio.addEventListener("change", function () {
          bootswapSelected = b.id;
          document.getElementById("bootswap-confirm-btn").disabled = false;
        });
        var text = document.createElement("span");
        var created = b["time-created"] ? MBot.formatTime(b["time-created"]) : "—";
        text.textContent = tr("instances.backup_item",
          (b["display-name"] || "—") + "（" +
          (b["size-in-gbs"] != null ? b["size-in-gbs"] + "GB" : "—") +
          "，" + created + "）",
          {
            name: b["display-name"] || "—",
            size: b["size-in-gbs"] != null ? b["size-in-gbs"] + "GB" : "—",
            created: created,
          });
        label.appendChild(radio);
        label.appendChild(text);
        listEl.appendChild(label);
      });
    } catch (err) {
      listEl.textContent = tr("instances.backups_load_failed", "加载备份失败：" + err.message, { error: err.message });
    }
  }

  // Boot-volume backup: ask for a name (default "<instance>-backup-YYYYMMDD-HHMM", empty = server-generated) and a type (FULL / INCREMENTAL) first; when the free quota is full (409 + full), open the delete-old-backups modal instead so the user deletes first, then creates. 引导卷备份：先弹确认框让用户填名字（默认“<实例名>-backup-年月日-时分”，留空后端自动生成）与类型（全量/增量）；免费额度满了（409 + full）时改弹删除历史备份弹窗，让用户先删再建。
  async function createBootBackup() {
    if (!detailTarget) return;
    var picked = await MBot.createBackupDialog(
      MBot.defaultBackupName(detailTarget.name));
    if (!picked) return;
    var btn = document.getElementById("detail-bootbackup-btn");
    btn.disabled = true;
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(detailTarget.id) + "/boot-backups",
        currentProfile, currentRegion), {
        method: "POST",
        body: {
          display_name: picked.name || undefined,
          type: picked.type || "FULL",
        },
      });
      var name = (res.backup && res.backup["display-name"]) || tr("instances.backup_default_name", "备份");
      var quota = (res.count != null && res.limit != null)
        ? tr("instances.free_quota", "（免费额度 " + res.count + "/" + res.limit + "）", { count: res.count, limit: res.limit }) : "";
      MBot.toast(tr("instances.backup_creating", "备份「" + name + "」创建中，几分钟后可用" + quota, { name: name, quota: quota }), "success");
    } catch (err) {
      if (err.status === 409 && err.data && err.data.full) {
        MBot.toast(err.message, "error");
        showBootBackupDelete();
      } else {
        MBot.toast(tr("instances.backup_create_failed", "创建备份失败：" + err.message, { error: err.message }), "error");
      }
    } finally {
      btn.disabled = false;
    }
  }

  async function showBootBackupDelete() {
    if (!detailTarget) return;
    bootBackupDelTarget = detailTarget;
    document.getElementById("bootbackup-del-name").textContent = bootBackupDelTarget.name;
    document.getElementById("bootbackup-del-confirm-btn").disabled = true;
    var listEl = document.getElementById("bootbackup-del-list");
    listEl.textContent = tr("instances.loading", "加载中…");
    MBot.closeModal("detail-modal");
    MBot.openModal("bootbackup-del-modal");
    try {
      var res = await MBot.api(MBot.withProfile(
        "/api/instances/" + encodeURIComponent(bootBackupDelTarget.id) + "/boot-backups?include_all=true",
        currentProfile, currentRegion));
      var backups = res.backups || [];
      if (!backups.length) {
        listEl.textContent = tr("instances.no_backups", "这台实例的启动盘还没有备份。");
        return;
      }
      listEl.innerHTML = "";
      backups.forEach(function (b) {
        var label = document.createElement("label");
        label.className = "check-row";
        var box = document.createElement("input");
        box.type = "checkbox";
        box.value = b.id;
        box.addEventListener("change", function () {
          var checked = listEl.querySelectorAll("input[type=checkbox]:checked").length;
          document.getElementById("bootbackup-del-confirm-btn").disabled = checked === 0;
        });
        var text = document.createElement("span");
        var created = b["time-created"] ? MBot.formatTime(b["time-created"]) : "—";
        text.textContent = tr("instances.backup_item_state",
          (b["display-name"] || "—") + "（" +
          (b["size-in-gbs"] != null ? b["size-in-gbs"] + "GB" : "—") +
          "，" + (b["lifecycle-state"] || "—") + "，" + created + "）",
          {
            name: b["display-name"] || "—",
            size: b["size-in-gbs"] != null ? b["size-in-gbs"] + "GB" : "—",
            state: b["lifecycle-state"] || "—",
            created: created,
          });
        label.appendChild(box);
        label.appendChild(text);
        listEl.appendChild(label);
      });
    } catch (err) {
      listEl.textContent = tr("instances.backups_load_failed", "加载备份失败：" + err.message, { error: err.message });
    }
  }

  // IPv6 cell: no address -> "无"; address -> the address; cloud address
  // present but disabled inside the system -> address + "已关闭（系统内禁用）".
  // IPv6 一格：无地址显示“无”；有地址显示地址；云上有地址但系统内已禁用
  // 时地址后面跟“已关闭（系统内禁用）”。
  function fmtIpv6Cell(ipv6, disabled) {
    if (!ipv6 || !ipv6.length) return tr("instances.none", "无");
    var text = ipv6.join(", ");
    if (disabled) {
      text += "（" + tr("instances.ipv6_disabled", "已关闭（系统内禁用）") + "）";
    }
    return text;
  }

  async function showIpManage(inst) {
    ipTarget = inst;
    document.getElementById("ip-name").textContent = norm(inst).name;
    document.getElementById("ip-public").textContent = norm(inst).public_ip || "—";
    document.getElementById("ip-private").textContent = tr("instances.loading", "加载中…");
    document.getElementById("ip-ipv6").textContent = tr("instances.loading", "加载中…");
    MBot.openModal("ip-modal");
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id), currentProfile, currentRegion));
      if (ipTarget !== inst) return;  // The instance changed while the modal was open; discard the stale result. 弹窗期间切了实例，丢弃旧结果。
      document.getElementById("ip-public").textContent = res.public_ip || "—";
      document.getElementById("ip-private").textContent = res.private_ip || "—";
      document.getElementById("ip-ipv6").textContent =
        fmtIpv6Cell(res.ipv6_addresses, res.ipv6_disabled);
    } catch (err) {
      if (ipTarget !== inst) return;
      document.getElementById("ip-private").textContent = "—";
      document.getElementById("ip-ipv6").textContent = tr("instances.load_failed", "加载失败：" + err.message, { error: err.message });
    }
  }

  // Boot-volume modal: prefer the detail API's boot-volume fields (freshly fetched, newest); fall back to the volume data already joined onto the card when unavailable; error and do not open when neither exists. 启动盘弹窗：详情优先用详情接口的启动盘字段（现查，最新），查不到时退回卡片拼好的启动盘数据；都没有时报错不打开。
  // Resize reuses POST /api/volumes/{id}/resize. 扩容复用 POST /api/volumes/{id}/resize。
  async function showBootVolume(inst) {
    var n = norm(inst);
    var vol = null;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id), currentProfile, currentRegion));
      if (res.boot_volume_id) {
        vol = {
          volumeId: res.boot_volume_id,
          sizeInGBs: res.boot_volume_size_gbs,
          vpusPerGB: res.boot_volume_vpus_per_gb,
          lifecycleState: res.boot_volume_state,
          attachmentState: res.boot_volume_attachment_state,
          attached: res.boot_volume_attachment_state === "ATTACHED"
            || res.boot_volume_attachment_state === "ATTACHING",
        };
      }
    } catch (err) {
    }
    if (!vol) {
      var joined = volumesByInstance[String(inst.id)];
      if (joined && (joined.volumeId || joined.id)) {
        vol = {
          volumeId: joined.volumeId || joined.id,
          sizeInGBs: joined.sizeInGBs != null ? joined.sizeInGBs : joined["size-in-gbs"],
          vpusPerGB: joined.vpusPerGB != null ? joined.vpusPerGB : joined["vpus-per-gb"],
          lifecycleState: joined.lifecycleState || joined["lifecycle-state"],
          attachmentState: joined.attachmentState,
          attached: !!joined.attached,
        };
      }
    }
    if (!vol || !vol.volumeId) {
      MBot.toast(tr("instances.boot_volume_not_found", "未找到该实例的启动盘"), "error");
      return;
    }
    bootVolumeTarget = { instance: inst, volumeId: vol.volumeId, size: vol.sizeInGBs };
    document.getElementById("boot-volume-instance").textContent = n.name;
    document.getElementById("boot-volume-size").textContent =
      vol.sizeInGBs != null ? vol.sizeInGBs + " GB" : "—";
    document.getElementById("boot-volume-vpus").textContent =
      vol.vpusPerGB != null ? vol.vpusPerGB : "—";
    document.getElementById("boot-volume-state").textContent =
      vol.lifecycleState || "—";
    document.getElementById("boot-volume-attached").textContent =
      vol.attached ? tr("instances.attached", "已附加") : (vol.attachmentState || "—");
    document.getElementById("boot-volume-ocid").textContent =
      "…" + String(vol.volumeId).slice(-12);
    document.getElementById("boot-volume-ocid").title = vol.volumeId;
    document.getElementById("boot-volume-new-size").value =
      vol.sizeInGBs != null ? vol.sizeInGBs + 10 : "";
    MBot.openModal("boot-volume-modal");
  }

  async function addIpv6(inst) {
    var name = norm(inst).name;
    var ok = await MBot.confirmDialog(
      tr("instances.add_ipv6", "附加 IPv6"),
      tr("instances.add_ipv6_confirm", "确认给实例 " + MBot.escapeHtml(name) + " 分配一个 IPv6 地址吗？", { name: MBot.escapeHtml(name) }),
      tr("instances.confirm_add", "确认附加"), false);
    if (!ok) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/ipv6", currentProfile, currentRegion), { method: "POST" });
      MBot.toast(tr("instances.ipv6_assigned", "已分配 IPv6：" + (res.ipv6 || "—"), { ip: res.ipv6 || "—" }), "success");
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.ipv6_add_failed", "附加 IPv6 失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function deleteIpv6(inst) {
    var name = norm(inst).name;
    var ok = await MBot.confirmDialog(
      tr("instances.delete_ipv6", "删除 IPv6"),
      tr("instances.delete_ipv6_confirm", "确认删除实例 " + MBot.escapeHtml(name) + " 的全部 IPv6 地址吗？<br>删除后这些地址立即不可达。", { name: MBot.escapeHtml(name) }),
      tr("instances.confirm_delete", "确认删除"), true);
    if (!ok) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/ipv6", currentProfile, currentRegion), { method: "DELETE" });
      var deleted = res.deleted || [];
      if (deleted.length === 0) {
        MBot.toast(res.message || tr("instances.no_ipv6", "该实例没有 IPv6"), "info");
      } else {
        MBot.toast(tr("instances.ipv6_deleted", "已删除 " + deleted.length + " 个 IPv6 地址", { n: deleted.length }), "success");
      }
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.ipv6_delete_failed", "删除 IPv6 失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function disableIpv6(inst) {
    var name = norm(inst).name;
    var ok = await MBot.confirmDialog(
      tr("instances.ip_disable_ipv6", "暂时关闭 IPv6"),
      tr("instances.ipv6_disable_confirm", "确认暂时关闭实例 " + MBot.escapeHtml(name) + " 的 IPv6 吗？<br>只在系统内禁用，不删除云上分配的地址，重启后恢复。", { name: MBot.escapeHtml(name) }),
      tr("instances.confirm_disable", "确认关闭"), false);
    if (!ok) return;
    try {
      await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/ipv6/disable", currentProfile, currentRegion), { method: "POST" });
      MBot.toast(tr("instances.ipv6_disabled_ok", "已暂时关闭 IPv6（重启后恢复，云上地址保留）"), "success");
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.ipv6_disable_failed", "暂时关闭 IPv6 失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function enableIpv6(inst) {
    var name = norm(inst).name;
    var ok = await MBot.confirmDialog(
      tr("instances.ip_enable_ipv6", "开启 IPv6"),
      tr("instances.ipv6_enable_confirm", "确认开启实例 " + MBot.escapeHtml(name) + " 的 IPv6 吗？<br>云上无地址时会先分配一个。", { name: MBot.escapeHtml(name) }),
      tr("instances.confirm_enable", "确认开启"), false);
    if (!ok) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/ipv6/enable", currentProfile, currentRegion), { method: "POST" });
      MBot.toast(tr("instances.ipv6_enabled", "已开启 IPv6：" + (res.ipv6 || "—"), { ip: res.ipv6 || "—" }), "success");
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.ipv6_enable_failed", "开启 IPv6 失败：" + err.message, { error: err.message }), "error");
    }
  }

  async function doRepair(inst) {
    var name = norm(inst).name;
    var ok = await MBot.confirmDialog(
      tr("instances.repair", "尝试修复"),
      tr("instances.repair_confirm", "确认尝试修复实例 " + MBot.escapeHtml(name) + " 吗？<br>只检查实例状态、主 VNIC 与公网 IP，公网 IP 缺失时重新附加一个临时公网 IP，不做其他改动。", { name: MBot.escapeHtml(name) }),
      tr("instances.confirm_repair", "确认修复"), false);
    if (!ok) return;
    try {
      var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/repair", currentProfile, currentRegion), { method: "POST" });
      var report = res.report || {};
      document.getElementById("repair-name").textContent = name;
      // Check-item separator follows the UI language (Chinese "：" vs English ": "). 检查项分隔符跟随界面语言（中文“：”与英文“: ”）。
      var colon = isEn() ? ": " : "：";
      document.getElementById("repair-report").innerHTML =
        (report.checks || []).map(function (c) {
          var mark = c.status === "fixed" ? "🔧" : "✅";
          return "<li>" + mark + " " + MBot.escapeHtml(c.name) + colon
            + MBot.escapeHtml(c.detail || "") + "</li>";
        }).join("");
      document.getElementById("repair-summary").textContent =
        report.repaired
          ? tr("instances.repair_fixed", "已修复：新公网 IP " + (report.new_ip || "—"), { ip: report.new_ip || "—" })
          : tr("instances.repair_ok", "检查通过，无需修复。当前公网 IP：" + (report.public_ip || "—"), { ip: report.public_ip || "—" });
      MBot.openModal("repair-modal");
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.repair_failed", "修复失败：" + err.message, { error: err.message }), "error");
    }
  }

  // Terminate confirm modal: delete and delete (keep boot volume) share it, switching title / warning / button text by mode. 终止确认弹窗：删除与删除（保留启动盘）共用，按模式切换标题/警告/按钮文案。
  function openTerminateModal(inst, preserve) {
    terminateTarget = inst;
    terminatePreserve = !!preserve;
    document.getElementById("terminate-name").textContent = norm(inst).name;
    document.getElementById("terminate-confirm-name").value = "";
    if (preserve) {
      document.getElementById("terminate-title").textContent = tr("instances.terminate_preserve", "终止实例（保留启动盘）");
      document.getElementById("terminate-warning").textContent =
        tr("instances.terminate_warning_preserve", "实例将终止，引导卷会保留下来（占用 200GB 免费额度），之后可在启动盘页面查看或删除；实例上的数据仍保存在该引导卷里。");
      document.getElementById("btn-confirm-terminate").textContent = tr("instances.confirm_terminate_preserve", "确认终止（保留启动盘）");
    } else {
      document.getElementById("terminate-title").textContent = tr("instances.terminate", "终止实例");
      document.getElementById("terminate-warning").textContent =
        tr("instances.terminate_warning", "此操作不可撤销，将永久删除引导卷，实例上的数据会全部丢失。");
      document.getElementById("btn-confirm-terminate").textContent = tr("instances.confirm_terminate", "确认终止");
    }
    MBot.openModal("terminate-modal");
  }

  async function batchAction(action, label, confirm) {
    var ids = selectedIds();
    if (ids.length === 0) return;
    try {
      var res = await MBot.withReauth(function () {
        return MBot.api(MBot.withProfile("/api/instances/batch", currentProfile, currentRegion), {
          method: "POST",
          body: { action: action, instance_ids: ids, confirm: !!confirm },
        });
      });
      var ok = (res.succeeded || []).length;
      var bad = (res.failed || []).length;
      if (bad === 0) {
        MBot.toast(tr("instances.batch_done", label + "完成：成功 " + ok + " 台", { label: label, ok: ok }), "success");
      } else {
        var detail = (res.failed || []).map(function (f) {
          return f.id.slice(-4) + (isEn() ? ": " : "：") + f.error;
        }).join(isEn() ? "; " : "；");
        MBot.toast(tr("instances.batch_partial", label + "：成功 " + ok + " 台，失败 " + bad + " 台（" + detail + "）", { label: label, ok: ok, bad: bad, detail: detail }), "error");
      }
      selected = {};
      MBot.cacheClear("inst:");
      await loadInstances();
    } catch (err) {
      MBot.toast(tr("instances.action_failed", label + "失败：" + err.message, { label: label, error: err.message }), "error");
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Fill the profile dropdown first (restoring the last choice), then the region dropdown (only shown for multi-region accounts), then load the list for the current account + region; when the profiles API fails, still load with the default account so the page is never blank. 先填 profile 下拉（恢复上次选择），再填区域下拉（多区账号才显示），最后按当前账号 + 区域加载列表；profiles 接口失败时仍按默认账号加载，不让页面空白。
    var profileSelect = document.getElementById("profile-select");
    var regionSelect = document.getElementById("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile;
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadInstances();
    }).catch(function () {
      loadInstances();
    });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      // Switching accounts resets the region to the new account's home region (same as the bot). 切账号时区域重置为新账号的主区（与机器人端一致）。
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      selected = {};
      // When switching accounts, clear the list and show loading placeholders first, then load the new account's data, so old-account cards never flash for a frame. 切账号时先清空列表并显示加载占位，再加载新账号数据，避免旧账号卡片闪一帧。
      instances = [];
      volumesByInstance = {};
      loading = true;
      render();
      loadInstances();
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      selected = {};
      instances = [];
      volumesByInstance = {};
      loading = true;
      render();
      loadInstances();
    });
    document.getElementById("btn-refresh-instances").addEventListener("click", function () { loadInstances(true); });

    // Re-render dynamic text after a language switch (state badges, selected counts, etc. go through the i18n dictionary). 语言切换后重渲染动态文案（状态徽标、已选台数等走 i18n 字典）。
    window.addEventListener("mbot-lang-change", function () { render(); });

    document.getElementById("select-all").addEventListener("change", function (e) {
      if (e.target.checked) {
        instances.forEach(function (raw) { selected[String(raw.id)] = true; });
      } else {
        selected = {};
      }
      render();
    });

    document.querySelectorAll("[data-batch]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        var action = btn.getAttribute("data-batch");
        var label = batchLabel(action);
        var targets = selectedInstances();
        if (targets.length === 0) return;
        if (action === "terminate") {
          document.getElementById("batch-terminate-count").textContent = targets.length;
          document.getElementById("batch-terminate-names").innerHTML =
            targets.map(function (raw) {
              return "<li>" + MBot.escapeHtml(norm(raw).name) + "</li>";
            }).join("");
          MBot.openModal("batch-terminate-modal");
          return;
        }
        var names = targets.map(function (raw) { return norm(raw).name; }).join(isEn() ? ", " : "、");
        var ok = await MBot.confirmDialog(
          label,
          tr("instances.batch_confirm_body", "确认" + label + "以下实例吗？<br>" + MBot.escapeHtml(names), { label: label, names: MBot.escapeHtml(names) }),
          tr("instances.batch_confirm_btn", "确认" + label, { label: label }), false);
        if (ok) await batchAction(action, label, false);
      });
    });

    document.getElementById("instance-grid").addEventListener("click", function (e) {
      var checkbox = e.target.closest("[data-select]");
      if (checkbox) {
        var id = checkbox.getAttribute("data-select");
        if (checkbox.checked) selected[id] = true;
        else delete selected[id];
        updateBatchBar();
        return;
      }
      var copyBtn = e.target.closest("[data-copy]");
      if (copyBtn) {
        MBot.copyText(copyBtn.getAttribute("data-copy"), copyBtn.getAttribute("data-copy-label") || "IP");
        return;
      }
      var btn = e.target.closest("[data-act]");
      if (!btn) return;
      var card = btn.closest("[data-instance-id]");
      var instId = card.getAttribute("data-instance-id");
      var inst = instances.find(function (x) { return String(x.id) === instId; });
      if (!inst) return;
      var act = btn.getAttribute("data-act");
      if (act === "start") instanceAction(instId, "start", tr("instances.start", "启动"));
      else if (act === "stop") instanceAction(instId, "stop", tr("instances.stop", "停止"));
      else if (act === "restart") instanceAction(instId, "restart", tr("instances.restart", "重启"));
      else if (act === "stop-change-ip") stopChangeIp(instId);
      else if (act === "detail") showDetail(inst);
      else if (act === "copy-password") {
        // Card password copy: the password lives only in cardPasswords
        // (memory, never in the DOM); the cell shows ••••••••. No password
        // stored means the button stays hidden, so this is unreachable then.
        // 卡片密码复制：密码只在 cardPasswords（内存，不进 DOM），格子只显示
        // ••••••••；没存密码时按钮是隐藏的，走不到这里。
        MBot.toast(tr("instances.password_once_only", "root 密码只在创建时显示一次，请用当时记下的密码登录"), "error");
      }
      else if (act === "edit-password") {
        // Open inline password editing for this card. The draft always starts
        // empty: the saved password is never prefilled into the input, so it
        // never appears in the DOM. The user types the new password (or the
        // first one for an old machine with none saved). 进入卡片密码编辑：
        // 草稿永远从空开始，已存密码不预填进输入框，真密码绝不进 DOM；用户
        // 自己输新密码（老机器补填也一样）。
        pwEditing[instId] = true;
        pwDraft[instId] = "";
        render();
        // render() rebuilds the grid, so the old card node is detached;
        // find the fresh input in the document (OCIDs are safe inside a
        // quoted attribute selector). render() 会重建列表，旧卡片节点已
        // 脱离文档，从文档里找新输入框（OCID 放引号属性选择器里是安全的）。
        var pwInput = document.querySelector('[data-password-input="' + instId + '"]');
        if (pwInput) pwInput.focus();
      }
      else if (act === "cancel-password") {
        delete pwEditing[instId];
        delete pwDraft[instId];
        render();
      }
      else if (act === "save-password") {
        // Read the input from the card (the input event also keeps pwDraft
        // up to date; the DOM read is the fallback). 从卡片里读输入框
        // （input 事件已同步更新 pwDraft，DOM 读取是兜底）。
        var saveInput = card.querySelector("[data-password-input]");
        var newPw = saveInput ? saveInput.value : (pwDraft[instId] || "");
        newPw = (newPw || "").trim();
        if (!newPw) {
          MBot.toast(tr("instances.password_empty", "密码不能为空"), "error");
          return;
        }
        saveCardPassword(instId, newPw);
      }
      else if (act === "delete-password") {
        deleteCardPassword(instId);
      }
      else if (act === "ssh") {
        // Instance card SSH one-click login: the terminal page auto-connects as root (fixed password first, else the per-instance password saved at creation; see /api/ssh/connect-instance); on failure it falls back to the manual form with the host prefilled. 实例卡片 SSH 一键直连：终端页自动登录 root（固定密码优先，没有时用开机时按实例存的那份，见 /api/ssh/connect-instance），失败回落手动表单（预填主机）。
        var n = norm(inst);
        var q = "instance=" + encodeURIComponent(instId) +
          "&profile=" + encodeURIComponent(currentProfile || "") +
          "&region=" + encodeURIComponent(currentRegion || "");
        if (n.public_ip) q += "&host=" + encodeURIComponent(n.public_ip);
        window.location.href = "/terminal?" + q;
      } else if (act === "ip-manage") showIpManage(inst);
      else if (act === "boot-volume") showBootVolume(inst);
      else if (act === "resize") {
        resizeTarget = inst;
        var n = norm(inst);
        document.getElementById("resize-name").textContent = n.name;
        document.getElementById("resize-current").textContent =
          (n.ocpus != null ? n.ocpus + " " + tr("instances.cores", "核") + " / " + n.memory_gb + " GB" : tr("instances.unknown", "未知"));
        document.getElementById("resize-ocpus").value = n.ocpus != null ? n.ocpus : 2;
        document.getElementById("resize-memory").value = n.memory_gb != null ? n.memory_gb : 12;
        MBot.openModal("resize-modal");
      } else if (act === "repair") doRepair(inst);
      else if (act === "terminate") openTerminateModal(inst, false);
      else if (act === "terminate-keep") openTerminateModal(inst, true);
      else if (act === "rename") {
        renameTarget = inst;
        document.getElementById("rename-current").textContent = norm(inst).name;
        document.getElementById("rename-name").value = norm(inst).name;
        MBot.openModal("rename-modal");
      } else if (act === "dd") {
        ddTarget = inst;
        document.getElementById("dd-name").textContent = norm(inst).name;
        document.getElementById("dd-root-password").value = "";
        document.getElementById("dd-confirm-name").value = "";
        MBot.openModal("dd-modal");
      } else if (act === "console") {
        // Double-click guard: disable the card button while the console
        // connection string is being fetched (a second click would only
        // refetch the same read-only string). 防重复点击：取连接命令期间
        // 禁用卡片按钮（再点也只是重复取同一条只读命令）。
        if (btn.disabled) return;
        btn.disabled = true;
        (async function () {
          try {
            var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(instId) + "/console", currentProfile, currentRegion));
            var conn = res.console || {};
            consoleCommand = conn["connection-string"] || "";
            consoleTarget = inst;
            document.getElementById("console-name").textContent = norm(inst).name;
            document.getElementById("console-state").textContent =
              conn["lifecycle-state"] ? tr("instances.console_state", "（" + conn["lifecycle-state"] + "）", { state: conn["lifecycle-state"] }) : "";
            document.getElementById("console-command").textContent =
              consoleCommand || tr("instances.no_console_command", "未返回连接命令");
            document.getElementById("console-fingerprint").textContent =
              conn.fingerprint ? tr("instances.fingerprint", "指纹：" + conn.fingerprint, { fp: conn.fingerprint }) : "";
            // Direct connect needs a connection command (button disabled when none is returned). 直接连接要有连接命令（没有时禁用按钮）。
            document.getElementById("btn-connect-console").disabled = !consoleCommand;
            MBot.openModal("console-modal");
          } catch (err) {
            MBot.toast(tr("instances.console_load_failed", "获取串行控制台失败：" + err.message, { error: err.message }), "error");
          } finally {
            btn.disabled = false;
          }
        })();
      }
    });

    // Card password draft: keep what the user types in the inline password
    // input so a list refresh (which re-renders the cards) does not wipe it.
    // 卡片密码草稿：输入框每敲一个字都记进 pwDraft，列表刷新重渲染也不丢。
    document.getElementById("instance-grid").addEventListener("input", function (e) {
      var input = e.target.closest ? e.target.closest("[data-password-input]") : null;
      if (!input) return;
      pwDraft[input.getAttribute("data-password-input")] = input.value;
    });

    document.getElementById("btn-confirm-terminate").addEventListener("click", async function () {
      if (!terminateTarget) return;
      var inst = terminateTarget;
      var preserve = terminatePreserve;
      // 输入名必须与实例名完全一致才提交（服务端同样校验）。
      var confirmName = document.getElementById("terminate-confirm-name").value;
      if (confirmName !== norm(inst).name) {
        MBot.toast(tr("instances.terminate_name_mismatch", "输入的实例名与实际不符，请完整输入实例名"), "error");
        return;
      }
      try {
        await MBot.withReauth(function () {
          return MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/terminate", currentProfile, currentRegion), {
            method: "POST",
            body: { confirm: true, confirm_name: confirmName, preserve_boot_volume: preserve },
          });
        });
        MBot.toast(preserve
          ? tr("instances.terminated_kept", "实例已终止，引导卷已保留（可在启动盘页面删除）")
          : tr("instances.terminated_deleted", "实例已终止，引导卷已永久删除"), "success");
        MBot.closeModal("terminate-modal");
        MBot.cacheClear("inst:");
        if (preserve) MBot.cacheClear("vol:");
        await loadInstances();
      } catch (err) {
        MBot.toast(tr("instances.terminate_failed", "终止失败：" + err.message, { error: err.message }), "error");
      }
    });

    document.getElementById("detail-bootswap-btn").addEventListener("click", function () {
      showBootswap();
    });

    document.getElementById("detail-bootbackup-btn").addEventListener("click", function () {
      createBootBackup();
    });

    document.getElementById("detail-bootbackup-del-btn").addEventListener("click", function () {
      showBootBackupDelete();
    });
    document.getElementById("detail-watchdog-btn").addEventListener("click", function () {
      toggleWatchdog();
    });
    document.getElementById("detail-cpu-btn").addEventListener("click", function () {
      refreshCpuModel();
    });
    document.getElementById("detail-fix-network-btn").addEventListener("click", async function () {
      if (!detailTarget) return;
      var btn = document.getElementById("detail-fix-network-btn");
      btn.disabled = true;
      try {
        var res = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(detailTarget.id) + "/fix-network", currentProfile, currentRegion), { method: "POST" });
        MBot.toast(res.message || tr("instances.op_done", "操作完成"), "success");
        await refreshWatchdog();
      } catch (err) { MBot.toast(err.message, "error"); }
      finally { btn.disabled = false; }
    });
    // S2: the detail password cell shows only the saved state/input; the
    // password itself is never returned after creation, so there is nothing
    // to copy. (Old click-to-copy handler removed.)

    document.getElementById("bootbackup-del-confirm-btn").addEventListener("click", async function () {
      if (!bootBackupDelTarget) return;
      var ids = Array.prototype.slice.call(
        document.querySelectorAll("#bootbackup-del-list input[type=checkbox]:checked")
      ).map(function (box) { return box.value; });
      if (!ids.length) return;
      var btn = document.getElementById("bootbackup-del-confirm-btn");
      btn.disabled = true;
      try {
        var res = await MBot.api(MBot.withProfile("/api/boot-backups/delete-batch", currentProfile, currentRegion), {
          method: "POST",
          body: { backup_ids: ids },
        });
        var deleted = (res.deleted || []).length;
        var failed = (res.failed || []).length;
        var failedPart = failed ? tr("instances.backups_deleted_failed", "，" + failed + " 个失败", { n: failed }) : "";
        MBot.toast(tr("instances.backups_deleted", "已删除 " + deleted + " 个备份" + failedPart, { deleted: deleted, failedPart: failedPart }), failed ? "error" : "success");
        MBot.closeModal("bootbackup-del-modal");
        MBot.cacheClear("vol:");
      } catch (err) {
        MBot.toast(tr("instances.backup_delete_failed", "删除备份失败：" + err.message, { error: err.message }), "error");
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("bootswap-confirm-btn").addEventListener("click", async function () {
      if (!bootswapTarget || !bootswapSelected) return;
      var btn = document.getElementById("bootswap-confirm-btn");
      btn.disabled = true;
      try {
        await MBot.api(MBot.withProfile(
          "/api/instances/" + encodeURIComponent(bootswapTarget.id) + "/restore-boot-volume",
          currentProfile, currentRegion), {
          method: "POST",
          body: { backup_id: bootswapSelected, confirm: true },
        });
        MBot.toast(tr("instances.bootswap_started", "引导卷恢复已开始，进度请在任务页查看"), "success");
        MBot.closeModal("bootswap-modal");
        window.location.href = "/tasks";
      } catch (err) {
        MBot.toast(tr("instances.restore_failed", "恢复失败：" + err.message, { error: err.message }), "error");
        btn.disabled = false;
      }
    });

    document.getElementById("btn-ip-change").addEventListener("click", function () {
      if (!ipTarget) return;
      changeIpTarget = ipTarget;
      document.getElementById("change-ip-name").textContent = norm(ipTarget).name;
      var prefixEl = document.getElementById("change-ip-prefix");
      if (prefixEl) prefixEl.value = "";
      var retriesEl = document.getElementById("change-ip-max-retries");
      if (retriesEl) retriesEl.value = "10";
      var segSelect = document.getElementById("change-ip-segment");
      if (segSelect) segSelect.innerHTML = "";
      if (changeIpTasks[String(ipTarget.id)]) {
        // 这台已在换 IP：恢复进行中状态（而不是复位成初始态）。
        showChangeIpRunning(ipTarget.id);
      } else {
        resetChangeIpModal();
      }
      MBot.closeModal("ip-modal");
      MBot.openModal("change-ip-modal");
      loadChangeIpSegments();
    });
    document.getElementById("btn-ip-add-ipv6").addEventListener("click", function () {
      if (!ipTarget) return;
      var inst = ipTarget;
      MBot.closeModal("ip-modal");
      addIpv6(inst);
    });
    document.getElementById("btn-ip-delete-ipv6").addEventListener("click", function () {
      if (!ipTarget) return;
      var inst = ipTarget;
      MBot.closeModal("ip-modal");
      deleteIpv6(inst);
    });
    document.getElementById("btn-ip-disable-ipv6").addEventListener("click", function () {
      if (!ipTarget) return;
      var inst = ipTarget;
      MBot.closeModal("ip-modal");
      disableIpv6(inst);
    });
    document.getElementById("btn-ip-enable-ipv6").addEventListener("click", function () {
      if (!ipTarget) return;
      var inst = ipTarget;
      MBot.closeModal("ip-modal");
      enableIpv6(inst);
    });

    document.getElementById("btn-boot-volume-backup").addEventListener("click", async function () {
      if (!bootVolumeTarget || !bootVolumeTarget.volumeId) return;
      var created = await MBot.backupBootVolume(bootVolumeTarget.volumeId, currentProfile);
      if (created) MBot.closeModal("boot-volume-modal");
    });

    document.getElementById("btn-boot-volume-restore").addEventListener("click", function () {
      if (!bootVolumeTarget || !bootVolumeTarget.instance) return;
      detailTarget = bootVolumeTarget.instance;
      MBot.closeModal("boot-volume-modal");
      showBootswap();
    });

    // Boot-volume resize: the frontend validates the new size is larger than the current one first; the backend validates again. 启动盘扩容：前端先校验新容量大于当前容量，后端再校验一次。
    document.getElementById("boot-volume-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!bootVolumeTarget) return;
      var size = parseInt(document.getElementById("boot-volume-new-size").value, 10);
      if (!size || size <= 0) {
        MBot.toast(tr("instances.resize_positive", "新容量必须是正整数（GB）"), "error");
        return;
      }
      if (bootVolumeTarget.size != null && size <= bootVolumeTarget.size) {
        MBot.toast(tr("instances.resize_larger", "新容量必须大于当前容量 " + bootVolumeTarget.size + "GB", { size: bootVolumeTarget.size }), "error");
        return;
      }
      var ok = await MBot.confirmDialog(
        tr("instances.confirm_resize", "确认扩容"),
        tr("instances.resize_confirm_body", "确认把实例 " + MBot.escapeHtml(norm(bootVolumeTarget.instance).name)
        + " 的启动盘扩到 " + size + "GB 吗？<br>扩容后无法缩回，扩出的部分会计入 200GB 免费额度。", { name: MBot.escapeHtml(norm(bootVolumeTarget.instance).name), size: size }),
        tr("instances.confirm_resize", "确认扩容"), false);
      if (!ok) return;
      try {
        await MBot.api(MBot.withProfile("/api/volumes/" + encodeURIComponent(bootVolumeTarget.volumeId) + "/resize", currentProfile, currentRegion), {
          method: "POST",
          body: { size_in_gbs: size },
        });
        MBot.toast(tr("instances.resize_submitted", "扩容已提交，启动盘正在扩大到 " + size + "GB", { size: size }), "success");
        MBot.closeModal("boot-volume-modal");
        MBot.cacheClear("vol:");
        MBot.cacheClear("inst:");
        await loadInstances();
      } catch (err) {
        MBot.toast(tr("instances.resize_failed", "扩容失败：" + err.message, { error: err.message }), "error");
      }
    });

    // Load the Oracle public-IP segments for the current profile/region and fill the change-IP dropdown; on failure or an empty list the dropdown stays hidden and only manual input remains. 按当前 profile/region 拉 Oracle 公网 IP 段填换 IP 下拉框；取不到就隐藏下拉框，只留手动输入。
    async function loadChangeIpSegments() {
      var group = document.getElementById("change-ip-segment-group");
      var select = document.getElementById("change-ip-segment");
      if (!group || !select) return;
      select.innerHTML = "";
      group.hidden = true;
      try {
        var res = await MBot.api(MBot.withProfile("/api/ip-ranges", currentProfile, currentRegion));
        var segments = (res && res.segments) || [];
        if (!segments.length) return;
        var manual = document.createElement("option");
        manual.value = "";
        manual.textContent = tr("instances.change_ip_segment_manual", "手动输入（不选段）");
        select.appendChild(manual);
        segments.forEach(function (seg) {
          var opt = document.createElement("option");
          opt.value = seg;
          opt.textContent = seg;
          select.appendChild(opt);
        });
        group.hidden = false;
      } catch (err) {
        // 取不到段列表不报错，只留手动输入。
      }
    }

    // Picking a segment fills the prefix input (the user can still narrow it by hand, or pick manual input to clear it). 选一段就填进前缀输入框（仍可手改得更细，或选“手动输入”清空后手填）。
    document.getElementById("change-ip-segment").addEventListener("change", function () {
      var prefixEl = document.getElementById("change-ip-prefix");
      if (prefixEl) prefixEl.value = this.value;
    });

    // Light prefix validation (backend validates again strictly): dotted 1-4 segments or CIDR. 前缀轻量校验（后端再严格校验一次）：点分 1–4 段或 CIDR。
    function isValidIpPrefix(p) {
      if (!p) return true;
      if (p.indexOf("/") !== -1) {
        var parts = p.split("/");
        if (parts.length !== 2) return false;
        var base = parts[0].split(".");
        if (base.length !== 4) return false;
        if (!base.every(function (s) { return /^\d+$/.test(s) && +s >= 0 && +s <= 255; })) return false;
        return /^\d+$/.test(parts[1]) && +parts[1] >= 0 && +parts[1] <= 32;
      }
      var text = p.charAt(p.length - 1) === "." ? p.slice(0, -1) : p;
      var segs = text.split(".");
      if (segs.length < 1 || segs.length > 4) return false;
      return segs.every(function (s) { return /^\d+$/.test(s) && +s >= 0 && +s <= 255; });
    }

    document.getElementById("btn-confirm-change-ip").addEventListener("click", async function () {
      if (!changeIpTarget) return;
      var inst = changeIpTarget;
      var prefixEl = document.getElementById("change-ip-prefix");
      var retriesEl = document.getElementById("change-ip-max-retries");
      var prefix = prefixEl ? prefixEl.value.trim() : "";
      var retriesRaw = retriesEl ? retriesEl.value.trim() : "";
      var retries = 10;
      if (retriesRaw !== "") {
        retries = parseInt(retriesRaw, 10);
        if (String(retries) !== retriesRaw || retries < 1 || retries > 200) {
          MBot.toast(tr("instances.change_ip_retries_invalid", "重试次数须为 1–200 的整数"), "error");
          return;
        }
      }
      if (!isValidIpPrefix(prefix)) {
        MBot.toast(tr("instances.change_ip_prefix_invalid", "目标网段格式不对：如 129.150.48. 或 129.150.48.0/24"), "error");
        return;
      }
      if (changeIpTasks[String(inst.id)]) {
        MBot.toast(tr("instances.change_ip_busy", "这台实例正在更换公网 IP"), "info");
        return;
      }
      // 先切进行中状态（显示「正在更换…」+ 转圈、禁用确认按钮、
      // 出现「停止更换」按钮与关弹框说明），再发请求。
      changeIpTasks[String(inst.id)] = { taskId: null, status: "running" };
      showChangeIpRunning(inst.id);
      render();
      resolvePendingChangeIpTask(inst.id);
      try {
        var res = await MBot.withReauth(function () {
          return MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/change-ip", currentProfile, currentRegion), {
            method: "POST",
            body: { confirm: true, prefix: prefix || null, max_retries: retries },
          });
        });
        var stopped = !!(res.stopped || res.cancelled);
        clearChangeIp(inst.id);
        if (stopped) {
          toastStoppedOnce(res.task_id || ("inst:" + inst.id), res.new_ip, res.attempts);
        } else if (res.matched === false) {
          MBot.toast(tr("instances.ip_changed_prefix_miss", "已换 " + (res.attempts || 1) + " 次，未撞中目标段，当前 IP 是 " + (res.new_ip || "—"), { count: res.attempts || 1, ip: res.new_ip || "—" }), "info");
        } else if (res.prefix) {
          MBot.toast(tr("instances.ip_changed_prefix_hit", "已换 " + (res.attempts || 1) + " 次，撞中目标段：" + (res.old_ip || "—") + " → " + (res.new_ip || "—"), { count: res.attempts || 1, old: res.old_ip || "—", new: res.new_ip || "—" }), "success");
        } else {
          MBot.toast(tr("instances.ip_changed", "换 IP 成功：" + (res.old_ip || "—") + " → " + (res.new_ip || "—"), { old: res.old_ip || "—", new: res.new_ip || "—" }), "success");
        }
        var dnsSync = res.dns_sync || {};
        if (dnsSync.updated && dnsSync.updated.length) {
          MBot.toast(tr("instances.dns_synced", "绑定域名已同步到新 IP：" + dnsSync.updated.join("、"), { names: dnsSync.updated.join("、") }), "success");
        }
        if (dnsSync.failed && dnsSync.failed.length) {
          var failedNames = dnsSync.failed.map(function (f) { return f.name; }).join("、");
          MBot.toast(tr("instances.dns_sync_failed", "绑定域名同步失败：" + failedNames + "，可重试", { names: failedNames }), "error");
          if (window.confirm(tr("instances.dns_sync_retry", "绑定域名同步失败（" + failedNames + "），现在重试吗？", { names: failedNames }))) {
            try {
              var retryRes = await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(inst.id) + "/sync-domain-dns", currentProfile, currentRegion), {
                method: "POST",
                body: { old_ip: res.old_ip },
              });
              var retryUpdated = (retryRes.dns_sync && retryRes.dns_sync.updated) || [];
              MBot.toast(tr("instances.dns_synced", "绑定域名已同步到新 IP：" + retryUpdated.join("、"), { names: retryUpdated.join("、") }), "success");
            } catch (retryErr) {
              MBot.toast(tr("instances.dns_sync_failed", "绑定域名同步失败：" + retryErr.message, { names: retryErr.message }), "error");
            }
          }
        }
        resetChangeIpModal();
        MBot.closeModal("change-ip-modal");
        MBot.cacheClear("inst:");
        await loadInstances();
      } catch (err) {
        clearChangeIp(inst.id);
        resetChangeIpModal();
        MBot.toast(tr("instances.ip_change_failed", "换 IP 失败：" + err.message, { error: err.message }), "error");
      }
    });

    document.getElementById("btn-stop-change-ip").addEventListener("click", function () {
      if (!changeIpTarget) return;
      stopChangeIp(changeIpTarget.id);
    });

    // Confirm resize: the frontend validates against the free-tier cap first; the backend validates again. 确认升/降配：前端先按免费额度上限校验，后端再校验一次。
    document.getElementById("resize-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!resizeTarget) return;
      var ocpus = parseInt(document.getElementById("resize-ocpus").value, 10);
      var memory = parseInt(document.getElementById("resize-memory").value, 10);
      if (!ocpus || ocpus < 1 || ocpus > 4) {
        MBot.toast(tr("instances.ocpu_range", "OCPU 必须在 1–4 之间（免费额度上限 4 核）"), "error");
        return;
      }
      if (!memory || memory < 1 || memory > 24) {
        MBot.toast(tr("instances.memory_range", "内存必须在 1–24GB 之间（免费额度上限 24GB）"), "error");
        return;
      }
      try {
        await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(resizeTarget.id) + "/resize", currentProfile, currentRegion), {
          method: "POST",
          body: { ocpus: ocpus, memory_gb: memory, confirm: true },
        });
        MBot.toast(tr("instances.resize_spec_submitted", "改规格已提交（" + ocpus + " 核 / " + memory + "GB），实例可能会重启", { ocpus: ocpus, memory: memory }), "success");
        MBot.closeModal("resize-modal");
        MBot.cacheClear("inst:");
        await loadInstances();
      } catch (err) {
        MBot.toast(tr("instances.resize_spec_failed", "升/降配失败：" + err.message, { error: err.message }), "error");
      }
    });

    document.getElementById("btn-confirm-batch-terminate").addEventListener("click", async function () {
      MBot.closeModal("batch-terminate-modal");
      await batchAction("terminate", batchLabel("terminate"), true);
    });

    document.getElementById("rename-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!renameTarget) return;
      var newName = document.getElementById("rename-name").value.trim();
      if (!newName) {
        MBot.toast(tr("instances.rename_empty", "新实例名不能为空"), "error");
        return;
      }
      try {
        await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(renameTarget.id) + "/rename", currentProfile, currentRegion), {
          method: "POST",
          body: { name: newName },
        });
        MBot.toast(tr("instances.renamed", "实例已改名为 " + newName, { name: newName }), "success");
        MBot.closeModal("rename-modal");
        MBot.cacheClear("inst:");
        await loadInstances();
      } catch (err) {
        MBot.toast(tr("instances.rename_failed", "改名失败：" + err.message, { error: err.message }), "error");
      }
    });

    // Confirm one-click DD: the typed name must match the instance name exactly. 确认一键 DD：输入名必须与实例名完全一致。
    var ddForm = document.getElementById("dd-form");
    if (ddForm) ddForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!ddTarget) return;
      var confirmName = document.getElementById("dd-confirm-name").value;
      if (confirmName !== norm(ddTarget).name) {
        MBot.toast(tr("instances.dd_name_mismatch", "输入的实例名与实际不符，请完整输入实例名"), "error");
        return;
      }
      var rootPassword = document.getElementById("dd-root-password").value;
      try {
        await MBot.api(MBot.withProfile("/api/instances/" + encodeURIComponent(ddTarget.id) + "/dd", currentProfile, currentRegion), {
          method: "POST",
          body: { confirm: true, confirm_name: confirmName, root_password: rootPassword },
        });
        MBot.toast(tr("instances.dd_submitted", "一键 DD 已提交，正在重装为 Debian 13，完成后双通道通知"), "success");
        MBot.closeModal("dd-modal");
        MBot.cacheClear("inst:");
        await loadInstances();
      } catch (err) {
        MBot.toast(tr("instances.dd_failed", "一键 DD 失败：" + err.message, { error: err.message }), "error");
      }
    });

    document.getElementById("btn-copy-console").addEventListener("click", function () {
      if (consoleCommand) MBot.copyText(consoleCommand, tr("instances.copy_console_command", "连接命令"));
    });

    // Serial console direct connect: the backend dials the OCI console
    // host from the displayed connection command and returns a session;
    // open it straight in the terminal page (same as the card SSH button,
    // no copy-paste needed). 串行控制台直接连接：后端按弹窗里的连接命令
    // 直连 OCI 控制台主机，拿到会话后直接在终端页打开（与卡片 SSH 按钮
    // 一样，不用复制命令再去别处跑）。
    document.getElementById("btn-connect-console").addEventListener("click", async function () {
      if (!consoleCommand) return;
      // Double-click guard: disable the button at once so a second click
      // cannot fire a second POST — two POSTs would open two SSH clients
      // on the same OCI console connection and OCI kicks one with
      // "Another ssh client has connected". Re-enable only on error;
      // success navigates to the terminal page. The button is looked up
      // by id (not `this`: the listener may be invoked without the
      // element as receiver). 防重复点击：点下立即禁用，避免第二个 POST
      //（两个 POST 会在同一个 OCI 控制台连接上开两个 SSH 客户端，OCI 会
      // 踢掉一个）；失败时才恢复，成功直接跳走。用 id 取按钮（不用 this，
      // 监听器被调用时 this 未必是按钮）。
      var btn = document.getElementById("btn-connect-console");
      if (btn.disabled) return;
      btn.disabled = true;
      var label = tr("instances.console", "串行控制台") + (consoleTarget ? (isEn() ? ": " : "：") + norm(consoleTarget).name : "");
      // Host-key errors (409 unknown_host_key / host_key_changed) show
      // the fingerprint for the user to confirm (MBot.confirmHostKey)
      // and retry. The console connect has two host keys (gateway +
      // instance), so allow up to 3 attempts: each 409 is confirmed
      // once and retried. 主机密钥错误（409）时弹指纹确认、确认后重
      // 连；控制台直连涉及网关与实例两把主机密钥，最多试 3 次，每次
      // 409 确认一次再重连。
      var res = null;
      var lastErr = null;
      for (var attempt = 0; attempt < 3; attempt++) {
        try {
          res = await MBot.api("/api/ssh/connect-console", {
            method: "POST",
            // noRedirect: a 401 here means console key auth failed, not a
            // login failure — show the error instead of bouncing to /login.
            // noRedirect：这里的 401 是控制台密钥认证失败，不是没登录，
            // 要显示报错而不是跳回登录页。
            noRedirect: true,
            body: { connection_string: consoleCommand, label: label },
          });
          lastErr = null;
          break;
        } catch (err) {
          lastErr = err;
          if (err.data && MBot.confirmHostKey && await MBot.confirmHostKey(err.data)) continue;
          break;
        }
      }
      if (lastErr) {
        btn.disabled = false;
        MBot.toast(tr("instances.console_connect_failed", "串行控制台直连失败：" + lastErr.message, { error: lastErr.message }), "error");
        return;
      }
      MBot.closeModal("console-modal");
      // Pass the instance OCID so the terminal page can auto-login with
      // the saved boot root password (see terminal.js consoleAutoLogin).
      // Use console_instance (not instance: ?instance= already means
      // one-click SSH auto-connect on the terminal page). 把实例 OCID
      // 传给终端页，让它能用保存的开机 root 密码自动登录（见
      // terminal.js 的 consoleAutoLogin）。用 console_instance（不用
      // instance：终端页上 ?instance= 已是一键 SSH 自动连接的意思）。
      var instParam = "";
      if (consoleTarget) {
        var instId = consoleTarget.id || norm(consoleTarget).id;
        if (instId) instParam = "&console_instance=" + encodeURIComponent(instId);
      }
      window.location.href = "/terminal?session=" + encodeURIComponent(res.session_id) +
        "&label=" + encodeURIComponent(label) + instParam;
    });
  });
})();
