#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (expected values)."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch40_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
CASES = []


def add(name, op, inp):
    CASES.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})


def rrq(filename, mode=b"octet"):
    return [0, 1] + list(filename) + [0] + list(mode) + [0]


PANEL = "ocid1.securitylist.oc1.ap-singapore-1.aaaaaaaafake"
# panel id / region
add("panel-ok", "panel_security_list_id", {"value": PANEL})
add("panel-strip", "panel_security_list_id", {"value": "  " + PANEL + " "})
add("panel-empty", "panel_security_list_id", {"value": ""})
add("panel-none", "panel_security_list_id", {"value": None})
add("panel-placeholder", "panel_security_list_id",
    {"value": "ocid1.securitylist.oc1..xxxxxxxx"})
add("panel-xxxxxxxx-anywhere", "panel_security_list_id",
    {"value": "abcxxxxxxxxdef"})
add("panel-num", "panel_security_list_id", {"value": 42})
add("region-ok", "panel_region", {"value": PANEL})
add("region-placeholder", "panel_region",
    {"value": "ocid1.securitylist.oc1..xxxxxxxx"})
add("region-wrong-type", "panel_region",
    {"value": "ocid1.subnet.oc1.ap-singapore-1.aaaa"})
add("region-short", "panel_region", {"value": "ocid1.securitylist.oc1"})
add("region-empty-part", "panel_region",
    {"value": "ocid1.securitylist.oc1..aaaa"})
add("region-no-oc1-check", "panel_region",
    {"value": "ocid1.securitylist.xx.eu-frankfurt-1.aaaa"})
add("region-none", "panel_region", {"value": None})
# allowlist
add("allow-v4-hit", "in_allowlist",
    {"ip": "203.0.113.7", "allowlist": ["203.0.113.0/24"]})
add("allow-v4-miss", "in_allowlist",
    {"ip": "203.0.114.7", "allowlist": ["203.0.113.0/24"]})
add("allow-host", "in_allowlist",
    {"ip": "203.0.113.7", "allowlist": ["203.0.113.7"]})
add("allow-hostbits", "in_allowlist",
    {"ip": "203.0.113.9", "allowlist": ["203.0.113.7/24"]})
add("allow-netmask", "in_allowlist",
    {"ip": "203.0.113.9", "allowlist": ["203.0.113.0/255.255.255.0"]})
add("allow-v6-hit", "in_allowlist",
    {"ip": "2001:db8::5", "allowlist": ["2001:db8::/64"]})
add("allow-v6-miss", "in_allowlist",
    {"ip": "2001:db8:1::5", "allowlist": ["2001:db8::/64"]})
add("allow-version-mismatch", "in_allowlist",
    {"ip": "203.0.113.7", "allowlist": ["2001:db8::/64"]})
add("allow-invalid-entry-skip", "in_allowlist",
    {"ip": "203.0.113.7", "allowlist": ["junk", "203.0.113.0/24"]})
add("allow-empty", "in_allowlist", {"ip": "203.0.113.7", "allowlist": []})
add("allow-bad-ip", "in_allowlist",
    {"ip": "999.0.0.1", "allowlist": ["0.0.0.0/0"]})
add("allow-leading-zero", "in_allowlist",
    {"ip": "010.0.0.1", "allowlist": ["0.0.0.0/0"]})
add("allow-zone-ip", "in_allowlist",
    {"ip": "fe80::1%eth0", "allowlist": ["fe80::/64"]})
add("allow-none", "in_allowlist", {"ip": None, "allowlist": None})
# error packet / dispatch
add("errpkt-1", "error_packet", {"code": 1, "message": "文件不存在：x"})
add("errpkt-0", "error_packet", {"code": 0, "message": ""})
add("errpkt-big", "error_packet", {"code": 65535, "message": "boom"})
add("errpkt-wrap", "error_packet", {"code": 65536, "message": "wrap"})
add("dispatch-rrq", "dispatch_packet", {"data": rrq(b"netboot.xyz.efi")})
add("dispatch-wrq", "dispatch_packet", {"data": [0, 2, 97, 0]})
add("dispatch-short", "dispatch_packet", {"data": [0, 1, 97]})
add("dispatch-empty", "dispatch_packet", {"data": []})
add("dispatch-none", "dispatch_packet", {"data": None})
add("dispatch-data-op", "dispatch_packet", {"data": [0, 3, 0, 1, 65]})
add("dispatch-ack", "dispatch_packet", {"data": [0, 4, 0, 1]})
# rrq decision
ALLOW = ["203.0.113.0/24"]
add("rrq-serve", "rrq_decision",
    {"data": rrq(b"netboot.xyz.efi"), "client_ip": "203.0.113.7",
     "allowlist": ALLOW, "file_exists": True})
add("rrq-serve-arm", "rrq_decision",
    {"data": rrq(b"netboot.xyz-arm64.efi", b"OCTET"),
     "client_ip": "203.0.113.7", "allowlist": ALLOW, "file_exists": True})
