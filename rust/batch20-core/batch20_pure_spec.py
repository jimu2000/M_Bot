#!/usr/bin/env python3
"""Reconstructed pure-logic spec: dd_init group2 (VERSION 3.42).
SSH public key validation/identity/dedupe, DD codename/mirror/sums,
require_pinned, preseed IPv6 rewrite. Synthetic fixtures only.
Ambiguities in SPEC.md.
"""
import base64, binascii, re

TYPES = ["ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384",
         "ecdsa-sha2-nistp521", "sk-ssh-ed25519@openssh.com",
         "sk-ecdsa-sha2-nistp256@openssh.com"]
FMT_RE = re.compile(
    r"^(ssh-rsa|ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|"
    r"ecdsa-sha2-nistp521|sk-ssh-ed25519@openssh\.com|"
    r"sk-ecdsa-sha2-nistp256@openssh\.com)[ \t]+"
    r"([A-Za-z0-9+/]{16,}={0,2})(?:[ \t]+([^\x00-\x1f\x7f]*))?$")
FMT_ERR = "SSH 公钥格式无效（应为：类型 base64 体 [注释]，类型须为 ssh-rsa / ssh-ed25519 / ecdsa-sha2-... 等，不得含换行或控制字符）"

CURVES = {
    "nistp256": (32,
        int("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16),
        int("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b", 16)),
    "nistp384": (48,
        int("fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffeffffffff0000000000000000ffffffff", 16),
        int("b3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef", 16)),
    "nistp521": (66,
        (1 << 521) - 1,
        int("0051953eb9618e1c9a1f929a21a0b68540eea2da725b99b315f3b8b489918ef109e156193951ec7e937b1652c0bd3bb1bf073573df883d2c34f1ef451fd46b503f00", 16)),
}


def _wire_fields(blob):
    fields, i = [], 0
    while i < len(blob):
        if len(blob) - i < 4:
            return None, "SSH 公钥 wire format 截断（字段长度不完整）"
        n = int.from_bytes(blob[i:i + 4], "big"); i += 4
        if n > len(blob) - i:
            return None, "SSH 公钥 wire format 字段长度越界"
        fields.append(blob[i:i + n]); i += n
    return fields, None


def _check_point(curve, point):
    coord, p, b = CURVES[curve]
    if len(point) != 1 + 2 * coord or not point or point[0] != 4:
        return "SSH 公钥 ECDSA 点格式无效（须为未压缩点）"
    x = int.from_bytes(point[1:1 + coord], "big")
    y = int.from_bytes(point[1 + coord:], "big")
    if x >= p or y >= p:
        return "SSH 公钥 ECDSA 坐标越界"
    if (y * y - (x * x * x - 3 * x + b)) % p != 0:
        return "SSH 公钥 ECDSA 点不在曲线上"
    return None


def _validate(key):
    """Return (ok, stripped_or_error, type_or_None, blob_or_None)."""
    if not isinstance(key, str):
        return False, "SSH 公钥不是字符串", None, None
    stripped = key.strip()
    if not stripped:
        return False, "SSH 公钥为空", None, None
    m = FMT_RE.match(stripped)
    if not m:
        return False, FMT_ERR, None, None
    ktype, body = m.group(1), m.group(2)
    try:
        blob = base64.b64decode(body + "=" * (-len(body) % 4), validate=True)
    except (binascii.Error, ValueError):
        return False, "SSH 公钥 base64 体无效，不是合法的公钥", None, None
    if base64.b64encode(blob).decode().rstrip("=") != body.rstrip("="):
        return False, "SSH 公钥 base64 体不是规范编码", None, None
    if len(blob) > 16384:
        return False, "SSH 公钥过长", None, None
    fields, err = _wire_fields(blob)
    if err:
        return False, err, None, None
    if not fields or fields[0] != ktype.encode():
        return False, "SSH 公钥内容与声明的类型不符", None, None
    rest = fields[1:]
    if ktype == "ssh-ed25519":
        if len(rest) != 1 or len(rest[0]) != 32 or not any(rest[0]):
            return False, "SSH 公钥 ed25519 密钥须为 32 字节非零值", None, None
    elif ktype == "ssh-rsa":
        if len(rest) != 2:
            return False, "SSH 公钥 RSA 字段数无效", None, None
        vals = []
        for label, f in zip(["指数", "模数"], rest):
            if not f:
                return False, f"SSH 公钥 RSA {label} 为空", None, None
            if f[0] & 0x80:
                return False, f"SSH 公钥 RSA {label} 为负数", None, None
            if len(f) > 1 and f[0] == 0 and not (f[1] & 0x80):
                return False, f"SSH 公钥 RSA {label} 有多余前导零", None, None
            vals.append(int.from_bytes(f, "big"))
        e, n = vals
        if e < 3 or e % 2 == 0 or e.bit_length() > 33:
            return False, "SSH 公钥 RSA 指数无效", None, None
        if n % 2 == 0 or not (1024 <= n.bit_length() <= 16384):
            return False, "SSH 公钥 RSA 模数无效（须为 1024-16384 位奇数）", None, None
    elif ktype.startswith("ecdsa-sha2-"):
        curve = ktype[len("ecdsa-sha2-"):]
        if len(rest) != 2 or rest[0] != curve.encode():
            return False, "SSH 公钥 ECDSA 曲线名与类型不符", None, None
        err = _check_point(curve, rest[1])
        if err:
            return False, err, None, None
    elif ktype == "sk-ssh-ed25519@openssh.com":
        if (len(rest) != 2 or len(rest[0]) != 32 or not any(rest[0])
                or not (1 <= len(rest[1]) <= 255)
                or any(c < 0x20 or c == 0x7f for c in rest[1])):
            return False, "SSH 公钥 sk-ed25519 字段无效", None, None
    elif ktype == "sk-ecdsa-sha2-nistp256@openssh.com":
        if (len(rest) != 3 or rest[0] != b"nistp256"
                or not (1 <= len(rest[2]) <= 255)
                or any(c < 0x20 or c == 0x7f for c in rest[2])):
            return False, "SSH 公钥 sk-ecdsa 字段无效", None, None
        err = _check_point("nistp256", rest[1])
        if err:
            return False, err, None, None
    return True, stripped, ktype, blob


def validate_ssh_public_key(key):
    ok, val, _, _ = _validate(key)
    return [ok, val]


def ssh_public_key_identity(key):
    ok, _, ktype, blob = _validate(key)
    return [ktype, blob.hex()] if ok else None


def dedupe_ssh_public_keys(keys):
    out, seen = [], set()
    for k in keys if isinstance(keys, list) else []:
        if not k:
            continue
        text = k.strip() if isinstance(k, str) else str(k).strip()
        if not text:
            continue
        ident = ssh_public_key_identity(text)
        marker = ("id", ident[0], ident[1]) if ident else ("raw", text)
        if marker in seen:
            continue
        seen.add(marker); out.append(text)
    return out


def _repr(v):
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if v is None:
        return "None"
    if isinstance(v, bool):
        return "True" if v else "False"
    return str(v)


def dd_debian_codename(version):
    if version == "13":
        return [True, "trixie"]
    return [False, f"no Debian codename mapped for DD_VERSION={_repr(version)}"]


def dd_installnet_mirror(region):
    if not region:
        return None
    if str(region).strip().lower() == "us-sanjose-1":
        return "http://mirrors.ocf.berkeley.edu/debian"
    return None


def dd_netboot_sums_base(region):
    base = dd_installnet_mirror(region) or "https://deb.debian.org/debian"
    if base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base.rstrip("/")


def require_pinned(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


CASE_A_RE = re.compile(r"d-i\s+netcfg/get_ipaddress\s+string\s+(\S*:\S*)")
FIVE_RE = re.compile(
    r"in-target sed -i '\$aiface (\S+) inet6 static' /etc/network/interfaces"
    r"(?:\s*;\s*in-target sed -i '\$a(?:\\+t|\t| )?(?:address|netmask|gateway) \S+' /etc/network/interfaces){3}"
    r"\s*;\s*in-target sed -i '\$a(?:\\+t|\t| )?dns-nameservers [^']+' /etc/network/interfaces")


def rewrite_preseed_ipv6_auto(text):
    text = text if isinstance(text, str) else ("" if not text else str(text))
    if CASE_A_RE.search(text):
        return [text, "refused", "preseed 里 d-i netcfg 手动配了 IPv6（Case A），static 段由安装器自己写，不敢改"]
    late = None
    for line in text.split("\n"):
        if line.startswith("d-i preseed/late_command string"):
            late = line; break
    if late is None:
        return [text, "refused", "preseed 里没有 late_command 行，找不到要改的 static 段"]
    n_static = late.count("inet6 static")
    if n_static > 1:
        return [text, "refused", "late_command 里有多个 inet6 static 段，不敢猜改哪段"]
    if n_static == 0:
        if "inet6 auto" in late:
            return [text, "already-auto", "late_command 里 IPv6 已是 auto，无需改动"]
        return [text, "refused", "late_command 里没有 inet6 static 段，无可改"]
    m = FIVE_RE.search(late)
    if not m:
        return [text, "refused", "late_command 里有 inet6 static 段，但五段追加的格式认不出，不敢改"]
    iface = m.group(1)
    replacement = f"in-target sed -i '$aiface {iface} inet6 auto' /etc/network/interfaces"
    new_line = late[:m.start()] + replacement + late[m.end():]
    if new_line.count("inet6 auto") != 1 or "inet6 static" in new_line:
        return [text, "refused", "改写后复核失败（auto 不是恰一次或 static 还在）"]
    new_text = text.replace(late, new_line, 1)
    return [new_text, "rewritten", f"已把 preseed 里 {iface} 的 inet6 static 改成 inet6 auto"]


OPS = {
    "validate_ssh_public_key": lambda i: validate_ssh_public_key(i.get("key")),
    "ssh_public_key_identity": lambda i: ssh_public_key_identity(i.get("key")),
    "dedupe_ssh_public_keys": lambda i: dedupe_ssh_public_keys(i.get("keys")),
    "dd_debian_codename": lambda i: dd_debian_codename(i.get("version")),
    "dd_installnet_mirror": lambda i: dd_installnet_mirror(i.get("region")),
    "dd_netboot_sums_base": lambda i: dd_netboot_sums_base(i.get("region")),
    "require_pinned": lambda i: require_pinned(i.get("value")),
    "rewrite_preseed_ipv6_auto": lambda i: rewrite_preseed_ipv6_auto(i.get("text")),
}


def dispatch(op, inp):
    if op not in OPS:
        raise ValueError(f"unknown op {op}")
    return OPS[op](inp if isinstance(inp, dict) else {})
