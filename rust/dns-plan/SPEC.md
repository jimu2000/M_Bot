# dns-plan SPEC

Pure DNS record change decision (shadow mode, not wired to execution).

## Inputs
Zone, relative name (`@`/empty = apex, or FQDN inside zone), record type
(A/AAAA/CNAME/TXT/MX), desired content and TTL, current content (`-` = none)
and TTL, protected flag.

## Output
Decision { action: create|update|noop|deny, reason, fqdn, content } with
normalized lowercase FQDN/content (`-` on deny).

## Rules
- TTL must be 1 (auto) or 60..=86400. CNAME at apex denied.
- A: dotted quad, no leading zeros, rejects 0.0.0.0/255.255.255.255/multicast+.
- AAAA: hex groups with optional `::`, no zone id / embedded IPv4.
- CNAME/MX host: valid hostname, normalized; MX priority 0..=65535.
- TXT: printable ASCII except `"`, 1..=255 bytes.
- Existing identical normalized content+TTL = noop (even if protected);
  protected records otherwise deny changes. Unparseable current forces update.
- Zero dependencies, std-only, no I/O, no DNS API calls; caller enforces.
