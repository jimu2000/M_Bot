use std::env;
fn main() {
    let a: Vec<String> = env::args().collect();
    // cli <zone> <name> <type> <content> <ttl> <current> <current_ttl> <protected 0|1>
    let d = dns_plan::decide(
        &a[1],
        &a[2],
        &a[3],
        &a[4],
        a[5].parse().unwrap(),
        &a[6],
        a[7].parse().unwrap(),
        a[8] == "1",
    );
    // content may contain spaces (MX/TXT): print it last, tab-separated
    println!("{}\t{}\t{}\t{}", d.action, d.reason, d.fqdn, d.content);
}
