# Batch113 SPEC — mcp_server (VERSION 3.56, zh)

Source: circled spec from leader (chat), VERSION 3.56. Pure logic only:
no network/file/environment/system time; env, auth, items, results and
requests are inputs; side effects are calls/logs markers. Synthetic
requests/instances/regions, fake credentials only. Shadow pool only:
not deployed, not hooked into execution, not pushed to GitHub.

Envelope: `schema_version=1`, ops below, error codes
bad_json/bad_schema_version/unknown_op/bad_input/internal, failure
nonzero exit, stdin 1MiB cap, Python fallback on failure.

## Ops (27)

mcp_constants, mcp_import_state, server_profile, current_actor,
allowlist_values, validate_allowlisted, authorize_resource,
make_client_args, resolve_compartment_arg, unwrap_mcp_data,
redact_mcp_text, check_arg_length, tool_error_result,
tool_list_instances, tool_instance_detail, authorize_billing,
tool_quota_summary, tool_cf_zones, tool_cf_dns, mcp_tool_defs,
get_mcp_tools, rpc_error_response, rpc_result_response, call_mcp_tool,
handle_rpc_request, serve_rpc_lines, mcp_main.

## Rules

- Constants: mbot 0.1.0, protocol 2024-11-05, max line 262144,
  max arg 4096, detail whitelist 9 fields, env profile/region/
  compartment defaults DEFAULT / ap-singapore-1 / placeholder.
- Imports: path insert marker; CF import error -> module None +
  placeholder error text.
- Profile/actor: bound profile wins, else env, else DEFAULT; actor
  from user id/name.
- Allowlist: raw missing -> {default}; split/strip; value strip
  empty -> None; not allowlisted -> value_error.
- Authorize: actor missing -> identity value_error; role not in
  ROLES -> unknown-role value_error.
- Client: profile arg ignored (bound wins), region/compartment
  allowlist-validated with defaults.
- Unwrap: dict with `data` key unwraps, else original.
- Redact: OCID keeps last 4, IPv4 -> 203.0.113.x, IPv6 full/:: ->
  2001:db8::x (times and bare :: untouched), token/apikey/password/
  passwd/secret/bearer values -> [已脱敏]. Key matching is ASCII
  case-insensitive (full Unicode lowercasing can change length, e.g.
  İ, and misalign the scan). A quoted value is swallowed whole,
  spaces/escaped quotes inside included, quotes re-emitted
  (`password="..."` -> `password="[已脱敏]"`); an unterminated quote
  swallows to the end; a quoted key (`{"password": "..."}`) matches
  too. A quote closing an enclosing string ends an unquoted value.
- check_arg: string >4096 -> value_error, never echoes the value.
- error_result: kind prefix + redacted message, ok=false.
- list_instances: arg lengths, authorize, client compartment, items
  mapped to 5 fields, OCI/value errors as error_result.
- instance_detail: empty id rejected, lengths, authorize, client
  get, unwrap, non-dict format error, whitelist fields present only.
- authorize_billing: actor + bound-profile consistency.
- quota_summary: lengths, billing authorize, client compartment,
  a1/e2/boot results + summary.
- cf zones/dns: module missing -> not ready; zone empty rejected;
  lengths; billing authorize; name/type filters or None; CF/value
  errors as error_result.
- tool defs: 6 tools name/description/schema/required/handler in
  order; get_tools returns only name/description/inputSchema.
- RPC: error/result responses carry jsonrpc 2.0 + id; call_tool
  params/arguments must be dicts, unknown tool and TypeError ->
  -32602, content text is JSON (ensure_ascii=false, redacted),
  isError = not ok (default True).
- handle: non-dict/jsonrpc mismatch -> -32600 id null; method
  non-string -> -32600 with id; notifications -> None;
  initialize/tools/list/tools/call; unknown -> -32601; other
  failures -> -32603 redacted.
- serve: strip/skip empty, >262144 parse error, JSON error parse
  error, handle None skipped, write JSON + newline, flush, EOF.
- main: serve over stdio.

## Reconstruction ambiguities (for leader check)

- Input field names and result shapes (flat helper dicts with ok,
  calls markers); auth accepted as {actor,role} or flat fields.
- error_stage enum oci/value/cf/type/rpc/other; unknown stages fall
  through to the success path except explicit matches.
- Env var names assumed MBOT_MCP_PROFILE / MBOT_MCP_REGION /
  MBOT_MCP_COMPARTMENT and allowlists MBOT_MCP_REGIONS /
  MBOT_MCP_COMPARTMENTS; placeholder compartment
  ocid1.compartment.oc1..placeholder.
- ROLES assumed admin/operator/viewer/billing; role missing is
  allowed (only actor required), unknown role rejected.
- Detail whitelist 9 assumed id/name/state/shape/region/
  availability_domain/public_ip/private_ip/time_created; list
  items 5 fields id/name/state/shape/region.
- 6 tools assumed list_instances/instance_detail/quota_summary/
  cf_zones/cf_dns_records/health_check with reconstructed
  descriptions/schemas; quota summary shape a1/e2/boot passthrough.
- Redact scanners hand-written identically both sides: KV keys
  api_key/apikey/api-key/password/passwd/secret/token + Bearer,
  ASCII-folded key scan, quoted key allowed, unquoted value ends
  at whitespace/,/; (mid-value quoted segments swallowed,
  enclosing quote preserved), quoted value swallowed whole;
  OCID charset [A-Za-z0-9._-];
  IPv4 octets validated <=255; IPv6 full 8 groups or single ::
  with <=7 groups, bare :: and times untouched.
- call_tool unknown tool/params/arguments errors return rpc_error
  -32602 marker; handle maps it to a JSON-RPC error response.
- serve lines accept strings or dicts; results queue consumed by
  tools/call in order, missing result defaults ok; parse errors
  -32700 (overlong and bad JSON), output JSON uses Python-style
  separators (", ", ": ").
- strip/lower/format approximations; lengths count Unicode code
  points (line cap counts UTF-8 bytes); numeric strings accepted
  in numeric positions where noted.
