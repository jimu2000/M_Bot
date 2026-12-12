/* 救机页逻辑：前置检查 / 安全恢复 / 无盘救机 / 孤儿盘 / Netboot 向导 / 控制台连接 / 半自动救砖（串行控制台终端 + 步骤机） */
(function () {
  "use strict";
  var MBot = window.MBot;
  var I18n = window.MBotI18n;
  function t(key, params) { return I18n ? I18n.t(key, params) : key; }

  var instances = [];
  var backups = [];
  var currentProfile = null;
  var currentRegion = null;
  var shrinkOpen = false;
  var shrinkLoadedLang = null;
  var sshlockOpen = false;
  var sshlockLoadedLang = null;
  var autoRunId = null;
  var autoRun = null;
  var autoPollTimer = null;

  function qs(id) { return document.getElementById(id); }

  function withProfile(url) {
    return MBot.withProfile(url, currentProfile, currentRegion);
  }

  function fillInstanceSelects() {
    ["preflight-instance", "restore-instance", "diskless-instance",
     "netboot-instance", "auto-rescue-instance", "tftp-instance"].forEach(function (id) {
      var sel = qs(id);
      if (!sel) return;
      sel.innerHTML = instances.map(function (inst, i) {
        return "<option value=\"" + i + "\">" +
          MBot.escapeHtml(inst.name || inst.id) + "（" +
          MBot.escapeHtml(inst.state || "?") + "）</option>";
      }).join("");
    });
  }

  function fillBackupSelect() {
    var sel = qs("restore-backup");
    if (!sel) return;
    sel.innerHTML = backups.map(function (b, i) {
      return "<option value=\"" + i + "\">" +
        MBot.escapeHtml(b.name || b.id) + "（" +
        MBot.escapeHtml(b.state || "?") + "，" + (b.size || "?") + " GB）</option>";
    }).join("");
  }

  function loadInstances() {
    return MBot.api(withProfile("/api/instances")).then(function (r) {
      instances = (r.instances || []).map(function (inst) {
        return {
          id: inst.instanceId || inst.id,
          name: inst.displayName || inst["display-name"] || inst.id,
          state: inst.lifecycleState || inst["lifecycle-state"] || "",
        };
      });
      fillInstanceSelects();
    });
  }

  function loadBackups() {
    return MBot.api(withProfile("/api/boot-backups")).then(function (r) {
      backups = (r.backups || []).map(function (b) {
        return {
          id: b.backupId || b.id,
          name: b.displayName || b["display-name"] || b.id,
          size: b.sizeInGBs != null ? b.sizeInGBs : b["size-in-gbs"],
          state: b.lifecycleState || b["lifecycle-state"] || "",
        };
      });
      fillBackupSelect();
    });
  }

  function loadOrphans() {
    var tbody = qs("orphan-tbody");
    return MBot.api(withProfile("/api/rescue/orphans")).then(function (r) {
      var list = r.orphans || [];
      qs("orphan-total").textContent =
        t("rescue.orphan_total", { count: r.count || 0, gb: r.total_gb || 0 });
      if (!list.length) {
        tbody.innerHTML = "<tr><td colspan=\"4\" style=\"text-align: center; color: var(--text-muted);\">" + MBot.escapeHtml(t("rescue.no_orphans")) + "</td></tr>";
        return;
      }
      tbody.innerHTML = list.map(function (o) {
        return "<tr><td><b>" + MBot.escapeHtml(o.displayName || o.id) + "</b></td>" +
          "<td>" + MBot.escapeHtml(o.sizeInGBs) + " GB</td>" +
          "<td>" + MBot.escapeHtml(o.lifecycleState || "") + "</td>" +
          "<td><button type=\"button\" class=\"btn btn-sm btn-danger\" data-orphan=\"" +
          MBot.escapeHtml(o.volumeId || o.id) + "\">" + MBot.escapeHtml(t("rescue.delete_orphan")) + "</button></td></tr>";
      }).join("");
    });
  }

  function loadConsoles() {
    return MBot.api(withProfile("/api/rescue/console")).then(function (r) {
      var list = r.connections || [];
      qs("console-list").textContent = list.length
        ? list.map(function (c) {
            return (c["instance-id"] || c.instanceId || "?") + " · " +
              (c["lifecycle-state"] || c.lifecycleState || "?") + "\n" +
              (c["connection-string"] || c.connectionString || "");
          }).join("\n\n")
        : t("rescue.no_consoles");
    });
  }

  function loadAll() {
    return Promise.all([loadInstances(), loadBackups(), loadOrphans(), loadConsoles(), loadTftpStatus()])
      .catch(function (err) { MBot.toast(t("rescue.load_failed", { error: err.message })); });
  }

  /* TFTP 救砖节点开关：状态展示 + 两步确认开/关（先拿预览弹框，
     用户确认后带 confirm=true 再调一次；不用原生 confirm 弹框）。 */
  var tftpStatus = null;

  function renderTftpStatus(status) {
    tftpStatus = status;
    var el = qs("tftp-status");
    if (!el) return;
    if (!status) { el.textContent = t("rescue.tftp_load_failed"); return; }
    var lines = [];
    lines.push(t("rescue.tftp_state", { state: status.enabled ? t("rescue.tftp_on") : t("rescue.tftp_off") }));
    if (status.enabled) {
      lines.push(t("rescue.tftp_node", { ip: status.node_ip || "?" }));
      lines.push(t("rescue.tftp_expires", { time: status.expires_at || "?" }));
      lines.push(t("rescue.tftp_source_line", { source: status.allowed_source || "?" }));
      lines.push(t("rescue.tftp_auto_off", { minutes: status.auto_off_minutes != null ? status.auto_off_minutes : "?" }));
      if (status.stop_after_run_id) {
        lines.push(t("rescue.tftp_run", { run: status.stop_after_run_id }));
      }
    }
    if (status.expired) lines.push(t("rescue.tftp_expired"));
    if (!status.enabled && status.firewall) lines.push(t("rescue.tftp_stopped_pending"));
    else if (status.firewall_cleanup === "manual") lines.push(t(status.enabled ? "rescue.tftp_manual_check" : "rescue.tftp_stopped_manual"));
    var ready = status.files_ready || {};
    var missing = Object.keys(ready).filter(function (k) { return !ready[k]; });
    lines.push(missing.length ? t("rescue.tftp_files_missing", { files: missing.join("、") }) : t("rescue.tftp_files_ready"));
    if (!status.panel_security_list_configured) {
      lines.push(t("rescue.tftp_no_panel_sl"));
    }
    el.textContent = lines.join("\n");
  }

  function loadTftpStatus() {
    return MBot.api("/api/rescue/tftp/status").then(function (r) {
      renderTftpStatus(r);
    }).catch(function () {
      renderTftpStatus(null);
    });
  }

  function tftpPreviewHtml(preview) {
    var lines = [];
    lines.push("<p>" + MBot.escapeHtml(t("rescue.tftp_preview_node", { ip: preview.node_ip || t("rescue.tftp_node_unknown") })) + "</p>");
    lines.push("<p>" + MBot.escapeHtml(t("rescue.tftp_preview_source", { source: preview.allowed_source || "?" })) + "</p>");
    lines.push("<p>" + MBot.escapeHtml(t("rescue.tftp_preview_expires", { time: preview.expires_at || "?" })) + "</p>");
    (preview.firewall_actions || []).forEach(function (a) {
      lines.push("<p>• " + MBot.escapeHtml(a) + "</p>");
    });
    if (preview.wide_open_warning) {
      lines.push("<p><strong>" + MBot.escapeHtml(preview.wide_open_warning) + "</strong></p>");
    }
    if (preview.shared_warning) {
      lines.push("<p>" + MBot.escapeHtml(preview.shared_warning) + "</p>");
    }
    return lines.join("");
  }

  function onTftpStart() {
    var minutes = Number(qs("tftp-minutes").value);
    if (!Number.isInteger(minutes) || minutes < 5 || minutes > 480) {
      MBot.toast(t("rescue.tftp_minutes_invalid"), "error");
      return;
    }
    var kind = qs("tftp-source-kind").value;
    var body = { auto_off_minutes: minutes, preview: true };
    if (kind === "custom") {
      body.allowed_source_kind = "custom";
      body.allowed_source = qs("tftp-source").value.trim();
      if (!body.allowed_source) { MBot.toast(t("rescue.tftp_source_required"), "error"); return; }
    } else if (kind === "instance") {
      var inst = selectedInstance("tftp-instance");
      if (!inst) return;
      body.instance_id = inst.id;
    } else {
      body.allowed_source_kind = kind;
    }
    if (autoRunId) body.stop_after_run_id = autoRunId;
    MBot.api(withProfile("/api/rescue/tftp/start"), { method: "POST", body: body })
      .then(function (res) {
        if (!res.needs_confirm) return res;
        return MBot.confirmDialog(
          t("rescue.tftp_start_confirm_title"),
          tftpPreviewHtml(res.preview || {}),
          t("rescue.tftp_start_confirm"), true
        ).then(function (ok) {
          if (!ok) return null;
          var execBody = Object.assign({}, body, { preview: false, confirm: true });
          return MBot.api(withProfile("/api/rescue/tftp/start"), { method: "POST", body: execBody });
        });
      })
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        qs("tftp-result").textContent = t("rescue.tftp_started", { ip: res.node_ip || "?" });
        loadTftpStatus();
      })
      .catch(function (err) {
        qs("tftp-result").textContent = t("rescue.tftp_start_failed", { error: err.message });
      });
  }

  function onTftpStop() {
    MBot.api("/api/rescue/tftp/stop", { method: "POST", body: { preview: true } })
      .then(function (res) {
        if (!res.needs_confirm) return res;
        var preview = res.preview || {};
        var lines = (preview.firewall_actions || []).map(function (a) {
          return "<p>• " + MBot.escapeHtml(a) + "</p>";
        }).join("");
        return MBot.confirmDialog(
          t("rescue.tftp_stop_confirm_title"), lines,
          t("rescue.tftp_stop_confirm"), true
        ).then(function (ok) {
          if (!ok) return null;
          return MBot.api("/api/rescue/tftp/stop", { method: "POST", body: { confirm: true } });
        });
      })
      .then(function (res) {
        if (!res) { MBot.toast("已取消", "info"); return; }
        qs("tftp-result").textContent = res.firewall ? t("rescue.tftp_stopped_pending") : (res.firewall_cleanup === "manual" ? t("rescue.tftp_stopped_manual") : t("rescue.tftp_stopped"));
        loadTftpStatus();
      })
      .catch(function (err) {
        qs("tftp-result").textContent = t("rescue.tftp_stop_failed", { error: err.message });
      });
  }

  /* 缩容教程：只读静态片段，按当前语言加载（zh/en），跟随语言切换重载。
     Shrink tutorial: read-only static fragment, loaded for the current
     language and reloaded on language switch. */
  function shrinkLang() {
    return (I18n && I18n.getLang && I18n.getLang() === "en") ? "en" : "zh";
  }

  function loadShrinkTutorial() {
    var box = qs("shrink-tutorial");
    if (!box) return;
    var lang = shrinkLang();
    if (shrinkLoadedLang === lang) return;
    if (typeof window.fetch !== "function") {
      box.textContent = t("rescue.shrink_load_failed", { error: "fetch" });
      return;
    }
    box.textContent = t("rescue.loading");
    window.fetch("/static/docs/shrink-tutorial-" + lang + ".html").then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.text();
    }).then(function (html) {
      box.innerHTML = html;
      shrinkLoadedLang = lang;
    }).catch(function (err) {
      box.textContent = t("rescue.shrink_load_failed", { error: err.message });
    });
  }

  function setShrinkOpen(open) {
    shrinkOpen = open;
    var box = qs("shrink-tutorial");
    var btn = qs("btn-shrink-tutorial");
    if (box) box.hidden = !open;
    if (btn) btn.textContent = t(open ? "rescue.shrink_hide" : "rescue.shrink_show");
    if (open) loadShrinkTutorial();
  }

  /* 锁定后恢复 SSH 教程：与缩容教程同款只读静态片段，按当前语言加载
     （zh/en），跟随语言切换重载；正文中文，标题中英双语。
     SSH-lockout tutorial: same read-only static-fragment pattern as the
     shrink tutorial, loaded for the current language and reloaded on
     language switch; body in Chinese, title bilingual. */
  function loadSshlockTutorial() {
    var box = qs("sshlock-tutorial");
    if (!box) return;
    var lang = shrinkLang();
    if (sshlockLoadedLang === lang) return;
    if (typeof window.fetch !== "function") {
      box.textContent = t("rescue.sshlock_load_failed", { error: "fetch" });
      return;
    }
    box.textContent = t("rescue.loading");
    window.fetch("/static/docs/ssh-lockout-tutorial-" + lang + ".html").then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.text();
    }).then(function (html) {
      box.innerHTML = html;
      sshlockLoadedLang = lang;
    }).catch(function (err) {
      box.textContent = t("rescue.sshlock_load_failed", { error: err.message });
    });
  }

  function setSshlockOpen(open) {
    sshlockOpen = open;
    var box = qs("sshlock-tutorial");
    var btn = qs("btn-sshlock-tutorial");
    if (box) box.hidden = !open;
    if (btn) btn.textContent = t(open ? "rescue.sshlock_hide" : "rescue.sshlock_show");
    if (open) loadSshlockTutorial();
  }

  /* ---------- 半自动救砖（串行控制台终端 + 步骤机） ---------- */

  function autoStepTitle(step) {
    var key = "rescue.auto_step_" + step.id;
    var text = t(key);
    return text === key ? (step.title || step.id) : text;
  }

  function autoRunFinished(r) {
    return r && (r.status === "done" || r.status === "failed" ||
      r.status === "stopped");
  }

  function renderAutoRun(r) {
    autoRun = r;
    var ol = qs("auto-rescue-steps");
    if (ol) {
      ol.innerHTML = (r.steps || []).map(function (s) {
        var statusText = t("rescue.auto_step_status_" + s.status);
        var detail = s.detail ? " — " + MBot.escapeHtml(s.detail) : "";
        return "<li><b>" + MBot.escapeHtml(autoStepTitle(s)) + "</b>： " +
          MBot.escapeHtml(statusText === "rescue.auto_step_status_" + s.status
            ? s.status : statusText) + detail + "</li>";
      }).join("");
    }
    var statusEl = qs("auto-rescue-status");
    if (statusEl) {
      var statusText = t("rescue.auto_status_" + r.status);
      statusEl.textContent = (statusText === "rescue.auto_status_" + r.status
        ? r.status : statusText) +
        (r.current_step ? "（" + autoStepTitle({ id: r.current_step }) + "）" : "");
    }
    var logEl = qs("auto-rescue-log");
    if (logEl) logEl.textContent = (r.log || []).join("\n");
    var actions = qs("auto-rescue-actions");
    if (actions) actions.hidden = !r || autoRunFinished(r) && !r.terminal_url;
    var confirmBtn = qs("btn-auto-rescue-confirm");
    if (confirmBtn) {
      confirmBtn.style.display =
        r.status === "awaiting_confirm" ? "" : "none";
    }
    var manualBtn = qs("btn-auto-rescue-manual-done");
    if (manualBtn) {
      manualBtn.style.display =
        r.status === "awaiting_manual" ? "" : "none";
    }
    var terminalBtn = qs("btn-auto-rescue-terminal");
    if (terminalBtn) {
      terminalBtn.style.display = r.terminal_url ? "" : "none";
    }
    var stopBtn = qs("btn-auto-rescue-stop");
    if (stopBtn) {
      stopBtn.style.display = autoRunFinished(r) ? "none" : "";
    }
  }

  function pollAutoRun() {
    if (!autoRunId) return;
    MBot.api(withProfile("/api/rescue/console-auto/" +
      encodeURIComponent(autoRunId))).then(function (r) {
      renderAutoRun(r);
      if (autoRunFinished(r)) {
        if (autoPollTimer) { clearInterval(autoPollTimer); autoPollTimer = null; }
      }
    }).catch(function (err) {
      MBot.toast(t("rescue.auto_poll_failed", { error: err.message }));
      if (autoPollTimer) { clearInterval(autoPollTimer); autoPollTimer = null; }
    });
  }

  function startAutoPoll() {
    if (autoPollTimer) clearInterval(autoPollTimer);
    autoPollTimer = setInterval(pollAutoRun, 2000);
    pollAutoRun();
  }

  /* 打开串行控制台 Web 终端：建连接 → 接通会话 → 新标签页开 /terminal。 */
  function openConsoleTerminal(inst) {
    if (!inst) return;
    if (!window.confirm(t("rescue.auto_open_confirm"))) return;
    MBot.api(withProfile("/api/rescue/console-open"), {
      method: "POST",
      body: { instance_id: inst.id, confirm: true },
    }).then(function (r) {
      if (r.terminal_url) window.open(r.terminal_url, "_blank");
      MBot.toast(t("rescue.auto_opened"));
    }).catch(function (err) {
      MBot.toast(t("rescue.auto_open_failed", { error: err.message }));
    });
  }

  function selectedInstance(selectId) {
    var sel = qs(selectId);
    if (!sel || !instances.length) return null;
    return instances[parseInt(sel.value, 10)] || null;
  }

  function init() {
    var profileSelect = qs("profile-select");
    var regionSelect = qs("region-select");
    MBot.fillProfileSelect(profileSelect).then(function (profile) {
      currentProfile = profile;
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadAll();
    }).catch(function () {
      loadAll();
    });
    // Re-render dynamic text after a language switch (selects, orphan table, console list go through the i18n dictionary). 语言切换后重渲染动态文案（下拉、孤儿盘表、控制台列表走 i18n 字典）。
    window.addEventListener("mbot-lang-change", function () {
      loadAll();
      if (shrinkOpen) setShrinkOpen(true);
      if (sshlockOpen) setSshlockOpen(true);
    });
    profileSelect.addEventListener("change", function (e) {
      currentProfile = e.target.value;
      MBot.setProfile(currentProfile);
      MBot.setRegion(null);
      currentRegion = MBot.fillRegionSelect(regionSelect, currentProfile);
      loadAll();
    });
    regionSelect.addEventListener("change", function (e) {
      currentRegion = e.target.value;
      MBot.setRegion(currentRegion);
      loadAll();
    });

    qs("btn-refresh-rescue").addEventListener("click", loadAll);
    qs("btn-tftp-start").addEventListener("click", onTftpStart);
    qs("btn-tftp-stop").addEventListener("click", onTftpStop);
    qs("tftp-source-kind").addEventListener("change", function (e) {
      qs("tftp-source").hidden = e.target.value !== "custom";
      qs("tftp-instance").hidden = e.target.value !== "instance";
    });

    var shrinkBtn = qs("btn-shrink-tutorial");
    if (shrinkBtn) shrinkBtn.addEventListener("click", function () { setShrinkOpen(!shrinkOpen); });

    var sshlockBtn = qs("btn-sshlock-tutorial");
    if (sshlockBtn) sshlockBtn.addEventListener("click", function () { setSshlockOpen(!sshlockOpen); });

    qs("btn-preflight").addEventListener("click", function () {
      var inst = selectedInstance("preflight-instance");
      var action = qs("preflight-action").value;
      if (!inst) return;
      qs("preflight-result").textContent = t("rescue.checking");
      MBot.api(withProfile("/api/rescue/preflight?instance_id=" +
        encodeURIComponent(inst.id) + "&action=" + encodeURIComponent(action))).then(function (r) {
        var lines = [t("rescue.verdict", { verdict: r.can_do ? t("rescue.can_do") : t("rescue.cannot_do") })];
        (r.blockers || []).forEach(function (b) { lines.push("⛔ " + b); });
        (r.warnings || []).forEach(function (w) { lines.push("⚠️ " + w); });
        var f = r.facts || {};
        lines.push(t("rescue.preflight_facts", {
          state: f.instance_state || "?",
          boot: f.has_boot_volume ? t("rescue.boot_attached") : t("rescue.boot_not_attached"),
          quota: f.remaining_gb != null ? f.remaining_gb + " GB" : "?",
        }));
        qs("preflight-result").textContent = lines.join("\n");
      }).catch(function (err) {
        qs("preflight-result").textContent = t("rescue.check_failed", { error: err.message });
      });
    });

    qs("btn-safe-restore").addEventListener("click", function () {
      var inst = selectedInstance("restore-instance");
      var sel = qs("restore-backup");
      var backup = sel && backups.length ? backups[parseInt(sel.value, 10)] : null;
      if (!inst || !backup) return;
      if (!window.confirm(t("rescue.restore_confirm"))) return;
      qs("restore-result").textContent = t("rescue.restoring");
      MBot.api(withProfile("/api/rescue/safe-restore"), {
        method: "POST",
        body: {
          instance_id: inst.id, backup_id: backup.id, confirm: true,
        },
      }).then(function (r) {
        var lines = [t("rescue.restore_done", { id: r.new_boot_volume_id || "?" })];
        lines.push(r.old_volume_deleted ? t("rescue.old_deleted_yes") : t("rescue.old_deleted_no"));
        (r.warnings || []).forEach(function (w) { lines.push("⚠️ " + w); });
        qs("restore-result").textContent = lines.join("\n");
        loadAll();
      }).catch(function (err) {
        qs("restore-result").textContent = t("rescue.restore_failed", { error: err.message });
      });
    });

    qs("btn-diskless-plan").addEventListener("click", function () {
      var inst = selectedInstance("diskless-instance");
      if (!inst) return;
      qs("diskless-result").textContent = t("rescue.querying");
      MBot.api(withProfile("/api/rescue/diskless/" + encodeURIComponent(inst.id))).then(function (r) {
        var lines = [r.message, "", r.cost_note || ""];
        (r.backups || []).forEach(function (b, i) {
          lines.push((i + 1) + ". " + (b["display-name"] || b.id) +
            "（" + (b["size-in-gbs"] || "?") + " GB）");
        });
        if (!r.can_rebuild) lines.push(t("rescue.cannot_rebuild"));
        qs("diskless-result").textContent = lines.join("\n");
      }).catch(function (err) {
        qs("diskless-result").textContent = t("rescue.query_failed", { error: err.message });
      });
    });

    qs("btn-netboot").addEventListener("click", function () {
      var inst = selectedInstance("netboot-instance");
      if (!inst) return;
      qs("netboot-result").textContent = t("rescue.loading");
      MBot.api(withProfile("/api/rescue/netboot-guide?instance_id=" +
        encodeURIComponent(inst.id)))
        .then(function (r) {
          var lines = [t("rescue.netboot_applies", { text: r.applies_when }), "", t("rescue.netboot_prereq")];
          (r.prerequisites || []).forEach(function (s) { lines.push("• " + s); });
          lines.push("", t("rescue.netboot_console_steps"));
          (r.console_steps || []).forEach(function (s, i) {
            lines.push((i + 1) + ". " + s.text + (s.manual ? t("rescue.manual") : ""));
          });
          lines.push("", t("rescue.netboot_efi"));
          (r.efi_commands || []).forEach(function (c) { lines.push("  " + c); });
          if (r.efi_arch_note) { lines.push("  " + r.efi_arch_note); }
          if (r.tftp_available && r.tftp_server) {
            lines.push("", t("rescue.netboot_tftp", { server: r.tftp_server }));
          } else {
            lines.push("", t("rescue.netboot_tftp_unavailable"));
          }
          lines.push("", t("rescue.netboot_menu"));
          (r.menu_steps || []).forEach(function (s, i) {
            lines.push((i + 1) + ". " + s.text + t("rescue.manual"));
          });
          lines.push("", t("rescue.netboot_dd_steps"));
          (r.dd_steps || []).forEach(function (s, i) {
            lines.push((i + 1) + ". " + s);
          });
          qs("netboot-result").textContent = lines.join("\n");
        }).catch(function (err) {
          qs("netboot-result").textContent = t("rescue.netboot_load_failed", { error: err.message });
        });
    });

    qs("btn-netboot-console").addEventListener("click", function () {
      var inst = selectedInstance("netboot-instance");
      if (!inst) return;
      if (!window.confirm(t("rescue.console_confirm"))) return;
      MBot.api(withProfile("/api/rescue/console"), {
        method: "POST",
        body: { instance_id: inst.id, confirm: true },
      }).then(function (r) {
        qs("netboot-result").textContent =
          t("rescue.console_created", {
            state: r.connection["lifecycle-state"] || "?",
            conn: r.connection["connection-string"] || "",
          });
        loadConsoles();
      }).catch(function (err) {
        qs("netboot-result").textContent = t("rescue.console_create_failed", { error: err.message });
      });
    });

    qs("btn-sftp-start").addEventListener("click", function () {
      var inst = selectedInstance("netboot-instance");
      // v2.43.12：启动文件下到选的那台待救实例上，不选实例不发请求。
      if (!inst) {
        qs("netboot-result").textContent =
          t("rescue.sftp_failed", { error: t("rescue.select_instance_aria") + "：请先在上面选一台待救实例" });
        return;
      }
      qs("netboot-result").textContent = t("rescue.sftp_starting");
      var body = { instance_id: inst.id };
      MBot.api(withProfile("/api/rescue/sftp-start"), {
        method: "POST",
        body: body,
      }).then(function (r) {
        var lines = [t("rescue.sftp_ready"), "", t("rescue.sftp_address")];
        var addr = (r.sftp && (r.sftp.address_text || r.sftp.sftp_url)) || "";
        lines.push(addr);
        lines.push("", t("rescue.sftp_files"));
        (r.files || []).forEach(function (f) {
          lines.push("• " + f.name + "（" + f.arch + "，" + f.size + " 字节）");
        });
        var warnings = (r.firewall && r.firewall.warnings) || [];
        if (warnings.length) {
          lines.push("", t("rescue.sftp_firewall_warnings"));
          warnings.forEach(function (w) { lines.push("⚠️ " + w); });
        }
        qs("netboot-result").textContent = lines.join("\n");
        if (addr && navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(addr).then(function () {
            MBot.toast(t("rescue.sftp_copied"));
          }).catch(function () {
            MBot.toast(t("rescue.sftp_copy_manual"));
          });
        }
      }).catch(function (err) {
        qs("netboot-result").textContent = t("rescue.sftp_failed", { error: err.message });
      });
    });

    /* ---------- 半自动救砖按钮 ---------- */

    qs("btn-auto-rescue-start").addEventListener("click", function () {
      var inst = selectedInstance("auto-rescue-instance");
      if (!inst) return;
      if (!window.confirm(t("rescue.auto_start_confirm"))) return;
      MBot.api(withProfile("/api/rescue/console-auto/start"), {
        method: "POST",
        body: { instance_id: inst.id },
      }).then(function (r) {
        autoRunId = r.run_id;
        renderAutoRun(r);
        startAutoPoll();
        MBot.toast(t("rescue.auto_started"));
      }).catch(function (err) {
        MBot.toast(t("rescue.auto_start_failed", { error: err.message }));
      });
    });

    qs("btn-auto-rescue-open-console").addEventListener("click", function () {
      openConsoleTerminal(selectedInstance("auto-rescue-instance"));
    });

    qs("btn-netboot-open-console").addEventListener("click", function () {
      openConsoleTerminal(selectedInstance("netboot-instance"));
    });

    qs("btn-auto-rescue-confirm").addEventListener("click", function () {
      if (!autoRunId || !autoRun) return;
      var step = autoRun.current_step;
      var msgKey = step === "boot_single_user"
        ? "rescue.auto_confirm_boot" : "rescue.auto_confirm_reboot";
      if (!window.confirm(t(msgKey))) return;
      MBot.api(withProfile("/api/rescue/console-auto/" +
        encodeURIComponent(autoRunId) + "/confirm"), {
        method: "POST",
        body: { step: step, confirm: true },
      }).then(function (r) { renderAutoRun(r); })
        .catch(function (err) {
          MBot.toast(t("rescue.auto_confirm_failed", { error: err.message }));
        });
    });

    qs("btn-auto-rescue-manual-done").addEventListener("click", function () {
      if (!autoRunId || !autoRun) return;
      MBot.api(withProfile("/api/rescue/console-auto/" +
        encodeURIComponent(autoRunId) + "/manual-done"), {
        method: "POST",
        body: { step: autoRun.current_step },
      }).then(function (r) { renderAutoRun(r); })
        .catch(function (err) {
          MBot.toast(t("rescue.auto_manual_failed", { error: err.message }));
        });
    });

    qs("btn-auto-rescue-terminal").addEventListener("click", function () {
      if (autoRun && autoRun.terminal_url) {
        window.open(autoRun.terminal_url, "_blank");
      } else {
        MBot.toast(t("rescue.auto_no_terminal"));
      }
    });

    qs("btn-auto-rescue-stop").addEventListener("click", function () {
      if (!autoRunId) return;
      MBot.api(withProfile("/api/rescue/console-auto/" +
        encodeURIComponent(autoRunId) + "/stop"), {
        method: "POST",
        body: {},
      }).then(function (r) {
        renderAutoRun(r);
        if (autoPollTimer) { clearInterval(autoPollTimer); autoPollTimer = null; }
        MBot.toast(t("rescue.auto_stopped"));
      }).catch(function (err) {
        MBot.toast(t("rescue.auto_stop_failed", { error: err.message }));
      });
    });

    qs("orphan-tbody").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-orphan]");
      if (!btn) return;
      var volumeId = btn.getAttribute("data-orphan");
      if (!window.confirm(t("rescue.orphan_delete_confirm"))) return;
      MBot.api(withProfile("/api/rescue/orphans/" + encodeURIComponent(volumeId) +
        "/delete"), {
        method: "POST",
        body: { confirm: true },
      }).then(function () {
        MBot.toast(t("rescue.orphan_deleted"));
        loadOrphans();
      }).catch(function (err) { MBot.toast(t("rescue.orphan_delete_failed", { error: err.message })); });
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
