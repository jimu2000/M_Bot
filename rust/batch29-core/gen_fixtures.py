#!/usr/bin/env python3
import json, pathlib
from batch29_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, t in enumerate([
    "ssh-rsa AAAAB3NzaC1fake fake@example", "  ssh-rsa AAAA  ",
    "ssh-ed25519 AAAA", "", None, "   ", "ecdsa-sha2-nistp256 AAAA",
    "ssh-rsa", "\tssh-rsa\tAAAA comment", 123,
]):
    add(f"rsa-{i}", "validate_rsa_key", {"text": t})
for i, inp in enumerate([
    {"explicit": "/tmp/k.pub", "env_value": "/env/k", "home": "/home/fake", "exists": True},
    {"explicit": None, "env_value": "/env/k.pub", "home": "/home/fake", "exists": True},
    {"explicit": "", "env_value": "", "home": "/home/fake", "exists": True},
    {"explicit": None, "env_value": None, "home": "/home/fake", "exists": False},
    {"explicit": "/x/y.pub", "env_value": None, "home": "/h", "exists": False},
]):
    add(f"path-{i}", "resolve_key_path", inp)
for i, inp in enumerate([
    {"created": {"id": "ocid1.fake1", "connection-string": "ssh fake1", "extra": 1},
     "detail": {"fingerprint": "aa:bb", "lifecycle-state": "ACTIVE", "id": None}},
    {"created": None, "detail": {"id": "ocid1.fake2"}},
    {"created": {"id": "a", "fingerprint": "old"}, "detail": {"fingerprint": "new"}},
    {"created": {}, "detail": None},
    {"created": {"id": "a"}, "detail": {"connection-string": ""}},
]):
    add(f"create-{i}", "simplify_console_create", inp)
for i, items in enumerate([
    [{"id": "c1", "instance-id": "i1", "connection-string": "ssh a",
      "lifecycle-state": "ACTIVE", "time-created": "2026-01-01", "x": 1},
     {"id": "c2"}],
    [], None, ["junk", {"id": "c3", "lifecycle-state": "CREATING"}],
]):
    add(f"list-{i}", "simplify_console_list", {"items": items})
add("steps", "rescue_step_defs", {})
for s in ["preflight", "create_console", "reboot", "intercept_uefi",
          "enter_efi_shell", "config_network", "download_netboot",
          "boot_single_user", "nope"]:
    for lang in ["zh", "en", "fr", None]:
        add(f"title-{s}-{lang}", "rescue_step_title", {"step": s, "lang": lang})
for i, (k, t) in enumerate([
    ("boot", "Press ESC to enter"), ("boot", "Boot Manager menu"),
    ("boot", "nothing here"), ("boot", "shell> lower"),
    ("efi", "Shell> ls"), ("efi", "EFI Shell"),
    ("ping", "64 bytes from 203.0.113.1"), ("ping", "0% packet loss"),
    ("ping", "100% loss"), ("netboot", "iPXE starting"),
    ("netboot", "loading netboot.xyz"), ("unknown", "Shell>"),
    ("boot", None), ("ping", "Reply from host"),
]):
    add(f"marker-{i}", "marker_match", {"kind": k, "text": t})
add("timeouts", "rescue_timeouts", {})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
