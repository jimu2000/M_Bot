# instance-state
Pure Rust lifecycle transition guard for M_Bot (P0 #9, after traffic/config/capacity/firewall/backup/notification/auth/dd). No I/O/execution. Protected instances: terminate always denied, stop/restart need confirmation. Terminate needs confirmation. Failed needs reset before start. Busy/terminal/unknown denied, idempotent noop where safe.
MIT © 2026 jimu2000
