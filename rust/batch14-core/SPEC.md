# batch14 SPEC — keyboards group 3 zh (VERSION 3.42)
Source: 老大 spec text 2026-12-25 (domain records keyboards + traffic/keepalive/ssl).
Python mirror: batch14_pure_spec.py. 13 ops (incl. fmt_threshold/traffic_action_label helpers).
Envelope schema_version=1, errors bad_json/bad_schema_version/unknown_op/bad_input/internal,
failure nonzero exit, Python fallback. Keyboard rows of {text, callback_data}.
Pure logic: no network/file/env/time/unsafe. Fixtures synthetic (example.com, 203.0.113.x).

Ambiguities for老大核原文:
1. Preset button text: ✅ prefix + (fmt_threshold + level).strip(); level keyed by int gb.
2. fmt_threshold int() conversion: float truncates, bool 1/0, numeric string parses,
   failure f'{gb}GB' (None -> 'NoneGB').
3. domain_delete_pick: bound_map content->instance name dict; only first 20 records
   considered before bound-first stable sort; type/name falsy '?'.
4. traffic scope name: display-name or id last4 or '?'; keepalive name falsy id -> ''
   (no '?'), cfg assumed dict id->bool, state.gave_up list.
5. cfg fields enabled/action/notify_enabled(default True)/threshold_gb/instance_ids;
   presets None -> default [200,1024,5120,9216], non-list -> [].
6. Non-dict/list inputs treated empty; zone_id/idx py_str (None -> 'None').
