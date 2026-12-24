use plan::*;
use std::collections::BTreeMap;

fn unesc(s: &str) -> Option<String> {
    if s == "-" {
        return None;
    }
    let mut out = String::new();
    let mut chars = s.chars();
    while let Some(c) = chars.next() {
        if c == '\\' {
            match chars.next() {
                Some('n') => out.push('\n'),
                Some('t') => out.push('\t'),
                Some('\\') => out.push('\\'),
                Some(o) => {
                    out.push('\\');
                    out.push(o);
                }
                None => out.push('\\'),
            }
        } else {
            out.push(c);
        }
    }
    Some(out)
}

fn parse_map(s: &str) -> PlanMap {
    let mut map = PlanMap::new();
    if s == "-" {
        return map;
    }
    for pair in s.split(';') {
        let (k, v) = pair.split_once('=').unwrap();
        map.insert(k.to_string(), v.to_string());
    }
    map
}

fn enc_map(map: &PlanMap) -> String {
    if map.is_empty() {
        return "-".into();
    }
    map.iter()
        .map(|(k, v)| format!("{k}={v}"))
        .collect::<Vec<_>>()
        .join(";")
}

fn parse_preset(s: &str) -> Preset {
    let mut preset = Preset::new();
    if s == "-" {
        return preset;
    }
    for pair in s.split(';') {
        let (k, v) = pair.split_once('=').unwrap();
        let value = match v {
            "~" => PresetValue::Null,
            "true" => PresetValue::Bool(true),
            "false" => PresetValue::Bool(false),
            _ => match v.parse::<i64>() {
                Ok(n) => PresetValue::Int(n),
                Err(_) => PresetValue::Str(v.to_string()),
            },
        };
        preset.insert(k.to_string(), value);
    }
    preset
}

fn enc_preset(preset: &Preset) -> String {
    if preset.is_empty() {
        return "-".into();
    }
    preset
        .iter()
        .map(|(k, v)| {
            let v = match v {
                PresetValue::Null => "~".to_string(),
                PresetValue::Bool(b) => b.to_string(),
                PresetValue::Int(n) => n.to_string(),
                PresetValue::Str(s) => s.clone(),
            };
            format!("{k}={v}")
        })
        .collect::<Vec<_>>()
        .join(";")
}

fn enc_list(list: &[Preset]) -> String {
    if list.is_empty() {
        return "-".into();
    }
    list.iter().map(enc_preset).collect::<Vec<_>>().join("|")
}

fn parse_subnet(s: &str) -> Subnet {
    let f: Vec<&str> = s.split(':').collect();
    // availability-domain itself contains ':' (tenA:R1-AD-1)
    Subnet {
        lifecycle_state: unesc(f[0]),
        display_name: unesc(f[1]),
        id: Some(f[2].to_string()),
        availability_domain: Some(f[3..].join(":")),
    }
}

