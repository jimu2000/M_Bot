//! Pure CIDR planning: validate a VCN CIDR + existing subnets and allocate
//! the lowest aligned free subnet of a requested prefix. No I/O, no cloud
//! calls, no execution — caller enforces the decision.
//! IPv4 only. VCN must be RFC1918 private, prefix 16..=28; subnet prefix
//! must be >= VCN prefix and <= 30. Existing subnets must be valid network
//! addresses inside the VCN and pairwise non-overlapping.
#[derive(Debug, PartialEq, Eq)]
pub struct Decision {
    pub action: &'static str, // "allocate" | "deny"
    pub reason: String,
    pub allocated: String, // CIDR or "-"
    pub usable_hosts: u64, // 2^(32-prefix)-2 for allocated, else 0
}

fn deny(reason: &str) -> Decision {
    Decision { action: "deny", reason: reason.into(), allocated: "-".into(), usable_hosts: 0 }
}

/// Parse "a.b.c.d/p" -> (network_addr, prefix). Rejects host bits set.
pub fn parse_cidr(s: &str) -> Option<(u32, u8)> {
    let (ip, p) = s.split_once('/')?;
    let prefix: u8 = p.parse().ok()?;
    if prefix > 32 { return None; }
    let mut addr: u32 = 0;
    let parts: Vec<&str> = ip.split('.').collect();
    if parts.len() != 4 { return None; }
    for part in parts {
        if part.is_empty() || (part.len() > 1 && part.starts_with('0')) { return None; }
        let octet: u32 = part.parse().ok()?;
        if octet > 255 { return None; }
        addr = (addr << 8) | octet;
    }
    let mask: u32 = if prefix == 0 { 0 } else { u32::MAX << (32 - prefix) };
    if addr & !mask != 0 { return None; } // host bits set: not a network
    Some((addr, prefix))
}

fn range(addr: u32, prefix: u8) -> (u64, u64) {
    let size: u64 = 1u64 << (32 - prefix);
    (addr as u64, addr as u64 + size - 1)
}

fn is_rfc1918(addr: u32) -> bool {
    let a = addr >> 24;
    let b = (addr >> 16) & 0xff;
    a == 10 || (a == 172 && (16..=31).contains(&b)) || (a == 192 && b == 168)
}

pub fn fmt_cidr(addr: u32, prefix: u8) -> String {
    format!("{}.{}.{}.{}/{}", addr >> 24, (addr >> 16) & 0xff, (addr >> 8) & 0xff, addr & 0xff, prefix)
}

/// existing: comma-separated CIDRs, "" or "-" for none.
pub fn decide(vcn: &str, requested_prefix: i64, existing: &str) -> Decision {
    let (vaddr, vprefix) = match parse_cidr(vcn) {
        Some(v) => v,
        None => return deny("invalid_vcn_cidr"),
    };
    if !is_rfc1918(vaddr) { return deny("vcn_not_rfc1918"); }
    if !(16..=28).contains(&vprefix) { return deny("vcn_prefix_out_of_range"); }
    if requested_prefix < vprefix as i64 || requested_prefix > 30 {
        return deny("subnet_prefix_out_of_range");
    }
    let sprefix = requested_prefix as u8;
    let (vlo, vhi) = range(vaddr, vprefix);

    let mut taken: Vec<(u64, u64)> = Vec::new();
    if !existing.is_empty() && existing != "-" {
        for item in existing.split(',') {
            let (addr, prefix) = match parse_cidr(item.trim()) {
                Some(v) => v,
                None => return deny("invalid_existing_cidr"),
            };
            if prefix < vprefix || prefix > 30 { return deny("existing_prefix_out_of_range"); }
            let (lo, hi) = range(addr, prefix);
            if lo < vlo || hi > vhi { return deny("existing_outside_vcn"); }
            if taken.iter().any(|&(tlo, thi)| lo <= thi && tlo <= hi) {
                return deny("existing_overlap");
            }
            taken.push((lo, hi));
        }
    }
    taken.sort();

    // First-fit: step aligned candidates from VCN base.
    let size: u64 = 1u64 << (32 - sprefix);
    let mut cand = vlo;
    while cand + size - 1 <= vhi {
        let (lo, hi) = (cand, cand + size - 1);
        if !taken.iter().any(|&(tlo, thi)| lo <= thi && tlo <= hi) {
            return Decision {
                action: "allocate",
                reason: "allocated_first_fit".into(),
                allocated: fmt_cidr(cand as u32, sprefix),
                usable_hosts: size - 2,
            };
        }
        cand += size;
    }
    deny("no_free_subnet")
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn first() { let d = decide("10.0.0.0/16", 24, "-"); assert_eq!(d.allocated, "10.0.0.0/24"); assert_eq!(d.usable_hosts, 254); }
    #[test] fn skips_taken() { assert_eq!(decide("10.0.0.0/16", 24, "10.0.0.0/24,10.0.1.0/24").allocated, "10.0.2.0/24"); }
    #[test] fn fills_gap() { assert_eq!(decide("10.0.0.0/16", 24, "10.0.1.0/24").allocated, "10.0.0.0/24"); }
    #[test] fn larger_block_alignment() { assert_eq!(decide("10.0.0.0/16", 23, "10.0.0.0/24").allocated, "10.0.2.0/23"); }
    #[test] fn host_bits_rejected() { assert_eq!(decide("10.0.0.1/16", 24, "-").reason, "invalid_vcn_cidr"); }
    #[test] fn public_rejected() { assert_eq!(decide("8.8.0.0/16", 24, "-").reason, "vcn_not_rfc1918"); }
    #[test] fn overlap_rejected() { assert_eq!(decide("10.0.0.0/16", 24, "10.0.0.0/24,10.0.0.128/25").reason, "existing_overlap"); }
    #[test] fn outside_rejected() { assert_eq!(decide("10.0.0.0/16", 24, "10.1.0.0/24").reason, "existing_outside_vcn"); }
    #[test] fn full() { assert_eq!(decide("192.168.1.0/28", 28, "192.168.1.0/28").reason, "no_free_subnet"); }
    #[test] fn prefix_range() { assert_eq!(decide("10.0.0.0/16", 31, "-").reason, "subnet_prefix_out_of_range"); assert_eq!(decide("10.0.0.0/16", 15, "-").reason, "subnet_prefix_out_of_range"); }
    #[test] fn leading_zero_rejected() { assert_eq!(decide("010.0.0.0/16", 24, "-").reason, "invalid_vcn_cidr"); }
    #[test] fn whole_vcn() { assert_eq!(decide("172.16.0.0/20", 20, "-").allocated, "172.16.0.0/20"); }
}
