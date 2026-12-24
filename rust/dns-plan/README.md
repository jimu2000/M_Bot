# dns-plan (Rust P0, muse-2)

Pure DNS record change decision for M_Bot `rust/` — no I/O, no DNS API
calls, no execution. Caller enforces create/update/noop/deny.

`decide(zone, name, type, content, ttl, current, current_ttl, protected)`
types A/AAAA/CNAME/TXT/MX; TTL 1 (auto) or 60..=86400; CNAME at apex
denied; protected records cannot change (noop still allowed); hostname
content normalized (lowercase, trailing dot stripped) before compare.
Zero dependencies, MIT.
