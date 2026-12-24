use ip_plan::decide;
use std::env;
fn main() {
    let a: Vec<String> = env::args().skip(1).collect();
    if a.len() != 3 { eprintln!("usage: cli <vcn_cidr> <requested_prefix> <existing_csv|->"); std::process::exit(2); }
    let p: i64 = a[1].parse().unwrap_or(-1);
    let d = decide(&a[0], p, &a[2]);
    println!("{} {} {} {}", d.action, d.reason, d.allocated, d.usable_hosts);
}
