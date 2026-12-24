#!/usr/bin/env python3
"""Differential test: Rust fw-logic vs public v3.9 Python reference.

Expected outputs are generated from the reference modules
(oci/firewall.py, oci/ssh_firewall.py) with oci.client stubbed;
no network, no execution of firewall changes.

Paths are parameterized (no hard-coded checkout layout required):
  python3 tests/differential.py [--binary PATH] [--spec DIR]
                                [--fixtures PATH]
  # legacy positional form still works:
  python3 tests/differential.py [path-to-fw-logic-binary]
Environment fallbacks: FW_LOGIC_BINARY, FW_LOGIC_SPEC, FW_LOGIC_FIXTURES.
Defaults: binary ../target/release/fw-logic, spec ../../spec/src
(the directory containing oci/), fixtures ./fixtures.json.
Prints a summary; exit 1 on mismatch.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))


def _parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary_pos", nargs="?", default=None,
                        help="legacy positional path to fw-logic binary")
    parser.add_argument("--binary", default=None,
                        help="path to fw-logic binary")
    parser.add_argument("--spec", default=None,
                        help="v3.9 spec dir containing oci/firewall.py")
    parser.add_argument("--fixtures", default=None,
                        help="where to write fixtures.json")
    args = parser.parse_args(argv)
    binary = (args.binary or args.binary_pos
              or os.environ.get("FW_LOGIC_BINARY")
              or os.path.join(HERE, "..", "target", "release", "fw-logic"))
    spec = (args.spec or os.environ.get("FW_LOGIC_SPEC")
            or os.path.join(HERE, "..", "..", "spec", "src"))
    fixtures = (args.fixtures or os.environ.get("FW_LOGIC_FIXTURES")
                or os.path.join(HERE, "fixtures.json"))
    return (os.path.abspath(binary), os.path.abspath(spec),
            os.path.abspath(fixtures))


BINARY, SPEC, FIXTURES = _parse_args(sys.argv[1:])


def load_reference():
    oci = types.ModuleType("oci")
    client = types.ModuleType("oci.client")

    class OCIError(Exception):
        pass

    class AuthError(Exception):
        pass

    client.OCIError = OCIError
    client.AuthError = AuthError
    oci.client = client
    sys.modules["oci"] = oci
    sys.modules["oci.client"] = client
    mods = {}
    for name in ("firewall", "ssh_firewall"):
        path = os.path.join(SPEC, "oci", name + ".py")
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mods[name] = mod
    return mods["firewall"], mods["ssh_firewall"]


FW, SSH = load_reference()

R_TCP22 = {"protocol": "6", "source": "0.0.0.0/0", "source-type": "CIDR_BLOCK",
           "is-stateless": False,
           "tcp-options": {"destination-port-range": {"min": 22, "max": 22}},
           "description": "SSH"}
R_TCP_RANGE = {"protocol": "6", "source": "203.0.113.0/24",
               "tcp-options": {"destination-port-range": {"min": 8000, "max": 9000}}}
R_ALL = {"protocol": "all", "source": "0.0.0.0/0"}
R_ICMP = {"protocol": "1", "source": "0.0.0.0/0",
          "icmp-options": {"type": 8, "code": 0}}
R_ICMP6 = {"protocol": "58", "source": "2001:db8::/32",
           "icmp-options": {"type": 128}}
R_UDP = {"protocol": "17", "source": "198.51.100.0/24", "is-stateless": True,
         "udp-options": {"destination-port-range": {"min": 53, "max": 53}}}

CASES = []


def case(name, request):
    CASES.append((name, dict(request, version=1)))


# validate_config: normal / boundary / abnormal
case("validate-tcp-single", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "203.0.113.10",
     "description": "SSH"})
case("validate-tcp-range-cidr", {"op": "validate_config", "protocol": "TCP",
     "port_min": 1, "port_max": 65535, "source": "203.0.113.10/24",
     "stateless": True})
case("validate-udp", {"op": "validate_config", "protocol": "udp",
     "port_min": 53, "port_max": 53, "source": "198.51.100.0/24"})
case("validate-icmp-v4", {"op": "validate_config", "protocol": "icmp",
     "source": "0.0.0.0/0", "icmp_type": 8, "icmp_code": 0})
case("validate-icmp-v6", {"op": "validate_config", "protocol": "icmp",
     "source": "2001:0db8:0000::0001", "icmp_type": 128})
case("validate-all", {"op": "validate_config", "protocol": "all",
     "source": "0.0.0.0/0"})
case("validate-no-ports-delete", {"op": "validate_config", "protocol": "tcp",
     "source": "0.0.0.0/0", "require_ports": False})
case("validate-bad-protocol", {"op": "validate_config", "protocol": "gre",
     "source": "0.0.0.0/0"})
case("validate-missing-protocol", {"op": "validate_config",
     "source": "0.0.0.0/0"})
case("validate-port-zero", {"op": "validate_config", "protocol": "tcp",
     "port_min": 0, "port_max": 22, "source": "0.0.0.0/0"})
case("validate-port-too-big", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 65536, "source": "0.0.0.0/0"})
case("validate-port-reversed", {"op": "validate_config", "protocol": "tcp",
     "port_min": 100, "port_max": 22, "source": "0.0.0.0/0"})
case("validate-port-float", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22.0, "port_max": 22, "source": "0.0.0.0/0"})
case("validate-port-bool", {"op": "validate_config", "protocol": "tcp",
     "port_min": True, "port_max": 22, "source": "0.0.0.0/0"})
case("validate-missing-port", {"op": "validate_config", "protocol": "udp",
     "port_min": 53, "source": "0.0.0.0/0"})
case("validate-icmp-with-port", {"op": "validate_config", "protocol": "icmp",
     "port_min": 8, "source": "0.0.0.0/0"})
case("validate-icmp-type-range", {"op": "validate_config", "protocol": "icmp",
     "source": "0.0.0.0/0", "icmp_type": 256})
case("validate-all-with-icmp", {"op": "validate_config", "protocol": "all",
     "source": "0.0.0.0/0", "icmp_type": 8})
case("validate-bad-source-ip", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "999.0.0.1"})
case("validate-bad-source-cidr", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "203.0.113.0/33"})
case("validate-empty-source", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "  "})
case("validate-netmask-source", {"op": "validate_config", "protocol": "tcp",
     "port_min": 443, "port_max": 443,
     "source": "203.0.113.0/255.255.255.0"})
case("validate-desc-too-long", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "0.0.0.0/0",
     "description": "x" * 256})
case("validate-desc-not-string", {"op": "validate_config", "protocol": "tcp",
     "port_min": 22, "port_max": 22, "source": "0.0.0.0/0",
     "description": 42})
case("validate-stateless-not-bool", {"op": "validate_config",
     "protocol": "tcp", "port_min": 22, "port_max": 22,
     "source": "0.0.0.0/0", "stateless": "yes"})

# fw_diff
case("diff-add-remove-keep", {"op": "fw_diff",
     "current": [R_TCP22, R_ICMP], "desired": [R_TCP22, R_UDP]})
case("diff-empty", {"op": "fw_diff", "current": [], "desired": []})
case("diff-duplicates", {"op": "fw_diff",
     "current": [R_TCP22, R_TCP22], "desired": [R_TCP22]})
case("diff-string-ports-equal", {"op": "fw_diff",
     "current": [{"protocol": "6", "source": "0.0.0.0/0",
                  "tcp-options": {"destination-port-range":
                                  {"min": "22", "max": "22"}}}],
     "desired": [{"protocol": 6, "source": "0.0.0.0/0",
                  "tcp-options": {"destination-port-range":
                                  {"min": 22, "max": 22}}}]})

# ssh_port_candidates
case("ssh-allowed-single", {"op": "ssh_port_candidates", "port": 22,
     "old_port": 2222, "rules": [R_TCP22]})
case("ssh-missing-with-old", {"op": "ssh_port_candidates", "port": 2222,
     "old_port": 22, "rules": [R_TCP22, R_ICMP]})
case("ssh-all-open", {"op": "ssh_port_candidates", "port": 2222,
     "old_port": 22, "rules": [R_ALL, R_TCP22]})
case("ssh-range-covers", {"op": "ssh_port_candidates", "port": 8500,
     "rules": [dict(R_TCP_RANGE, source="0.0.0.0/0")]})
case("ssh-other-source", {"op": "ssh_port_candidates", "port": 8500,
     "source": "203.0.113.0/24", "rules": [R_TCP_RANGE]})
case("ssh-no-rules", {"op": "ssh_port_candidates", "port": 22, "rules": []})

# normalize_rule
case("normalize-tcp", {"op": "normalize_rule", "rule": R_TCP22})
case("normalize-icmp6", {"op": "normalize_rule", "rule": R_ICMP6})
case("normalize-all", {"op": "normalize_rule", "rule": R_ALL})
case("normalize-udp-stateless", {"op": "normalize_rule", "rule": R_UDP})


def expected(req):
    op = req["op"]
    if op == "validate_config":
        try:
            rule = FW.validate_rule_input(
                req.get("protocol"), port_min=req.get("port_min"),
                port_max=req.get("port_max"), source=req.get("source"),
                description=req.get("description"),
                icmp_type=req.get("icmp_type"),
                icmp_code=req.get("icmp_code"),
                stateless=req.get("stateless", False),
                require_ports=req.get("require_ports", True))
            return {"valid": True, "rule": rule}
        except ValueError as exc:
            return {"valid": False, "error": str(exc)}
    if op == "fw_diff":
        matched = [False] * len(req["current"])
        added, unchanged = [], []
        for d in req["desired"]:
            hit = None
            for i, c in enumerate(req["current"]):
                if not matched[i] and FW.rules_equal(c, d):
                    hit = i
                    break
            if hit is None:
                added.append(d)
            else:
                matched[hit] = True
                unchanged.append(d)
        removed = [c for i, c in enumerate(req["current"]) if not matched[i]]
        return {"added": added, "removed": removed, "unchanged": unchanged}
    if op == "ssh_port_candidates":
        rules, port = req["rules"], req["port"]
        allowed = any(SSH._rule_allows_port(r, port) for r in rules)
        all_open = any(SSH._rule_allows_all_ports(r) for r in rules)
        result = {
            "port": port, "allowed": allowed, "all_open": all_open,
            "old_single_port_rule_indexes": [
                i for i, r in enumerate(rules)
                if SSH._is_single_port_rule(r, req.get("old_port"))],
            "missing_rule": None if (allowed or all_open)
            else SSH._ssh_ingress_rule(port),
        }
        if req.get("source") is not None:
            result["allowed_for_source"] = any(
                FW._rule_allows_port(r, port, req["source"]) for r in rules)
        return result
    if op == "normalize_rule":
        return FW.normalize_rule(req["rule"])
    raise AssertionError(op)


def main():
    fixtures, failures = [], []
    for name, req in CASES:
        want = expected(req)
        proc = subprocess.run([BINARY], input=json.dumps(req),
                              capture_output=True, text=True, timeout=10)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = {"unparseable_stdout": proc.stdout, "stderr": proc.stderr}
        ok = (proc.returncode == 0 and got.get("ok") is True
              and got.get("version") == 1 and got.get("result") == want)
        fixtures.append({"name": name, "request": req, "expected": want,
                         "rust_ok": ok})
        if not ok:
            failures.append((name, want, got, proc.returncode))
    with open(FIXTURES, "w", encoding="utf-8") as fh:
        json.dump(fixtures, fh, ensure_ascii=False, indent=2)
    print(f"cases={len(CASES)} passed={len(CASES) - len(failures)} "
          f"failed={len(failures)}")
    for name, want, got, rc in failures:
        print(f"FAIL {name} rc={rc}\n  want={json.dumps(want, ensure_ascii=False)}"
              f"\n  got ={json.dumps(got, ensure_ascii=False)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
