# instance-state SPEC
Pure lifecycle transition guard, zero-dependency crate, no I/O/execution.
States: stopped/starting/running/stopping/terminated/failed/unknown.
Actions: start/stop/restart/terminate/reset. Ctx: protected/confirmed/force.
Rules: protected terminate always denied; protected stop/restart need confirmation;
terminate needs confirmation; failed needs reset before start/restart;
busy/terminal/unknown denied; idempotent noop where safe;
starting+stop only with force. Decision: kind(allow/noop/deny)+next+reason.
