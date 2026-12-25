# Batch84 SPEC — web/tasks last (VERSION 3.42)

Pure-logic reconstruction for the shadow pool. Not deployed, not hooked into
execution, not pushed to GitHub. Synthetic profile/instance inputs only;
credentials only as presence flags (`token_present`).

## Envelope
- stdin/stdout JSON, `schema_version=1`, ops below.
- Error codes: `bad_json` / `bad_schema_version` / `unknown_op` /
  `bad_input` / `internal`; failure exits nonzero; caller falls back to
  Python on any nonconforming output.
- No network/file/env/system-time access; side effects are returned as
  `calls`/`logs`/`prints` markers only.

## Ops (27)
`run_bootswap`, `start_bootswap`, `run_bootshrink`, `start_bootshrink`,
`validate_cron`, `check_cron_interval`, `plans_persist_path`,
`load_plans_status`, `load_plans`, `save_plans`, `list_plans`, `get_plan`,
`add_plan`, `delete_plan`, `set_plan_enabled`, `reset_plans`,
`plan_job_id`, `plan_params`, `resolve_plan_image`,
`validate_plan_runtime`, `record_plan_failure`, `run_plan_job`,
`sync_plan_jobs`, `refresh_plan_scheduler`, `start_plan_scheduler`,
`stop_plan_scheduler`, `tasks2_constants`.

## Key semantics
- Boot-swap/shrink failure bodies carry the rolled-back note only for the
  typed `bootswap`/`bootshrink` error stage (and missing shrink backend);
  generic errors omit it. Success logs use volume-id tail-4 and the
  deleted/detached note; shrink body appends IP and backup-kept/deleted
  lines.
- Cron: APScheduler-missing, empty, parse-error and <300s interval errors
  verbatim; interval computed from supplied first/second epochs.
- Plans file: signed envelope `{version:1, plans}`; legacy bare list only
  accepted with mtime before cutoff 1795968000 (missing/newer mtime =
  tampered), then migrated with one warning + save marker. Corrupt/missing
  degrade to empty with status.
- Add plan: cron validated first, shape E2/A1, ocpus 1–4, memory 1–24,
  id = `p<max numeric suffix + 1>`, extra whitelist
  profile/ad/image/subnet/display/ssh_keys_file/target_cpu (non-null only).
- Runtime validation: profile configured, image/subnet OCID prefixes,
  placeholder rejection, image-region match, shape/range, keys error.
- Scheduler: job ids `plan-<id>`, refresh job `plans-refresh` every 60s;
  sync removes stale plan jobs and skips disabled/bad-cron plans with a
  print; run-plan skips tampered/corrupt (recorded failure), missing,
  disabled, or already-running marker tasks.

## Reconstruction ambiguities (for 老大 to verify against original)
- Input field names and return shapes are designed (flat helper dicts,
  `logs`/`calls`/`prints` markers, task `{id,kind,detail,status}`).
- `error_stage` enum: bootswap/bootshrink/other/value/os/corrupt/tampered/
  missing; unknown stages in runners treated as generic failure.
- Boot-swap `was_running`/`deleted`, shrink `target_gb`/`ip` field aliases;
  step logs pass through `steps` input.
- Cron trigger/interval simulated via `trigger_present`/`trigger_error`/
  `first`/`second` epochs instead of APScheduler.
- Legacy migration warning text and tampered/corrupt warning strings are
  designed; cutoff and statuses per spec.
- `plan_params` display fallback `<defaults.display>-<id>` or `grab-<id>`;
  params field set designed.
- `resolve_plan_image` arch-None returns default image; resolved image is
  an input, no CLI call.
- Scheduler/registry state simulated via inputs (`scheduler`, `jobs`,
  `cron_results`); prints returned instead of emitted.
- strip/repr/contains approximations: Python `repr` for strings/None/bool
  mirrored; marker containment is plain substring.
