# SPEC — cf_config + guard_key label (batch7)

Source:老大 spec text, VERSION 3.42. Reconstructed Python spec
`batch7_pure_spec.py` is the differential baseline. Synthetic fake
credentials only; no real tokens/keys/emails in fixtures.

## Ops (7)
- `default_config {}` → `{api_token:"", api_key:"", email:""}`
- `cf_configured {cfg}` → bool: api_token truthy, else api_key+email truthy
- `cf_auth_mode {cfg}` → `"token"` / `"api_key"` / null
- `mask_cf_email {email}` → `a***@domain`, `***@domain`, or `***`
- `validate_precheck {client_available, api_token, api_key, email}` →
  `[false,0,"config"]` or `[true,0,"continue"]`.
  **New pure-decision abstraction, NOT a production-function mirror:**
  production has no `validate_precheck`; real
  `validate_cf_credentials` continue path calls the CF API and returns
  `(True, zones_total, None)`. The `[true,0,"continue"]` marker is a
  new design for this shadow-pool spec only; differential fixtures
  prove self-consistency with this spec, not production equivalence
  for that continue path.
- `extract_cf_from_script {text}` → `{api_key, email}` (null when missing)
- `guard_key_label {configured, lang}` → zh/en label, lang≠en → zh

Envelope: `{"schema_version":1,"op":...,"input":{...}}` →
`{"schema_version":1,"ok":true,"result":...}`; errors
bad_json/bad_schema_version/unknown_op/bad_input/internal, nonzero exit.

## Reconstruction ambiguities (老大核原文)
1. **validate_precheck is new design**: it is an added pure-decision
   abstraction, not a mirror of any existing production function.
   Production `validate_cf_credentials` continue path calls the CF
   API and returns `(True, zones_total, None)`; this spec's
   `[true, 0, "continue"]` continue marker is newly designed here
   and must not be read as production-equivalent. Other 6 ops
   (default_config/cf_configured/cf_auth_mode/mask_cf_email/
   extract_cf_from_script/guard_key_label) mirror production.
2. extract regex assumed
   `^\s*(?:export\s+)?(CF_Key|CF_Email)\s*=\s*['"]?([^\s'"]+)['"]?\s*$`
   (trailing comments therefore do not match; empty value no match).
3. cfg non-dict treated as empty; Python truthiness for all fields.
4. mask_cf_email non-str → `***`; local first char is Unicode char.
5. extract text non-str/None → both null.
