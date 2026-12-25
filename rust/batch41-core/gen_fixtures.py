#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (expected values)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch41_pure_spec import dispatch, AMD64_SPEC, ARM64_SPEC

HERE = pathlib.Path(__file__).parent
CASES = []


def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})


HOST = "203.0.113.7"
# sftp_address
add("addr-default", "sftp_address",
    {"host": HOST, "port": 16789, "remote_dir": None})
add("addr-empty-dir", "sftp_address",
    {"host": HOST, "port": 22, "remote_dir": ""})
add("addr-custom-dir", "sftp_address",
    {"host": HOST, "port": 22, "remote_dir": "/srv/rescue"})
add("addr-missing", "sftp_address", {})
# arch_file_spec / shape_arch
for i, v in enumerate(["arm64", "aarch64", "ARM", " amd64 ", "x86_64",
                       "x86-64", "x64", "x86", "amd",
                       "VM.Standard.A1.Flex", "VM.Standard.E2.1.Micro",
                       "VM.Standard.E3.Flex", "VM.Standard.E4.Flex",
                       "VM.Standard.E5.Flex", "VM.Standard.Optimized3.Flex",
                       "A1 E5", "XE5", "E5X", "VM.Standard2.1", "", None, 0,
                       "unknown"]):
    add(f"arch-{i}", "arch_file_spec", {"value": v})
add("shape-arch-arm", "shape_arch", {"value": "VM.Standard.A1.Flex"})
add("shape-arch-amd", "shape_arch", {"value": "VM.Standard.E5.Flex"})
add("shape-arch-none", "shape_arch", {"value": "junk"})
# verify_file_decision
add("verify-ok", "verify_file_decision",
    {"spec": AMD64_SPEC, "actual_size": AMD64_SPEC["size"],
     "actual_sha": AMD64_SPEC["sha256"]})
add("verify-size-bad", "verify_file_decision",
    {"spec": AMD64_SPEC, "actual_size": 1,
     "actual_sha": AMD64_SPEC["sha256"]})
add("verify-sha-bad", "verify_file_decision",
    {"spec": ARM64_SPEC, "actual_size": ARM64_SPEC["size"],
     "actual_sha": "deadbeef"})
add("verify-float-size", "verify_file_decision",
    {"spec": AMD64_SPEC, "actual_size": float(AMD64_SPEC["size"]),
     "actual_sha": AMD64_SPEC["sha256"]})
add("verify-no-spec", "verify_file_decision",
    {"spec": None, "actual_size": 1, "actual_sha": "x"})
# is_tcp_failure
add("tcp-refused", "is_tcp_failure",
    {"chain": [{"kind": "ConnectionRefusedError"}]})
add("tcp-timeout", "is_tcp_failure", {"chain": [{"kind": "TimeoutError"}]})
add("tcp-errno", "is_tcp_failure",
    {"chain": [{"kind": "OSError", "errno": 111}]})
add("tcp-errno-other", "is_tcp_failure",
    {"chain": [{"kind": "OSError", "errno": 13}]})
add("tcp-group-all", "is_tcp_failure",
    {"chain": [{"kind": "ExceptionGroup",
                "errors": {"a": [{"kind": "TimeoutError"}],
                           "b": [{"kind": "OSError", "errno": 104}]}}]})
add("tcp-group-mixed", "is_tcp_failure",
    {"chain": [{"kind": "ExceptionGroup",
                "errors": {"a": [{"kind": "TimeoutError"}],
                           "b": [{"kind": "ValueError"}]}}]})
add("tcp-chain-second", "is_tcp_failure",
    {"chain": [{"kind": "ValueError"}, {"kind": "ConnectionResetError"}]})
add("tcp-empty", "is_tcp_failure", {"chain": []})
add("tcp-nested-node", "is_tcp_failure",
    {"chain": [{"kind": "ExceptionGroup",
                "errors": {"a": {"kind": "ConnectionAbortedError"}}}]})
# connect_decision
add("connect-first", "connect_decision",
    {"host": HOST, "ports": [16789, 22],
     "results": [{"success": True}]})
add("connect-second", "connect_decision",
    {"host": HOST, "ports": [16789, 22],
     "results": [{"success": False, "tcp": True, "error": "refused"},
                 {"success": True}]})
add("connect-non-tcp", "connect_decision",
    {"host": HOST, "ports": [16789, 22],
     "results": [{"success": False, "tcp": False, "error": "auth failed"}]})
add("connect-all-tcp", "connect_decision",
    {"host": HOST, "ports": [16789, 22],
     "results": [{"success": False, "tcp": True, "error": "refused"},
                 {"success": False, "tcp": True, "error": "timeout"}]})
add("connect-empty", "connect_decision",
    {"host": HOST, "ports": [], "results": []})
# parse_ufw
add("ufw-active-allow", "parse_ufw",
    {"out": "Status: active\n16789/tcp ALLOW Anywhere", "port": 16789})
add("ufw-active-deny", "parse_ufw",
    {"out": "Status: active\n16789/tcp DENY Anywhere", "port": 16789})
