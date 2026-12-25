#!/usr/bin/env python3
import base64, json, pathlib
from batch20_pure_spec import dispatch

def wire(*fields):
    out = b""
    for f in fields:
        if isinstance(f, str): f = f.encode()
        out += len(f).to_bytes(4, "big") + f
    return out

def key(ktype, blob, comment=""):
    return ktype + " " + base64.b64encode(blob).decode() + ((" " + comment) if comment else "")

ED = key("ssh-ed25519", wire("ssh-ed25519", bytes(range(1, 33))), "fake@example")
ED2 = key("ssh-ed25519", wire("ssh-ed25519", bytes(range(1, 33))), "other comment")
ED_ZERO = key("ssh-ed25519", wire("ssh-ed25519", bytes(32)))
ED_SHORT = key("ssh-ed25519", wire("ssh-ed25519", bytes(range(1, 32))))
TYPE_MISMATCH = key("ssh-ed25519", wire("ssh-rsa", bytes(range(1, 33))))
TRUNC = key("ssh-ed25519", wire("ssh-ed25519") + b"\x00\x00")
OVER = key("ssh-ed25519", wire("ssh-ed25519") + (999).to_bytes(4, "big") + b"ab")
# RSA 1024-bit odd modulus (synthetic: 2^1023+... odd), e=65537
n1024 = (1 << 1023) | (1 << 512) | 1
def mpint(v):
    b = v.to_bytes((v.bit_length() + 7) // 8, "big")
    return (b"\x00" + b) if b[0] & 0x80 else b
RSA = key("ssh-rsa", wire("ssh-rsa", mpint(65537), mpint(n1024)))
RSA_EVEN_E = key("ssh-rsa", wire("ssh-rsa", mpint(65538), mpint(n1024)))
RSA_SMALL_N = key("ssh-rsa", wire("ssh-rsa", mpint(65537), mpint((1 << 511) | 1)))
RSA_NEG = key("ssh-rsa", wire("ssh-rsa", b"\x80\x01\x00\x01", mpint(n1024)))
RSA_LEAD0 = key("ssh-rsa", wire("ssh-rsa", b"\x00\x01\x00\x01", mpint(n1024)))
RSA_EMPTY_E = key("ssh-rsa", wire("ssh-rsa", b"", mpint(n1024)))
RSA_1FIELD = key("ssh-rsa", wire("ssh-rsa", mpint(65537)))
# ECDSA generator points
G256 = (int("6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296", 16),
        int("4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5", 16))
G384 = (int("aa87ca22be8b05378eb1c71ef320ad746e1d3b628ba79b9859f741e082542a385502f25dbf55296c3a545e3872760ab7", 16),
        int("3617de4a96262c6f5d9e98bf9292dc29f8f41dbd289a147ce9da3113b5f0b8c00a60b1ce1d7e819d7a431d7c90ea0e5f", 16))
G521 = (int("00c6858e06b70404e9cd9e3ecb662395b4429c648139053fb521f828af606b4d3dbaa14b5e77efe75928fe1dc127a2ffa8de3348b3c1856a429bf97e7e31c2e5bd66", 16),
        int("011839296a789a3bc0045c8a5fb42c7d1bd998f54449579b446817afbd17273e662c97ee72995ef42640c550b9013fad0761353c7086a272c24088be94769fd16650", 16))
def ec_key(curve, g, coord):
    point = b"\x04" + g[0].to_bytes(coord, "big") + g[1].to_bytes(coord, "big")
    return key(f"ecdsa-sha2-{curve}", wire(f"ecdsa-sha2-{curve}", curve, point))
EC256 = ec_key("nistp256", G256, 32)
EC384 = ec_key("nistp384", G384, 48)
EC521 = ec_key("nistp521", G521, 66)
EC_OFF = ec_key("nistp256", (G256[0], G256[1] ^ 1), 32)
EC_CURVE_BAD = key("ecdsa-sha2-nistp256", wire("ecdsa-sha2-nistp256", "nistp384",
                   b"\x04" + G256[0].to_bytes(32, "big") + G256[1].to_bytes(32, "big")))
EC_COMPRESSED = key("ecdsa-sha2-nistp256", wire("ecdsa-sha2-nistp256", "nistp256",
                    b"\x02" + G256[0].to_bytes(32, "big")))
P256 = int("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16)
EC_OOB = ec_key("nistp256", (P256, G256[1]), 32)
SK_ED = key("sk-ssh-ed25519@openssh.com",
            wire("sk-ssh-ed25519@openssh.com", bytes(range(1, 33)), b"ssh:"))
SK_ED_BAD = key("sk-ssh-ed25519@openssh.com",
                wire("sk-ssh-ed25519@openssh.com", bytes(32), b"ssh:"))
SK_EC = key("sk-ecdsa-sha2-nistp256@openssh.com",
            wire("sk-ecdsa-sha2-nistp256@openssh.com", "nistp256",
                 b"\x04" + G256[0].to_bytes(32, "big") + G256[1].to_bytes(32, "big"), b"ssh:"))
SK_EC_BADAPP = key("sk-ecdsa-sha2-nistp256@openssh.com",
                   wire("sk-ecdsa-sha2-nistp256@openssh.com", "nistp256",
                        b"\x04" + G256[0].to_bytes(32, "big") + G256[1].to_bytes(32, "big"), b""))
NONCANON = "ssh-ed25519 " + base64.b64encode(wire("ssh-ed25519", bytes(range(1, 33)))).decode().rstrip("=") + "x"
# body with non-zero trailing bits: flip last char before padding if padded
_b = base64.b64encode(wire("ssh-ed25519", bytes(range(1, 33)))).decode()
NONCANON2 = "ssh-ed25519 " + _b[:-3] + ("B" if _b[-3] != "B" else "C") + _b[-2:]

cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp, "expected": dispatch(op, inp)})

