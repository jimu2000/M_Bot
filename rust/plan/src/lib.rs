//! Region boot plans / presets pure logic.
//! Mirrors public Python: tgbot/config.py get_region_plan /
//! _pick_subnet / discover_region_plan (selection core) /
//! save_region_plan (merge core) / get_discovered_region_plan (TTL),
//! tgbot/boot_form.py get_deploy_defaults (merge core) /
//! _image_region / resolve_image_id (no-cli branch) / resolve_delay /
//! region_of_availability_domain / deploy_region_mismatch /
//! validate_form / form_from_preset, and tgbot/handlers_extra.py
//! load_presets / save_preset / update_preset / delete_preset
//! (list core). No OCI, no filesystem, no clock: parsed values,
//! env defaults and timestamps are caller-supplied. Synthetic data
//! only in fixtures; real region_plans/presets never enter here.
use std::collections::BTreeMap;

use mbot_pure::instance::{image_arch_from_name, resolve_arch, resolve_shape};

pub type PlanMap = BTreeMap<String, String>;
pub type RegionPlans = BTreeMap<String, BTreeMap<String, PlanMap>>;

pub const PLAN_KEYS: [&str; 6] = [
    "availability_domain",
    "subnet_id",
    "image_aarch64",
    "image_x86_64",
    "ol_aarch64",
    "ol_x86_64",
];
pub const IMAGE_PLACEHOLDER: &str = "ocid1.image.oc1..xxxxxxxx";
pub const SUBNET_PLACEHOLDER: &str = "ocid1.subnet.oc1..xxxxxxxx";
pub const AD_PLACEHOLDER: &str = "xxxx:AP-SINGAPORE-1-AD-1";
pub const SSH_KEYS_PLACEHOLDER: &str = "/path/to/keys.pub";
pub const DISCOVERY_CACHE_TTL_OK: u64 = 3600;
pub const DISCOVERY_CACHE_TTL_EMPTY: u64 = 300;
pub const SHAPE_A1_FLEX: &str = "VM.Standard.A1.Flex";
pub const SHAPE_E2_MICRO: &str = "VM.Standard.E2.1.Micro";
pub const PUBLIC_IP_MODES: [&str; 3] = ["ephemeral", "reserved_existing", "reserved_new"];

fn truthy(map: &PlanMap, key: &str) -> bool {
    map.get(key).map(|v| !v.is_empty()).unwrap_or(false)
}

/// config.get_region_plan core: (profile, region) double-key lookup;
/// anything missing / wrong shape -> {} (caller falls back).
pub fn get_region_plan(plans: &RegionPlans, profile: &str, region: &str) -> PlanMap {
    plans
        .get(profile)
        .and_then(|by_region| by_region.get(region))
        .cloned()
        .unwrap_or_default()
}

/// Keys of PLAN_KEYS absent/empty in plan (discovery trigger list).
pub fn missing_plan_keys(plan: &PlanMap) -> Vec<&'static str> {
    PLAN_KEYS.iter().copied().filter(|k| !truthy(plan, k)).collect()
}

/// config.save_region_plan merge core: only fill missing keys with
/// truthy discovered values; manual values are never overwritten.
pub fn merge_region_plan(current: &PlanMap, discovered: &PlanMap) -> PlanMap {
    let mut merged = current.clone();
    for (key, value) in discovered {
        if !value.is_empty() && !truthy(&merged, key) {
            merged.insert(key.clone(), value.clone());
        }
    }
    merged
}

