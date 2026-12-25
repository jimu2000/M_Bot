# Batch73 SPEC — web/routes/cert pure logic (VERSION 3.42, shadow pool)

Source: spec relayed in interconnect chat 2026-12-25 (VERSION 3.42);
original file not in this environment, reconstruction ambiguities below.
Envelope: schema_version=1, {op,input} -> {ok,result}; errors bad_json /
bad_schema_version / unknown_op / bad_input / internal, nonzero exit,
Python fallback. Only serde_json 1.0.157 preserve_order + std.
No network/file/env/system time; glob/read/openssl/crypto/subprocess/thread
are inputs or call markers. Synthetic domains/paths/cert fields only.

## Ops (25)
valid_domain, within_dir, acme_enabled, find_acme_cert, find_certbot_cert,
find_lego_cert, nginx_cert_paths, cert_common_name, domain_from_cert_path,
find_nginx_cert, find_any_cert, parse_crypto_cert, parse_openssl_cert,
parse_cert, cert_iso, cert_status, renew_registry_create,
renew_registry_get, renew_registry_reset, run_renew, cert_status_route,
cert_renew_route, cert_renew_status_route, cert_body_defaults,
cert_constants.

Rules as relayed: domain regex + len<=253 (status route regex only, no
length); within = normpath equal or base.rstrip('/')+'/' prefix; acme
domain/domain_ecc then no-domain sorted matches excluding ca.cer, dirname
minus _ecc; certbot live/domain/fullchain.pem then sorted first dirname;
lego dirs in order domain.crt then per-dir sorted first basename minus
.crt; nginx patterns in order, confs sorted, OSError skip, regex
^\s*ssl_certificate\s+([^;\s]+)\s*; MULTILINE, dedup + isfile;
CN crypto first attr else openssl RFC2253 timeout30, OS/Subprocess/nonzero
-> None, regex (?:^|,)CN=([^,]+); domain_from_path live segment, .crt
basename, else CN; find_nginx in order skip mismatched domain; find_any
acme.sh/certbot/lego/nginx order; parse openssl splitlines partition '=',
notBefore/notAfter %b %d %H:%M:%S %Y %Z, missing/Value -> None, issuer or
''; iso UTC %Y-%m-%dT%H:%M:%SZ; status none/expired(<0h)/expiring(<168h)/
valid, hours floor((after-now)/3600); registry create running/output ''/
error None/started/finished None, get or None, reset clear; run_renew
cmd acme --renew -d domain timeout300, output stdout+stderr [:10000],
done/failed exit-code wording, Timeout/OSError wording verbatim, Timeout
does not change output; routes confirm/domain/404/503/202 wording verbatim.

## Reconstruction ambiguities (verify against original)
- Input field names and return shapes are designed: find_* {domain,path},
  routes {status,body} (+task/call on renew), cert_status flat dict with
  domain/path/acme_enabled/issuer/not_before/not_after/hours_remaining/
  status/source, registry task fields id/domain/status/output/error/
  started_at/finished_at, task_id default task-<n+1>, renew taskId.
- files/matches/confs/contents/exists/attrs/found_domains/results/tasks
  input shapes designed; exists absent = all nginx paths exist;
  found_domains dict-by-path or parallel list; results dict or pairs.
- error_stage enum crypto/os/subprocess/timeout; crypto attrs empty falls
  back to openssl; common_name source/call markers designed.
- cert_status display domain = domain or default or found.domain;
  after_epoch from input, parsed.after_epoch, or parsed not_after iso;
  hours None -> status none (parsed present but no dates).
- parse_openssl parsed_dates supplied iso dates override strptime;
  openssl date parser accepts any tz token as UTC, day 1-31 (no per-month
  day validation), seconds <=60; issuer '' default.
- cert_iso accepts epoch number, {year..second} dict, or iso-like string.
- normpath POSIX approximation (// preserved, no symlink/expanduser);
  join approximation; sorted = plain string sort; nginx scan is per-line
  (regex \s* crossing lines not mirrored); domain length counts chars.
- constants nginx_globs (3) and lego_dirs (2) values are semantic guesses;
  routes /api/cert/status|renew|renew/{task_id} method/path guessed;
  body_defaults required [] assumed.
