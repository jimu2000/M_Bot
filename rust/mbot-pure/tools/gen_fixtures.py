#!/usr/bin/env python3
"""Regenerate templates + differential fixtures from the public Python
tree (VERSION 3.8). Usage: gen_fixtures.py /path/to/M_Bot-public
Templates are build_dd_script output with password/port placeholders;
fixtures use a fixed dummy UUID password (not a real credential)."""
import os, sys
sys.path.insert(0, sys.argv[1])
os.environ.setdefault("MBOT_PROTECTED_DD_IPS", "none")
from oci.dd_init import build_dd_script, rewrite_preseed_ipv6_auto
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PWD = "11111111-2222-3333-4444-555555555555"
for ipv6 in (False, True):
    for region in (None, "us-sanjose-1"):
        s = build_dd_script(PWD, ssh_port=16789, enable_ipv6=ipv6, region=region)
        assert s.count(PWD) == 1 and s.count("16789") == 1
        s = s.replace(PWD, "__MBOT_DD_PASSWORD__").replace("16789", "__MBOT_DD_SSH_PORT__")
        name = f"dd_{'ipv6' if ipv6 else 'ipv4'}_{'sanjose' if region else 'default'}.sh.tmpl"
        open(os.path.join(root, "templates", name), "w").write(s)
cases = [(False, None, 16789), (True, None, 2222),
         (False, "us-sanjose-1", 16789), (True, "US-SANJOSE-1 ", 2200)]
for i, (ipv6, region, port) in enumerate(cases):
    s = build_dd_script("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                        ssh_port=port, enable_ipv6=ipv6, region=region)
    open(os.path.join(root, "tests/fixtures", f"dd_case{i}.sh"), "w").write(s)
print("fixtures regenerated")
