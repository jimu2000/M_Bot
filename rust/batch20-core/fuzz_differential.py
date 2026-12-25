#!/usr/bin/env python3
"""Randomized differential fuzz vs Python spec (synthetic keys/text only)."""
import base64, json, pathlib, random, subprocess, sys
from batch20_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch20-core"
random.seed(20261225)

def wire(*fields):
    out = b""
    for f in fields:
        if isinstance(f, str): f = f.encode()
        out += len(f).to_bytes(4, "big") + f
    return out

def rnd_key():
    t = random.choice(["ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
                       "sk-ssh-ed25519@openssh.com", "ssh-dss", "garbage"])
    blob = wire(t, bytes(random.randrange(256) for _ in range(random.choice([0, 4, 32, 33, 65]))),
                bytes(random.randrange(256) for _ in range(random.choice([0, 3, 32]))))
    if random.random() < 0.3:
        blob = bytes(random.randrange(256) for _ in range(random.randrange(0, 80)))
    s = t + random.choice([" ", "\t", "  "]) + base64.b64encode(blob).decode()
    if random.random() < 0.3: s += " fake comment"
    if random.random() < 0.2: s = s[:-random.randrange(1, 5)]
    return s

def rnd_input(op):
    if op in ("validate_ssh_public_key", "ssh_public_key_identity"):
        return {"key": random.choice([rnd_key(), None, 42, "", "x"])}
    if op == "dedupe_ssh_public_keys":
        return {"keys": [rnd_key() for _ in range(random.randrange(0, 5))]}
    if op == "dd_debian_codename":
        return {"version": random.choice(["13", "12", 13, None, ""])}
    if op in ("dd_installnet_mirror", "dd_netboot_sums_base"):
        return {"region": random.choice(["us-sanjose-1", "ap-seoul-1", None, "", " US-SANJOSE-1"])}
    if op == "require_pinned":
        return {"value": random.choice(["1", "true", "yes", "on", "0", None, "", "YES"])}
    late = random.choice([
        "in-target true",
        "in-target sed -i '$aiface eth0 inet6 auto' /etc/network/interfaces",
        "in-target sed -i '$aiface eth0 inet6 static' /etc/network/interfaces; "
        "in-target sed -i '$a\\taddress 2001:db8::2' /etc/network/interfaces; "
        "in-target sed -i '$a\\tnetmask 64' /etc/network/interfaces; "
        "in-target sed -i '$a\\tgateway 2001:db8::1' /etc/network/interfaces; "
        "in-target sed -i '$a\\tdns-nameservers 2001:db8::53' /etc/network/interfaces",
        "inet6 static inet6 static"])
    return {"text": random.choice(["", "d-i preseed/late_command string " + late + "\n",
                                    "d-i netcfg/get_ipaddress string 2001:db8::1\n"])}

OPS = ["validate_ssh_public_key", "ssh_public_key_identity", "dedupe_ssh_public_keys",
       "dd_debian_codename", "dd_installnet_mirror", "dd_netboot_sums_base",
       "require_pinned", "rewrite_preseed_ipv6_auto"]
fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = rnd_input(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], input=json.dumps(
            {"schema_version": 1, "op": op, "input": inp}, ensure_ascii=False),
            capture_output=True, text=True, timeout=30)
        try: resp = json.loads(p.stdout)
        except Exception: resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, inp, p.stdout.strip(), "expected", expected)
print(f"fuzz {total - fails}/{total} matched")
sys.exit(1 if fails else 0)
