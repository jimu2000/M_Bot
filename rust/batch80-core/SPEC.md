# Batch80 SPEC — web/routes/instances last (VERSION 3.42)

Source: 老大 chat spec 2026-12-25 19:05 CST (public VERSION 3.42),
reconstructed pure logic; synthetic profile/instance/IP, password presence only.
Envelope schema_version=1, ops below, error codes
bad_json/bad_schema_version/unknown_op/bad_input/internal, failure nonzero
exit, Python fallback on failure. Only serde_json 1.0.157 preserve_order.

## Ops (12)
boot_backups_route, create_boot_backup_route, restore_boot_route,
watchdog_host, watchdog_status_route, refresh_cpu_route,
watchdog_toggle_route, get_ssh_port_route, set_ssh_port_route,
fix_network_route, instances3_body_defaults, instances3_constants.

## Behaviour
- boot_backups: resolve/attachment, attachment None 400「找不到该实例当前
  挂载的启动盘」; non-all filters lifecycle upper == AVAILABLE; non-all
  empty adds all_available_count from all_backups (all_error -> 0).
- create_backup: validate type (default FULL) first, type_error 400;
  display or None; attachment None 400; paid skips quota; free quota full
  (flag or count>=limit) 409「备份已满 count/limit 个（免费额度）…」with
  full/count/limit; chat non-None watches backup (detail name or id tail4,
  token presence, chat); free returns count+1/limit.
- restore: confirm 400「请确认恢复（confirm=true）」; backup_id strip empty
  400; detail state upper RUNNING/STOPPED else 400 with state/未知;
  attachment None 400; backup volume mismatch 400; backup state
  AVAILABLE else 400; space not ok 400「启动盘额度不足：还剩…」; notify
  token presence/chat; start compartment/name/backup/display; value error
  containing 正在换盘/正在缩容 -> 409 else 400, OCI 502; success clears
  list/volumes/quota, message「引导卷恢复已开始，进度请在任务页查看」.
- watchdog_host: safe ip (ip_error -> None), host dict/string or ip.
- watchdog_status: resolve value/OCI; host None -> can_probe false, reason
  zh「未配置 SSH 密钥或无公网 IP」/en, record state/date[:10] label with
  上次状态（date）, record without state no since, no record
  「看门狗：未检测（…，无法实时探测）」/「Watchdog: not checked (…)」;
  probe valid false ->「探针输出无效（退出码 code）」, probe_error non-remote
  warning, record failure (record_error warning), label with
  上次状态（date），本次探测失败 / no-state / no-record「看门狗：未知（exc）」,
  can_probe true; success status/probe_state, writeback, write_error
  warning, skipped label suffix zh「（实时探测完成，但状态已被更新，未回写）」
  en「 (probed, but state changed meanwhile; not written back)」.
- refresh_cpu: host None ok model None「该实例无公网 IP 或未配置 SSH
  密钥，无法检测」; model None error cpu_error or「SSH 连不上该实例」,
  message「CPU 型号检测失败：err」; success clears list,
  message「CPU 型号：model」.
- watchdog_toggle: host None 400; enabled install/bark/run/put/vnstat else
  disable; watchdog error 400, remote 502; action messages
  installed/upgraded/enabled/already/repaired/disabled/already_off,
  installed/upgraded/enabled with test false appends
  「（测试推送没发出去，请检查 Bark 配置）」; record enabled/disabled
  safe ip action.
- ssh_port: get returns port; set 1..65535 else 400「SSH 端口必须是
  1–65535 的整数」, updated false 500「保存 SSH 端口失败」, pin,
  message「SSH 端口已记录：port」.
- fix_network: host None 400; run timeout 120; remote 502; code nonzero
  502「修复网络配置失败：err/out strip tail200」; ok
  「网络配置已修复（inet6 auto，原配置已备份），dhcpcd 将常驻续租」.
- body_defaults: Watchdog enabled true; SshPort ssh_port required.
- constants: backup free limit 5, fix timeout 120, routes
  boot-backups/restore/watchdog/cpu/ssh-port/fix, reauth [].

## Reconstruction ambiguities (待老大核)
- Input field names and return shapes: routes {status,body} with
  call/clear markers; watchdog_host flat {host,ip}; guard reduced to
  {configured}; labels {zh,en}; record/status/new_record shapes;
  all_available_count only when non-all empty; create profile field and
  quota defaults count 0/limit 5, full also count>=limit; restore
  task/task_id dual return, space {ok,remaining} or false.
- error_stage enum value/oci/remote/watchdog/detail; detail only drives
  name tail4 fallback; OCI 502 marker string「OCI 错误：…」; attachment
  None check before list/create/restore stage errors; watchdog_status /
  refresh_cpu / fix_network only value/oci at resolve, remote at probe/run.
- watchdog label templates en wording designed; date = updated/date[:10];
  skipped = write_result "skipped" or skipped flag; new_record fallback
  status/record; toggle test-false suffix only installed/upgraded/enabled.
- strip/upper Python semantics approximated (Unicode trim/uppercase);
  ssh_port float integral accepted, bool rejected; fix tail200 by chars.
- constants routes paths/methods derived (/api/instances/{id}/...).
