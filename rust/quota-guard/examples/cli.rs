use quota_guard::decide;use std::env;
fn main(){let a:Vec<i64>=env::args().skip(1).map(|s|s.parse().unwrap_or(-999999)).collect();
 if a.len()!=9{eprintln!("usage: cli uo ro lo um rm lm uv rv lv");std::process::exit(2);}
 let d=decide(a[0],a[1],a[2],a[3],a[4],a[5],a[6],a[7],a[8]);
 println!("{} {} {} {} {} {}",d.action,d.reason,d.max_permille,d.headroom.0,d.headroom.1,d.headroom.2);}
