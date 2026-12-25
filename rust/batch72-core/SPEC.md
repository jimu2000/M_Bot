# Batch72 SPEC — web/routes/boot_backups pure logic

- Source: public version VERSION 3.42, spec relayed by 老大 2026-12-25 18:38 CST
  (web/routes/boot_backups: cache / backup shape & time / restore shape /
  quota / list / create / paid / batch delete / delete / restore).
  Synthetic profile/backup only; no real OCID/IP/credentials in fixtures
  (aaaaaaa placeholders).
- Envelope: `schema_version=1`, ops below, error codes
  `bad_json`/`bad_schema_version`/`unknown_op`/`bad_input`/`internal`,
  failure nonzero exit, failure falls back to Python.
- Pure logic: stdin/stdout JSON only; no network/file/env/system time.
  Side effects are markers only (`call`/`clear`/`cache`/`cache_put`).
- Dependency: serde_json 1.0.157 preserve_order only (see DEPENDENCIES.md).

## Ops (13)
clear_boot_cache, format_backup, fmt_backup_time, resolve_restore_shape,
boot_quota_route, set_paid_route, delete_backup_batch_route,
list_backups_route, create_backup_route, delete_backup_route,
restore_backup_route, boot_body_defaults, boot_constants.

## Behaviour (verbatim wording from spec)
- clear_boot_cache: profile None clears all, else delete entries key[0]==profile.
- format_backup: backupId/displayName/bootVolumeId/sizeInGBs/lifecycleState/
  sourceType/type/timeCreated/imageId with old kebab-case fallbacks;
  `type` only from the new field, once.
- fmt_backup_time: falsy「未知时间」; str len>=16 and [10]=T → date + space + HH:MM;
  otherwise original string.
- resolve_restore_shape: body shape truthy and not auto (.Flex defaults 1/6,
  non-Flex None/None); else detected (Flex defaults filled, non-Flex as-is);
  no detected → VM.Standard.A1.Flex/1/6. get_source marker.
- boot_quota_route: resolve, prof=profile or default, key prof/region/quota,
  refresh false + entry + now<expires returns payload; paid/check markers;
  Value 400 / OCI marker; payload ok/profile/paid/count/limit (paid→None)/
  full (paid→false)/oldest id/name/time_created or None; cache expires now+30.
- set_paid_route: prof, resolve Value 400, set paid, clear prof, ok profile/paid.
- delete_backup_batch_route: ids falsy 400「未选择要删除的备份」; resolve
  Value 400; per-id delete, OCI/other failed with sanitized str; deleted
  non-empty clears profile-or-default; ok deleted/failed.
- list_backups_route: same cache, key list, payload ok/profile/backups
  formatted, cache 30, Value 400 / OCI.
- create_backup_route: validate Value 400 first; resolve prof/paid; paid
  creates directly; free quota: full + non-FULL 400「免费备份已满 count/limit
  个，增量备份不能自动删最早备份（会断链），请先手动删除不用的备份再创建。」;
  oldest None 400「免费备份已满，但未找到可删除的最早备份，请手动清理。」;
  delete oldest, deleted id/name, retry create; not full creates;
  Value 400 / OCI; ok backup formatted, deleted only when non-None, clear prof.
  Order validate/resolve/paid/quota/delete/retry.
- delete_backup_route: confirm or body confirm, else 400「删除备份需要确认：
  请传 confirm=true（query 参数 ?confirm=true，或 DELETE 请求体
  {"confirm": true}）」; resolve/delete Value 400 / OCI, clear
  profile-or-default, ok backup_id.
