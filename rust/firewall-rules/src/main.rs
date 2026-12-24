use std::io::Read;
fn main() {
    let mut buf = String::new();
    if std::io::stdin().take(1024*1024+1).read_to_string(&mut buf).is_err() || buf.len()>1024*1024 { eprintln!("input too large"); println!("{{\"schema_version\":1,\"ok\":false,\"error\":\"input too large\"}}"); std::process::exit(2); }
    let out = match firewall_rules::json::parse(&buf) {
        Ok(v) => firewall_rules::generate(&v),
        Err(e) => Err(e.to_string()),
    };
    match out {
        Ok(v) => println!("{}", firewall_rules::json::to_string(&v)),
        Err(e) => {
            eprintln!("{e}");
            println!("{{\"schema_version\":1,\"ok\":false,\"error\":{}}}", firewall_rules::json::to_string(&firewall_rules::json::Json::Str(e)));
            std::process::exit(2);
        }
    }
}
