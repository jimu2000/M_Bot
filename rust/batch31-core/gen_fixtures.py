#!/usr/bin/env python3
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch31_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

for i, v in enumerate(["alpha,beta", " alpha , beta ,, gamma ", "solo",
                       "", " , ,", None, 42, ["a"], "a,a,b"]):
    add(f"allowlist-{i}", "parse_allowlist", {"value": v})

for i, (d, a) in enumerate([("beta", ["alpha", "beta"]),
                            ("zzz", ["alpha", "beta"]),
                            (None, ["alpha"]), ("", ["alpha"]),
                            ("alpha", []), ("alpha", None),
                            (None, None), ("", None)]):
    add(f"bound-{i}", "bound_profile", {"default": d, "allowlist": a})

for i, (p, c, a) in enumerate([("alpha", ["alpha"], None),
                               ("zzz", ["alpha"], None),
                               ("alpha", ["zzz"], ["alpha"]),
                               ("zzz", ["zzz"], ["alpha"]),
                               ("", ["alpha"], None),
                               (None, None, ["alpha"]),
                               ("alpha", None, None),
                               ("alpha", [], None),
                               ("alpha", None, [])]):
    add(f"allowed-{i}", "profile_allowed",
        {"profile": p, "configured": c, "allowlist": a})

for i, (r, d, c, a) in enumerate([(None, "beta", ["alpha", "beta"], None),
                                  ("", "zzz", None, ["alpha", "beta"]),
                                  (" alpha ", "beta", ["alpha"], None),
                                  ("zzz", "beta", ["alpha"], None),
                                  ("   ", "beta", ["alpha"], None),
                                  ("beta", "alpha", None, ["alpha"]),
                                  ("alpha", "beta", None, ["alpha"])]):
    add(f"resolve-{i}", "resolve_profile",
        {"requested": r, "default": d, "configured": c, "allowlist": a})

for i, r in enumerate([{"data": [1, 2]}, {"data": None}, {"data": "x"},
                       {"x": 1}, {}, [3], "x", None, 5]):
    add(f"extract-{i}", "extract_data", {"result": r})

for i, n in enumerate(["a", "bucket-1.example", "0abc", "a" * 63,
                       "a" * 64, "-bad", ".bad", "Bad", "bad_name",
                       "bad name", "", None, 42, "a'b", 'a"b', "a'b\"c",
                       "桶", "a\\b"]):
    add(f"bucket-{i}", "validate_bucket_name", {"name": n})

add("bucket-full", "simplify_bucket", {"item": {
    "name": "b1", "time-created": "2026-01-01",
    "public-access-type": "NoPublicAccess", "storage-tier": "Standard",
    "extra": 1}})
add("bucket-empty", "simplify_bucket", {"item": {}})
add("bucket-null", "simplify_bucket", {"item": None})
add("object-full", "simplify_object", {"item": {
    "name": "o.txt", "size": 123, "time-created": "2026-01-01", "x": 2}})
add("object-partial", "simplify_object", {"item": {"name": "o.txt"}})

for i, (ns, f) in enumerate([("ns1", None), ("ns1", "ns2"),
                             (None, "ns2"), ("", "ns2"),
                             (None, ""), (None, None), (None, 42)]):
    add(f"namespace-{i}", "namespace_decision",
        {"namespace": ns, "fetched": f})

for i, (b, o, e, p) in enumerate([("ok-bucket", "o.txt", True, "/tmp/o"),
                                  ("Bad", "o.txt", True, "/tmp/o"),
                                  ("ok-bucket", "", True, "/tmp/o"),
                                  ("ok-bucket", None, True, "/tmp/o"),
                                  ("ok-bucket", "o.txt", False, "/tmp/o"),
                                  ("ok-bucket", 42, True, "/tmp/o")]):
    add(f"upload-{i}", "upload_validate",
        {"bucket": b, "object_name": o, "file_exists": e, "file_path": p})

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
