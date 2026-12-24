#!/usr/bin/env python3
"""Differential test: Rust config-core binary vs spec reference.py.

Same config_text in, parsed config dict must be identical.
Usage: differential.py [path-to-config-core-binary]
Exit 0 iff all cases pass. All values are placeholders, no credentials.
"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import parse as ref_parse  # noqa: E402

PROFILE = ("[DEFAULT]\nuser=ocid1.user.oc1..aaaa\n"
           "fingerprint=aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99\n"
           "tenancy=ocid1.tenancy.oc1..bbbb\nregion=ap-singapore-1\n"
           "key_file=/root/.oci/oci_api_key.pem\n")

CASES = [
    ("empty", ""),
    ("comments-only", "# hi\n\n#username=x\n"),
    ("example-oci", f"oci=begin\n{PROFILE}oci=end\n"),
    ("two-profiles", f"oci=begin\n{PROFILE}[ACCOUNT2]\nuser=u2\nregion=us-sanjose-1\noci=end\n"),
    ("oci-key-case-lowered", "oci=begin\n[DEFAULT]\nUSER=u\nRegion=r\noci=end\n"),
    ("oci-colon-delim", "oci=begin\n[DEFAULT]\nuser:u1\nregion:ap-tokyo-1\noci=end\n"),
    ("oci-semicolon-comment", "oci=begin\n[DEFAULT]\n; note\nuser=u\noci=end\n"),
    ("oci-dup-key-fallback", "oci=begin\n[DEFAULT]\nuser=a\nuser=b\noci=end\n"),
    ("oci-dup-section-fallback", "oci=begin\n[A]\nuser=a\n[A]\nuser=b\noci=end\n"),
    ("oci-flat-before-section-fallback", "oci=begin\nuser=a\n[A]\nuser=b\noci=end\n"),
    ("oci-no-delim-fallback", "oci=begin\n[A]\ngarbage line\nuser=b\noci=end\n"),
    ("oci-empty-value", "oci=begin\n[A]\nuser=\nregion=r\noci=end\n"),
    ("oci-value-with-eq", "oci=begin\n[A]\nkey_file=/p/a=b.pem\noci=end\n"),
    ("oci-extra-allowed", "oci=begin\n[A]\nuser=u\npass_phrase=p\nsecurity_token_file=/t\noci=end\n"),
    ("block-case-insensitive", "OCI=BEGIN\n[A]\nuser=u\nOCI=END\n"),
    ("block-spaces", "  oci=begin  \n[A]\nuser=u\n  oci=end\n"),
    ("end-closes-any", "oci=begin\n[A]\nuser=u\nbark=end\ncf_email=a@b.c\n"),
    ("begin-switches", "oci=begin\n[A]\nuser=u\nbark=begin\nurl=https://x\nbark=end\n"),
    ("unclosed-block", "oci=begin\n[A]\nuser=u\n"),
    ("cf-basic", "cf_email=user@example.com\ncf_account_key=abc123\n"),
    ("cf-empty-skipped", "cf_email=\ncf_account_key=\n"),
    ("cf-last-wins", "cf_email=a@b.c\ncf_email=d@e.f\n"),
    ("cf-case-sensitive", "CF_EMAIL=a@b.c\nCf_Email=d@e.f\n"),
    ("top-ignored", "username=x\npassword=y\nlocal_address=z\nmodel=local\n"),
    ("bark-basic", "bark=begin\nurl=https://api.day.app/k\nkey=kk\nenabled=true\nchat_id=123456\nbark=end\n"),
    ("bark-bool-variants", "bark=begin\nenabled=YES\nbark=end\n"),
    ("bark-bool-off", "bark=begin\nenabled=off\nbark=end\n"),
    ("bark-bool-garbage", "bark=begin\nenabled=maybe\nbark=end\n"),
    ("bark-chat-negative", "bark=begin\nchat_id=-100123\nbark=end\n"),
    ("bark-chat-inline-comment", "bark=begin\nchat_id=0000000000  # fill id\nbark=end\n"),
    ("bark-chat-underscore", "bark=begin\nchat_id=1_000_000\nbark=end\n"),
    ("bark-empty-skipped", "bark=begin\nurl=\nkey=\nenabled=\nchat_id=\nbark=end\n"),
    ("bark-extra-key", "bark=begin\nurl=https://x\ngroup=g1\nbark=end\n"),
    ("reserved-azure-flat+profile", "azure=begin\nflat=1\n[P]\na=b\nc=\nazure=end\n"),
    ("reserved-ssh-flat", "ssh=begin\nssh_192.0.2.10=root:pw\nssh_192.0.2.11=opc:/k\nssh=end\n"),
    ("reserved-solusvm", "solusvm=begin\n[racknerd-1]\napi=https://example.invalid/x\nkey=k\nhash=h\nsolusvm=end\n"),
    ("reserved-empty-section-name", "azure=begin\n[]\na=b\nazure=end\n"),
    ("reserved-dup-last-wins", "azure=begin\na=1\na=2\nazure=end\n"),
    ("reserved-no-eq-ignored", "azure=begin\ngarbage\na=b\nazure=end\n"),
    ("crlf", "oci=begin\r\n[A]\r\nuser=u\r\noci=end\r\ncf_email=a@b.c\r\n"),
    ("full-example-shape",
     f"oci=begin\n{PROFILE}oci=end\ncf_email=user@example.com\n"
     "cf_account_key=xxxx\nbark=begin\nurl=https://api.day.app/x\nkey=x\n"
     "enabled=true\nchat_id=42\nbark=end\nazure=begin\nazure=end\n"
     "ssh=begin\nssh=end\nsolusvm=begin\nsolusvm=end\n"),
    ("value-spaces-trimmed", "cf_email=  a@b.c  \nbark=begin\nkey=  kk  \nbark=end\n"),
]

ERROR_INPUTS = [
    ("bad-json", "{nope"),
    ("wrong-schema", json.dumps({"schema_version": 2, "config_text": ""})),
    ("missing-text", json.dumps({"schema_version": 1})),
    ("text-not-string", json.dumps({"schema_version": 1, "config_text": 3})),
]


def run_bin(binary, payload):
    p = subprocess.run([binary], input=payload, capture_output=True,
                       text=True, timeout=10)
    return p.returncode, json.loads(p.stdout)


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/config-core"
    passed = failed = 0
    for name, text in CASES:
        rc, out = run_bin(binary, json.dumps(
            {"schema_version": 1, "config_text": text}))
        expected = ref_parse(text)
        if rc == 0 and out.get("ok") and out.get("config") == expected:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {name}: rc={rc}\n  rust={out.get('config')}\n  ref ={expected}")
    for name, payload in ERROR_INPUTS:
        rc, out = run_bin(binary, payload)
        if rc == 2 and out.get("ok") is False and out.get("error"):
            passed += 1
        else:
            failed += 1
            print(f"FAIL {name}: rc={rc} out={out}")
    print(f"differential: {passed} passed, {failed} failed, "
          f"{len(CASES)} parse cases + {len(ERROR_INPUTS)} error cases")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