- restore_backup_route: confirm false 400「从备份恢复需要确认：请求体须含
  confirm=true」; resolve/get/shape markers; A1.Flex + cap_error 400 verbatim;
  boot size or 47; can_launch shape/ocpus-or-0/memory-or-0/count 1/boot,
  false 400「配额预检不通过：reason」; ad/subnet/keys body-or-default,
  ad None/empty/xxxx:AP-SINGAPORE-1-AD-1 400「未配置可用域：请在请求里传
  availability_domain，或在部署环境变量 MBOT_PLAN_AD 里配置。」,
  subnet None/empty/ocid1.subnet.oc1..xxxxxxxx 400「未配置子网：请在请求里传
  subnet_id，或在部署环境变量 MBOT_PLAN_SUBNET_ID 里配置。」,
  keys None/empty//path/to/keys.pub → empty; display body or backup display
  or backup-restored; restore all params + assign, clear instance/volumes
  profile-or-default, cloudreport, quota profile-or-default; Value 400 / OCI;
  ok instance/boot/shape/ocpus/memory. Order cap/can/ad/subnet.
- boot_body_defaults: Create volume required, display None, type FULL,
  delete false; Paid paid required; Batch ids required; Restore
  display/shape/ocpus/memory/ad/subnet/keys None, assign true, confirm false;
  Delete confirm false.
- boot_constants: TTL 30, placeholders ad/subnet/keys, auto A1/1/6, boot 47,
  fixed quota/paid/delete-batch before param routes, routes
  quota/paid/batch/list/create/delete/restore.

## Reconstruction ambiguities (待老大核)
- Input field names and return shapes are designed: routes return
  {status, body} plus cached/cache_key/cache_put/expires/cache/call/clear
  markers; clear_boot_cache returns {cache, cleared, profile};
  format_backup takes {backup} (bare backup dict also accepted);
  fmt_backup_time takes {value} and returns a bare string;
  resolve_restore_shape takes body_shape (body.shape fallback) and detected
  as dict {shape,ocpus,memory} or tuple list.
- error_stage enum: value/oci plus resolve_/validate_/get_ prefixed variants;
  resolve errors fire before cache lookup, others after cache miss;
  unknown stage treated as value-class 400; OCI is a 502 `<oci_error:text>`
  marker string; error_text empty → empty error string.
- Cache entries are a list of {key:[...], expires, payload}; junk entries
  (non-dict / non-list key) are kept on clear and never hit; payload None
  counts as a miss; cache_store replaces same key and returns the new list.
- prof resolution: profile or body.profile or default (empty string falls
  through); region taken as given (no cli_region input in this batch).
- format_backup: `or` fallbacks (empty string falls to kebab), except
  sizeInGBs which falls back only on None so 0 is preserved.
- fmt_backup_time non-string truthy values use Python str() approximation
  (bool → True/False, int → digits); float formatting not mirrored.
- resolve_restore_shape: detected ocpus/memory missing fall back to input
  ocpus/memory before Flex defaults; body non-Flex ignores provided
  ocpus/memory (None/None per spec).
- quota oldest accepts id/backupId, name/displayName/display-name,
  time_created/timeCreated/time-created; empty dict → None.
- delete batch: results keyed by id {ok,error,sanitized}; failure when
  ok is false or error truthy; sanitized precedence per-item → top-level →
  str(error); ids non-list truthy iterates as empty (Python lst guard).
- create: validated_type wins over body.type, default FULL; full-message
  count/limit via Python str(); create marker carries volume/display/type/
  delete; error_stage create-class fires after quota/delete-oldest markers
  are decided but the error response carries no markers.
- restore: shape_tuple list or dict, missing parts fall back to body;
  cap_error only for exact VM.Standard.A1.Flex; can_ok missing defaults
  true; defaults keys are ad/subnet/keys; assign defaults true;
  result instance/boot_volume (bootVolumeId fallback); clear list shape
  [{instance,volumes}, "cloudreport", {quota}] is a design.
- boot_body_defaults required markers are {"required": true} objects;
  boot_constants routes paths/methods are semantic derivations
  (/api/boot-backups/...), fixed_before_param lists quota/paid/delete-batch.

## Verification
- Differential fixtures >= 110 (gen_fixtures.py → fixtures.json,
  run_differential.py), cargo test unit tests, fuzz_differential.py
  100 rounds x 13 ops vs Python spec.
- Shadow pool only: not deployed, not hooked into execution, not pushed.