/// boot_form.get_deploy_defaults merge core: env/placeholder defaults
/// (caller-supplied) <- static plan (truthy keys win) <- discovered
/// values only for keys missing from the static plan.
pub fn apply_deploy_defaults(
    defaults: &PlanMap,
    plan: &PlanMap,
    discovered: &PlanMap,
) -> PlanMap {
    let mut out = defaults.clone();
    for key in PLAN_KEYS {
        if truthy(plan, key) {
            out.insert(key.to_string(), plan[key].clone());
        }
    }
    for key in missing_plan_keys(plan) {
        if truthy(discovered, key) {
            out.insert(key.to_string(), discovered[key].clone());
        }
    }
    out
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Subnet {
    pub lifecycle_state: Option<String>,
    pub display_name: Option<String>,
    pub id: Option<String>,
    pub availability_domain: Option<String>,
}

/// config._pick_subnet: AVAILABLE only; first name containing
/// "public" wins; otherwise a single available subnet; else None
/// (never guess between several non-public subnets).
pub fn pick_subnet(subnets: &[Subnet]) -> Option<usize> {
    let available: Vec<usize> = subnets
        .iter()
        .enumerate()
        .filter(|(_, s)| s.lifecycle_state.as_deref() == Some("AVAILABLE"))
        .map(|(i, _)| i)
        .collect();
    if available.is_empty() {
        return None;
    }
    for &i in &available {
        let name = subnets[i].display_name.as_deref().unwrap_or("");
        if name.to_lowercase().contains("public") {
            return Some(i);
        }
    }
    if available.len() == 1 {
        return Some(available[0]);
    }
    None
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ImageRef {
    pub display_name: Option<String>,
    pub id: Option<String>,
}

fn pick_images(plan: &mut PlanMap, images: &[ImageRef], keys: (&str, &str)) {
    let mut found: BTreeMap<&str, &str> = BTreeMap::new();
    for image in images {
        let arch = image_arch_from_name(image.display_name.as_deref());
        if let (Some(arch), Some(id)) = (arch, image.id.as_deref()) {
            if (arch == "aarch64" || arch == "x86_64") && !id.is_empty() {
                found.entry(arch).or_insert(id);
            }
        }
    }
    for (arch, key) in [("aarch64", keys.0), ("x86_64", keys.1)] {
        if let Some(id) = found.get(arch) {
            plan.insert(key.to_string(), id.to_string());
        }
    }
}

/// config.discover_region_plan selection core (OCI calls are the
/// caller's): subnet AD/id win; without a subnet the first AD name;
/// per-arch first image (list is newest-first) for Ubuntu then OL.
pub fn discovered_plan(
    subnet: Option<&Subnet>,
    ad_names: &[String],
    ubuntu_images: &[ImageRef],
    ol_images: &[ImageRef],
) -> PlanMap {
    let mut plan = PlanMap::new();
    match subnet {
        Some(s) => {
            if let Some(ad) = s.availability_domain.as_deref().filter(|v| !v.is_empty()) {
                plan.insert("availability_domain".into(), ad.into());
            }
            if let Some(id) = s.id.as_deref().filter(|v| !v.is_empty()) {
                plan.insert("subnet_id".into(), id.into());
            }
        }
        None => {
            if let Some(first) = ad_names.first() {
                plan.insert("availability_domain".into(), first.clone());
            }
        }
    }
    pick_images(&mut plan, ubuntu_images, ("image_aarch64", "image_x86_64"));
    pick_images(&mut plan, ol_images, ("ol_aarch64", "ol_x86_64"));
    plan
}

/// config.get_discovered_region_plan cache rule.
pub fn discovery_ttl(plan_nonempty: bool) -> u64 {
    if plan_nonempty {
        DISCOVERY_CACHE_TTL_OK
    } else {
        DISCOVERY_CACHE_TTL_EMPTY
    }
}

pub fn discovery_cache_fresh(age_secs: f64, plan_nonempty: bool) -> bool {
    age_secs < discovery_ttl(plan_nonempty) as f64
}

/// boot_form.region_of_availability_domain.
pub fn region_of_availability_domain(ad: Option<&str>) -> Option<String> {
    let ad = ad.filter(|v| !v.is_empty())?;
    let middle = ad.rsplit(':').next().unwrap_or("");
    let idx = middle.rfind("-AD-")?;
    if idx == 0 {
        return None;
    }
    Some(middle[..idx].to_lowercase())
}

/// boot_form.deploy_region_mismatch (deploy AD vs working region).
pub fn deploy_region_mismatch(
    availability_domain: Option<&str>,
    region: Option<&str>,
    profile: Option<&str>,
) -> Option<String> {
    let region = region.filter(|v| !v.is_empty())?;
    let ad_region = region_of_availability_domain(availability_domain)?;
    if ad_region == region {
        return None;
    }
    let where_ = match profile.filter(|v| !v.is_empty()) {
        Some(p) => format!("{p}/{region}"),
        None => region.to_string(),
    };
    Some(format!(
        "部署值是 {ad_region} 区的，与当前工作区域 {region} 不一致：\
         {where_} 还没有配置开机网络（可用域/子网/镜像），直接开机 \
         Oracle 会报 CannotParseRequest。请先在 region_plans.json \
         里给该账号+区域配好，或切到已配置的账号/区域再开机。"
    ))
}

/// boot_form._image_region: ocid1.image.oc1.<region>.<unique>.
pub fn image_region(image_id: Option<&str>) -> Option<String> {
    let parts: Vec<&str> = image_id?.split('.').collect();
    if parts.len() >= 4 && parts[0] == "ocid1" && parts[1] == "image" && parts[2] == "oc1" {
        let region = parts[3];
        if !region.is_empty() {
            return Some(region.to_lowercase());
        }
    }
    None
}

/// boot_form.resolve_image_id without cli (no live region lookup):
/// ubuntu/centos by arch from deploy, placeholder -> error naming
/// the env var, custom value passes through, unselected -> error.
pub fn resolve_image_id(
    os_value: Option<&str>,
    cpu: Option<&str>,
    deploy: &PlanMap,
) -> (Option<String>, Option<String>) {
    let os_value = match os_value {
        None => return (None, Some("未选系统".into())),
        Some(v) => v,
    };
    let arch = resolve_arch(cpu);
    if os_value == "ubuntu" || os_value == "centos" {
        let (key, label, env) = if os_value == "ubuntu" {
            (
                format!("image_{arch}"),
                "Ubuntu",
                if arch == "aarch64" { "MBOT_IMAGE_AARCH64" } else { "MBOT_IMAGE_X86_64" },
            )
        } else {
            (
                format!("ol_{arch}"),
                "Oracle Linux",
                if arch == "aarch64" {
                    "MBOT_IMAGE_OL_AARCH64"
                } else {
                    "MBOT_IMAGE_OL_X86_64"
                },
            )
        };
        let image_id = deploy
            .get(&key)
            .filter(|v| !v.is_empty())
            .cloned()
            .unwrap_or_else(|| IMAGE_PLACEHOLDER.into());
        if image_id == IMAGE_PLACEHOLDER {
            return (
                None,
                Some(format!(
                    "未配置 {arch} 的 {label} 镜像（环境变量 {env} 或 region_plans.json）"
                )),
            );
        }
        return (Some(image_id), None);
    }
    (Some(os_value.to_string()), None)
}

/// boot_form.resolve_delay.
pub fn resolve_delay(delays: &[i64]) -> (Option<i64>, Option<i64>) {
    let mut sorted = delays.to_vec();
    sorted.sort_unstable();
    match sorted.len() {
        0 => (None, None),
        1 => (Some(sorted[0]), Some(sorted[0])),
        _ => (Some(sorted[0]), Some(sorted[sorted.len() - 1])),
    }
}

#[derive(Debug, Clone, Default)]
pub struct FormInput {
    pub cpu: Option<String>,
    pub os: Option<String>,
    pub ocpus: Option<i64>,
    pub memory_gb: Option<i64>,
    pub disk_gb: Option<i64>,
    pub count: Option<i64>,
    pub public_ip_mode: Option<String>,
    pub reserved_ip_id: Option<String>,
    pub delays: Vec<i64>,
    pub ssh_key: Option<String>,
    pub root_login: bool,
    pub script_content: Option<String>,
    pub dd: bool,
    pub ssh_port: Option<String>,
    pub ssh_public_key: Option<String>,
}

/// boot_form.validate_form (deploy/region/profile caller-supplied;
/// ssh public-key *content* validation stays with the caller --
/// a present key is accepted here, see SPEC known differences).
pub fn validate_form(
    form: &FormInput,
    deploy: &PlanMap,
    region: Option<&str>,
    profile: Option<&str>,
) -> Vec<String> {
    let mut errors = Vec::new();
    let (shape, _) = resolve_shape(form.cpu.as_deref());
    if shape.is_none() {
        errors.push("未选 CPU 类型".into());
    }
    if form.os.is_none() {
        errors.push("未选系统".into());
    } else if let (_, Some(err)) = resolve_image_id(form.os.as_deref(), form.cpu.as_deref(), deploy)
    {
        errors.push(err);
    }
    if shape.as_deref() != Some(SHAPE_E2_MICRO) {
        if form.ocpus.is_none() {
            errors.push("未选核心数".into());
        }
        if form.memory_gb.is_none() {
            errors.push("未选内存".into());
        }
    }
    if shape.as_deref() == Some(SHAPE_A1_FLEX) {
        if form.ocpus.unwrap_or(0) > 4 {
            errors.push("A1 免费额度内单台上限 4 核".into());
        }
        if form.memory_gb.unwrap_or(0) > 24 {
            errors.push("A1 免费额度内单台上限 24GB 内存".into());
        }
    }
    if let Some(disk) = form.disk_gb {
        if !(50..=200).contains(&disk) {
            errors.push("硬盘应为 50–200GB".into());
        }
    }
    match form.count {
        None => errors.push("未选数量".into()),
        Some(c) if !(1..=10).contains(&c) => errors.push("数量应为 1–10 台".into()),
        _ => {}
    }
    if form.public_ip_mode.as_deref() == Some("reserved_existing")
        && form.reserved_ip_id.as_deref().unwrap_or("").is_empty()
    {
        errors.push("已选使用已有保留 IP，但还没选是哪一个".into());
    }
    for delay in &form.delays {
        if !(1..=3600).contains(delay) {
            errors.push(format!("延迟 {delay} 秒超出范围 (1–3600)"));
            break;
        }
    }
    if form.ssh_key.as_deref() == Some("none") && !form.root_login {
        errors.push("不用公钥时必须开启 root 登录，否则无法登录实例。".into());
    }
    if form
        .script_content
        .as_deref()
        .unwrap_or("")
        .trim_start()
        .starts_with("#cloud-config")
        && form.root_login
    {
        errors.push("开机脚本已是 #cloud-config 格式时不能同时开 root 密码登录，请二选一。".into());
    }
    if form.dd && !form.root_login {
        errors.push("开 DD 重装时必须开 root 登录（DD 后的 SSH 靠 root 密码进）。".into());
    }
    if let Some(port) = &form.ssh_port {
        match port.trim().parse::<i64>() {
            Ok(v) if (1..=65535).contains(&v) => {}
            _ => errors.push("SSH 端口应为 1–65535 的整数".into()),
        }
    }
    let ad = deploy.get("availability_domain").map(|s| s.as_str());
    if matches!(ad, None | Some("") | Some(AD_PLACEHOLDER)) {
        errors.push("未配置可用域（环境变量 MBOT_PLAN_AD）".into());
    }
    let subnet = deploy.get("subnet_id").map(|s| s.as_str());
    if matches!(subnet, None | Some("") | Some(SUBNET_PLACEHOLDER)) {
        errors.push("未配置子网（环境变量 MBOT_PLAN_SUBNET_ID）".into());
    }
    if form.ssh_key.as_deref() == Some("use") {
        let keys = deploy.get("ssh_keys_file").map(|s| s.as_str());
        if matches!(keys, None | Some("") | Some(SSH_KEYS_PLACEHOLDER)) {
            errors.push("未配置 SSH 公钥文件（环境变量 MBOT_PLAN_SSH_KEYS_FILE）".into());
        }
    }
    if matches!(form.ssh_key.as_deref(), Some("paste") | Some("generate"))
        && form.ssh_public_key.as_deref().unwrap_or("").is_empty()
    {
        errors.push("已选粘贴/自动生成公钥，但还未设置公钥内容".into());
    }
    if !matches!(ad, None | Some("") | Some(AD_PLACEHOLDER)) {
        if !ad.unwrap_or("").contains(':') {
            errors.push(
                "可用域格式不对：须带租户前缀，如 amiO:US-SANJOSE-1-AD-1，\
                 不带前缀的可用域 OCI 会报 CannotParseRequest。请在 \
                 region_plans.json 里配完整可用域。"
                    .into(),
            );
        }
        if let Some(mismatch) = deploy_region_mismatch(ad, region, profile) {
            errors.push(mismatch);
        }
    }
    errors
}

/// Preset field value (parsed JSON scalar; caller parses the file).
#[derive(Debug, Clone, PartialEq)]
pub enum PresetValue {
    Null,
    Bool(bool),
    Int(i64),
    Str(String),
}

impl PresetValue {
    pub fn truthy(&self) -> bool {
        match self {
            PresetValue::Null => false,
            PresetValue::Bool(b) => *b,
            PresetValue::Int(n) => *n != 0,
            PresetValue::Str(s) => !s.is_empty(),
        }
    }
    pub fn as_str(&self) -> Option<&str> {
        match self {
            PresetValue::Str(s) => Some(s),
            _ => None,
        }
    }
    pub fn as_int(&self) -> Option<i64> {
        match self {
            PresetValue::Int(n) => Some(*n),
            _ => None,
        }
    }
}

pub type Preset = BTreeMap<String, PresetValue>;

/// handlers_extra.load_presets core: parsed non-list -> [].
pub fn presets_from_parsed(parsed: Option<Vec<Preset>>) -> Vec<Preset> {
    parsed.unwrap_or_default()
}

/// save/update entry core: root_password never persists, saved_at
/// is caller-supplied (clock stays outside).
pub fn sanitize_preset_entry(preset: &Preset, saved_at: &str) -> Preset {
    let mut entry = preset.clone();
    entry.remove("root_password");
    entry.insert("saved_at".into(), PresetValue::Str(saved_at.into()));
    entry
}

pub fn append_preset(presets: &[Preset], preset: &Preset, saved_at: &str) -> Vec<Preset> {
    let mut out = presets.to_vec();
    out.push(sanitize_preset_entry(preset, saved_at));
    out
}

/// update_preset core: out-of-range index returns the list unchanged
/// (second value = whether it changed / would write).
pub fn update_preset(
    presets: &[Preset],
    idx: i64,
    preset: &Preset,
    saved_at: &str,
) -> (Vec<Preset>, bool) {
    if idx < 0 || idx as usize >= presets.len() {
        return (presets.to_vec(), false);
    }
    let mut out = presets.to_vec();
    out[idx as usize] = sanitize_preset_entry(preset, saved_at);
    (out, true)
}

pub fn delete_preset(presets: &[Preset], idx: i64) -> (Vec<Preset>, bool) {
    if idx < 0 || idx as usize >= presets.len() {
        return (presets.to_vec(), false);
    }
    let mut out = presets.to_vec();
    out.remove(idx as usize);
    (out, true)
}

#[derive(Debug, Clone, Default, PartialEq)]
pub struct FormFromPreset {
    pub cpu: Option<String>,
    pub os: Option<String>,
    pub ocpus: Option<i64>,
    pub memory_gb: Option<i64>,
    pub disk_gb: Option<i64>,
    pub count: i64,
    pub delays: Vec<Option<i64>>,
    pub ssh_key: String,
    pub ssh_public_key: Option<String>,
    pub root_login: bool,
    pub public_ip_mode: String,
    pub reserved_ip_id: Option<String>,
    pub reserved_ip_address: Option<String>,
    pub reserved_ip_name: Option<String>,
    pub public_ip: bool,
    pub ipv6: bool,
    pub dd: bool,
    pub install_security: bool,
    pub disable_password_login: bool,
    pub ssh_port: Option<i64>,
    pub script_content: Option<String>,
}

fn pstr(preset: &Preset, key: &str) -> Option<String> {
    preset.get(key).and_then(|v| v.as_str()).map(|s| s.to_string())
}
fn pint(preset: &Preset, key: &str) -> Option<i64> {
    preset.get(key).and_then(|v| v.as_int())
}
fn pbool(preset: &Preset, key: &str, default: bool) -> bool {
    preset.get(key).map(|v| v.truthy()).unwrap_or(default)
}

/// boot_form.form_from_preset (deploy images caller-supplied for
/// os inference; new_form defaults: count 1, install_security /
/// disable_password_login default True, public_ip always True).
pub fn form_from_preset(preset: &Preset, deploy: &PlanMap) -> FormFromPreset {
    let shape = pstr(preset, "shape").unwrap_or_default();
    let mut cpu = pstr(preset, "cpu");
    if cpu.is_none() {
        if shape == SHAPE_E2_MICRO {
            cpu = Some("amd".into());
        } else if shape == SHAPE_A1_FLEX {
            cpu = Some("arm".into());
        }
    }
    let mut os_value = pstr(preset, "os");
    if os_value.is_none() {
        let image_id = pstr(preset, "image_id");
        let eq = |key: &str| {
            image_id.is_some() && deploy.get(key).map(|s| s.as_str()) == image_id.as_deref()
        };
        if eq("image_aarch64") || eq("image_x86_64") {
            os_value = Some("ubuntu".into());
        } else if eq("ol_aarch64") || eq("ol_x86_64") {
            os_value = Some("centos".into());
        } else if let Some(id) = image_id.filter(|v| !v.is_empty()) {
            os_value = Some(id);
        }
    }
    let (ocpus, memory_gb) = if shape != SHAPE_E2_MICRO {
        (pint(preset, "ocpus"), pint(preset, "memory_gb"))
    } else {
        (None, None)
    };
    let min_delay = pint(preset, "min_delay");
    let max_delay = pint(preset, "max_delay");
    let delays = if min_delay.is_none() && max_delay.is_none() {
        Vec::new()
    } else if min_delay == max_delay {
        vec![min_delay]
    } else {
        vec![min_delay, max_delay]
    };
    let public_key = pstr(preset, "ssh_public_key").filter(|v| !v.is_empty());
    let (ssh_key, ssh_public_key) = if let Some(key) = public_key {
        ("paste".to_string(), Some(key))
    } else if preset.get("ssh_keys_file").map(|v| v.truthy()).unwrap_or(false) {
        ("use".to_string(), None)
    } else {
        ("none".to_string(), None)
    };
    let mode = pstr(preset, "public_ip_mode").unwrap_or_default();
    let public_ip_mode = if PUBLIC_IP_MODES.contains(&mode.as_str()) {
        mode
    } else {
        "ephemeral".into()
    };
    FormFromPreset {
        cpu,
        os: os_value,
        ocpus,
        memory_gb,
        disk_gb: pint(preset, "boot_volume_size_gbs"),
        count: pint(preset, "count").filter(|c| *c != 0).unwrap_or(1),
        delays,
        ssh_key,
        ssh_public_key,
        root_login: pbool(preset, "root_login", false),
        public_ip_mode,
        reserved_ip_id: pstr(preset, "reserved_ip_id"),
        reserved_ip_address: pstr(preset, "reserved_ip_address"),
        reserved_ip_name: pstr(preset, "reserved_ip_name"),
        public_ip: true,
        ipv6: pbool(preset, "assign_ipv6", false),
        dd: pbool(preset, "dd", false),
        install_security: pbool(preset, "install_security", true),
        disable_password_login: pbool(preset, "disable_password_login", true),
        ssh_port: pint(preset, "ssh_port"),
        script_content: pstr(preset, "startup_script").filter(|v| !v.is_empty()),
    }
}