add("ufw-inactive", "parse_ufw",
    {"out": "Status: inactive", "port": 16789})
add("ufw-none", "parse_ufw", {"out": None, "port": 16789})
add("ufw-other-port", "parse_ufw",
    {"out": "Status: active\n22/tcp ALLOW Anywhere", "port": 16789})
# system_firewall_decision
add("fw-ufw-allow", "system_firewall_decision",
    {"port": 16789, "results": {
        "ufw": {"rc": 0, "out": "Status: active\n16789/tcp ALLOW Anywhere"}}})
add("fw-ufw-deny", "system_firewall_decision",
    {"port": 16789, "results": {
        "ufw": {"rc": 0, "out": "Status: active"}}})
add("fw-ufw-inactive-fallthrough", "system_firewall_decision",
    {"port": 16789, "results": {
        "ufw": {"rc": 0, "out": "Status: inactive"},
        "firewalld_state": {"rc": 0, "out": "running\n"},
        "firewalld_query": {"rc": 0, "out": "yes"}}})
add("fw-firewalld-deny", "system_firewall_decision",
    {"port": 16789, "results": {
        "firewalld_state": {"rc": 0, "out": "running"},
        "firewalld_query": {"rc": 1, "out": "no"}}})
add("fw-nft-allow", "system_firewall_decision",
    {"port": 16789, "results": {
        "nft": {"rc": 0, "out": "tcp dport 16789 accept"}}})
add("fw-nft-deny", "system_firewall_decision",
    {"port": 16789, "results": {
        "nft": {"rc": 0, "out": "tcp dport 22 accept"}}})
add("fw-iptables-allow", "system_firewall_decision",
    {"port": 16789, "results": {
        "iptables": {"rc": 0,
                     "out": "-A INPUT -p tcp --dport 16789 -j ACCEPT"}}})
add("fw-iptables-deny", "system_firewall_decision",
    {"port": 16789, "results": {
        "iptables": {"rc": 0,
                     "out": "-A INPUT -p tcp --dport 16789 -j DROP"}}})
add("fw-none", "system_firewall_decision", {"port": 16789, "results": {}})
add("fw-empty-outs", "system_firewall_decision",
    {"port": 16789, "results": {
        "nft": {"rc": 0, "out": "  "},
        "iptables": {"rc": 0, "out": ""}}})
# fix_command
for mgr in ["ufw", "firewalld", "iptables", "nft", None]:
    add(f"fix-{mgr}", "fix_command", {"manager": mgr, "port": 16789})
# missing_ingress_rule
add("missing-rule", "missing_ingress_rule", {"port": 16789})
# port_range_covers / rule_allows_port
RULE = {"protocol": "6", "source": "0.0.0.0/0",
        "tcp-options": {"destination-port-range":
                        {"min": 16789, "max": 16789}}}
add("covers-exact", "port_range_covers", {"rule": RULE, "port": 16789})
add("covers-out", "port_range_covers", {"rule": RULE, "port": 22})
add("covers-no-range", "port_range_covers", {"rule": {}, "port": 22})
add("covers-min-only", "port_range_covers",
    {"rule": {"tcp-options": {"destination-port-range": {"min": 100}}},
     "port": 16789})
add("covers-str-bounds", "port_range_covers",
    {"rule": {"tcp-options": {"destination-port-range":
                              {"min": "16780", "max": "16799"}}},
     "port": 16789})
add("covers-bad-bound", "port_range_covers",
    {"rule": {"tcp-options": {"destination-port-range":
                              {"min": "x", "max": 16799}}},
     "port": 16789})
add("allows-exact", "rule_allows_port", {"rule": RULE, "port": 16789})
add("allows-all-proto", "rule_allows_port",
    {"rule": {"protocol": "all", "source": "0.0.0.0"}, "port": 22})
add("allows-num-proto", "rule_allows_port",
    {"rule": {"protocol": 6, "source": "0.0.0.0/0"}, "port": 22})
add("allows-none-proto", "rule_allows_port",
    {"rule": {"protocol": None, "source": "0.0.0.0/0"}, "port": 22})
add("allows-bad-source", "rule_allows_port",
    {"rule": {"protocol": "6", "source": "198.51.100.0/24"}, "port": 22})
add("allows-udp", "rule_allows_port",
    {"rule": {"protocol": "17", "source": "0.0.0.0/0"}, "port": 22})
# is_permission_error
add("perm-auth-kind", "is_permission_error",
    {"kind": "AuthError", "raw": "", "text": ""})
add("perm-raw", "is_permission_error",
    {"kind": "OCIError", "raw": "NotAuthorizedOrNotFound", "text": ""})
add("perm-text-fallback", "is_permission_error",
    {"kind": "OCIError", "raw": "", "text": "NotAuthenticated"})
add("perm-no", "is_permission_error",
    {"kind": "OCIError", "raw": "OutOfCapacity", "text": ""})
# constants
add("constants", "sftp_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(CASES)} fixtures")
