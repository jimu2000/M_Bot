//! DD script generation — mirrors `oci/dd_init.py` pure functions:
//! `validate_ssh_port`, `normalize_ssh_port`, `ssh_ports_to_try`,
//! `validate_dd_password`, `dd_debian_codename`,
//! `dd_installnet_mirror`, `dd_netboot_sums_base`,
//! `rewrite_preseed_ipv6_auto`, `build_dd_script` (template output is
//! byte-identical for the four ipv6 x region combinations; templates
//! were generated from the Python function and are differential-tested).
//! Execution (SSH trigger, waiting, reboot) is out of scope.

pub const DD_OS: &str = "debian";
pub const DD_VERSION: &str = "13";
pub const DD_SSH_PORT: u16 = 16789;
pub const DD_SWAP_MB: u32 = 1024;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DdError {
    InvalidPort(String),
    PortOutOfRange(String),
    EmptyPassword,
    ForbiddenPasswordChars(String),
    ControlCharPassword,
    NoCodename(String),
}
impl std::fmt::Display for DdError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            DdError::InvalidPort(p) => write!(f, "SSH port invalid: {p:?}"),
            DdError::PortOutOfRange(p) => write!(f, "SSH port out of range 1-65535: {p:?}"),
            DdError::EmptyPassword => write!(f, "DD root password must not be empty"),
            DdError::ForbiddenPasswordChars(c) => {
                write!(f, "DD root password contains forbidden chars ({c}), use a UUID password")
            }
            DdError::ControlCharPassword => write!(f, "DD root password must not contain control chars"),
            DdError::NoCodename(v) => write!(f, "no Debian codename mapped for DD_VERSION={v:?}"),
        }
    }
}
impl std::error::Error for DdError {}

/// Python `validate_ssh_port`: integer 1-65535, accepts str/int input.
/// Note: Python `int()` also accepts `+22`/`-1`/`1_000`; Rust mirrors
/// sign handling but rejects underscores (documented divergence).
pub fn validate_ssh_port(port: &str) -> Result<u16, DdError> {
    let t = port.trim();
    let v: i64 = t.parse().map_err(|_| DdError::InvalidPort(port.to_string()))?;
    if !(1..=65535).contains(&v) {
        return Err(DdError::PortOutOfRange(port.to_string()));
    }
    Ok(v as u16)
}

/// Python `normalize_ssh_port`: empty -> DD_SSH_PORT.
pub fn normalize_ssh_port(port: Option<&str>) -> Result<u16, DdError> {
    match port {
        None => Ok(DD_SSH_PORT),
        Some(p) if p.trim().is_empty() => Ok(DD_SSH_PORT),
        Some(p) => validate_ssh_port(p),
    }
}

/// Python `ssh_ports_to_try`: recorded -> DD_SSH_PORT -> 22, deduped;
/// invalid recorded port is skipped, never blocks connecting.
pub fn ssh_ports_to_try(recorded: Option<&str>) -> Vec<u16> {
    let mut ports: Vec<u16> = Vec::new();
    if let Some(r) = recorded {
        if !r.trim().is_empty() {
            if let Ok(p) = validate_ssh_port(r) {
                ports.push(p);
            }
        }
    }
    for c in [DD_SSH_PORT, 22] {
        if !ports.contains(&c) {
            ports.push(c);
        }
    }
    ports
}

const FORBIDDEN: &str = "'\"`:;| &$`\\<>(){}[]!#*?~\n\r\t ";

/// Python `validate_dd_password` (same forbidden set, same order of checks).
pub fn validate_dd_password(pw: &str) -> Result<&str, DdError> {
    if pw.is_empty() {
        return Err(DdError::EmptyPassword);
    }
    let mut bad: Vec<char> = pw.chars().filter(|c| FORBIDDEN.contains(*c)).collect();
    bad.sort_unstable();
    bad.dedup();
    if !bad.is_empty() {
        return Err(DdError::ForbiddenPasswordChars(bad.into_iter().collect()));
    }
    if pw.chars().any(|c| (c as u32) < 0x20 || c as u32 == 0x7f) {
        return Err(DdError::ControlCharPassword);
    }
    Ok(pw)
}

pub fn dd_debian_codename() -> Result<&'static str, DdError> {
    match DD_VERSION {
        "13" => Ok("trixie"),
        v => Err(DdError::NoCodename(v.to_string())),
    }
}

/// Python `dd_installnet_mirror`.
pub fn dd_installnet_mirror(region: Option<&str>) -> Option<&'static str> {
    match region.map(|r| r.trim().to_lowercase()).as_deref() {
        Some("us-sanjose-1") => Some("http://mirrors.ocf.berkeley.edu/debian"),
        _ => None,
    }
}

/// Python `dd_netboot_sums_base` (always https).
pub fn dd_netboot_sums_base(region: Option<&str>) -> String {
    let base = dd_installnet_mirror(region).unwrap_or("https://deb.debian.org/debian");
    let base = base.strip_prefix("http://").map(|r| format!("https://{r}")).unwrap_or_else(|| base.to_string());
    base.trim_end_matches('/').to_string()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PreseedStatus { Rewritten, AlreadyAuto, Refused }
impl PreseedStatus {
    pub fn as_str(&self) -> &'static str {
        match self { Self::Rewritten => "rewritten", Self::AlreadyAuto => "already-auto", Self::Refused => "refused" }
    }
}