for i, k in enumerate([ED, ED2, ED_ZERO, ED_SHORT, TYPE_MISMATCH, TRUNC, OVER,
                       RSA, RSA_EVEN_E, RSA_SMALL_N, RSA_NEG, RSA_LEAD0, RSA_EMPTY_E,
                       RSA_1FIELD, EC256, EC384, EC521, EC_OFF, EC_CURVE_BAD,
                       EC_COMPRESSED, EC_OOB, SK_ED, SK_ED_BAD, SK_EC, SK_EC_BADAPP,
                       None, 42, "", "   ", "ssh-ed25519 short", "ssh-dss " + "A" * 40,
                       ED + "\nssh-rsa " + "A" * 40, "  " + ED + "  ",
                       ED.replace(" ", "\t", 1), NONCANON, NONCANON2]):
    add(f"validate-{i}", "validate_ssh_public_key", {"key": k})
for i, k in enumerate([ED, RSA, EC256, "garbage", None]):
    add(f"identity-{i}", "ssh_public_key_identity", {"key": k})
add("dedupe-1", "dedupe_ssh_public_keys", {"keys": [ED, ED2, "", None, "garbage", "garbage", RSA, " " + ED + " "]})
add("dedupe-2", "dedupe_ssh_public_keys", {"keys": []})
add("dedupe-3", "dedupe_ssh_public_keys", {"keys": None})
for i, v in enumerate(["13", "12", 13, None, "", "trixie"]):
    add(f"codename-{i}", "dd_debian_codename", {"version": v})
for i, r in enumerate(["us-sanjose-1", " US-SanJose-1 ", "ap-singapore-1", None, ""]):
    add(f"mirror-{i}", "dd_installnet_mirror", {"region": r})
    add(f"sums-{i}", "dd_netboot_sums_base", {"region": r})
for i, v in enumerate(["1", "true", " YES ", "on", "0", "false", None, "", 1, True]):
    add(f"pinned-{i}", "require_pinned", {"value": v})

def preseed(late, extra=""):
    return extra + "d-i preseed/late_command string " + late + "\n"
FIVE = ("in-target sed -i '$aiface eth0 inet6 static' /etc/network/interfaces; "
        "in-target sed -i '$a\\taddress 2001:db8::2' /etc/network/interfaces; "
        "in-target sed -i '$a\\\\tnetmask 64' /etc/network/interfaces; "
        "in-target sed -i '$a gateway 2001:db8::1' /etc/network/interfaces; "
        "in-target sed -i '$adns-nameservers 2001:db8::53 2001:db8::54' /etc/network/interfaces")
for i, t in enumerate([
    preseed(FIVE),
    preseed(FIVE, "d-i netcfg/get_ipaddress string 2001:db8::2\n"),
    preseed(FIVE, "d-i netcfg/get_ipaddress string 203.0.113.5\n"),
    "d-i foo string bar\n",
    preseed("in-target true"),
    preseed("in-target sed -i '$aiface eth0 inet6 auto' /etc/network/interfaces"),
    preseed(FIVE + "; " + FIVE),
    preseed("in-target sed -i '$aiface eth0 inet6 static' /etc/network/interfaces"),
    preseed(FIVE + "; in-target sed -i '$aiface eth1 inet6 auto' /etc/network/interfaces"),
    "", None,
    preseed(FIVE.replace("\\taddress", "\taddress")),
]):
    add(f"preseed-{i}", "rewrite_preseed_ipv6_auto", {"text": t})

pathlib.Path(__file__).with_name("fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
for c in cases:
    if c["op"] == "validate_ssh_public_key":
        print(c["name"], c["expected"][0], str(c["expected"][1])[:60])
