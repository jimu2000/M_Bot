# Batch108 SPEC — tgbot/bot + client_ops (VERSION 3.55, zh)

Source: bot+client_ops pure logic as circled by 老大 (启动/路由/服务/升级/UFW).
Python spec `batch108_pure_spec.py` is the sole specification for this
shadow-pool mirror; Rust binary is JSON stdin/stdout, `schema_version=1`,
error codes bad_json/bad_schema_version/unknown_op/bad_input/internal,
nonzero exit on failure, stdin capped at 1MiB. Pure logic only: no
network/file/environment/system time; time and subprocess results are
inputs; side effects are calls/logs markers. Synthetic services/paths
only; credentials appear as presence only.

## Ops (17)
bot_constants, setup_logging, post_init, build_application, check_proxy,
bot_main, client_ops_constants, subprocess_env, run_command_spec,
pip_install, service_status, restart_service, is_git_repo,
git_rev_parse, verify_pinned_release, upgrade_client, ufw_allow_port.

## Key rules
- Bot: monitor 10min/600s, daily 08:00, ssl 08:30, billing 08:00,
  Asia/Shanghai, INFO, sys.path root bootstrap. setup_logging ensure
  dir 700, basicConfig level (unknown→INFO), file utf8 + stdout,
  httpx/telegram WARNING. post_init set_my_commands + warm
  get_profile_regions (error→warning). build_application: empty
  allowed whitelist → runtime refusal; token presence, concurrent 4,
  post_init, 17 commands, callback patterns in registration order
  (pr before p), text groups 0 extra/1 bind/2 client/3 oci, document
  client/boot/oci, unknown command, error handler, jobs check
  600/first30, daily, ssl, billing, gfw first60, inbox 60/60;
  missing job_queue → warning, no jobs. check_proxy error → warning
  and continue (value true, proxy null); empty proxy → null. main:
  setup/bootstrap (guard error→warning), check proxy, build, cleanup
  (error→warning), audit (error→warning), resume, info sorted
  allowed, polling message+callback_query.
- client_ops: services web=mbot-web/bot=mbot-bot, panel 9527,
  timeouts service60/git120/pip300/ssh30/ufw30, pinned tag v3.7,
  commit from env, pip 26.3, ssh/DD user root, known states 6, env
  whitelist keys 8. subprocess_env keeps truthy whitelist values,
  PATH/HOME/LANG defaults. run capture/text/env, FileNotFound and
  Timeout re-raised (error_kind). pip_install executable -m pip
  install, 300s, timeout→label 超时, OSError→无法运行 pip, nonzero
  detail stderr/stdout strip[:300]. service_status unknown service
  → value error; systemctl is-active 60s; error or unrecognized
  stdout → unknown. restart_service bot adds --no-block;
  Timeout/OSError → runtime; nonzero detail[:300]; success None.
  is_git_repo git -C rev-parse --is-inside-work-tree 120s, error →
  False, code0+stdout true. git_rev_parse error/nonzero → None,
  stdout strip or None. verify_pinned: head/tag_head missing or
  differing → runtime refusal; pinned commit mismatch → runtime;
  tag -v failure → warning only; returns tag_head.
- upgrade: non-git → value error; fetch then checkout (timeout/
  OSError/code per stage); tag_head missing or commit mismatch →
  refuse; verify pinned; requirements.lock missing/unreadable →
  refuse, must match ^pip==26.3[ \t] multiline; pip --require-hashes
  lock then requirements; restart web then bot; ✅ 已升级到 tag.
- ufw_allow_port: port int 1-65535 else value error. With host, try
  SSH ports recorded→default(16789)→22 (deduped, validated),
  BatchMode + ConnectTimeout=10, timeout or exit 255 → next port,
  OSError/other code → runtime detail[:300]. Without host, local
  ufw 30s timeout/OSError/code handling.

## Reconstruction ambiguities (待老大核)
- Input field names and return shapes (flat helper dict with ok,
  calls/logs markers, stage_results/results per-stage dicts).
- error_stage enum guard/cleanup/audit/timeout/os/value/runtime/other
  (plus warm/tag_verify/not_git/file_not_found sub-stages); unknown
  stages fall through to the success path except where explicitly
  matched (service_status/git helpers treat any stage as failure).
- Callback pattern list reconstructed from the circled order
  (88 prefixes; action six + bootbackup folded into i:action/boot/
  bootbackup entries); job first/interval values for gfw/daily/ssl/
  billing reconstructed; check_proxy error return (value true) and
  empty-proxy null reconstructed.
- Pinned tag v3.7 and commit env name MBOT_PINNED_COMMIT, panel port
  9527, env whitelist 8 keys and PATH/LANG defaults, known states 6,
  log format/file defaults reconstructed. upgrade pip hash install
  order (lock then requirements) and lock_content input shape
  reconstructed; ufw recorded/default port inputs and results queue
  reconstructed. strip/lower/format approximations; numeric strings
  accepted in numeric positions.
