# ip-plan SPEC

Pure CIDR subnet-allocation decision (shadow mode, not wired to execution).

## Inputs
VCN CIDR (RFC1918, prefix 16-28, network address), requested subnet prefix
(VCN prefix..=30), existing subnet CIDRs (comma-separated, inside VCN,
non-overlapping, network addresses).

## Output
Decision { action: allocate|reject, reason_code, cidr, usable_hosts }.
Allocation is the lowest aligned free block of the requested prefix
(first-fit); reject reasons cover invalid/public/host-bits VCN, bad prefix,
existing subnet outside/overlapping/host-bits, and no space.

## Notes
- IPv4 only. Leading-zero octets rejected.
- Zero dependencies, std-only, no I/O, no cloud calls; caller enforces.