#[test]
fn plan_differential_fixture() {
    let fx = include_str!("fixtures/plan.tsv");
    let mut n = 0;
    // stateful preset list ops replay in fixture order
    let mut presets: Vec<Preset> = Vec::new();
    for line in fx.lines() {
        let f: Vec<&str> = line.split('\t').collect();
        match f[0] {
            "lookup" => {
                let mut plans = RegionPlans::new();
                if f[1] != "-" {
                    for entry in f[1].split('|') {
                        let (who, map) = entry.split_once(':').unwrap();
                        let (profile, region) = who.split_once('@').unwrap();
                        plans
                            .entry(profile.into())
                            .or_default()
                            .insert(region.into(), parse_map(map));
                    }
                }
                assert_eq!(enc_map(&get_region_plan(&plans, f[2], f[3])), f[4], "{line}");
            }
            "merge" => {
                let got = merge_region_plan(&parse_map(f[1]), &parse_map(f[2]));
                assert_eq!(enc_map(&got), f[3], "{line}");
            }
            "pick" => {
                let subs: Vec<Subnet> = if f[1] == "-" {
                    Vec::new()
                } else {
                    f[1].split(',').map(parse_subnet).collect()
                };
                let got = pick_subnet(&subs)
                    .and_then(|i| subs[i].id.clone())
                    .unwrap_or_else(|| "-".into());
                assert_eq!(got, f[2], "{line}");
            }
            "ttl" => {
                let age: f64 = f[1].parse().unwrap();
                let got = discovery_cache_fresh(age, f[2] == "1");
                assert_eq!(got, f[3] == "1", "{line}");
            }
            "discovered" => {
                let subnet = if f[1] == "-" { None } else { Some(parse_subnet(f[1])) };
                let ads: Vec<String> = if f[2] == "-" {
                    Vec::new()
                } else {
                    f[2].split(',').map(|s| s.to_string()).collect()
                };
                let imgs = |s: &str| -> Vec<ImageRef> {
                    if s == "-" {
                        Vec::new()
                    } else {
                        s.split(',')
                            .map(|p| {
                                let (name, id) = p.split_once('=').unwrap();
                                ImageRef {
                                    display_name: Some(name.into()),
                                    id: Some(id.into()),
                                }
                            })
                            .collect()
                    }
                };
                let got = discovered_plan(subnet.as_ref(), &ads, &imgs(f[3]), &imgs(f[4]));
                assert_eq!(enc_map(&got), f[5], "{line}");
            }
            "defaults" => {
                let mut defaults = PlanMap::new();
                for (k, v) in [
                    ("availability_domain", AD_PLACEHOLDER),
                    ("subnet_id", SUBNET_PLACEHOLDER),
                    ("ssh_keys_file", SSH_KEYS_PLACEHOLDER),
                    ("image_aarch64", "env-img-arm"),
                    ("image_x86_64", "env-img-x86"),
                    ("ol_aarch64", "env-ol-arm"),
                    ("ol_x86_64", "env-ol-x86"),
                ] {
                    defaults.insert(k.into(), v.into());
                }
                let got = apply_deploy_defaults(&defaults, &parse_map(f[1]), &parse_map(f[2]));
                assert_eq!(enc_map(&got), f[3], "{line}");
            }
            "adregion" => {
                assert_eq!(
                    region_of_availability_domain(unesc(f[1]).as_deref()),
                    unesc(f[2]),
                    "{line}"
                );
            }
            "mismatch" => {
                let got = deploy_region_mismatch(
                    unesc(f[1]).as_deref(),
                    unesc(f[2]).as_deref(),
                    unesc(f[3]).as_deref(),
                );
                assert_eq!(got, unesc(f[4]), "{line}");
            }
            "imageregion" => {
                assert_eq!(image_region(unesc(f[1]).as_deref()), unesc(f[2]), "{line}");
            }
            "resolveimage" => {
                let (img, err) =
                    resolve_image_id(unesc(f[1]).as_deref(), unesc(f[2]).as_deref(), &parse_map(f[3]));
                assert_eq!(img, unesc(f[4]), "{line}");
                assert_eq!(err, unesc(f[5]), "{line}");
            }
            "delay" => {
                let delays: Vec<i64> = if f[1] == "-" {
                    Vec::new()
                } else {
                    f[1].split(',').map(|s| s.parse().unwrap()).collect()
                };
                let (lo, hi) = resolve_delay(&delays);
                assert_eq!(lo.map(|v| v.to_string()), unesc(f[2]), "{line}");
                assert_eq!(hi.map(|v| v.to_string()), unesc(f[3]), "{line}");
            }
            "validate" => {
                let mut fields: BTreeMap<String, String> = BTreeMap::new();
                for pair in f[1].split(';') {
                    let (k, v) = pair.split_once('=').unwrap();
                    fields.insert(k.into(), v.into());
                }
                let opt = |k: &str| -> Option<String> {
                    match fields.get(k).map(|s| s.as_str()) {
                        None | Some("~") => None,
                        Some(v) => Some(v.to_string()),
                    }
                };
                let oint = |k: &str| opt(k).and_then(|v| v.parse::<i64>().ok());
                let form = FormInput {
                    cpu: opt("cpu"),
                    os: opt("os"),
                    ocpus: oint("ocpus"),
                    memory_gb: oint("memory_gb"),
                    disk_gb: oint("disk_gb"),
                    count: oint("count"),
                    public_ip_mode: opt("public_ip_mode"),
                    reserved_ip_id: opt("reserved_ip_id"),
                    delays: match fields.get("delays").map(|s| s.as_str()) {
                        None | Some("-") => Vec::new(),
                        Some(v) => v.split(',').map(|s| s.parse().unwrap()).collect(),
                    },
                    ssh_key: opt("ssh_key"),
                    root_login: fields.get("root_login").map(|s| s == "true").unwrap_or(false),
                    script_content: unesc(fields.get("script").map(|s| s.as_str()).unwrap_or("-")),
                    dd: fields.get("dd").map(|s| s == "true").unwrap_or(false),
                    ssh_port: opt("ssh_port"),
                    ssh_public_key: opt("ssh_public_key"),
                };
                let errs = validate_form(
                    &form,
                    &parse_map(f[2]),
                    unesc(f[3]).as_deref(),
                    unesc(f[4]).as_deref(),
                );
                assert_eq!(errs.join("|"), f[5], "{line}");
            }
            "formpreset" => {
                let mut deploy = PlanMap::new();
                for (k, v) in [
                    ("image_aarch64", "img-arm"),
                    ("image_x86_64", "img-x86"),
                    ("ol_aarch64", "ol-arm"),
                    ("ol_x86_64", "ol-x86"),
                ] {
                    deploy.insert(k.into(), v.into());
                }
                let form = form_from_preset(&parse_preset(f[1]), &deploy);
                let val = |v: &Option<String>| v.clone().unwrap_or_else(|| "~".into());
                let ival = |v: &Option<i64>| v.map(|n| n.to_string()).unwrap_or_else(|| "~".into());
                let mut got: BTreeMap<String, String> = BTreeMap::new();
                got.insert("cpu".into(), val(&form.cpu));
                got.insert("os".into(), val(&form.os));
                got.insert("ocpus".into(), ival(&form.ocpus));
                got.insert("memory_gb".into(), ival(&form.memory_gb));
                got.insert("disk_gb".into(), ival(&form.disk_gb));
                got.insert("count".into(), form.count.to_string());
                got.insert(
                    "delays".into(),
                    if form.delays.is_empty() {
                        "-".into()
                    } else {
                        form.delays
                            .iter()
                            .map(|d| d.map(|n| n.to_string()).unwrap_or_else(|| "~".into()))
                            .collect::<Vec<_>>()
                            .join(",")
                    },
                );
                got.insert("ssh_key".into(), form.ssh_key.clone());
                got.insert("ssh_public_key".into(), val(&form.ssh_public_key));
                got.insert("root_login".into(), form.root_login.to_string());
                got.insert("public_ip_mode".into(), form.public_ip_mode.clone());
                got.insert("reserved_ip_id".into(), val(&form.reserved_ip_id));
                got.insert("reserved_ip_address".into(), val(&form.reserved_ip_address));
                got.insert("reserved_ip_name".into(), val(&form.reserved_ip_name));
                got.insert("public_ip".into(), form.public_ip.to_string());
                got.insert("ipv6".into(), form.ipv6.to_string());
                got.insert("dd".into(), form.dd.to_string());
                got.insert("install_security".into(), form.install_security.to_string());
                got.insert(
                    "disable_password_login".into(),
                    form.disable_password_login.to_string(),
                );
                got.insert("ssh_port".into(), ival(&form.ssh_port));
                got.insert("script".into(), val(&form.script_content));
                let enc = got
                    .iter()
                    .map(|(k, v)| format!("{k}={v}"))
                    .collect::<Vec<_>>()
                    .join(";");
                assert_eq!(enc, f[2], "{line}");
            }
            "presetload" => {
                presets = match f[1] {
                    "list" => presets_from_parsed(Some(vec![parse_preset("shape=s1")])),
                    _ => presets_from_parsed(None),
                };
                assert_eq!(enc_list(&presets), f[2], "{line}");
            }
            "presetappend" => {
                let entry = parse_preset("count=2;root_password=synth-secret;shape=s2");
                presets = append_preset(&presets, &entry, "2026-01-01T00:00:00+00:00");
                assert_eq!(enc_list(&presets), f[1], "{line}");
            }
            "presetupdate" => {
                let idx: i64 = f[1].parse().unwrap();
                let entry = if idx == 0 {
                    parse_preset("root_password=x;shape=s1b")
                } else {
                    parse_preset("shape=nope")
                };
                let (next, _changed) =
                    update_preset(&presets, idx, &entry, "2026-01-01T00:00:00+00:00");
                presets = next;
                assert_eq!(enc_list(&presets), f[2], "{line}");
            }
            "presetdelete" => {
                let idx: i64 = f[1].parse().unwrap();
                let (next, _changed) = delete_preset(&presets, idx);
                presets = next;
                assert_eq!(enc_list(&presets), f[2], "{line}");
            }
            other => panic!("bad fixture {other}"),
        }
        n += 1;
    }
    assert!(n >= 30, "only {n} cases");
}

#[test]
fn plan_extra_rules() {
    // missing keys / conflict: manual wins, discovered fills gaps only
    let mut plan = PlanMap::new();
    plan.insert("subnet_id".into(), "manual".into());
    assert_eq!(missing_plan_keys(&plan).len(), 5);
    assert!(!missing_plan_keys(&plan).contains(&"subnet_id"));
    // root_password never survives sanitize
    let mut entry = Preset::new();
    entry.insert("root_password".into(), PresetValue::Str("synth".into()));
    let clean = sanitize_preset_entry(&entry, "2026-01-01T00:00:00+00:00");
    assert!(!clean.contains_key("root_password"));
    assert!(clean.contains_key("saved_at"));
    // out-of-range update/delete report unchanged
    let list = vec![clean];
    assert!(!update_preset(&list, 5, &Preset::new(), "t").1);
    assert!(!delete_preset(&list, -1).1);
    assert!(delete_preset(&list, 0).1);
    assert_eq!(discovery_ttl(true), 3600);
    assert_eq!(discovery_ttl(false), 300);
}
