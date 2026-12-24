#!/usr/bin/env python3
"""Differential: Rust binary vs Python reference, full-JSON equality.
Usage: differential.py [path-to-ssh-trust]"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import decide  # noqa: E402

FP = "aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
FP2 = "99:88:77:66:55:44:33:22:11:00:ff:ee:dd:cc:bb:aa"
KEY = ("ssh-ed25519 "
       "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl")


def pin(**kw):
    inp = {"schema_version": 1, "op": "pin_check", "host": "203.0.113.7",
           "port": 22, "presented_fingerprint": FP,
           "expected_fingerprint": None, "pinned_fingerprint": None,
           "store_present": True, "require_pinned": False}
    inp.update(kw)
    return inp


def entries():
    return [{"host": "203.0.113.7", "port": 22, "fingerprint": "aabb"},
            {"host": "203.0.113.7", "port": 16789, "fingerprint": "ccdd"},
            {"host": "198.51.100.9", "port": 22, "fingerprint": "eeff"}]


CASES = [
    ("first pin", pin()),
    ("first pin dd port", pin(port=16789)),
    ("pinned match colonless upper", pin(pinned_fingerprint=FP.replace(":", "").upper())),
    ("pinned match spaced", pin(pinned_fingerprint=FP.replace(":", " "))),
    ("pinned changed reject", pin(pinned_fingerprint=FP2)),
    ("pinned empty string changed", pin(pinned_fingerprint="")),
    ("expected match", pin(expected_fingerprint=FP.upper())),
    ("expected match overrides pinned diff", pin(expected_fingerprint=FP, pinned_fingerprint=FP2)),
    ("expected mismatch", pin(expected_fingerprint=FP2)),
    ("expected empty mismatch", pin(expected_fingerprint="")),
    ("missing presented", pin(presented_fingerprint="")),
    ("missing presented colons only", pin(presented_fingerprint=":: ::")),
    ("require pinned missing", pin(require_pinned=True)),
    ("require pinned missing beats missing fp",
     pin(require_pinned=True, presented_fingerprint="")),
    ("require pinned with expected ok", pin(require_pinned=True, expected_fingerprint=FP)),
    ("require pinned expected mismatch", pin(require_pinned=True, expected_fingerprint=FP2)),
    ("no store accept no pin", pin(store_present=False)),
    ("no store expected still wins", pin(store_present=False, expected_fingerprint=FP2)),
    ("odd length fingerprint", pin(presented_fingerprint="abc")),
    ("drop exact port keeps dd port",
     {"schema_version": 1, "op": "drop_pin", "host": "203.0.113.7",
      "port": 22, "entries": entries()}),
    ("drop dd port keeps 22",
     {"schema_version": 1, "op": "drop_pin", "host": "203.0.113.7",
      "port": 16789, "entries": entries()}),
    ("drop not found",
     {"schema_version": 1, "op": "drop_pin", "host": "203.0.113.7",
      "port": 2222, "entries": entries()}),
    ("drop empty store",
     {"schema_version": 1, "op": "drop_pin", "host": "203.0.113.7",
      "port": 22, "entries": []}),
    ("drop no entries field",
     {"schema_version": 1, "op": "drop_pin", "host": "203.0.113.7", "port": 22}),
    ("env 1", {"schema_version": 1, "op": "require_pinned_env", "env_value": "1"}),
    ("env TRUE spaced", {"schema_version": 1, "op": "require_pinned_env", "env_value": " TRUE "}),
    ("env yes", {"schema_version": 1, "op": "require_pinned_env", "env_value": "yes"}),
    ("env on", {"schema_version": 1, "op": "require_pinned_env", "env_value": "On"}),
    ("env 0", {"schema_version": 1, "op": "require_pinned_env", "env_value": "0"}),
    ("env empty", {"schema_version": 1, "op": "require_pinned_env", "env_value": ""}),
    ("env null", {"schema_version": 1, "op": "require_pinned_env", "env_value": None}),
    ("env garbage", {"schema_version": 1, "op": "require_pinned_env", "env_value": "enable"}),
    ("key valid", {"schema_version": 1, "op": "validate_public_key", "public_key": KEY}),
    ("key valid comment", {"schema_version": 1, "op": "validate_public_key",
                           "public_key": KEY + " user@host note"}),
    ("key valid tab sep", {"schema_version": 1, "op": "validate_public_key",
                           "public_key": KEY.replace(" ", "\t", 1)}),
    ("key valid padded outer", {"schema_version": 1, "op": "validate_public_key",
                                "public_key": "  " + KEY + "  "}),
    ("key rsa", {"schema_version": 1, "op": "validate_public_key",
                 "public_key": "ssh-rsa " + KEY.split()[1]}),
    ("key sk ed25519", {"schema_version": 1, "op": "validate_public_key",
                        "public_key": "sk-ssh-ed25519@openssh.com " + KEY.split()[1]}),
    ("key ecdsa384", {"schema_version": 1, "op": "validate_public_key",
                      "public_key": "ecdsa-sha2-nistp384 " + KEY.split()[1]}),
    ("key empty", {"schema_version": 1, "op": "validate_public_key", "public_key": ""}),
    ("key bad type", {"schema_version": 1, "op": "validate_public_key",
                      "public_key": "ssh-dss " + KEY.split()[1]}),
    ("key short blob", {"schema_version": 1, "op": "validate_public_key",
                        "public_key": "ssh-ed25519 AAAABBBB"}),
    ("key injection quote", {"schema_version": 1, "op": "validate_public_key",
                             "public_key": KEY + "'; rm -rf / #"}),
    ("key newline injection", {"schema_version": 1, "op": "validate_public_key",
                               "public_key": KEY + "\nssh-rsa " + KEY.split()[1]}),
    ("key bad b64 chars", {"schema_version": 1, "op": "validate_public_key",
                           "public_key": "ssh-ed25519 AAAABBBBCCCCDDD!"}),
    ("key excess padding", {"schema_version": 1, "op": "validate_public_key",
                            "public_key": "ssh-ed25519 AAAABBBBCCCCDDDD==="}),
    ("key blob only padding tail", {"schema_version": 1, "op": "validate_public_key",
                                    "public_key": "ssh-ed25519 AAAAAAAAAAAAAA=="}),
    ("format fp", {"schema_version": 1, "op": "format_fingerprint", "fingerprint": FP.upper()}),
    ("format odd", {"schema_version": 1, "op": "format_fingerprint", "fingerprint": "abcde"}),
    ("format empty", {"schema_version": 1, "op": "format_fingerprint", "fingerprint": ""}),
]

ERROR_CASES = [
    ("not json", "{oops"),
    ("empty stdin", ""),
    ("bad schema", json.dumps({"schema_version": 2, "op": "pin_check"})),
    ("bad op", json.dumps(pin(op="explode"))),
    ("port 0", json.dumps(pin(port=0))),
    ("port 65536", json.dumps(pin(port=65536))),
    ("port float", json.dumps(pin(port=22.5))),
    ("entries not array", json.dumps(
        {"schema_version": 1, "op": "drop_pin", "entries": {}})),
]


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/ssh-trust"
    passed = failed = 0
    for name, inp in CASES:
        proc = subprocess.run([binary], input=json.dumps(inp),
                              capture_output=True, text=True)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = None
        want = decide(inp)
        if proc.returncode == 0 and got == want:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {name}: rc={proc.returncode}\n  got={got}\n  want={want}")
    for name, text in ERROR_CASES:
        proc = subprocess.run([binary], input=text,
                              capture_output=True, text=True)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = None
        if proc.returncode == 2 and got and got.get("ok") is False:
            passed += 1
        else:
            failed += 1
            print(f"FAIL error-case {name}: rc={proc.returncode} out={proc.stdout}")
    print(f"differential: {passed} passed, {failed} failed "
          f"({len(CASES)} cases + {len(ERROR_CASES)} error cases)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
