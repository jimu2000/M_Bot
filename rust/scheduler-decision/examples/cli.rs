use scheduler_decision::decide;
use std::env;
fn main() {
    let a: Vec<i64> = env::args().skip(1).map(|s| s.parse().unwrap()).collect();
    let r = decide(
        a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8], a[9], a[10],
    );
    println!("{} {} {} {}", r.action, r.reason, r.next_due, r.overdue)
}
