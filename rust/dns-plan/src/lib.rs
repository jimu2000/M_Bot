//! Pure DNS change planning: given zone, relative name, record type,
//! desired content/TTL and current content/TTL, decide create/update/noop/deny.
//! No I/O, no DNS API calls, no execution — caller enforces the decision.
//! Types: A, AAAA, CNAME, TXT, MX ("<priority> <host>"). TTL: 1 (auto) or
//! 60..=86400. Protected records may not be changed. CNAME at apex denied.
#[derive(Debug, PartialEq, Eq)]
pub struct Decision {
    pub action: &'static str, // "create" | "update" | "noop" | "deny"
    pub reason: String,
    pub fqdn: String,    // normalized, "-" on deny
    pub content: String, // normalized desired content, "-" on deny
}
fn deny(r: &str) -> Decision {
    Decision {
        action: "deny",
        reason: r.into(),
        fqdn: "-".into(),
        content: "-".into(),
    }
}
fn valid_label(l: &str) -> bool {
    !l.is_empty()
        && l.len() <= 63
        && !l.starts_with('-')
        && !l.ends_with('-')
        && l.chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}
fn valid_hostname(h: &str) -> bool {
    let h = h.strip_suffix('.').unwrap_or(h);
    if h.is_empty() || h.len() > 253 {
        return false;
    }
    let labels: Vec<&str> = h.split('.').collect();
    labels.len() >= 2
        && labels.iter().all(|l| valid_label(l))
        && labels.last().unwrap().len() >= 2
        && labels
            .last()
            .unwrap()
            .chars()
            .all(|c| c.is_ascii_alphabetic())
}
fn norm_host(h: &str) -> String {
    h.strip_suffix('.').unwrap_or(h).to_ascii_lowercase()
}
fn parse_ipv4(s: &str) -> Option<[u32; 4]> {
    let p: Vec<&str> = s.split('.').collect();
    if p.len() != 4 {
        return None;
    }
    let mut o = [0u32; 4];
    for (i, part) in p.iter().enumerate() {
        if part.is_empty() || (part.len() > 1 && part.starts_with('0')) {
            return None;
        }
        o[i] = part.parse().ok()?;
        if o[i] > 255 {
            return None;
        }
    }
    Some(o)
}
fn valid_ipv6(s: &str) -> bool {
    // Accept full or ::-compressed hex groups; reject zone ids / embedded v4.
    if s.contains('%') || s.contains('.') || !s.contains(':') {
        return false;
    }
    let halves: Vec<&str> = s.split("::").collect();
    if halves.len() > 2 {
        return false;
    }
    let count = |part: &str| -> Option<usize> {
        if part.is_empty() {
            return Some(0);
        }
        let g: Vec<&str> = part.split(':').collect();
        if g.iter()
            .any(|x| x.is_empty() || x.len() > 4 || !x.chars().all(|c| c.is_ascii_hexdigit()))
        {
            return None;
        }
        Some(g.len())
    };
    match (
        count(halves[0]),
        if halves.len() == 2 {
            count(halves[1])
        } else {
            Some(0)
        },
    ) {
        (Some(a), Some(b)) => {
            if halves.len() == 2 {
                a + b < 8
            } else {
                a == 8
            }
        }
        _ => false,
    }
}
/// Normalize+validate desired content; None = invalid for the type.
fn norm_content(rtype: &str, content: &str) -> Option<String> {
    match rtype {
        "A" => {
            let o = parse_ipv4(content)?;
            if o == [0, 0, 0, 0] || o == [255, 255, 255, 255] || o[0] >= 224 {
                return None;
            }
            Some(content.to_string())
        }
        "AAAA" => {
            if valid_ipv6(content) {
                Some(content.to_ascii_lowercase())
            } else {
                None
            }
        }
        "CNAME" => {
            if valid_hostname(content) {
                Some(norm_host(content))
            } else {
                None
            }
        }
        "MX" => {
            let (pri, host) = content.split_once(' ')?;
            let p: u32 = pri.parse().ok()?;
            if p > 65535 || !valid_hostname(host.trim()) {
                return None;
            }
            Some(format!("{} {}", p, norm_host(host.trim())))
        }
        "TXT" => {
            if content.is_empty()
                || content.len() > 255
                || !content
                    .chars()
                    .all(|c| (' '..='~').contains(&c) && c != '"')
            {
                None
            } else {
                Some(content.to_string())
            }
        }
        _ => None,
    }
}
/// current: "-" for no existing record, else its content; current_ttl ignored then.
#[allow(clippy::too_many_arguments)]
pub fn decide(
    zone: &str,
    name: &str,
    rtype: &str,
    content: &str,
    ttl: i64,
    current: &str,
    current_ttl: i64,
    protected: bool,
) -> Decision {
    if !valid_hostname(zone) {
        return deny("invalid_zone");
    }
    let zone = norm_host(zone);
    let fqdn = if name == "@" || name.is_empty() {
        zone.clone()
    } else {
        let n = name.strip_suffix('.').unwrap_or(name).to_ascii_lowercase();
        if n == zone {
            zone.clone()
        } else if n.ends_with(&format!(".{}", zone)) {
            if !n.split('.').all(valid_label) {
                return deny("invalid_name");
            }
            n
        } else {
            if !n.split('.').all(valid_label) || n.len() + zone.len() + 1 > 253 {
                return deny("invalid_name");
            }
            format!("{}.{}", n, zone)
        }
    };
    if !["A", "AAAA", "CNAME", "TXT", "MX"].contains(&rtype) {
        return deny("unsupported_type");
    }
    if rtype == "CNAME" && fqdn == zone {
        return deny("cname_at_apex");
    }
    if ttl != 1 && !(60..=86400).contains(&ttl) {
        return deny("ttl_out_of_range");
    }
    let want = match norm_content(rtype, content) {
        Some(c) => c,
        None => return deny("invalid_content"),
    };
    if current == "-" {
        return Decision {
            action: "create",
            reason: "no_existing_record".into(),
            fqdn,
            content: want,
        };
    }
    // Compare normalized current when possible; unparseable current forces update.
    let cur_norm = norm_content(rtype, current);
    let same = cur_norm.as_deref() == Some(want.as_str()) && current_ttl == ttl;
    if same {
        return Decision {
            action: "noop",
            reason: "already_desired".into(),
            fqdn,
            content: want,
        };
    }
    if protected {
        return deny("protected_record");
    }
    let reason = if cur_norm.as_deref() != Some(want.as_str()) {
        "content_differs"
    } else {
        "ttl_differs"
    };
    Decision {
        action: "update",
        reason: reason.into(),
        fqdn,
        content: want,
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[allow(clippy::too_many_arguments)]
    fn d(z: &str, n: &str, t: &str, c: &str, ttl: i64, cur: &str, cttl: i64, p: bool) -> Decision {
        decide(z, n, t, c, ttl, cur, cttl, p)
    }
    #[test]
    fn create_a() {
        let x = d("Example.COM.", "www", "A", "1.2.3.4", 300, "-", 0, false);
        assert_eq!((x.action, x.fqdn.as_str()), ("create", "www.example.com"));
    }
    #[test]
    fn noop_case_dot() {
        assert_eq!(
            d(
                "example.com",
                "www",
                "CNAME",
                "Target.Example.NET.",
                300,
                "target.example.net",
                300,
                false
            )
            .action,
            "noop"
        );
    }
    #[test]
    fn update_ttl() {
        assert_eq!(
            d(
                "example.com",
                "www",
                "A",
                "1.2.3.4",
                600,
                "1.2.3.4",
                300,
                false
            )
            .reason,
            "ttl_differs"
        );
    }
    #[test]
    fn protected() {
        assert_eq!(
            d(
                "example.com",
                "@",
                "A",
                "1.2.3.4",
                300,
                "5.6.7.8",
                300,
                true
            )
            .reason,
            "protected_record"
        );
    }
    #[test]
    fn protected_noop_ok() {
        assert_eq!(
            d(
                "example.com",
                "@",
                "A",
                "1.2.3.4",
                300,
                "1.2.3.4",
                300,
                true
            )
            .action,
            "noop"
        );
    }
    #[test]
    fn cname_apex() {
        assert_eq!(
            d(
                "example.com",
                "@",
                "CNAME",
                "x.example.net",
                300,
                "-",
                0,
                false
            )
            .reason,
            "cname_at_apex"
        );
    }
    #[test]
    fn bad_zone() {
        assert_eq!(
            d("localhost", "www", "A", "1.2.3.4", 300, "-", 0, false).reason,
            "invalid_zone"
        );
    }
    #[test]
    fn bad_name() {
        assert_eq!(
            d("example.com", "-bad", "A", "1.2.3.4", 300, "-", 0, false).reason,
            "invalid_name"
        );
    }
    #[test]
    fn fqdn_name() {
        assert_eq!(
            d(
                "example.com",
                "www.example.com",
                "A",
                "1.2.3.4",
                300,
                "-",
                0,
                false
            )
            .fqdn,
            "www.example.com"
        );
    }
    #[test]
    fn ttl() {
        assert_eq!(
            d("example.com", "www", "A", "1.2.3.4", 30, "-", 0, false).reason,
            "ttl_out_of_range"
        );
        assert_eq!(
            d("example.com", "www", "A", "1.2.3.4", 1, "-", 0, false).action,
            "create"
        );
    }
    #[test]
    fn bad_a() {
        for c in ["999.1.1.1", "01.2.3.4", "0.0.0.0", "224.0.0.1"] {
            assert_eq!(
                d("example.com", "www", "A", c, 300, "-", 0, false).reason,
                "invalid_content",
                "{c}"
            );
        }
    }
    #[test]
    fn aaaa() {
        assert_eq!(
            d(
                "example.com",
                "www",
                "AAAA",
                "2001:DB8::1",
                300,
                "-",
                0,
                false
            )
            .content,
            "2001:db8::1"
        );
        assert_eq!(
            d("example.com", "www", "AAAA", "2001:::1", 300, "-", 0, false).reason,
            "invalid_content"
        );
    }
    #[test]
    fn mx() {
        assert_eq!(
            d(
                "example.com",
                "@",
                "MX",
                "10 Mail.Example.com.",
                300,
                "-",
                0,
                false
            )
            .content,
            "10 mail.example.com"
        );
        assert_eq!(
            d(
                "example.com",
                "@",
                "MX",
                "99999 mail.example.com",
                300,
                "-",
                0,
                false
            )
            .reason,
            "invalid_content"
        );
    }
    #[test]
    fn txt() {
        assert_eq!(
            d(
                "example.com",
                "_dmarc",
                "TXT",
                "v=DMARC1; p=none",
                300,
                "-",
                0,
                false
            )
            .action,
            "create"
        );
        assert_eq!(
            d("example.com", "x", "TXT", "bad\"quote", 300, "-", 0, false).reason,
            "invalid_content"
        );
    }
    #[test]
    fn unsupported() {
        assert_eq!(
            d("example.com", "www", "SRV", "x", 300, "-", 0, false).reason,
            "unsupported_type"
        );
    }
}
