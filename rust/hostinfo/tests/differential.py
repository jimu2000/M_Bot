#!/usr/bin/env python3
"""Differential test: Rust hostinfo-logic vs Python reference.

Paths are parameterized:
  python3 tests/differential.py [--binary PATH] [--reference PATH]
                                [--fixtures PATH]
Environment fallbacks: HOSTINFO_LOGIC_BINARY,
HOSTINFO_LOGIC_REFERENCE, HOSTINFO_LOGIC_FIXTURES. Defaults:
../target/release/hostinfo-logic, ../python/hostinfo_reference.py,
./fixtures.json. Exit 1 on mismatch.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=None)
    parser.add_argument("--reference", default=None)
    parser.add_argument("--fixtures", default=None)
    args = parser.parse_args(argv)
    binary = (args.binary or os.environ.get("HOSTINFO_LOGIC_BINARY")
              or os.path.join(HERE, "..", "target", "release",
                              "hostinfo-logic"))
    reference = (args.reference
                 or os.environ.get("HOSTINFO_LOGIC_REFERENCE")
                 or os.path.join(HERE, "..", "python",
                                 "hostinfo_reference.py"))
    fixtures = (args.fixtures or os.environ.get("HOSTINFO_LOGIC_FIXTURES")
                or os.path.join(HERE, "fixtures.json"))
    return (os.path.abspath(binary), os.path.abspath(reference),
            os.path.abspath(fixtures))


BINARY, REFERENCE, FIXTURES = parse_args(sys.argv[1:])
spec = importlib.util.spec_from_file_location("hostinfo_reference", REFERENCE)
REF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(REF)

CASES = []


def case(name, request):
    CASES.append((name, dict(request, version=1)))


DEBIAN = ('PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n'
          'NAME="Debian GNU/Linux"\nVERSION_ID="13"\n'
          'VERSION="13 (trixie)"\nID=debian\n')
UBUNTU = ('PRETTY_NAME="Ubuntu 22.04.3 LTS"\nNAME="Ubuntu"\n'
          'VERSION_ID="22.04"\nID=ubuntu\n')
ORACLE = ('PRETTY_NAME="Oracle Linux Server 9.4"\n'
          'NAME="Oracle Linux Server"\nVERSION_ID="9.4"\nID="ol"\n')


def os_out(release, debian_version=""):
    return release + "---DEBIAN_VERSION---\n" + debian_version + "\n"


# parse_os_version
case("os-debian-point", {"op": "parse_os_version",
                         "text": os_out(DEBIAN, "13.7")})
case("os-debian-major", {"op": "parse_os_version",
                         "text": os_out(DEBIAN, "")})
case("os-debian-no-marker", {"op": "parse_os_version", "text": DEBIAN})
case("os-ubuntu", {"op": "parse_os_version", "text": os_out(UBUNTU)})
case("os-oracle", {"op": "parse_os_version", "text": os_out(ORACLE)})
case("os-empty", {"op": "parse_os_version", "text": ""})
case("os-null", {"op": "parse_os_version", "text": None})
case("os-missing", {"op": "parse_os_version"})
case("os-garbage", {"op": "parse_os_version", "text": "hello world\n"})
case("os-marker-only", {"op": "parse_os_version",
                        "text": "---DEBIAN_VERSION---\n"})
case("os-debian-bad-point", {"op": "parse_os_version",
                             "text": os_out(DEBIAN, "trixie/sid")})
case("os-debian-point-multiline",
     {"op": "parse_os_version", "text": os_out(DEBIAN, "12.5\nextra")})
case("os-version-lts-suffix",
     {"op": "parse_os_version",
      "text": 'NAME="Ubuntu"\nVERSION_ID="22.04 LTS"\nID=ubuntu\n'})
case("os-version-trailing-dot",
     {"op": "parse_os_version",
      "text": 'NAME="Ubuntu"\nVERSION_ID="22."\nID=ubuntu\n'})
case("os-version-alpha",
     {"op": "parse_os_version",
      "text": 'NAME="Fedora Linux"\nVERSION_ID="rawhide"\nID=fedora\n'
              'PRETTY_NAME="Fedora Linux Rawhide (development)"\n'})
case("os-pretty-fallback",
     {"op": "parse_os_version",
      "text": 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\n'})
case("os-pretty-only-unknown",
     {"op": "parse_os_version",
      "text": 'PRETTY_NAME="Kali GNU/Linux Rolling"\n'})
case("os-rocky", {"op": "parse_os_version",
                  "text": 'NAME="Rocky Linux"\nVERSION_ID="9.3"\n'
                          'ID="rocky"\n'})
case("os-almalinux", {"op": "parse_os_version",
                      "text": 'NAME="AlmaLinux"\nVERSION_ID="8.9"\n'
                              'ID="almalinux"\n'})
case("os-centos", {"op": "parse_os_version",
                   "text": 'NAME="CentOS Stream"\nVERSION_ID="9"\n'
                           'ID="centos"\n'})
case("os-alpine", {"op": "parse_os_version",
                   "text": 'NAME="Alpine Linux"\nVERSION_ID=3.19.1\n'
                           'ID=alpine\n'})
case("os-arch-no-version",
     {"op": "parse_os_version",
      "text": 'NAME="Arch Linux"\nPRETTY_NAME="Arch Linux"\nID=arch\n'})
case("os-opensuse", {"op": "parse_os_version",
                     "text": 'NAME="openSUSE Leap"\nVERSION_ID="15.6"\n'
                             'ID="opensuse-leap"\n'})
case("os-single-quotes",
     {"op": "parse_os_version",
      "text": "NAME='Debian GNU/Linux'\nVERSION_ID='12'\nID=debian\n"})
case("os-spaces-around-eq",
     {"op": "parse_os_version",
      "text": 'NAME = "Ubuntu" \nVERSION_ID = "24.04"\nID = ubuntu\n'})
case("os-name-empty-pretty",
     {"op": "parse_os_version",
      "text": 'NAME=""\nPRETTY_NAME="Ubuntu 24.04 LTS"\n'
              'VERSION_ID="24.04"\nID=ubuntu\n'})
case("os-debian-id-only",
     {"op": "parse_os_version",
      "text": os_out('NAME="Custom Linux"\nVERSION_ID="13"\nID=debian\n',
                     "13.7")})
case("os-nonstring-number", {"op": "parse_os_version", "text": 13})
case("os-long-pretty-truncate",
     {"op": "parse_os_version",
      "text": 'PRETTY_NAME="' + "VeryLongDistroName " * 4 + '1.0"\n'})

# parse_cpu_model
case("cpu-amd-7j13", {"op": "parse_cpu_model",
                      "text": "model name\t: AMD EPYC 7J13 64-Core Processor"})
case("cpu-amd-7742", {"op": "parse_cpu_model",
                      "text": "model name : AMD EPYC 7742 64-Core Processor"})
case("cpu-ampere", {"op": "parse_cpu_model",
                    "text": "Model name: Ampere(R) Altra(R)"})
case("cpu-ampere-lower-r", {"op": "parse_cpu_model",
                            "text": "Model name: Ampere(r) Altra Max(r)"})
case("cpu-neoverse", {"op": "parse_cpu_model",
                      "text": "Model name: Neoverse-N1"})
case("cpu-intel", {"op": "parse_cpu_model",
                   "text": "model name : Intel(R) Xeon(R) Platinum "
                           "8272CL CPU @ 2.60GHz"})
case("cpu-intel-short", {"op": "parse_cpu_model",
                         "text": "model name : Intel Core i7"})
case("cpu-amd-two-tokens", {"op": "parse_cpu_model",
                            "text": "model name : AMD EPYC"})
case("cpu-first-line", {"op": "parse_cpu_model",
                        "text": "Model name: AMD EPYC 7J13 64-Core\n"
                                "Model name: AMD EPYC 7742 64-Core"})
case("cpu-empty-first-value",
     {"op": "parse_cpu_model",
      "text": "model name :   \nmodel name : AMD EPYC 7763 64-Core"})
case("cpu-empty", {"op": "parse_cpu_model", "text": ""})
case("cpu-null", {"op": "parse_cpu_model", "text": None})
case("cpu-no-colon", {"op": "parse_cpu_model", "text": "no colon here"})
case("cpu-blank-value", {"op": "parse_cpu_model",
                         "text": "model name :   "})
case("cpu-unknown-truncate", {"op": "parse_cpu_model",
                              "text": "model name : " + "x" * 100})
case("cpu-only-r", {"op": "parse_cpu_model", "text": "model name : (R)"})
case("cpu-extra-spaces", {"op": "parse_cpu_model",
                          "text": "model name :   AMD   EPYC   7J13  "})
case("cpu-nonstring", {"op": "parse_cpu_model", "text": 7763})

# short_distro_name
case("short-debian", {"op": "short_distro_name",
                      "name": "Debian GNU/Linux", "distro_id": "debian"})
case("short-oracle", {"op": "short_distro_name",
                      "name": "Oracle Linux Server"})
case("short-kali", {"op": "short_distro_name",
                    "name": "Kali GNU/Linux"})
case("short-quoted", {"op": "short_distro_name", "name": '"Ubuntu"'})
case("short-empty", {"op": "short_distro_name", "name": ""})
case("short-null", {"op": "short_distro_name", "name": None})
case("short-nonstring", {"op": "short_distro_name", "name": 42})
case("short-opensuse-case", {"op": "short_distro_name",
                             "name": "openSUSE Tumbleweed"})

# parse_host_info
case("host-both", {"op": "parse_host_info",
                   "os_text": os_out(DEBIAN, "13.7"),
                   "cpu_text": "model name : AMD EPYC 7J13 64-Core"})
case("host-os-only", {"op": "parse_host_info",
                      "os_text": os_out(UBUNTU), "cpu_text": None})
case("host-neither", {"op": "parse_host_info"})

# cpu_error_labels
case("cpu-err-none", {"op": "cpu_error_labels", "error": None})
case("cpu-err-empty", {"op": "cpu_error_labels", "error": ""})
case("cpu-err-timeout", {"op": "cpu_error_labels", "error": "timeout"})
case("cpu-err-zh", {"op": "cpu_error_labels", "error": "连接被拒绝"})


def main():
    fixtures, failures = [], []
    for name, req in CASES:
        want = REF.handle(req)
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
        print(f"FAIL {name} rc={rc}\n  want={json.dumps(want, ensure_ascii=False)}\n"
              f"  got ={json.dumps(got, ensure_ascii=False)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