/// Python `rewrite_preseed_ipv6_auto`: pure text transform, same
/// statuses and refusal conditions. Returns (new_text, status).
pub fn rewrite_preseed_ipv6_auto(text: &str) -> (String, PreseedStatus) {
    // Case A: d-i netcfg manual IPv6.
    for line in text.lines() {
        let mut it = line.split_whitespace();
        if it.next() == Some("d-i") && it.next() == Some("netcfg/get_ipaddress") && it.next() == Some("string") {
            if let Some(addr) = it.next() {
                if addr.contains(':') {
                    return (text.to_string(), PreseedStatus::Refused);
                }
            }
        }
    }
    let late = text.lines().find(|l| {
        let mut it = l.split_whitespace();
        it.next() == Some("d-i") && it.next() == Some("preseed/late_command") && it.next() == Some("string")
    });
    let late = match late {
        Some(l) => l.to_string(),
        None => return (text.to_string(), PreseedStatus::Refused),
    };
    if late.matches("inet6 static").count() > 1 {
        return (text.to_string(), PreseedStatus::Refused);
    }
    if !late.contains("inet6 static") {
        if late.contains("inet6 auto") {
            return (text.to_string(), PreseedStatus::AlreadyAuto);
        }
        return (text.to_string(), PreseedStatus::Refused);
    }
    // Match the five-segment block manually (no regex dependency):
    // in-target sed -i '$aiface <iface> inet6 static' /etc/network/interfaces;
    // then address/netmask/gateway/dns-nameservers segments in order.
    let Some(start) = late.find("in-target") else {
        return (text.to_string(), PreseedStatus::Refused);
    };
    let rest = &late[start..];
    let iface = (|| {
        let a = rest.find("'$aiface ")? + "'$aiface ".len();
        let b = rest[a..].find(' ')? + a;
        Some(rest[a..b].to_string())
    })();
    let iface = match iface {
        Some(i) if rest.contains(&format!("'$aiface {i} inet6 static' /etc/network/interfaces;")) => i,
        _ => return (text.to_string(), PreseedStatus::Refused),
    };
    let mut pos = 0usize;
    for key in ["address", "netmask", "gateway", "dns-nameservers"] {
        let pat = format!("{key} ");
        match rest[pos..].find(&pat) {
            Some(off) => {
                let seg = &rest[pos + off..];
                match seg.find("' /etc/network/interfaces") {
                    Some(end) => pos = pos + off + end + "' /etc/network/interfaces".len(),
                    None => return (text.to_string(), PreseedStatus::Refused),
                }
            }
            None => return (text.to_string(), PreseedStatus::Refused),
        }
    }
    // Each of the 4 segments must be an in-target sed append.
    if rest[..pos].matches("in-target sed -i '$a").count() != 5 {
        return (text.to_string(), PreseedStatus::Refused);
    }
    let replacement = format!("in-target sed -i '$aiface {iface} inet6 auto' /etc/network/interfaces");
    let new_late = format!("{}{}{}", &late[..start], replacement, &rest[pos..]);
    if new_late.matches("inet6 auto").count() != 1 || new_late.contains("inet6 static") {
        return (text.to_string(), PreseedStatus::Refused);
    }
    (text.replacen(&late, &new_late, 1), PreseedStatus::Rewritten)
}

const TMPL_IPV4_DEFAULT: &str = include_str!("../templates/dd_ipv4_default.sh.tmpl");
const TMPL_IPV4_SANJOSE: &str = include_str!("../templates/dd_ipv4_sanjose.sh.tmpl");
const TMPL_IPV6_DEFAULT: &str = include_str!("../templates/dd_ipv6_default.sh.tmpl");
const TMPL_IPV6_SANJOSE: &str = include_str!("../templates/dd_ipv6_sanjose.sh.tmpl");

/// Python `build_dd_script` template generation. Password is validated
/// with the same strict charset, then single-quoted exactly like
/// `shlex.quote` for charset-safe input (no quote chars can occur).
/// The script itself is never executed here.
pub fn build_dd_script(
    root_password: &str,
    ssh_port: Option<&str>,
    enable_ipv6: bool,
    region: Option<&str>,
) -> Result<String, DdError> {
    validate_dd_password(root_password)?;
    let port = normalize_ssh_port(ssh_port)?;
    let sanjose = dd_installnet_mirror(region).is_some();
    let tmpl = match (enable_ipv6, sanjose) {
        (false, false) => TMPL_IPV4_DEFAULT,
        (false, true) => TMPL_IPV4_SANJOSE,
        (true, false) => TMPL_IPV6_DEFAULT,
        (true, true) => TMPL_IPV6_SANJOSE,
    };
    Ok(tmpl
        .replace("__MBOT_DD_PASSWORD__", root_password)
        .replace("__MBOT_DD_SSH_PORT__", &port.to_string()))
}
