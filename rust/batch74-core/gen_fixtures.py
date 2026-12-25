#!/usr/bin/env python3
import json, pathlib
from batch74_pure_spec import OPS
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp):
    cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                  "expected": OPS[op](inp)})

K1 = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeKeyMaterial0000000000000001 fake@host"
K2 = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQFakeKeyMaterial00000000000002 fake@host"
K3 = "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYFake000000000003 fake@host"

for inp in [{"configured": "/home/u/keys.pub", "home": "/home/u"},
            {"configured": "  /home/u/keys.pub  ", "home": "/home/u"},
            {"configured": "/path/to/keys.pub", "home": "/home/u"},
            {"configured": "relative/keys.pub", "home": "/home/u"},
            {"configured": "", "home": "/home/u/"},
            {"configured": None, "home": "/"},
            {"home": "/root"}, {}]:
    add("ssh_keys_target", inp)
for inp in [{"text": K1 + "\n"},
            {"text": "# comment\n\n" + K1 + "\n" + K2 + "\n" + K1 + "\n"},
            {"text": K3},
            {"text": "-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n"},
            {"text": "not-a-key AAAA\n"},
            {"text": "ssh-ed25519\n"},
            {"text": ""}, {"text": "# only\n\n"},
            {"text": K1, "decode_error": True},
            {"text": K1 + "\n" + K2, "validated": [True, False]},
            {"text": K1 + "\n" + K2, "validated": [True, {"ok": False}]},
            {"text": K1, "validated": {K1: False}},
            {"text": K1 + "\n" + K2, "deduped": [K2]},
            {"text": "x" * 60 + " AAAA"},
            {"text": "sk-ssh-ed25519@openssh.com AAAAFake fake"},
            {"text": "ssh-dss AAAAFake fake"}]:
    add("parse_ssh_keys", inp)
for inp in [{"shape": "VM.Standard.A1.Flex", "arch": "aarch64"},
            {"shape": "VM.Standard.A1.Flex", "arch": "x86_64"},
            {"shape": "VM.Standard.E2.1.Micro", "arch": "aarch64"},
            {"shape": "VM.Standard.E2.1.Micro", "arch": "x86_64"},
            {"shape": "VM.Standard.A1.Flex", "arch": None},
            {"shape": "VM.Standard3.Flex", "arch": "x86_64"},
            {"shape": None, "arch": "aarch64"}, {}]:
    add("check_image_shape", inp)
IMG = "ocid1.image.oc1..aaaaaaaa"
for inp in [{"image": IMG},
            {"image": "ocid1.image.oc1..xxxxxxxx"},
            {"image": "ubuntu-24.04-aarch64", "region": "ap-singapore-1",
             "table": {"aarch64": IMG}, "table_region": "ap-singapore-1"},
            {"image": "ubuntu-24.04-aarch64", "region": "AP-SINGAPORE-1",
             "table": {"aarch64": IMG}, "table_region": "ap-singapore-1"},
            {"image": "ubuntu-24.04-x86", "region": "us-sanjose-1",
             "table": {"x86_64": IMG}, "table_region": "ap-singapore-1",
             "usable_cli": True, "resolved": "ocid1.image.oc1..bbbbbbbb"},
            {"image": "ubuntu-24.04-x86", "region": "us-sanjose-1",
             "table": {"x86_64": IMG}, "table_region": "ap-singapore-1"},
            {"image": "ubuntu-24.04-aarch64",
             "table": {"aarch64": "ocid1.image.oc1..xxxxxxxx"},
             "usable_cli": True, "resolved": IMG},
            {"image": "ubuntu-24.04-aarch64",
             "table": {"aarch64": "ocid1.image.oc1..xxxxxxxx"},
             "usable_cli": True, "error_text": "CLI 失败："},
            {"image": "ubuntu-24.04-aarch64",
             "table": {"aarch64": "ocid1.image.oc1..xxxxxxxx"}},
            {"image": "ubuntu-24.04-x86", "table": {}},
            {"image": ""}, {}]:
    add("resolve_image_id", inp)
for inp in [{"bark_chat": "123", "allowed": ["456"]},
            {"bark_chat": "", "allowed": ["456", "789"]},
            {"bark_chat": None, "allowed": []},
            {"bark_chat": "", "allowed": None}, {}]:
    add("notify_chat_id", inp)
