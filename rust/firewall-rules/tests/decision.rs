use firewall_rules::{generate, json};
fn run(s:&str)->Result<json::Json,String>{generate(&json::parse(s).unwrap())}
#[test] fn tcp_world(){let v=run(r#"{"schema_version":1,"protocol":"tcp","port_min":22,"port_max":22,"source":"0.0.0.0/0"}"#).unwrap();assert_eq!(v.get("ufw_command").unwrap().as_str(),Some("ufw allow 22/tcp"));}
#[test] fn bare_ip(){let v=run(r#"{"schema_version":1,"protocol":"UDP","port_min":53,"port_max":53,"source":"203.0.113.10"}"#).unwrap();assert!(v.get("describe").unwrap().as_str().unwrap().contains("203.0.113.10/32"));}
#[test] fn bad_port(){assert!(run(r#"{"schema_version":1,"protocol":"tcp","port_min":0,"port_max":22,"source":"0.0.0.0/0"}"#).is_err());}
#[test] fn icmp_no_ufw(){let v=run(r#"{"schema_version":1,"protocol":"icmp","icmp_type":8,"icmp_code":0,"source":"0.0.0.0/0"}"#).unwrap();assert_eq!(v.get("ufw_command"),Some(&json::Json::Null));}