add("rrq-denied", "rrq_decision",
    {"data": rrq(b"netboot.xyz.efi"), "client_ip": "198.51.100.7",
     "allowlist": ALLOW, "file_exists": True})
add("rrq-mode", "rrq_decision",
    {"data": rrq(b"netboot.xyz.efi", b"netascii"),
     "client_ip": "203.0.113.7", "allowlist": ALLOW, "file_exists": True})
add("rrq-no-mode", "rrq_decision",
    {"data": [0, 1] + list(b"netboot.xyz.efi") + [0],
     "client_ip": "203.0.113.7", "allowlist": ALLOW, "file_exists": True})
add("rrq-missing", "rrq_decision",
    {"data": rrq(b"evil.efi"), "client_ip": "203.0.113.7",
     "allowlist": ALLOW, "file_exists": True})
add("rrq-unreadable", "rrq_decision",
    {"data": rrq(b"netboot.xyz.efi"), "client_ip": "203.0.113.7",
     "allowlist": ALLOW, "file_exists": False})
add("rrq-order-allow-first", "rrq_decision",
    {"data": rrq(b"evil.efi", b"netascii"), "client_ip": "198.51.100.7",
     "allowlist": ALLOW, "file_exists": False})
add("rrq-invalid-utf8-name", "rrq_decision",
    {"data": [0, 1, 0xFF, 0xFE, 0] + list(b"octet") + [0],
     "client_ip": "203.0.113.7", "allowlist": ALLOW, "file_exists": True})
# data packets
add("data-empty", "data_packets", {"content": []})
add("data-small", "data_packets", {"content": [65, 66, 67]})
add("data-512", "data_packets", {"content": [7] * 512})
add("data-513", "data_packets", {"content": [7] * 513})
add("data-1024", "data_packets", {"content": [9] * 1024})
add("data-none", "data_packets", {"content": None})
# state
add("state-default", "default_state", {})
add("state-merge", "merge_state",
    {"state": {"enabled": True, "node_ip": "203.0.113.1", "extra": 1}})
add("state-merge-none", "merge_state", {"state": None})
add("state-merge-junk", "merge_state", {"state": "x"})
add("history-append", "record_history",
    {"state": {"enabled": True, "history": []}, "action": "start",
     "operator": "op1", "detail": "d", "ts": "2026-12-25T00:00:00Z"})
add("history-defaults", "record_history",
    {"state": {}, "action": "stop", "operator": None, "detail": None,
     "ts": 123})
add("history-cap", "record_history",
    {"state": {"history": [{"ts": i} for i in range(50)]},
     "action": "x", "operator": "", "detail": "", "ts": 999})
add("history-nonlist", "record_history",
    {"state": {"history": "ab"}, "action": "x", "operator": "o",
     "detail": "d", "ts": 1})
# expiry (2026-12-25T00:00:00Z == 1798156800)
add("expiry-disabled", "is_expired",
    {"state": {"enabled": False, "expires_at": "2020-01-01T00:00:00Z"},
     "now_epoch": 1798156800})
add("expiry-before", "is_expired",
    {"state": {"enabled": True, "expires_at": "2026-12-25T01:00:00Z"},
     "now_epoch": 1798156800})
add("expiry-equal", "is_expired",
    {"state": {"enabled": True, "expires_at": "2026-12-25T00:00:00Z"},
     "now_epoch": 1798156800})
add("expiry-naive", "is_expired",
    {"state": {"enabled": True, "expires_at": "2026-12-24 23:00:00"},
     "now_epoch": 1798156800})
add("expiry-offset", "is_expired",
    {"state": {"enabled": True,
               "expires_at": "2026-12-25T08:00:00+08:00"},
     "now_epoch": 1798156800})
add("expiry-bad", "is_expired",
    {"state": {"enabled": True, "expires_at": "junk"},
     "now_epoch": 1798156800})
add("expiry-none", "is_expired",
    {"state": {"enabled": True, "expires_at": None},
     "now_epoch": 1798156800})
add("expiry-frac", "is_expired",
    {"state": {"enabled": True,
               "expires_at": "2026-12-25T00:00:00.500Z"},
     "now_epoch": 1798156800})
# ufw
add("ufw-active", "ufw_active", {"text": "Status: active\n69/udp ALLOW Anywhere"})
add("ufw-inactive", "ufw_active", {"text": "Status: inactive"})
add("ufw-unknown", "ufw_active", {"text": "hello"})
add("ufw-none", "ufw_active", {"text": None})
add("ufw-allow", "ufw_already_allowed",
    {"text": "69/udp                     ALLOW       Anywhere"})
add("ufw-allow-lower", "ufw_already_allowed",
    {"text": "69/udp allow anywhere"})
add("ufw-deny", "ufw_already_allowed", {"text": "69/udp DENY Anywhere"})
add("ufw-split-lines", "ufw_already_allowed",
    {"text": "69/udp\nALLOW Anywhere"})
add("ufw-none2", "ufw_already_allowed", {"text": None})
add("constants", "tftp_constants", {})

(HERE / "fixtures.json").write_text(
    json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(CASES), "fixtures")
