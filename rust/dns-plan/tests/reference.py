"""Python reference mirror of dns-plan decide() for differential tests."""
def valid_label(l):
    return bool(l) and len(l) <= 63 and not l.startswith('-') and not l.endswith('-') \
        and all(c.isascii() and (c.isalnum() or c in '-_') for c in l)
def valid_hostname(h):
    h = h[:-1] if h.endswith('.') else h
    if not h or len(h) > 253: return False
    labels = h.split('.')
    return len(labels) >= 2 and all(valid_label(l) for l in labels) \
        and len(labels[-1]) >= 2 and labels[-1].isalpha() and labels[-1].isascii()
def norm_host(h):
    return (h[:-1] if h.endswith('.') else h).lower()
def parse_ipv4(s):
    p = s.split('.')
    if len(p) != 4: return None
    o = []
    for part in p:
        if not part or (len(part) > 1 and part.startswith('0')) or not part.isdigit():
            return None
        v = int(part)
        if v > 255: return None
        o.append(v)
    return o
def valid_ipv6(s):
    if '%' in s or '.' in s or ':' not in s: return False
    halves = s.split('::')
    if len(halves) > 2: return False
    def count(part):
        if part == '': return 0
        g = part.split(':')
        if any(not x or len(x) > 4 or not all(c in '0123456789abcdefABCDEF' for c in x) for x in g):
            return None
        return len(g)
    a = count(halves[0]); b = count(halves[1]) if len(halves) == 2 else 0
    if a is None or b is None: return False
    return a + b < 8 if len(halves) == 2 else a == 8
def norm_content(rtype, content):
    if rtype == 'A':
        o = parse_ipv4(content)
        if o is None or o in ([0,0,0,0],[255,255,255,255]) or o[0] >= 224: return None
        return content
    if rtype == 'AAAA':
        return content.lower() if valid_ipv6(content) else None
    if rtype == 'CNAME':
        return norm_host(content) if valid_hostname(content) else None
    if rtype == 'MX':
        if ' ' not in content: return None
        pri, host = content.split(' ', 1)
        if not pri.isdigit() or int(pri) > 65535 or not valid_hostname(host.strip()):
            return None
        return f"{int(pri)} {norm_host(host.strip())}"
    if rtype == 'TXT':
        if not content or len(content) > 255 or not all(' ' <= c <= '~' and c != '"' for c in content):
            return None
        return content
    return None
def decide(zone, name, rtype, content, ttl, current, current_ttl, protected):
    def deny(r): return ("deny", r, "-", "-")
    if not valid_hostname(zone): return deny("invalid_zone")
    zone = norm_host(zone)
    if name in ("@", ""):
        fqdn = zone
    else:
        n = (name[:-1] if name.endswith('.') else name).lower()
        if n == zone:
            fqdn = zone
        elif n.endswith("." + zone):
            if not all(valid_label(l) for l in n.split('.')): return deny("invalid_name")
            fqdn = n
        else:
            if not all(valid_label(l) for l in n.split('.')) or len(n) + len(zone) + 1 > 253:
                return deny("invalid_name")
            fqdn = f"{n}.{zone}"
    if rtype not in ("A","AAAA","CNAME","TXT","MX"): return deny("unsupported_type")
    if rtype == "CNAME" and fqdn == zone: return deny("cname_at_apex")
    if ttl != 1 and not (60 <= ttl <= 86400): return deny("ttl_out_of_range")
    want = norm_content(rtype, content)
    if want is None: return deny("invalid_content")
    if current == "-":
        return ("create", "no_existing_record", fqdn, want)
    cur = norm_content(rtype, current)
    if cur == want and current_ttl == ttl:
        return ("noop", "already_desired", fqdn, want)
    if protected: return deny("protected_record")
    return ("update", "content_differs" if cur != want else "ttl_differs", fqdn, want)
