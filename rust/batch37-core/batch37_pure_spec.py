#!/usr/bin/env python3
"""batch37 pure spec: oci/network (VERSION 3.42). Synthetic IPs only."""
import ipaddress


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else None


def _items(v):
    return v if isinstance(v, list) else []


def _simplify(items, fields):
    return [{f: _get(it, f) for f in fields} for it in _items(items)]


def simplify_vnics(items):
    return _simplify(items, ["id", "display-name", "public-ip",
                             "private-ip", "is-primary"])


def public_ip_of(vnics):
    for v in _items(vnics):
        if _get(v, "is-primary"):
            return _get(v, "public-ip")
    return None


def simplify_public_ips(items):
    out = []
    for it in _items(items):
        out.append({"id": _get(it, "id"),
                    "ip-address": _get(it, "ip-address"),
                    "lifetime": _get(it, "lifetime"),
                    "lifecycle-state": _get(it, "lifecycle-state"),
                    "assigned-entity": _get(it, "assigned-entity-id"),
                    "display-name": _get(it, "display-name")})
    return out


def unbound_reserved(items):
    return [p for p in simplify_public_ips(items)
            if p["lifetime"] == "RESERVED" and not p["assigned-entity"]]


def simplify_private_ips(items):
    return _simplify(items, ["id", "ip-address", "is-primary",
                             "display-name"])


def primary_of(items, kind, id_value):
    for it in _items(items):
        if _get(it, "is-primary"):
            return [True, it]
    if kind == "vnic":
        return [False, f"VNIC {id_value} 没有主内网 IP"]
    return [False, f"实例 {id_value} 没有主 VNIC"]


def instance_ipv6(items):
    for it in _items(items):
        ip = _get(it, "ip-address")
        if ip:
            return ip
    return None


def has_default_ipv6_route(rules):
    for r in _items(rules):
        if (_get(r, "destination") == "::/0"
                and (_get(r, "destination-type") or "CIDR_BLOCK")
                == "CIDR_BLOCK"):
            return True
    return False


def has_ipv6_egress(rules):
    for r in _items(rules):
        proto = _get(r, "protocol")
        # False == 0, so protocol False hits like numeric 0.
        if _get(r, "destination") == "::/0" \
                and proto in ("all", "0", 0):
            return True
    return False


def _norm_used(block):
    if isinstance(block, str):
        try:
            net = ipaddress.ip_network(block)
        except ValueError:
            return block
        if isinstance(net, ipaddress.IPv6Network):
            return str(net)
        return block
    return str(block)


def pick_free_64(vcn_blocks, used_blocks):
    used = {_norm_used(b) for b in _items(used_blocks)}
    for block in _items(vcn_blocks):
        if not isinstance(block, str):
            continue
        try:
            net = ipaddress.ip_network(block)
        except ValueError:
            continue
        if not isinstance(net, ipaddress.IPv6Network):
            continue
        if net.prefixlen > 64:
            continue
        for subnet in net.subnets(new_prefix=64):
            cand = str(subnet)
            if cand not in used:
                return cand
    return None


def _parse_ip(ip):
    """(address, error_reason) — non-str treated invalid (approx)."""
    if not isinstance(ip, str):
        return None, f"'{ip}' does not appear to be an IPv4 or IPv6 address"
    try:
        return ipaddress.ip_address(ip), None
    except ValueError as e:
        return None, str(e)


def ip_matches_prefix(ip, prefix):
    if prefix is None:
        return [True, None]
    if not isinstance(prefix, str):
        return [False, f"网段前缀须为字符串，收到 {type(prefix).__name__}"]
    p = prefix.strip()
    if not p:
        return [True, None]
    if "/" in p:
        try:
            net = ipaddress.ip_network(p, strict=False)
        except ValueError as e:
            return [False,
                    f"网段前缀格式非法：{p!r} 不是有效 CIDR（{e}）"]
        addr, err = _parse_ip(ip)
        if err:
            return [False, f"IP 地址格式非法：{ip!r}（{err}）"]
        if addr.version != net.version:
            return [False, None]
        return [addr in net, None]
    parts = p.rstrip(".").split(".")
    if not 1 <= len(parts) <= 4:
        return [False, f"网段前缀格式非法：{p!r} 须为 1–4 段点分十进制"]
    values = []
    for part in parts:
        if not part.isdigit():
            return [False,
                    f"网段前缀格式非法：{p!r} 每段须为 0–255 的数字"]
        try:
            values.append(int(part))
        except ValueError:
            return [False,
                    f"网段前缀格式非法：{p!r} 每段须为 0–255 的数字"]
    if any(v > 255 for v in values):
        return [False, f"网段前缀格式非法：{p!r} 每段须在 0–255 之间"]
    addr, err = _parse_ip(ip)
    if err:
        return [False, f"IP 地址格式非法：{ip!r}（{err}）"]
    if addr.version != 4:
        return [False, None]
    octets = [int(x) for x in str(addr).split(".")]
    return [octets[:len(values)] == values, None]


def validate_ipv6_create(vnic_id, ip):
    if ip is not None:
        try:
            ipaddress.IPv6Address(str(ip))
        except ValueError:
            return [False, f"IPv6 地址格式非法：{ip!r}"]
    args = ["network", "ipv6", "create", "--vnic-id", str(vnic_id)]
    if ip:
        args += ["--ip-address", ip if isinstance(ip, str) else str(ip)]
    return [True, args]


def attach_public_ips(instances, results):
    results = results if isinstance(results, dict) else {}
    out = []
    for inst in _items(instances):
        item = dict(inst) if isinstance(inst, dict) else {}
        state = str(item.get("lifecycle-state") or "").upper()
        iid = item.get("id")
        if state in ("TERMINATED", "TERMINATING") or not iid:
            item["public-ip"] = None
        else:
            item["public-ip"] = results.get(iid) \
                if isinstance(iid, str) else None
        out.append(item)
    return out


def dispatch(op, inp):
    if op == "simplify_vnics":
        return simplify_vnics(inp.get("items"))
    if op == "public_ip_of":
        return public_ip_of(inp.get("vnics"))
    if op == "simplify_public_ips":
        return simplify_public_ips(inp.get("items"))
    if op == "unbound_reserved":
        return unbound_reserved(inp.get("items"))
    if op == "simplify_private_ips":
        return simplify_private_ips(inp.get("items"))
    if op == "primary_of":
        return primary_of(inp.get("items"), inp.get("kind"),
                          inp.get("id_value"))
    if op == "instance_ipv6":
        return instance_ipv6(inp.get("items"))
    if op == "has_default_ipv6_route":
        return has_default_ipv6_route(inp.get("rules"))
    if op == "has_ipv6_egress":
        return has_ipv6_egress(inp.get("rules"))
    if op == "pick_free_64":
        return pick_free_64(inp.get("vcn_blocks"), inp.get("used_blocks"))
    if op == "ip_matches_prefix":
        return ip_matches_prefix(inp.get("ip"), inp.get("prefix"))
    if op == "validate_ipv6_create":
        return validate_ipv6_create(inp.get("vnic_id"), inp.get("ip"))
    if op == "attach_public_ips":
        return attach_public_ips(inp.get("instances"), inp.get("results"))
    raise KeyError(op)
