use instance_state::*;
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let s = parse_state(&a[1]).unwrap();
    let act = parse_action(&a[2]).unwrap();
    let c = Ctx {
        protected: a[3] == "1",
        confirmed: a[4] == "1",
        force: a[5] == "1",
    };
    let d = decide(s, act, c);
    println!("{} {} {}", kind_name(d.kind), state_name(d.next), d.reason);
}
