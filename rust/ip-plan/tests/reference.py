import ipaddress
def decide(vcn, req, existing):
    try:
        v = ipaddress.ip_network(vcn, strict=True)
        if not isinstance(v, ipaddress.IPv4Network): raise ValueError
        # reject leading zeros like Rust
        for part in vcn.split('/')[0].split('.'):
            if len(part) > 1 and part.startswith('0'): raise ValueError
    except Exception:
        return ("deny","invalid_vcn_cidr","-",0)
    a = int(v.network_address)
    o1, o2 = a>>24, (a>>16)&255
    if not (o1==10 or (o1==172 and 16<=o2<=31) or (o1==192 and o2==168)):
        return ("deny","vcn_not_rfc1918","-",0)
    if not (16 <= v.prefixlen <= 28): return ("deny","vcn_prefix_out_of_range","-",0)
    if req < v.prefixlen or req > 30: return ("deny","subnet_prefix_out_of_range","-",0)
    taken=[]
    if existing not in ("","-"):
        for item in existing.split(','):
            item=item.strip()
            try:
                n=ipaddress.ip_network(item, strict=True)
                if not isinstance(n, ipaddress.IPv4Network): raise ValueError
                for part in item.split('/')[0].split('.'):
                    if len(part)>1 and part.startswith('0'): raise ValueError
            except Exception:
                return ("deny","invalid_existing_cidr","-",0)
            if n.prefixlen < v.prefixlen or n.prefixlen > 30:
                return ("deny","existing_prefix_out_of_range","-",0)
            if not n.subnet_of(v): return ("deny","existing_outside_vcn","-",0)
            if any(n.overlaps(t) for t in taken): return ("deny","existing_overlap","-",0)
            taken.append(n)
    for cand in v.subnets(new_prefix=req):
        if not any(cand.overlaps(t) for t in taken):
            return ("allocate","allocated_first_fit",str(cand),cand.num_addresses-2)
    return ("deny","no_free_subnet","-",0)
