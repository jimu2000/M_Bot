/* 创建实例逻辑：四卡表单、快捷开机预设、配额预检、提交创建
 *
 * 注意（与后端 API 的对应关系，以后端实际实现为准）：
 * - 后端 POST /api/create 要求 subnet_id / availability_domain 必填，
 *   ssh_keys_file 是可选项（为空时不传公钥，只靠 root 密码登录）；
 * - 可用域 / 子网 / SSH 公钥文件由 GET /api/create/defaults 按当前
 *   账号与工作区域自动填充（与机器人开机表单同一套部署配置）；SSH
 *   公钥文件只在服务器上真实存在时才填，没有就留空；多区订阅的
 *   账号有二级区域下拉，切换区域后重新填充；
 * - ssh_keys_file 必须是面板服务器上的公钥文件路径（后端直传 OCI CLI
 *   --ssh-authorized-keys-file），不支持粘贴公钥内容；点“上传 .pub”
 *   可把本地公钥传到服务器（POST /api/ssh-keys/upload，追加去重），
 *   上传完路径自动填入表单；
 * - A1 的 ocpus/memory_gb 以 --shape-config 传给 launch（E2 是固定规格，
 *   不传 shape-config），boot_volume_size_gbs / assign_public_ip /
 *   assign_ipv6 / min_delay / max_delay / user_data 全部已接入后端，
 *   由 Grabber 传给 OCI CLI（见 oci/grabber.py）。 */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) {
    return I18n ? I18n.t(key, params) : key;
  }

  var SHAPE_E2 = "VM.Standard.E2.1.Micro";
  var SHAPE_A1 = "VM.Standard.A1.Flex";

  function $(id) { return document.getElementById(id); }

  function showError(msg) {
    var el = $("create-error");
    el.textContent = msg;
    el.hidden = false;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function hideError() { $("create-error").hidden = true; }

  // E2 is a fixed shape (1 OCPU / 1 GB); selecting it locks the OCPU/memory inputs. E2 是固定规格（1 OCPU / 1 GB），选中时锁定 OCPU/内存输入。
  function onShapeChange() {
    var isE2 = $("shape").value === SHAPE_E2;
    $("ocpus").disabled = isE2;
    $("memory-gb").disabled = isE2;
    $("e2-hint").hidden = !isE2;
    if (isE2) {
      $("ocpus").value = 1;
      $("memory-gb").value = 1;
      selectImageByArch("x86_64");
    } else {
      selectImageByArch("aarch64");
    }
  }

  function selectImageByArch(arch) {
    var sel = $("image-id");
    for (var i = 0; i < sel.options.length; i++) {
      if (sel.options[i].getAttribute("data-arch") === arch) {
        sel.selectedIndex = i;
        return;
      }
    }
  }

  function applyPreset(card) {
    var shape = card.getAttribute("data-shape");
    $("shape").value = shape;
    onShapeChange();
    if (shape !== SHAPE_E2) {
      $("ocpus").value = card.getAttribute("data-ocpus");
      $("memory-gb").value = card.getAttribute("data-memory");
    }
    selectImageByArch(card.getAttribute("data-arch"));
    var disk = card.getAttribute("data-disk");
    if (disk) $("disk-gb").value = disk;
    document.querySelectorAll(".preset-card").forEach(function (c) {
      c.style.borderColor = "";
      c.style.boxShadow = "";
    });
    card.style.borderColor = "var(--accent)";
    card.style.boxShadow = "var(--shadow)";
    MBot.toast(t("create.preset_applied", { name: card.querySelector("b").textContent }), "success");
  }

  function collectPayload() {
    var shape = $("shape").value;
    var isE2 = shape === SHAPE_E2;
    var name = $("display-name").value.trim();
    if (!name) {
      // When the instance name is left empty, it is auto-generated: free instances use type + date (same rule as the bot, e.g. AMD_2026-11-24 / ARM_2026-11-24); other shapes keep the timestamp format. 实例名留空时自动生成：免费实例按类型 + 日期（与机器人同规则，如 AMD_2026-11-24 / ARM_2026-11-24）；其他形状沿用时间戳格式。
      var d = new Date();
      if (shape === SHAPE_E2 || shape === SHAPE_A1) {
        var prefix = shape === SHAPE_E2 ? "AMD" : "ARM";
        name = prefix + "_" + d.getFullYear() + "-" +
               String(d.getMonth() + 1).padStart(2, "0") + "-" +
               String(d.getDate()).padStart(2, "0");
      } else {
        name = "mbot-" + String(d.getMonth() + 1).padStart(2, "0") + String(d.getDate()).padStart(2, "0") +
               "-" + String(d.getHours()).padStart(2, "0") + String(d.getMinutes()).padStart(2, "0");
      }
    }
    return {
      profile: $("profile").value || null,
      region: $("region-select").value || null,
      shape: shape,
      ocpus: isE2 ? 1 : parseInt($("ocpus").value, 10),
      memory_gb: isE2 ? 1 : parseInt($("memory-gb").value, 10),
      // A custom image OCID takes priority over the dropdown (fill the target region's image OCID for cross-region creation). 自定义镜像 OCID 优先于下拉（跨区域创建时填该区域的镜像 OCID）。
      image_id: $("image-id-custom").value.trim() || $("image-id").value,
      display_name: name,
      // Two required backend fields (collected in card 3) + an optional SSH public key file (empty means root password only). 后端必填两项（卡 3 收集）+ 可选 SSH 公钥文件（为空时只靠 root 密码）。
      subnet_id: $("subnet-id").value.trim(),
      availability_domain: $("availability-domain").value.trim(),
      ssh_keys_file: $("ssh-keys-file").value.trim(),
      // Disk: 47 or empty = the image default (send null; the backend omits the parameter); an explicit size must be at least 50 GB (an explicit 47 is rejected by OCI). 硬盘：47 或留空 = 镜像默认（发 null，后端不传该参数）；显式指定最少 50GB（显式传 47 会被 OCI 拒绝）。
      boot_volume_size_gbs: (function () {
        var disk = parseInt($("disk-gb").value, 10);
        return (isNaN(disk) || disk <= 47) ? null : disk;
      })(),
      assign_public_ip: $("public-ip").checked,
      assign_ipv6: $("ipv6").checked,
      min_delay: parseInt($("min-delay").value, 10) || 0,
      max_delay: parseInt($("max-delay").value, 10) || 0,
      target_cpu: $("target-cpu").value.trim(),
      user_data: $("startup-script").value,
      // DD reinstall: on, the instance is reinstalled to Debian 13 and the startup script runs after DD as the init script; off, the script runs as a cloud-init boot script. DD 重装：开时实例重装为 Debian 13，启动脚本在 DD 后作初始化脚本执行；关时脚本作 cloud-init 开机脚本。
      dd: $("dd").checked,
      // Install the VPS security hardening script after DD (v2.35.0 switch; default on). DD 后是否安装 VPS 安全加固脚本（v2.35.0 开关，默认勾选）；DD 关着时不起作用。
      install_security: $("install-security").checked,
      // Root login: on by default; the frontend prefills a UUID password, and the backend generates one when left empty. root 登录：默认开启；密码前端预填 UUID，留空由后端生成。
      root_login: $("root-login").checked,
      root_password: $("root-login").checked
        ? $("root-password").value.trim() : "",
    };
  }

  function generateUuidPassword() {
    // UUID4 as 32 hex chars (hyphens stripped), same as the bot. UUID4 的 32 位十六进制（去掉连字符），与机器人端一致。
    if (window.crypto && window.crypto.randomUUID) {
      return window.crypto.randomUUID().replace(/-/g, "");
    }
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    return Array.from(bytes, function (b) {
      return b.toString(16).padStart(2, "0");
    }).join("");
  }

  async function submitCreate(e) {
    e.preventDefault();
    hideError();
    var payload = collectPayload();
    // Image arch vs shape pre-check (ARM panel full test Bug 6): with no custom image OCID, the dropdown option's data-arch is compared against the shape's required arch (E2 needs x86_64, A1 needs aarch64); a mismatch is rejected here instead of failing in Oracle with InvalidParameter. 镜像架构与形状事前校验：没填自定义镜像时，用下拉选项的 data-arch 对形状要求的架构（E2 要 x86_64，A1 要 aarch64），不匹配直接报错，不等 OCI 报 InvalidParameter。
    if (!$("image-id-custom").value.trim()) {
      var selArch = $("image-id").selectedOptions[0].getAttribute("data-arch");
      var needArch = payload.shape === SHAPE_E2 ? "x86_64" : "aarch64";
      if (selArch && selArch !== needArch) {
        showError(t("create.arch_mismatch", { arch: selArch, shape: payload.shape, need: needArch }));
        return;
      }
    }
    var diskRaw = parseInt($("disk-gb").value, 10);
    if (!isNaN(diskRaw) && diskRaw > 47 && diskRaw < 50) {
      showError(t("create.disk_min"));
      return;
    }
    if (!payload.ocpus || payload.ocpus < 1 || !payload.memory_gb || payload.memory_gb < 1) {
      showError(t("create.invalid_shape"));
      return;
    }
    if (!payload.availability_domain || !payload.subnet_id) {
      showError(t("create.need_ad_subnet"));
      return;
    }
    var btn = $("btn-create");
    btn.disabled = true;
    btn.textContent = t("create.checking_quota");
    try {
      // First run the quota pre-check (with the current account and region; it checks that region's free quota). 先调配额预检（带当前账号与区域，预检该区域的免费额度）。
      var check = await MBot.api(MBot.withProfile("/api/quota/can-launch", payload.profile, payload.region), {
        method: "POST",
        body: { shape: payload.shape, ocpus: payload.ocpus, memory_gb: payload.memory_gb },
      });
      if (!check.can_launch) {
        showError(t("create.quota_insufficient", { reason: check.reason || t("create.quota_exhausted") }));
        return;
      }
      btn.textContent = t("create.creating");
      var result = await MBot.api("/api/create", { method: "POST", body: payload });
      MBot.toast(t("create.task_submitted"), "success");
      if (result.root_password) {
        // The root password is shown here once; it is also saved server-side (per-instance credential store) and can be viewed masked (click to copy) in the instance detail after the instance boots; on a successful grab it is also included in the Telegram / Bark notice. root 密码这里显示一次；它也已保存，开机成功后可在实例详情里查看（已隐藏，点击可复制），抢机成功后还会在 Telegram / Bark 通知里带上。
        await MBot.confirmDialog(
          t("create.root_password_title"),
          "<p>" + t("create.root_password_note1") + "</p>" +
          "<p><code>" + MBot.escapeHtml(result.root_password) + "</code></p>" +
          "<p>" + t("create.root_password_note2") + "</p>",
          t("create.noted"));
      }
      window.location.href = "/tasks";
    } catch (err) {
      showError(t("create.create_failed", { error: err.message }));
    } finally {
      btn.disabled = false;
      btn.textContent = t("create.submit");
    }
  }

  function onRootLoginChange() {
    var on = $("root-login").checked;
    $("root-password").disabled = !on;
    $("btn-regen-password").disabled = !on;
  }

  // Load the create defaults (availability domain / subnet / SSH public key file): the backend picks them from the deploy config for the current account and working region; the SSH public key file path is only returned when it really exists on the server, otherwise left empty. Reload when switching account or region. 加载创建默认值（可用域 / 子网 / SSH 公钥文件）：后端按当前账号与工作区域从部署配置里取；SSH 公钥文件只在服务器上真实存在时才返回路径，没有就不填。切换账号或区域时重新加载。
  async function loadDefaults() {
    try {
      var profile = $("profile").value || null;
      var region = $("region-select").value || null;
      var data = await MBot.api(MBot.withProfile("/api/create/defaults", profile, region));
      if (data.availability_domain) $("availability-domain").value = data.availability_domain;
      if (data.subnet_id) $("subnet-id").value = data.subnet_id;
      if (data.ssh_keys_file) $("ssh-keys-file").value = data.ssh_keys_file;
    } catch (err) {
      // A failed defaults load does not block the form (the user can fill it in by hand). 默认值加载失败不阻塞表单（用户手填即可）。
    }
  }

  // Upload a local .pub file to the panel server's keys file (POST /api/ssh-keys/upload, multipart). On success the returned path is filled into the SSH keys path input. 上传本地 .pub 到面板服务器的 keys 文件（POST /api/ssh-keys/upload，multipart），成功后把返回路径填进 SSH 公钥路径输入框。
  async function uploadSshKey(file) {
    var formData = new FormData();
    formData.append("key_file", file);
    try {
      var csrf = await MBot.csrfToken();
      var res = await fetch("/api/ssh-keys/upload",
        { method: "POST", body: formData, credentials: "same-origin",
          headers: csrf ? { "X-CSRF-Token": csrf } : {} });
      var data = await res.json();
      if (!data.ok) {
        throw new Error(data.detail || data.message || data.error ||
                        t("create.ssh_keys_upload_failed"));
      }
      if (data.ssh_keys_file) {
        $("ssh-keys-file").value = data.ssh_keys_file;
      }
      MBot.toast(t("create.ssh_keys_upload_ok",
                   { added: data.added, total: data.total }));
    } catch (err) {
      showError(t("create.ssh_keys_upload_failed") + "：" +
                (err.message || err));
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Fill the profile dropdown (restoring the last choice), then the region dropdown (only for multi-region accounts), then load the network defaults for that account + region. On failure, keep the default account and still load its defaults without blocking the form. 填 profile 下拉（恢复上次选择），再填区域下拉（多区账号才显示），最后加载该账号 + 区域的网络默认值。失败时保持默认账号，仍按默认账号加载默认值，不阻塞表单。
    var profileSelect = $("profile");
    var regionSelect = $("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      MBot.fillRegionSelect(regionSelect, profile);
      loadDefaults();
    }, loadDefaults);
    profileSelect.addEventListener("change", function (e) {
      MBot.setProfile(e.target.value);
      // Switching accounts resets the region to the new account's home region (same as the bot). 切账号时区域重置为新账号的主区（与机器人端一致）。
      MBot.setRegion(null);
      MBot.fillRegionSelect(regionSelect, e.target.value);
      loadDefaults();
    });
    regionSelect.addEventListener("change", function (e) {
      MBot.setRegion(e.target.value);
      loadDefaults();
    });
    $("shape").addEventListener("change", onShapeChange);
    onShapeChange();
    // The security-hardening checkbox only applies when DD is on; hide it when DD is off (same pattern as onRootLoginChange). 安全加固复选框只在 DD 开着时才起作用，DD 关时隐藏（与 onRootLoginChange 同款写法）。
    function onDdChange() {
      var show = $("dd").checked;
      $("install-security-row").hidden = !show;
      $("install-security-hint").hidden = !show;
    }
    $("dd").addEventListener("change", onDdChange);
    onDdChange();
    // The root password is prefilled with a random UUID by default; the input is disabled when root login is turned off. root 密码默认预填一个随机 UUID；关掉 root 登录时禁用输入框。
    $("root-password").value = generateUuidPassword();
    $("root-login").addEventListener("change", onRootLoginChange);
    onRootLoginChange();
    $("btn-regen-password").addEventListener("click", function () {
      $("root-password").value = generateUuidPassword();
    });
    $("btn-upload-ssh-key").addEventListener("click", function () {
      $("ssh-key-file-input").click();
    });
    $("ssh-key-file-input").addEventListener("change", function (e) {
      var file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (file) uploadSshKey(file);
    });
    document.getElementById("preset-grid").addEventListener("click", function (e) {
      var card = e.target.closest(".preset-card");
      if (card) applyPreset(card);
    });
    document.getElementById("preset-grid").addEventListener("keydown", function (e) {
      if ((e.key === "Enter" || e.key === " ") && e.target.classList.contains("preset-card")) {
        e.preventDefault();
        applyPreset(e.target);
      }
    });
    $("create-form").addEventListener("submit", submitCreate);
  });
})();
