#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic only)."""
import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch117_pure_spec import OPS

NOW = "2026-12-25T21:34:00Z"
STATE = {"month": "2026-12", "notified_stages": [50], "health_streak": 0,
         "tripped": False, "limited": False, "tx_gib": 120.5, "rx_gib": 80.25,
         "healthy": True}
ROW = {"found": True, "rx": 85899345920, "tx": 129453926400,
       "year": 2026, "month": 12, "iface": "eth0"}
SETTINGS = {"server": "https://api.day.app", "device_present": True,
            "enc_present": True, "group": "oracle-traffic-guard"}

BASE = {
    "traffic_guard_constants": {},
    "read_bark_config": {"lines": ["# bark", "server=https://api.day.app",
                                   "device='present'", "", "noequals", "group = guard "]},
    "load_bark_settings": {"env": {"device_present": True},
                           "file": {"server": "https://bark.example.com/",
                                    "enc_present": True, "group": "g1"}},
    "traffic_log": {"msg": "check ok", "now": NOW},
    "run_command": {"argv": ["ip", "route"], "result": {"returncode": 0,
                    "stdout": "default via 203.0.113.1 dev eth0\n", "stderr": ""}},
    "safe_iface": {"iface": "eth0"},
    "detect_iface": {"route": "default via 203.0.113.1 dev ens3 proto dhcp\n",
                     "exists": ["eth0", "ens3"]},
    "sshd_config_files": {"paths": ["/etc/ssh/sshd_config",
                                    "/etc/ssh/sshd_config.d/60-cloud.conf",
                                    "/etc/ssh/sshd_config.d/10-base.conf"],
                          "lines": {"/etc/ssh/sshd_config": ["Port 22"],
                                    "/etc/ssh/sshd_config.d/60-cloud.conf": ["#Port 2222"],
                                    "/etc/ssh/sshd_config.d/10-base.conf": ["port=16789"]}},
    "detect_ssh_port": {"ss": "LISTEN 0 128 0.0.0.0:16789 0.0.0.0:* users:((\"sshd\",pid=1))",
                        "sshd_t": "port 22\n", "paths": [], "lines": {}},
    "ip_geo_info": {"curl_results": {"ipify": "203.0.113.9",
                                     "geo_ipsb": {"city": "Singapore", "country": "Singapore"}}},
    "bark_notify": {"title": "t", "body": "b", "sound": "alarm", "settings": SETTINGS,
                    "iv": "0123456789abcdef0123456789abcdef",
                    "openssl": {"ciphertext": "c2ludGhldGlj"},
                    "curl": {"code": 200}},
    "ip_tx_bytes": {"iface": "eth0",
                    "result": "2: eth0: <UP>\n    RX: bytes packets\n    1000 10\n"
                              "    TX: bytes packets\n    129453926400 20\n"},
    "vnstat_month_row": {"iface": "eth0", "now": NOW,
                         "result": {"interfaces": [{"name": "eth0", "traffic": {"month": [
                             {"date": {"year": 2026, "month": 11}, "rx": 1, "tx": 2},
                             {"date": {"year": 2026, "month": 12},
                              "rx": 85899345920, "tx": 129453926400}]}}]}},
    "monthly_tx_gib": {"row": ROW},
    "rx_tx_gib": {"row": ROW},
    "iptables_backend": {"which": {"iptables": "/usr/sbin/iptables",
                                   "ip6tables": "/usr/sbin/ip6tables"}},
    "ensure_circuit_chain": {"results": [0, 0]},
    "ensure_circuit_chain6": {"results": [0, 1, 0]},
    "circuit_chain_last": {"rule": "-N ORACLE_TRAFFIC_GUARD\n"
                                   "-A ORACLE_TRAFFIC_GUARD -o lo -j RETURN\n"
                                   "-A ORACLE_TRAFFIC_GUARD -j DROP\n"},
    "circuit_chain_broken": {"state": dict(STATE, tripped=True),
                             "rule": "-A ORACLE_TRAFFIC_GUARD -j DROP"},
    "save_iptables_rules": {"tool": "iptables",
                            "which": {"iptables": "/usr/sbin/iptables"},
                            "result": {"returncode": 0, "stderr": ""}},
    "bark_server_ips": {"infos": ["203.0.113.10", "2001:db8::10", "203.0.113.10",
                                  "not-an-ip", {"address": "198.51.100.7"}]},
    "trip_circuit": {"reason": "流量超限", "state": STATE, "now": NOW,
                     "ssh_port": 16789, "ip": "203.0.113.9", "geo": "Singapore, Singapore",
                     "rx_gib": 80.25, "tx_gib": 205.5,
                     "bark_ips": ["203.0.113.10", "2001:db8::10"],
                     "results": {"which": {"iptables": "/usr/sbin/iptables",
                                           "ip6tables": "/usr/sbin/ip6tables"},
                                 "ensure_v4": [0, 0], "ensure_v6": [0, 0]}},
    "reset_circuit": {},
    "rate_limited": {"iface": "eth0",
                     "result": "qdisc tbf 8001: root refcnt 2 rate 1600Kbit burst 32Kb lat 400ms"},
    "safe_rate_value": {"value": "1600kbit"},
    "apply_rate_limit": {"iface": "eth0", "rate": "1600kbit", "results": [0, 0],
                         "ip_geo": {"ip": "203.0.113.9", "geo": "Singapore, Singapore"},
                         "rx_tx": {"rx_gib": 80.25, "tx_gib": 205.5}},
    "reset_rate_limit": {"iface": "eth0"},
    "run_selfheal": {"exists": True, "result": {"returncode": 0, "stderr": ""}},
    "traffic_check": {"state": STATE, "now": NOW, "health": True, "tx_gib": 120.5,
                      "rx_gib": 80.25, "limit_gib": 200, "mode": 0,
                      "ip_geo": {"ip": "203.0.113.9", "geo": "Singapore, Singapore"}},
    "traffic_status": {"state": STATE, "limit_gib": 200},
    "traffic_main": {"args": ["check"]},
}

