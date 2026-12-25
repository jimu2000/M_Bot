#!/usr/bin/env python3
import json, pathlib
from batch22_pure_spec import run_op
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": run_op(op, inp)})

IMG = "ocid1.image.oc1.ap-singapore-1.aaaa"
for i, v in enumerate([IMG, "ocid1.image.oc1.AP-SINGAPORE-1.aaaa",
                       "ocid1.image.oc1..aaaa", "ocid1.instance.oc1.x.y",
                       "ocid1.image.oc2.x.y", "ocid1.image.oc1.x", "", None, 123,
                       " ocid1.image.oc1.ap-singapore-1.aaaa"]):
    add(f"region-{i}", "ocid_region", {"image_id": v})
for i, (item, names) in enumerate([
        ({"a": None, "b": 2}, ["a", "b"]), ({"a": 0, "b": 2}, ["a", "b"]),
        ({"b": 2}, ["a", "b"]), ({}, ["a"]), (None, ["a"]), (0, ["a"]),
        ({"a": ""}, ["a"]), ({"a": 1}, []), ({"a": 1}, None),
        ("x", ["a"])]):
    add(f"field-{i}", "image_field", {"item": item, "names": names})
for i, v in enumerate(["Debian-aarch64", "img-ARM64", "img-x86_64", "img-amd64",
                       "aarch64-x86_64", "plain", "", None, 5]):
    add(f"arch-{i}", "arch_from_name", {"name": v})

def img(name, id_, created=None, **kw):
    d = {"display-name": name, "id": id_}
    if created is not None:
        d["time-created"] = created
    d.update(kw)
    return d

SEL = {"region": "ap-singapore-1", "arch": "aarch64",
       "os_name": "Debian", "os_version": "13"}
add("sel-latest", "select_region_image", dict(SEL, images=[
    img("Debian-aarch64", "id-old", "2026-01-01"),
    img("Debian-aarch64", "id-new", "2026-02-01"),
    img("Debian-x86_64", "id-x86", "2026-03-01")]))
add("sel-stable-tie", "select_region_image", dict(SEL, images=[
    img("Debian-arm64", "id-a", "2026-01-01"),
    img("Debian-arm64", "id-b", "2026-01-01")]))
add("sel-x86-default", "select_region_image",
    dict(SEL, arch="x86_64", images=[img("Debian-13", "id-plain", "2026-01-01")]))
add("sel-arm-no-default", "select_region_image",
    dict(SEL, images=[img("Debian-13", "id-plain", "2026-01-01")]))
add("sel-bad-arch", "select_region_image", dict(SEL, arch="riscv", images=[]))
add("sel-bad-arch-none", "select_region_image", dict(SEL, arch=None, images=[]))
add("sel-no-region", "select_region_image", dict(SEL, region="  ", images=[]))
add("sel-region-case", "select_region_image",
    dict(SEL, region=" AP-Singapore-1 ", images=[img("Debian-aarch64", "id-1")]))
add("sel-not-list", "select_region_image", dict(SEL, images={"x": 1}))
add("sel-empty", "select_region_image", dict(SEL, images=[]))
add("sel-no-id", "select_region_image",
    dict(SEL, images=[img("Debian-aarch64", None, "2026-01-01")]))
add("sel-alt-fields", "select_region_image", dict(SEL, images=[
    {"display_name": "Debian-aarch64", "id": "id-alt",
     "time_created": "2026-01-02"}]))
add("sel-non-dict", "select_region_image",
    dict(SEL, images=["x", img("Debian-aarch64", "id-2")]))

FB = {"lookup_ok": False, "lookup_value": None, "lookup_error": "boom",
      "region": "ap-singapore-1", "fallback_id": IMG}
add("fb-ok", "resolve_fallback", dict(FB, lookup_ok=True, lookup_value="id-live"))
add("fb-same-region", "resolve_fallback", FB)
add("fb-other-region", "resolve_fallback",
    dict(FB, fallback_id="ocid1.image.oc1.us-chicago-1.aaaa"))
add("fb-placeholder", "resolve_fallback",
    dict(FB, fallback_id="ocid1.image.oc1.ap-singapore-1.xxxxxxxx"))
add("fb-empty", "resolve_fallback", dict(FB, fallback_id="  "))
add("fb-none", "resolve_fallback", dict(FB, fallback_id=None))
add("fb-region-case", "resolve_fallback", dict(FB, region="AP-SINGAPORE-1"))
add("fb-strip", "resolve_fallback", dict(FB, fallback_id=f"  {IMG}  "))

(HERE / "fixtures.json").write_text(
    json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "cases")
