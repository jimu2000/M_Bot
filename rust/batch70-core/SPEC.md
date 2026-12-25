# Batch70 SPEC — web/routes/monitor (VERSION 3.42)

Source: leader spec in interconnect chat 2026-12-25 (public VERSION 3.42),
synthetic profile/instance only. Shadow pool only: not deployed, not hooked
into execution, not pushed to GitHub.

Envelope: schema_version=1, op dispatch, error codes bad_json /
bad_schema_version / unknown_op / bad_input / internal, failure nonzero
exit, Python fallback on failure. Only dependency serde_json 1.0.157
(preserve_order). stdin/stdout only; no network/file/env/time/unsafe.
Side effects are markers only (call/save/dispatch).

Ops (16): clean_presets, resolve_monitor_profile, dispatch_guard,
traffic_rule, keepalive_rule, stored_rule, get_rules, monitor_rules_route,
update_guard_route, apply_all_route, create_rule_route, update_rule_route,
delete_rule_route, toggle_rule_route, monitor_body_defaults,
monitor_constants.

## Reconstruction ambiguities (for leader check)
- Input field names and return shape: routes unified {status,body} with
  call markers; guard fields enabled/threshold_gb/action/notify/
  instance_ids/last_applied/profile/presets assumed; rule projection
  common fields id/kind/kind_label/enabled/name/instance_id/threshold_gb/
  action/action_label/notify/instance_ids/last_applied/source/warning,
  kind/action label defaults designed (labels input overrides).
- clean_presets: threshold_gb primary with threshold fallback; raw
  non-list treated as empty; name default "<n>GB"; float()/str() Python
  semantics approximated (bool threshold = 1, numeric strings accepted,
  nan/inf strings rejected, underscore numerals not mirrored).
- resolve_monitor_profile: error passthrough shape {error,reload};
  reload marker always true.
- dispatch_guard: instances assumed already running list; hosts/
  results_input keyed by instance id; result entry fields profile/
  instance_id/instance_name/ok/message; message last-line rule.
- get_rules: stored accepts list or {rules:[...]}; keepalive values bool
  or {enabled}; load_error degrades guard/keepalive/stored together;
  keepalive sorted by instance id string; stored auto_stop excluded from
  rules list; trafficGuard profile fallback guard.profile -> resolved ->
  DEFAULT.
- update_guard: saved input passthrough if given, else constructed from
  body; results only counted when saved enabled; action validated before
  threshold; threshold default 200 / action default notify from body
  defaults.
- apply_all: results_by_profile extended in profile order, flat results
  passthrough when no per-profile map; per-profile saved ids reset to [].
- create/update stored rule formatting via stored_rule; toggle traffic
  loads guard without profile, keepalive reset_state marker when enabling,
  stored ack marker.
- constants routes paths/methods are semantic derivations
  (/api/monitor/...); body_defaults required lists assumed.
