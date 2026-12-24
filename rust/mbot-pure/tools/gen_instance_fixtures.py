#!/usr/bin/env python3
"""Regenerate instance differential fixture from public Python tree.
Usage: gen_instance_fixtures.py /path/to/M_Bot-public
Rows: kind|args...|expected  ('-' = None, '~' separates pair)."""
import ast, os, sys, types
root_pub = sys.argv[1]
sys.path.insert(0, root_pub)
os.environ.setdefault("MBOT_PROTECTED_DD_IPS", "none")
tg = types.ModuleType("telegram")
tg.InlineKeyboardButton = object; tg.InlineKeyboardMarkup = object
sys.modules.setdefault("telegram", tg)
from datetime import datetime, timezone
from tgbot.boot_form import (resolve_shape, resolve_arch, resolve_spec,
    generate_display_name, set_custom)
from oci.quota import _normalize_shape, check_a1_single_instance_cap
from oci.instance import image_arch_from_name
# uniquify: extract pure function without importing handlers_extra
src = open(os.path.join(root_pub, "tgbot/handlers_extra.py")).read()
tree = ast.parse(src)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
          and n.name == "uniquify_display_name")
ns = {}; exec(compile(ast.Module([fn], []), "handlers_extra", "exec"), ns)
uniquify = ns["uniquify_display_name"]

rows = []
def opt(v): return "-" if v is None else str(v)
for cpu in [None, "arm", "amd", "intel", "VM.Standard.E4.Flex", ""]:
    s, note = resolve_shape({"cpu": cpu})
    rows.append(f"shape|{opt(cpu)}|{opt(s)}~{opt(note)}")
    rows.append(f"arch|{opt(cpu)}|{resolve_arch({'cpu': cpu})}")
for shape, oc, mem in [("VM.Standard.E2.1.Micro", 4, 24),
                       ("VM.Standard.E2.1.Micro", None, None),
                       ("VM.Standard.A1.Flex", 2, 12),
                       ("VM.Standard.A1.Flex", None, 6), (None, 1, 1)]:
    a, b = resolve_spec({"cpu": "amd" if shape and "E2" in shape else "arm",
                         "ocpus": oc, "memory_gb": mem}) \
        if shape in ("VM.Standard.E2.1.Micro", "VM.Standard.A1.Flex") \
        else (oc, mem)
    rows.append(f"spec|{opt(shape)}|{opt(oc)}|{opt(mem)}|{opt(a)}~{opt(b)}")
now = datetime(2026, 12, 24, 20, 30, 5, tzinfo=timezone.utc)  # Beijing 12-25
for shape, oc, mem in [("VM.Standard.A1.Flex", 1, 6),
                       ("VM.Standard.E2.1.Micro", 1, 1),
                       ("VM.Standard.E4.Flex", 2, 16),
                       ("BM.Standard.X9_2.52", 8, 64), (None, None, None),
                       ("VM.Standard.VeryLongShapeNameHere.Flex", 1, 2)]:
    name = generate_display_name(shape, oc, mem, now=now)
    # other-shape stamp uses real UTC clock in Python; normalize it out
    if name.startswith("bot-"):
        name = name.rsplit("-", 2)[0] + "-STAMP"
    rows.append(f"name|{opt(shape)}|{opt(oc)}|{opt(mem)}|2026-12-25|STAMP|{name}")
for base, count, existing in [("AMD_2026-11-24", 1, []),
        ("AMD_2026-11-24", 1, ["AMD_2026-11-24"]),
        ("AMD_2026-11-24", 1, ["AMD_2026-11-24", "AMD_2026-11-24-2"]),
        ("ARM_2026-11-24", 2, ["ARM_2026-11-24-1"]),
        ("ARM_2026-11-24", 2, ["ARM_2026-11-24-1", "ARM_2026-11-24-2-2"]),
        ("ARM_2026-11-24", 0, []), ("ARM_2026-11-24", 3, ["ARM_2026-11-24-3"])]:
    rows.append(f"uniq|{base}|{count}|{','.join(existing) or '-'}|"
                f"{uniquify(base, count, set(existing))}")
for row, text in [("cpu", "VM.Standard.A1.Flex"), ("cpu", "BM.Standard.E4.128"),
                  ("cpu", "E2.1.Micro"), ("cpu", "VM.Standard."),
                  ("ocpus", "4"), ("ocpus", "0"), ("ocpus", "81"),
                  ("ocpus", "x"), ("mem", "24"), ("mem", "1025"),
                  ("disk", "49"), ("disk", "200"), ("count", "10"),
                  ("count", "11"), ("bogus", "1"), ("mem", " 12 ")]:
    form = {"delays": []}
    ok, err = set_custom(form, row, text)
    val = form.get({"ocpus": "ocpus", "mem": "memory_gb", "disk": "disk_gb",
                    "count": "count", "cpu": "cpu"}.get(row, ""), "-")
    rows.append(f"custom|{row}|{text}|{val if ok else 'ERR:' + err}")
for oc, mem in [(4, 24), (5, 24), (4, 25), (None, None), (None, 99), (0, 0)]:
    rows.append(f"cap|{opt(oc)}|{opt(mem)}|{opt(check_a1_single_instance_cap(oc, mem))}")
for shape in ["VM.Standard.E2.1.Micro", "E2.1.Micro", "", None, "VM.Standard.A1.Flex"]:
    rows.append(f"norm|{opt(shape)}|{_normalize_shape(shape) or '-'}")
for name in ["Canonical-Ubuntu-24.04-aarch64-2026", "img-arm64-v1",
             "Canonical-Ubuntu-24.04-x86_64", "debian-amd64", "plain", None,
             "aarch64-x86_64-both"]:
    rows.append(f"imgarch|{opt(name)}|{opt(image_arch_from_name(name))}")
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tests/fixtures/instance_cases.txt")
open(out, "w").write("\n".join(rows) + "\n")
print(f"{len(rows)} cases -> {out}")