for ad in ["amiO:US-SANJOSE-1-AD-1", "xxxx:AP-SINGAPORE-1-AD-1",
           "US-SANJOSE-1-AD-1", "-AD-1", "plain", "", None,
           "amiO:EU-FRANKFURT-1-AD-2"]:
    add("ad_region", {"ad": ad})
for inp in [{"ad": "amiO:US-SANJOSE-1-AD-1"},
            {"ad": "  US-SANJOSE-1-AD-1  ",
             "deploy": {"ad": "amiO:US-SANJOSE-1-AD-1"}},
            {"ad": "us-sanjose-1-ad-1",
             "deploy": {"ad": "amiO:US-SANJOSE-1-AD-1"}},
            {"ad": "US-SANJOSE-1-AD-1", "deploy": {"ad": "zzzz:EU-FRANKFURT-1-AD-1"}},
            {"ad": "US-SANJOSE-1-AD-1", "deploy": {}},
            {"ad": "US-SANJOSE-1-AD-1", "error": True,
             "deploy": {"ad": "amiO:US-SANJOSE-1-AD-1"}},
            {"ad": ""}, {"ad": "plain"}, {}]:
    add("normalize_ad", inp)
for inp in [{"profile": "DEFAULT", "region": "ap-singapore-1",
             "eff_region": "ap-singapore-1",
             "deploy": {"ad": "xxxx:AP-SINGAPORE-1-AD-1",
                        "subnet": "ocid1.subnet.oc1..aaaaaaaa"}},
            {"default": "ACCOUNT2", "eff_region": "us-sanjose-1",
             "deploy": {"ad": "amiO:US-SANJOSE-1-AD-1",
                        "subnet": "ocid1.subnet.oc1..xxxxxxxx"}},
            {"profile": "DEFAULT", "eff_region": "ap-singapore-1",
             "deploy": {"ad": "amiO:US-SANJOSE-1-AD-1",
                        "subnet": "ocid1.subnet.oc1..aaaaaaaa"}},
            {"profile": "DEFAULT", "error_stage": "effective_value",
             "error_text": "未知区域"},
            {"profile": "DEFAULT", "error_text": "未知区域"},
            {"profile": "DEFAULT", "eff_region": "ap-singapore-1",
             "deploy": {}}, {}]:
    add("create_defaults_route", inp)
for inp in [{"profile": "DEFAULT", "region": "ap-singapore-1",
             "ips": [{"id": "ocid1.publicip.oc1..aaaaaaaa"}]},
            {"ips": []},
            {"error_stage": "resolve_value", "error_text": "未知账号"},
            {"error_stage": "oci", "error_text": "boom"}, {}]:
    add("reserved_ips_route", inp)

BODY = {"profile": "DEFAULT", "region": "ap-singapore-1",
        "availability_domain": "xxxx:AP-SINGAPORE-1-AD-1",
        "shape": "VM.Standard.A1.Flex", "ocpus": 1, "memory_gb": 6,
        "image_id": IMG, "subnet_id": "ocid1.subnet.oc1..aaaaaaaa",
        "display_name": "ARM_2026-01-01", "ssh_public_key": K1}
NOTIFY = {"token_present": True, "bark_chat": "", "allowed": ["123"],
          "profile_label": "新加坡", "region_label": "Singapore",
          "code": "sg", "home": "/home/u", "lang": "zh"}
def create(body=None, **kw):
    inp = {"body": {**BODY, **(body or {})}, "default": "DEFAULT",
           "dd_enabled": True, "region": "ap-singapore-1",
           "normalized_ad": "xxxx:AP-SINGAPORE-1-AD-1",
           "can_ok": True, "image_id": IMG, "image_arch": "aarch64",
           "target": "/home/u/admin_ssh_keys.pub", "notify": NOTIFY,
           "task_id": "t1"}
    inp.update(kw)
    return inp
