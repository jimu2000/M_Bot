//! Pure lifecycle transition guard. No I/O, no execution.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Stopped,
    Starting,
    Running,
    Stopping,
    Terminated,
    Failed,
    Unknown,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Start,
    Stop,
    Restart,
    Terminate,
    Reset,
}
#[derive(Clone, Copy, Debug)]
pub struct Ctx {
    pub protected: bool,
    pub confirmed: bool,
    pub force: bool,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Allow,
    Noop,
    Deny,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Decision {
    pub kind: Kind,
    pub next: State,
    pub reason: &'static str,
}
fn d(k: Kind, n: State, r: &'static str) -> Decision {
    Decision {
        kind: k,
        next: n,
        reason: r,
    }
}
pub fn decide(s: State, a: Action, c: Ctx) -> Decision {
    use Action::*;
    use Kind::*;
    use State::*;
    if s == Terminated {
        return d(Deny, s, "terminal");
    }
    if s == Unknown {
        return d(Deny, s, "unknown_state");
    }
    // protected: terminate always denied; stop/restart need confirmation
    if c.protected && a == Terminate {
        return d(Deny, s, "protected");
    }
    if c.protected && matches!(a, Stop | Restart) && !c.confirmed {
        return d(Deny, s, "protected_unconfirmed");
    }
    if a == Terminate && !c.confirmed {
        return d(Deny, s, "unconfirmed");
    }
    match (s, a) {
        (Stopped, Start) => (Allow, Starting, "start"),
        (Running, Start) => (Noop, Running, "already_running"),
        (Starting, Start) => (Noop, Starting, "already_starting"),
        (Failed, Start) => (Deny, Failed, "failed_needs_reset"),
        (Stopping, Start) => (Deny, Stopping, "busy_stopping"),
        (Running, Stop) => (Allow, Stopping, "stop"),
        (Stopped, Stop) => (Noop, Stopped, "already_stopped"),
        (Stopping, Stop) => (Noop, Stopping, "already_stopping"),
        (Starting, Stop) if c.force => (Allow, Stopping, "force_stop_starting"),
        (Starting, Stop) => (Deny, Starting, "busy_starting"),
        (Failed, Stop) => (Noop, Failed, "already_failed"),
        (Running, Restart) => (Allow, Stopping, "restart_via_stop"),
        (Stopped, Restart) => (Allow, Starting, "restart_from_stopped"),
        (Starting, Restart) | (Stopping, Restart) => (Deny, s, "busy"),
        (Failed, Restart) => (Deny, Failed, "failed_needs_reset"),
        (_, Terminate) => (Allow, Terminated, "terminate"),
        (Failed, Reset) => (Allow, Stopped, "reset_failed"),
        (Stopped, Reset) => (Noop, Stopped, "already_stopped"),
        (_, Reset) => (Deny, s, "reset_only_failed"),
        _ => (Deny, s, "invalid"),
    }
    .into_decision(s)
}
trait IntoD {
    fn into_decision(self, s: State) -> Decision;
}
impl IntoD for (Kind, State, &'static str) {
    fn into_decision(self, _s: State) -> Decision {
        d(self.0, self.1, self.2)
    }
}
pub fn parse_state(x: &str) -> Option<State> {
    Some(match x {
        "stopped" => State::Stopped,
        "starting" => State::Starting,
        "running" => State::Running,
        "stopping" => State::Stopping,
        "terminated" => State::Terminated,
        "failed" => State::Failed,
        "unknown" => State::Unknown,
        _ => return None,
    })
}
pub fn parse_action(x: &str) -> Option<Action> {
    Some(match x {
        "start" => Action::Start,
        "stop" => Action::Stop,
        "restart" => Action::Restart,
        "terminate" => Action::Terminate,
        "reset" => Action::Reset,
        _ => return None,
    })
}
pub fn state_name(s: State) -> &'static str {
    match s {
        State::Stopped => "stopped",
        State::Starting => "starting",
        State::Running => "running",
        State::Stopping => "stopping",
        State::Terminated => "terminated",
        State::Failed => "failed",
        State::Unknown => "unknown",
    }
}
pub fn kind_name(k: Kind) -> &'static str {
    match k {
        Kind::Allow => "allow",
        Kind::Noop => "noop",
        Kind::Deny => "deny",
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn ctx(p: bool, c: bool, f: bool) -> Ctx {
        Ctx {
            protected: p,
            confirmed: c,
            force: f,
        }
    }
    #[test]
    fn protected_terminate_always_denied() {
        assert_eq!(
            decide(State::Running, Action::Terminate, ctx(true, true, false)).reason,
            "protected"
        );
    }
    #[test]
    fn terminate_needs_confirmation() {
        assert_eq!(
            decide(State::Running, Action::Terminate, ctx(false, false, false)).kind,
            Kind::Deny
        );
        assert_eq!(
            decide(State::Running, Action::Terminate, ctx(false, true, false)).next,
            State::Terminated
        );
    }
    #[test]
    fn failed_needs_reset() {
        assert_eq!(
            decide(State::Failed, Action::Start, ctx(false, true, false)).reason,
            "failed_needs_reset"
        );
        assert_eq!(
            decide(State::Failed, Action::Reset, ctx(false, true, false)).next,
            State::Stopped
        );
    }
    #[test]
    fn idempotent_noop() {
        assert_eq!(
            decide(State::Running, Action::Start, ctx(false, true, false)).kind,
            Kind::Noop
        );
        assert_eq!(
            decide(State::Stopped, Action::Stop, ctx(false, true, false)).kind,
            Kind::Noop
        );
    }
    #[test]
    fn terminal_and_unknown_denied() {
        assert_eq!(
            decide(State::Terminated, Action::Start, ctx(false, true, false)).reason,
            "terminal"
        );
        assert_eq!(
            decide(State::Unknown, Action::Start, ctx(false, true, false)).reason,
            "unknown_state"
        );
    }
}
