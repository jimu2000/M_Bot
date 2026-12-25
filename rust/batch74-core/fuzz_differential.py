#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec (synthetic only)."""
import json, pathlib, random, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch74_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch74-core"
random.seed(74)
K1 = "ssh-ed25519 AAAAFake0001 fake@host"
K2 = "ssh-rsa AAAAFake0002 fake@host"
IMG = "ocid1.image.oc1..aaaaaaaa"
BODY = {"profile": "DEFAULT", "region": "ap-singapore-1",
        "availability_domain": "xxxx:AP-SINGAPORE-1-AD-1",
        "shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory_gb": 6,
        "image_id": IMG, "subnet_id": "ocid1.subnet.oc1..aaaaaaaa",
        "display_name": "ARM_2026-01-01", "ssh_public_key": K1}


def gen(op):
    r = random.choice
    body = dict(BODY)
    body.update({
        "shape": r(["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro", None]),
        "public_ip_mode": r(["ephemeral", "reserved_existing",
                             "reserved_new", "bogus", None]),
        "reserved_ip_id": r(["ocid1.publicip.oc1..aaaaaaaa", "", None]),
        "min_delay_seconds": r([0, 5, 10]),
        "max_delay_seconds": r([0, 5, 10]),
        "dd": r([True, False]), "root_login": r([True, False]),
        "password_present": r([True, False]),
        "user_data": r(["#!/bin/sh\necho hi", "  ", "", None]),
        "ssh_public_key": r([K1, "", None]),
        "assign_public_ip": r([True, False]),
        "enable_ipv6": r([True, False]),
    })
    return {
        "configured": r(["/home/u/keys.pub", "/path/to/keys.pub",
                         "rel/keys.pub", "", None]),
        "home": r(["/home/u", "/home/u/", "/", "", None]),
        "text": r([K1 + "\n" + K2, "# c\n" + K1, "bad line", "",
                   "-----BEGIN OPENSSH PRIVATE KEY-----", K1 + "\n" + K1]),
        "decode_error": r([True, False, None]),
        "validated": r([[True, False], [True, True], {K1: False}, None,
                        True, False]),
        "deduped": r([[K1], [], None]),
        "shape": r(["VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
                    "VM.Standard3.Flex", None]),
        "arch": r(["aarch64", "x86_64", None, ""]),
        "image": r([IMG, "ocid1.image.oc1..xxxxxxxx",
                    "ubuntu-24.04-aarch64", "ubuntu-24.04-x86", "", None]),
        "region": r(["ap-singapore-1", "AP-SINGAPORE-1", "us-sanjose-1",
                     None]),
        "table": r([{"aarch64": IMG, "x86_64": IMG},
                    {"aarch64": "ocid1.image.oc1..xxxxxxxx"}, {}, None]),
        "table_region": r(["ap-singapore-1", "us-sanjose-1", None]),
        "usable_cli": r([True, False, None]),
        "resolved": r([IMG, None]),
        "error_text": r([None, "", "boom", "CLI 失败："]),
        "bark_chat": r(["123", "", None]),
        "allowed": r([["456"], [], None]),
        "ad": r(["amiO:US-SANJOSE-1-AD-1", "US-SANJOSE-1-AD-1", "plain",
                 "", None, "xxxx:AP-SINGAPORE-1-AD-1"]),
        "deploy": r([{"ad": "amiO:US-SANJOSE-1-AD-1",
                      "subnet": "ocid1.subnet.oc1..aaaaaaaa"},
                     {"ad": "xxxx:AP-SINGAPORE-1-AD-1",
                      "subnet": "ocid1.subnet.oc1..xxxxxxxx"}, {}, None]),
        "error": r([True, False, None, "文件里没有合法的 SSH 公钥"]),
        "profile": r(["DEFAULT", "ACCOUNT2", None]),
        "default": r(["DEFAULT", None]),
        "eff_region": r(["ap-singapore-1", "us-sanjose-1", None]),
        "error_stage": r([None, "value", "oci", "resolve_value",
                          "resolve_oci", "effective_value",
                          "normalize_value", "start_value", "start_oci",
                          "timeout", "os"]),
        "ips": r([[{"id": "ocid1.publicip.oc1..aaaaaaaa"}], [], None]),
        "body": body,
        "dd_enabled": r([True, False, None]),
        "cap_error": r([None, "A1 额度已满"]),
        "priv_error": r([None, "无权限", {"detail": "无权限", "status": 403}]),
        "normalized_ad": r(["xxxx:AP-SINGAPORE-1-AD-1",
                            "amiO:US-SANJOSE-1-AD-1", None]),
        "can_ok": r([True, False, None]),
        "can_reason": r(["A1 核数不足", None]),
        "image_id": r([IMG, "ubuntu-24.04-x86-xxxxxxxx", None]),
        "image_arch": r(["aarch64", "x86_64", None]),
        "image_error": r([None, "镜像不存在"]),
        "generated_password_present": r([True, False, None]),
        "built_user_data": r(["#cloud-config\nfake", None]),
        "validated_key": r([True, False, "bad key", None]),
        "notify": r([{"token_present": True, "bark_chat": "",
                      "allowed": ["123"], "profile_label": "新加坡",
                      "region_label": "Singapore", "code": "sg",
                      "home": "/home/u", "lang": "zh"}, {}, None]),
        "task_id": r(["t1", None]),
        "target": r(["/home/u/admin_ssh_keys.pub", None]),
        "tasks": r([[{"id": "t1", "status": "running"}], [], None]),
        "task": r([{"id": "t1", "status": "running"}, None]),
        "id": r(["t1", "zz", None]),
        "cancelled": r([True, False, None]),
        "deleted": r([True, False, None]),
        "which": r(["/usr/bin/ssh-keygen", None, ""]),
        "returncode": r([0, 1, None]),
        "public": r([K1, "  " + K1 + "  ", "bogus", None]),
        "private_present": r([True, False, None]),
        "raw_len": r([0, 100, 16384, 16385]),
        "keys": r([[K1], [K1, K2], [], None]),
        "existing": r(["", "# c\n" + K1 + "\nbad\n", [K1], [], None]),
        "merged": r([[K1, K2], None]),
    }


fails = total = 0
for _ in range(100):
    for op in OPS:
        inp = gen(op)
        total += 1
        expected = OPS[op](inp)
        payload = json.dumps({"schema_version": 1, "op": op, "input": inp},
                             ensure_ascii=False)
        p = subprocess.run([str(BIN)], input=payload, capture_output=True,
                           text=True, timeout=30)
        try:
            resp = json.loads(p.stdout)
        except Exception:
            resp = {}
        if p.returncode != 0 or resp.get("result") != expected:
            fails += 1
            print("FAIL", op, p.returncode, p.stdout.strip()[:400],
                  "expected", json.dumps(expected, ensure_ascii=False)[:400],
                  "input", payload[:400])
print(f"{total-fails}/{total} passed")
sys.exit(1 if fails else 0)
