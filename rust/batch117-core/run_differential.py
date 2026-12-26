#!/usr/bin/env python3
"""Differential: Rust binary vs fixtures.json (Python spec expected)."""
import json, pathlib, subprocess, sys
HERE = pathlib.Path(__file__).parent
BIN = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/"rust"/"target"/"release"/"mbot-batch117-core"
FIX = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE/"fixtures.json"
def run(payload):
    p = subprocess.run([str(BIN)], input=payload, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout
cases = json.loads(FIX.read_text(encoding="utf-8"))
fails = 0
for c in cases:
    code, out = run(json.dumps({"schema_version":1,"op":c["op"],"input":c["input"]}, ensure_ascii=False))
    try: resp = json.loads(out)
    except Exception: resp = {}
    if code != 0 or resp.get("ok") is not True or resp.get("result") != c["expected"]:
        fails += 1
        if fails <= 5:
            print("FAIL", c["name"], code, out.strip(), "expected", c["expected"])
print(f"{len(cases)-fails}/{len(cases)} passed")
err_cases = [("bad_json","not json"),("bad_schema_version",json.dumps({"schema_version":2,"op":"traffic_guard_constants","input":{}})),
             ("unknown_op",json.dumps({"schema_version":1,"op":"nope","input":{}}))]
efails = 0
for want, payload in err_cases:
    code, out = run(payload)
    try: resp = json.loads(out)
    except Exception: resp = {}
    if code == 0 or resp.get("ok") is not False or resp.get("error",{}).get("code") != want:
        efails += 1; print("ERRFAIL", want, code, out.strip())
print(f"error envelopes {len(err_cases)-efails}/{len(err_cases)} passed")
sys.exit(1 if fails or efails else 0)
