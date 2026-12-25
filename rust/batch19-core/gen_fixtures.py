#!/usr/bin/env python3
import json, pathlib
from batch19_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, raw in enumerate([None, "", "  ", "none", "None", " NONE ",
        "203.0.113.10", "203.0.113.10, 203.0.113.11",
        "203.0.113.11,203.0.113.10,203.0.113.11",
        "none,203.0.113.10", ",,203.0.113.10,,", 123]):
    add(f"parse-{i}", "parse_protected_dd_env", {"raw": raw})
for i, (ip, prot) in enumerate([
        ("203.0.113.10", ["203.0.113.10"]), (" 203.0.113.10 ", ["203.0.113.10"]),
        ("203.0.113.99", ["203.0.113.10"]), (None, ["203.0.113.10"]),
        ("", [""]), ("203.0.113.10", None), ("203.0.113.10", [])]):
    add(f"isprot-{i}", "is_protected_dd_ip", {"ip": ip, "protected": prot})
for i, port in enumerate([22, "16789", " 22 ", 1, 65535, 0, 65536, -1,
        "abc", "", None, True, False, 22.9, "22.9", "+22", "022", [22]]):
    add(f"vport-{i}", "validate_ssh_port", {"port": port})
for i, port in enumerate([None, "", "  ", 22, "abc", 0, True]):
    add(f"nport-{i}", "normalize_ssh_port", {"port": port})
for i, rec in enumerate([None, "", "  ", 2222, "2222", 16789, 22,
        "abc", 0, True, 65536]):
    add(f"try-{i}", "ssh_ports_to_try", {"recorded": rec})
for i, fp in enumerate([None, "", "AA:BB:cc", "aa bb cc", "AABB",
        [0, 255, 16], [], [256], "SHA256:AbC", 123]):
    add(f"fp-{i}", "normalize_fingerprint", {"fingerprint": fp})
for i, (h, p) in enumerate([("203.0.113.10", 22), ("203.0.113.10", None),
        ("host.example.com", 16789), (None, None)]):
    add(f"label-{i}", "host_key_label", {"host": h, "port": p})

FP = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
FP2 = "11:22:33:44:55:66:77:88:99:aa:bb:cc:dd:ee:ff:00"
pin_cases = [
    {"store": None, "host": "203.0.113.10", "port": 22, "fingerprint": FP, "expected": None},
    {"store": {}, "host": "203.0.113.10", "port": 22, "fingerprint": FP, "expected": None},
    {"store": {"203.0.113.10:22": FP}, "host": "203.0.113.10", "port": 22, "fingerprint": FP.upper(), "expected": None},
    {"store": {"203.0.113.10:22": FP}, "host": "203.0.113.10", "port": 22, "fingerprint": FP2, "expected": None},
    {"store": {}, "host": "203.0.113.10", "port": 22, "fingerprint": "", "expected": None},
    {"store": {}, "host": "203.0.113.10", "port": None, "fingerprint": None, "expected": None},
    {"store": None, "host": "203.0.113.10", "port": 22, "fingerprint": FP, "expected": FP},
    {"store": {}, "host": "203.0.113.10", "port": 22, "fingerprint": FP, "expected": FP2},
    {"store": {"other:22": "aabb"}, "host": "203.0.113.10", "port": 22, "fingerprint": FP, "expected": None},
    {"store": {"203.0.113.10": FP}, "host": "203.0.113.10", "port": None, "fingerprint": FP2, "expected": None},
]
for i, inp in enumerate(pin_cases):
    add(f"pin-{i}", "pin_host_key", inp)
for i, inp in enumerate([
        {"store": {"203.0.113.10:22": "aabb"}, "ip": "203.0.113.10", "port": 22},
        {"store": {"203.0.113.10:22": "aabb"}, "ip": "203.0.113.99", "port": 22},
        {"store": None, "ip": "203.0.113.10", "port": 22},
        {"store": {}, "ip": "203.0.113.10", "port": 22},
        {"store": {"203.0.113.10:None": "aabb"}, "ip": "203.0.113.10", "port": None}]):
    add(f"drop-{i}", "drop_host_key", inp)
for i, pw in enumerate([None, "", "FakePass-1234", "550e8400-e29b-41d4-a716-446655440000",
        "Fake Pass123", "Fake'Pass", 'Fake"Pass', "Fake:Pass", "Fake;Pass",
        "Fake|Pass", "Fake$Pass", "Fake`Pass", "Fake\\Pass", "Fake<Pass>",
        "Fake(Pass)", "Fake{Pass}", "Fake[Pass]", "Fake!Pass", "Fake#Pass",
        "Fake*Pass", "Fake?Pass", "Fake~Pass", "Fake\tPass", "Fake\nPass",
        "Fake\x01Pass", "Fake\x7fPass", "a b:c", 12345678]):
    add(f"ddpw-{i}", "validate_dd_password", {"password": pw})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