VARIANTS = [
    {},
    {"error_stage": "os", "error": "permission denied"},
    {"error_stage": "network", "error": "timed out"},
    {"error_stage": "value"},
    {"error_stage": "other"},
    {"now": 1798761600},
    {"now": "2027-01-01T00:00:00Z"},
    {"iface": "ens3"},
    {"iface": "bad iface!"},
    {"iface": ""},
    {"route": "", "exists": ["ens5"]},
    {"route": "default via 203.0.113.1 dev bad!name", "exists": []},
    {"ss": "", "sshd_t": "port 2222\n"},
    {"ss": "", "sshd_t": "", "paths": ["/etc/ssh/sshd_config"],
     "lines": {"/etc/ssh/sshd_config": ["Port 2200"]}},
    {"curl_results": {"ipify": "not-an-ip", "ipsb": "198.51.100.9",
                      "geo_ipsb": "bad json",
                      "geo_ipwho": {"success": True, "city": "Tokyo", "country": "Japan"}}},
    {"curl_results": {}},
    {"settings": {"device_present": False, "enc_present": True}},
    {"settings": {"device": "CHANGE_ME", "enc_present": True}},
    {"curl": {"code": 400}},
    {"curl": {"text": "{\"code\":200,\"message\":\"success\"}"}},
    {"iv": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]},
    {"result": {"returncode": 1, "stdout": "", "stderr": "boom"}},
    {"result": "qdisc fq_codel 0: root"},
    {"row": {"found": False, "rx": 0, "tx": 0}},
    {"row": {"found": True, "rx": 1073741824, "tx": 0}},
    {"which": {"iptables": None, "ip6tables": "/usr/sbin/ip6tables"}},
    {"which": {}},
    {"results": [0, 1, 1]},
    {"results": [1, 1, 0]},
    {"state": dict(STATE, tripped=False, notified_stages=[])},
    {"state": dict(STATE, month="2026-11", notified_stages=[100, 50])},
    {"health": False, "state": dict(STATE, health_streak=5)},
    {"health": False, "state": dict(STATE, health_streak=0)},
    {"tx_gib": 205.5, "mode": 0},
    {"tx_gib": 205.5, "mode": 1},
    {"tx_gib": 205.5, "mode": 2},
    {"tx_gib": 199.9, "state": dict(STATE, notified_stages=[])},
    {"tx_gib": 10.0, "state": dict(STATE, notified_stages=[])},
    {"broken": True, "chain_tripped": True},
    {"args": ["status"]},
    {"args": ["reset"]},
    {"args": ["bogus"]},
    {"args": []},
    {"value": "10mbit"},
    {"value": "fast"},
    {"rate": "bogus", "results": [0, 2]},
    {"exists": False},
    {"ssh_port": 22, "bark_ips": []},
    {"infos": []},
]

EXTRA = {
    "safe_iface": [{"iface": v} for v in
                   ["eth0", "enp0s3", "a" * 16, "-eth0", ".eth0", "eth0.100", "wlan_0", None, 3]],
    "safe_rate_value": [{"value": v} for v in
                        ["1600kbit", "10 mbit", "1gbit", "0kbit", "-5kbit", "1600", "", None]],
    "read_bark_config": [{"lines": lines} for lines in [
        [], ["server = \"https://api.day.app\""], ["=novalue", "k="], [None, 3, "a=b=c"]]],
    "bark_server_ips": [{"infos": infos} for infos in [
        ["::1"], ["256.0.0.1"], ["2001:db8::g"], ["10.0.0.1", "10.0.0.1"]]],
    "traffic_check": [
        {"state": dict(STATE, notified_stages=[]), "now": NOW, "health": True,
         "tx_gib": tx, "rx_gib": 1, "limit_gib": 200, "mode": 0}
        for tx in (9.9, 10, 40, 100, 200, 400)],
}


def main():
    cases = []
    for op in OPS:
        inputs = [copy.deepcopy(BASE[op])]
        for variant in VARIANTS:
            merged = copy.deepcopy(BASE[op])
            merged.update(copy.deepcopy(variant))
            inputs.append(merged)
        for extra in EXTRA.get(op, []):
            merged = copy.deepcopy(BASE[op])
            merged.update(copy.deepcopy(extra))
            inputs.append(merged)
        for i, inp in enumerate(inputs):
            cases.append({"name": "%s#%d" % (op, i), "op": op, "input": inp,
                          "expected": OPS[op](copy.deepcopy(inp))})
    out = pathlib.Path(__file__).parent / "fixtures.json"
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(cases), "fixtures")


if __name__ == "__main__":
    main()