for inp in [create(),
            create({"password_present": True},
                   built_user_data="#cloud-config\nfake"),
            create({}, generated_password_present=True,
                   built_user_data="#cloud-config\nfake"),
            create({"root_login": False, "password_present": True,
                    "user_data": "  #!/bin/sh\necho hi  "}),
            create({"dd": True}, built_user_data="#cloud-config\ndd"),
            create({"dd": True}, dd_enabled=False),
            create({"min_delay_seconds": 10, "max_delay_seconds": 5}),
            create({"min_delay_seconds": 5, "max_delay_seconds": 5}),
            create({"public_ip_mode": "bogus"}),
            create({"public_ip_mode": "reserved_existing"}),
            create({"public_ip_mode": "reserved_existing",
                    "reserved_ip_id": " ocid1.publicip.oc1..aaaaaaaa ",
                    "assign_public_ip": True}),
            create({"public_ip_mode": "reserved_new"}),
            create({}, cap_error="A1 额度已满"),
            create({"shape": "VM.Standard.E2.1.Micro"}, cap_error="A1 额度已满",
                   image_arch="x86_64"),
            create({}, priv_error={"detail": "无权限", "status": 403}),
            create({}, priv_error="无权限"),
            create({}, error_stage="resolve_value", error_text="未知账号"),
            create({}, normalized_ad="amiO:US-SANJOSE-1-AD-1"),
            create({}, can_ok=False, can_reason="A1 核数不足"),
            create({}, image_error="镜像不存在"),
            create({}, image_arch="x86_64"),
            create({"image_id": "ubuntu-24.04-x86-xxxxxxxx"},
                   image_id="ubuntu-24.04-x86-xxxxxxxx", image_arch="aarch64"),
            create({}, validated_key="bad key"),
            create({}, validated_key=False),
            create({"ssh_public_key": ""}),
            create({}, error_stage="start_oci", error_text="boom"),
            create({}, error_stage="value", error_text="参数错"),
            create({"enable_ipv6": True, "boot_volume_size_gb": 47,
                    "ssh_port": 16789, "install_guard": False,
                    "disable_password_login": False,
                    "init_script": "echo hi"}),
            {"body": {}, "default": "DEFAULT"},
            {}]:
    add("create_instance_route", inp)
TASK = {"id": "t1", "status": "running"}
for inp in [{"tasks": [TASK]}, {"tasks": []}, {}]:
    add("list_create_tasks_route", inp)
for inp in [{"id": "t1", "task": TASK}, {"id": "zz", "task": None}]:
    add("get_create_task_route", inp)
for inp in [{"id": "t1", "task": TASK, "cancelled": True},
            {"id": "t1", "task": TASK, "cancelled": False},
            {"id": "zz", "task": None, "cancelled": True}]:
    add("cancel_create_task_route", inp)
for inp in [{"id": "t1", "task": TASK, "deleted": True},
            {"id": "t1", "task": TASK, "deleted": False},
            {"id": "zz", "task": None, "deleted": True}]:
    add("delete_create_task_route", inp)
for inp in [{"which": "/usr/bin/ssh-keygen", "returncode": 0,
             "public": "  " + K1 + "  ", "private_present": True},
            {"which": None},
            {"which": "/usr/bin/ssh-keygen", "error_stage": "timeout"},
            {"which": "/usr/bin/ssh-keygen", "returncode": 1},
            {"which": "/usr/bin/ssh-keygen", "returncode": 0,
             "public": "bogus", "private_present": True},
            {"which": "/usr/bin/ssh-keygen", "returncode": 0,
             "public": K1, "validated": False, "private_present": True},
            {"which": "/usr/bin/ssh-keygen", "returncode": 0,
             "public": K1, "private_present": False}]:
    add("generate_keypair_route", inp)
for inp in [{"raw_len": 100, "keys": [K1], "target": "/home/u/keys.pub",
             "existing": ""},
            {"raw_len": 100, "keys": [K1, K2], "target": "/home/u/keys.pub",
             "existing": "# c\n" + K1 + "\nbad line\n"},
            {"raw_len": 16385, "keys": [K1]},
            {"raw_len": 16384, "keys": [K1], "existing": [K1]},
            {"raw_len": 10, "error": "文件里没有合法的 SSH 公钥"},
            {"raw_len": 10, "keys": [K2], "existing": [K1],
             "merged": [K1, K2], "target": "/home/u/keys.pub"},
            {"raw_len": 10, "keys": [K1], "existing": [],
             "error_stage": "os", "error_text": "permission denied"}]:
    add("upload_keys_route", inp)
add("create_body_defaults", {})
add("create_constants", {})
for n in range(12):
    add("ad_region", {"ad": f"amiO:REGION-{n}-AD-1"})
    add("parse_ssh_keys", {"text": f"ssh-ed25519 AAAAFake{n:04d} fake{n}"})
    add("check_image_shape",
        {"shape": "VM.Standard.A1.Flex" if n % 2 else "VM.Standard.E2.1.Micro",
         "arch": "aarch64" if n % 3 else "x86_64"})
    add("create_instance_route",
        create({"ocpus": 1 + n % 4, "memory_gb": 6 * (1 + n % 4),
                "display_name": f"ARM_2026-01-{n + 1:02d}"}))

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
