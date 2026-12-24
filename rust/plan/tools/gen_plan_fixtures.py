#!/usr/bin/env python3
"""Generate plan (region plans / presets) differential fixture.
Usage: gen_plan_fixtures.py <M_Bot-public> <out.tsv>
Extracts pure functions via ast from tgbot/config.py,
tgbot/boot_form.py, tgbot/handlers_extra.py; all data synthetic
(no real region_plans/presets values). File/clock/OCI are faked
in-memory so the Python logic itself produces expected outputs."""
import ast, json, os, sys, tempfile, types, pathlib
root = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2])

def load(path, names, ns):
    tree = ast.parse((root / path).read_text())
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), ns)
    return ns

def esc(s):
    if s is None: return "-"
    return str(s).replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n")

def enc_map(m):
    if not m: return "-"
    return ";".join(f"{k}={m[k]}" for k in sorted(m) if m[k] is not None)

def enc_val(v):
    if v is None: return "~"
    if v is True: return "true"
    if v is False: return "false"
    return str(v)

def enc_preset(p):
    if not p: return "-"
    return ";".join(f"{k}={enc_val(p[k])}" for k in sorted(p))

lines = []
tmp = tempfile.mkdtemp()

# ---- config.py: get_region_plan / _pick_subnet / save merge / TTL ----
plans_file = os.path.join(tmp, "region_plans.json")
written = {}
def fake_atomic(path, data, mode=None):
    written[path] = json.loads(json.dumps(data))
    pathlib.Path(path).write_text(json.dumps(data))
cfg = load("tgbot/config.py",
           {"get_region_plan", "_pick_subnet", "save_region_plan"},
           {"os": os, "json": json, "REGION_PLANS_FILE": plans_file,
            "atomic_write_json": fake_atomic})
SYNTH_PLANS = {
    "P1": {"r1": {"availability_domain": "tenA:R1-AD-1", "subnet_id": "sub-a",
                  "image_aarch64": "img-arm-1"},
           "r2": {"subnet_id": "sub-b"}},
    "P2": {"r1": {"subnet_id": "sub-c", "image_x86_64": "img-x86-2"}},
    "P3": "not-a-dict",
}
pathlib.Path(plans_file).write_text(json.dumps(SYNTH_PLANS))
enc_plans = "|".join(
    f"{p}@{r}:{enc_map(v)}" for p, by in SYNTH_PLANS.items()
    if isinstance(by, dict) for r, v in by.items())
for profile, region in [("P1", "r1"), ("P1", "r2"), ("P2", "r1"),
                        ("P1", "r9"), ("PX", "r1"), ("P3", "r1")]:
    got = cfg["get_region_plan"](profile, region)
    lines.append(f"lookup\t{enc_plans}\t{profile}\t{region}\t{enc_map(got)}")
# corrupt / missing file -> {}
pathlib.Path(plans_file).write_text("{broken")
lines.append(f"lookup\t-\tP1\tr1\t{enc_map(cfg['get_region_plan']('P1', 'r1'))}")
pathlib.Path(plans_file).write_text(json.dumps(SYNTH_PLANS))

merge_cases = [
    ({"subnet_id": "manual-sub"}, {"subnet_id": "disc-sub", "image_aarch64": "img-1"}),
    ({"subnet_id": ""}, {"subnet_id": "disc-sub"}),
    ({}, {"availability_domain": "tenA:R1-AD-1", "subnet_id": ""}),
    ({"image_x86_64": "manual-img"}, {}),
    ({"availability_domain": "tenA:R1-AD-1", "subnet_id": "s1"},
     {"availability_domain": "tenB:R1-AD-2", "ol_x86_64": "ol-1"}),
]
for i, (current, discovered) in enumerate(merge_cases):
    profile, region = f"M{i}", "r1"
    data = json.loads(pathlib.Path(plans_file).read_text())
    data[profile] = {region: dict(current)}
    pathlib.Path(plans_file).write_text(json.dumps(data))
    got = cfg["save_region_plan"](profile, region, dict(discovered))
    lines.append(f"merge\t{enc_map(current)}\t{enc_map(discovered)}\t{enc_map(got)}")

def subnet(state, name, sid, ad):
    return {"lifecycle-state": state, "display-name": name, "id": sid,
            "availability-domain": ad}
pick_cases = [
    [], [subnet("PROVISIONING", "public-a", "s1", "tenA:R1-AD-1")],
    [subnet("AVAILABLE", "private-a", "s1", "tenA:R1-AD-1")],
    [subnet("AVAILABLE", "private-a", "s1", "tenA:R1-AD-1"),
     subnet("AVAILABLE", "private-b", "s2", "tenA:R1-AD-2")],
    [subnet("AVAILABLE", "private-a", "s1", "tenA:R1-AD-1"),
     subnet("AVAILABLE", "Public-B", "s2", "tenA:R1-AD-2")],
    [subnet("AVAILABLE", "public-a", "s1", "tenA:R1-AD-1"),
     subnet("AVAILABLE", "public-b", "s2", "tenA:R1-AD-2")],
    [subnet("TERMINATED", "public-a", "s1", "tenA:R1-AD-1"),
     subnet("AVAILABLE", "private-b", "s2", "tenA:R1-AD-2")],
    [subnet("AVAILABLE", None, "s1", "tenA:R1-AD-1"),
     subnet("AVAILABLE", None, "s2", "tenA:R1-AD-2")],
]
for subs in pick_cases:
    enc = ",".join(":".join(esc(s[k]) for k in
                   ("lifecycle-state", "display-name", "id", "availability-domain"))
                   for s in subs) or "-"
    got = cfg["_pick_subnet"](subs)
    lines.append(f"pick\t{enc}\t{esc(got['id']) if got else '-'}")

for age, nonempty in [(0, True), (3599, True), (3600, True), (299, False),
                      (300, False), (10000, False)]:
    ttl = 3600 if nonempty else 300
    lines.append(f"ttl\t{age}\t{1 if nonempty else 0}\t{1 if age < ttl else 0}")

# discover_region_plan selection core with a fake OCI client
import logging
class FakeCli:
    def __init__(self, ads, subnets, ubuntu, ol):
        self.ads, self.subnets, self.ubuntu, self.ol = ads, subnets, ubuntu, ol
    def sdk_list_availability_domains(self, comp, region=None):
        return [{"name": a} for a in self.ads]
    def sdk_list_subnets(self, comp, region=None):
        return self.subnets
    def sdk_list_images(self, comp, operating_system=None,
                        operating_system_version=None, region=None):
        return self.ubuntu if operating_system == "Canonical Ubuntu" else self.ol
fake_instance = types.ModuleType("oci.instance")
def _arch(name):
    if not isinstance(name, str): return None
    n = name.lower()
    if "aarch64" in n or "arm64" in n: return "aarch64"
    if "x86_64" in n or "amd64" in n: return "x86_64"
    return None
fake_instance.image_arch_from_name = _arch
fake_oci_pkg = types.ModuleType("oci"); fake_oci_pkg.instance = fake_instance
sys.modules["oci"] = fake_oci_pkg; sys.modules["oci.instance"] = fake_instance
disc_ns = {"os": os, "json": json, "logger": logging.getLogger("gen"),
           "_pick_subnet": cfg["_pick_subnet"],
           "get_compartment_id": lambda p: "comp-synth"}
disc = load("tgbot/config.py", {"discover_region_plan"}, disc_ns)
def img(name, iid): return {"display-name": name, "id": iid}
disc_cases = [
    (["tenA:R1-AD-1"], [subnet("AVAILABLE", "public-a", "sub-a", "tenA:R1-AD-1")],
     [img("Ubuntu-24.04-aarch64", "u-arm"), img("Ubuntu-24.04-x86_64", "u-x86"),
      img("Ubuntu-22.04-aarch64", "u-arm-old")],
     [img("OL-9-aarch64", "ol-arm"), img("OL-9-amd64", "ol-x86")]),
    (["tenA:R1-AD-1", "tenA:R1-AD-2"],
     [subnet("AVAILABLE", "private-a", "s1", "tenA:R1-AD-1"),
      subnet("AVAILABLE", "private-b", "s2", "tenA:R1-AD-2")],
     [img("Ubuntu-24.04-arm64", "u-arm")], []),
    ([], [], [img("Ubuntu-24.04", "u-unknown"), img("Ubuntu-x86_64", "")], []),
    (["tenA:R1-AD-1"], [subnet("AVAILABLE", "public-a", "", "")], [], []),
]
for ads, subs, ubuntu, ol in disc_cases:
    cli = FakeCli(ads, subs, ubuntu, ol)
    disc_ns["get_oci_client"] = lambda p, r, cli=cli: cli
    got = disc["discover_region_plan"]("P1", "r1")
    picked = cfg["_pick_subnet"](subs)
    enc_sub = ("-".join([]) or ":".join(
        esc(picked[k]) for k in ("lifecycle-state", "display-name", "id",
                                 "availability-domain"))) if picked else "-"
    enc_ads = ",".join(ads) or "-"
    enc_imgs = lambda xs: ",".join(f"{i['display-name']}={i['id']}" for i in xs) or "-"
    lines.append(f"discovered\t{enc_sub}\t{enc_ads}\t{enc_imgs(ubuntu)}\t"
                 f"{enc_imgs(ol)}\t{enc_map(got)}")

# ---- boot_form.py ----
bf_ns = {
    "os": os,
    "AD_PLACEHOLDER": "xxxx:AP-SINGAPORE-1-AD-1",
    "SUBNET_PLACEHOLDER": "ocid1.subnet.oc1..xxxxxxxx",
    "SSH_KEYS_PLACEHOLDER": "/path/to/keys.pub",
    "IMAGE_PLACEHOLDER": "ocid1.image.oc1..xxxxxxxx",
    "IMAGE_IDS": {"aarch64": "env-img-arm", "x86_64": "env-img-x86"},
    "OL_IMAGE_IDS": {"aarch64": "env-ol-arm", "x86_64": "env-ol-x86"},
    "SHAPE_A1_FLEX": "VM.Standard.A1.Flex",
    "SHAPE_E2_MICRO": "VM.Standard.E2.1.Micro",
    "DISK_MIN_GB": 50, "DISK_MAX_GB": 200, "COUNT_MIN": 1, "COUNT_MAX": 10,
    "DELAY_MIN_SECONDS": 1, "DELAY_MAX_SECONDS": 3600,
    "PUBLIC_IP_MODE_EPHEMERAL": "ephemeral",
    "PUBLIC_IP_MODE_RESERVED_EXISTING": "reserved_existing",
    "PUBLIC_IP_MODE_RESERVED_NEW": "reserved_new",
    "PUBLIC_IP_MODES": ("ephemeral", "reserved_existing", "reserved_new"),
}
bf = load("tgbot/boot_form.py",
          {"get_deploy_defaults", "new_form", "resolve_shape", "resolve_arch",
           "_image_region", "resolve_image_id", "resolve_delay",
           "region_of_availability_domain", "deploy_region_mismatch",
           "validate_form", "form_from_preset"}, bf_ns)
# get_deploy_defaults imports get_region_plan/get_discovered from
# tgbot.config inside the function: fake that module.
fake_config = types.ModuleType("tgbot.config")
fake_tgbot = types.ModuleType("tgbot")
fake_tgbot.config = fake_config
sys.modules["tgbot"] = fake_tgbot
sys.modules["tgbot.config"] = fake_config
for k in ("MBOT_PLAN_AD", "MBOT_PLAN_SUBNET_ID", "MBOT_PLAN_SSH_KEYS_FILE"):
    os.environ.pop(k, None)

defaults_cases = [
    ({}, {}),
    ({"subnet_id": "plan-sub", "image_aarch64": "plan-img"}, {}),
    ({"subnet_id": "plan-sub"}, {"subnet_id": "disc-sub", "image_x86_64": "disc-img"}),
    ({"availability_domain": "", "ol_aarch64": "plan-ol"},
     {"availability_domain": "tenA:R1-AD-1", "ol_aarch64": "disc-ol",
      "ol_x86_64": "disc-ol-x"}),
    ({"image_aarch64": "plan-img"}, {"image_aarch64": "disc-img"}),
]
for plan, discovered in defaults_cases:
    fake_config.get_region_plan = lambda p, r, plan=plan: dict(plan)
    fake_config.get_discovered_region_plan = lambda p, r, d=discovered: dict(d)
    got = bf["get_deploy_defaults"](region="r1", profile="P1")
    lines.append(f"defaults\t{enc_map(plan)}\t{enc_map(discovered)}\t{enc_map(got)}")

for ad in ["tenA:AP-SINGAPORE-1-AD-1", "US-SANJOSE-1-AD-1", "tenA:R1-AD-12",
           "", None, "no-ad-here", "-AD-1", "tenA:lower-1-ad-1"]:
    lines.append(f"adregion\t{esc(ad)}\t{esc(bf['region_of_availability_domain'](ad))}")
for ad, region, profile in [
        ("tenA:R1-AD-1", "r1", "P1"), ("tenA:R1-AD-1", "r2", "P1"),
        ("tenA:R1-AD-1", "r2", None), (None, "r2", "P1"),
        ("tenA:R1-AD-1", None, "P1"), ("garbage", "r2", "P1")]:
    got = bf["deploy_region_mismatch"]({"availability_domain": ad}, region, profile)
    lines.append(f"mismatch\t{esc(ad)}\t{esc(region)}\t{esc(profile)}\t{esc(got)}")
for img in ["ocid1.image.oc1.r1.unique1", "ocid1.image.oc1..xxxxxxxx",
            "ocid1.subnet.oc1.r1.unique1", "plain", None,
            "ocid1.image.oc1.R2.unique1"]:
    lines.append(f"imageregion\t{esc(img)}\t{esc(bf['_image_region'](img))}")

deploy_full = {"availability_domain": "tenA:R1-AD-1", "subnet_id": "sub-a",
               "ssh_keys_file": "keys-file", "image_aarch64": "img-arm",
               "image_x86_64": "img-x86", "ol_aarch64": "ol-arm",
               "ol_x86_64": "ol-x86"}
deploy_bare = {"availability_domain": "tenA:R1-AD-1", "subnet_id": "sub-a"}
for os_v, cpu, deploy in [
        (None, "arm", deploy_full), ("ubuntu", "arm", deploy_full),
        ("ubuntu", "amd", deploy_full), ("centos", "arm", deploy_full),
        ("centos", "amd", deploy_bare), ("ubuntu", "arm", deploy_bare),
        ("custom-img-9", "amd", deploy_bare), ("ubuntu", None, deploy_full)]:
    img, err = bf["resolve_image_id"]({"os": os_v, "cpu": cpu}, dict(deploy))
    lines.append(f"resolveimage\t{esc(os_v)}\t{esc(cpu)}\t{enc_map(deploy)}\t"
                 f"{esc(img)}\t{esc(err)}")
for delays in [[], [20], [60, 5], [10, 30, 20], [7, 7]]:
    lo, hi = bf["resolve_delay"]({"delays": delays})
    enc = ",".join(map(str, delays)) or "-"
    lines.append(f"delay\t{enc}\t{esc(lo)}\t{esc(hi)}")

# validate_form: fake oci.dd_init key validator (accepts present key)
fake_dd = types.ModuleType("oci.dd_init")
fake_dd.validate_ssh_public_key = lambda text: text
fake_oci = types.ModuleType("oci"); fake_oci.dd_init = fake_dd
sys.modules["oci"] = fake_oci; sys.modules["oci.dd_init"] = fake_dd

def enc_form(f):
    keys = ["cpu", "os", "ocpus", "memory_gb", "disk_gb", "count",
            "public_ip_mode", "reserved_ip_id", "ssh_key", "root_login",
            "dd", "ssh_port", "ssh_public_key"]
    parts = [f"{k}={enc_val(f.get(k))}" for k in keys]
    parts.append("delays=" + (",".join(map(str, f.get("delays") or [])) or "-"))
    script = (f.get("script") or {}).get("content")
    parts.append(f"script={esc(script)}")
    return ";".join(parts)

base_form = {"cpu": "arm", "os": "ubuntu", "ocpus": 2, "memory_gb": 12,
             "disk_gb": 100, "count": 1, "public_ip_mode": "ephemeral",
             "delays": [20], "ssh_key": "none", "root_login": True,
             "dd": False, "script": None}
validate_cases = [
    (dict(base_form), deploy_full, None, None),
    ({**base_form, "cpu": None, "os": None, "ocpus": None,
      "memory_gb": None, "count": None}, deploy_full, None, None),
    ({**base_form, "cpu": "amd", "ocpus": None, "memory_gb": None},
     deploy_full, None, None),
    ({**base_form, "ocpus": 5, "memory_gb": 25}, deploy_full, None, None),
    ({**base_form, "disk_gb": 49, "count": 11}, deploy_full, None, None),
    ({**base_form, "public_ip_mode": "reserved_existing"},
     deploy_full, None, None),
    ({**base_form, "delays": [0, 9999]}, deploy_full, None, None),
    ({**base_form, "root_login": False}, deploy_full, None, None),
    ({**base_form, "script": {"content": "  #cloud-config\nx"}},
     deploy_full, None, None),
    ({**base_form, "dd": True, "root_login": False, "ssh_key": "use"},
     deploy_full, None, None),
    ({**base_form, "ssh_port": "70000"}, deploy_full, None, None),
    ({**base_form, "ssh_port": "abc"}, deploy_full, None, None),
    (dict(base_form), {"availability_domain": "xxxx:AP-SINGAPORE-1-AD-1",
                       "subnet_id": "ocid1.subnet.oc1..xxxxxxxx",
                       "image_aarch64": "img-arm"}, None, None),
    ({**base_form, "ssh_key": "use"}, deploy_bare, None, None),
    ({**base_form, "ssh_key": "paste"}, deploy_full, None, None),
    (dict(base_form), {**deploy_full, "availability_domain": "R1-AD-1"},
     None, None),
    (dict(base_form), deploy_full, "r2", "P1"),
    ({**base_form, "os": "centos"}, deploy_bare, None, None),
]
for form, deploy, region, profile in validate_cases:
    errs = bf["validate_form"](dict(form), dict(deploy),
                               region=region, profile=profile)
    lines.append(f"validate\t{enc_form(form)}\t{enc_map(deploy)}\t"
                 f"{esc(region)}\t{esc(profile)}\t{esc('|'.join(errs))}")

fake_config.get_region_plan = lambda p, r: {}
fake_config.get_discovered_region_plan = lambda p, r: {}
os.environ["MBOT_PLAN_AD"] = "tenA:R1-AD-1"
# form_from_preset reads deploy via get_deploy_defaults() (env based);
# pin env images to deploy_full values through IMAGE_IDS/OL_IMAGE_IDS.
bf_ns["IMAGE_IDS"] = {"aarch64": "img-arm", "x86_64": "img-x86"}
bf_ns["OL_IMAGE_IDS"] = {"aarch64": "ol-arm", "x86_64": "ol-x86"}
preset_cases = [
    {},
    {"shape": "VM.Standard.E2.1.Micro", "image_id": "img-x86", "count": 2},
    {"shape": "VM.Standard.A1.Flex", "image_id": "ol-arm", "ocpus": 4,
     "memory_gb": 24, "boot_volume_size_gbs": 200, "min_delay": 5,
     "max_delay": 60, "ssh_public_key": "ssh-ed25519 AAAA synth",
     "root_login": True, "assign_ipv6": True, "dd": True},
    {"cpu": "amd", "os": "centos", "shape": "VM.Standard.E2.1.Micro",
     "ssh_keys_file": "keys-file", "public_ip_mode": "reserved_existing",
     "reserved_ip_id": "rip-1", "reserved_ip_address": "addr-1",
     "reserved_ip_name": "rip-name", "install_security": False,
     "disable_password_login": False, "ssh_port": 2200,
     "startup_script": "echo hi", "min_delay": 20, "max_delay": 20},
    {"shape": "VM.Standard.A1.Flex", "image_id": "custom-img-9",
     "public_ip_mode": "bogus", "count": 0},
    {"shape": "VM.Standard.A1.Flex", "image_id": "img-arm",
     "min_delay": None, "max_delay": 30},
]
for preset in preset_cases:
    form = bf["form_from_preset"](dict(preset))
    got = {
        "cpu": form["cpu"], "os": form["os"], "ocpus": form["ocpus"],
        "memory_gb": form["memory_gb"], "disk_gb": form["disk_gb"],
        "count": form["count"],
        "delays": ",".join(enc_val(d) for d in form["delays"]) or "-",
        "ssh_key": form["ssh_key"], "ssh_public_key": form["ssh_public_key"],
        "root_login": form["root_login"],
        "public_ip_mode": form["public_ip_mode"],
        "reserved_ip_id": form["reserved_ip_id"],
        "reserved_ip_address": form["reserved_ip_address"],
        "reserved_ip_name": form["reserved_ip_name"],
        "public_ip": form["public_ip"], "ipv6": form["ipv6"],
        "dd": form["dd"], "install_security": form["install_security"],
        "disable_password_login": form["disable_password_login"],
        "ssh_port": form["ssh_port"],
        "script": (form["script"] or {}).get("content"),
    }
    lines.append(f"formpreset\t{enc_preset(preset)}\t"
                 f"{';'.join(f'{k}={enc_val(got[k])}' for k in sorted(got))}")

# ---- handlers_extra presets list core (fake file + fixed clock) ----
presets_file = os.path.join(tmp, "presets.json")
class FakeDateTime:
    @staticmethod
    def now(tz=None):
        class D:
            def isoformat(self): return "2026-01-01T00:00:00+00:00"
        return D()
he_ns = {"os": os, "json": json, "datetime": FakeDateTime,
         "timezone": types.SimpleNamespace(utc=None),
         "bot_config": types.SimpleNamespace(PRESETS_FILE=presets_file)}
he = load("tgbot/handlers_extra.py",
          {"load_presets", "save_preset", "update_preset", "delete_preset"},
          he_ns)
fake_secure = types.ModuleType("tgbot._secure_io")
fake_secure.atomic_write_json = fake_atomic
fake_secure.ensure_dir_mode = lambda p: None
sys.modules["tgbot._secure_io"] = fake_secure
fake_tgbot._secure_io = fake_secure

def enc_list(lst):
    return "|".join(enc_preset(p) for p in lst) or "-"

pathlib.Path(presets_file).write_text("{broken")
lines.append(f"presetload\tbroken\t{enc_list(he['load_presets']())}")
pathlib.Path(presets_file).write_text(json.dumps({"not": "list"}))
lines.append(f"presetload\tdict\t{enc_list(he['load_presets']())}")
pathlib.Path(presets_file).write_text(json.dumps([{"shape": "s1"}]))
lines.append(f"presetload\tlist\t{enc_list(he['load_presets']())}")
got = he["save_preset"]({"shape": "s2", "root_password": "synth-secret",
                         "count": 2})
lines.append(f"presetappend\t{enc_list(got)}")
got = he["update_preset"](0, {"shape": "s1b", "root_password": "x"})
lines.append(f"presetupdate\t0\t{enc_list(got)}")
got = he["update_preset"](9, {"shape": "nope"})
lines.append(f"presetupdate\t9\t{enc_list(got)}")
got = he["delete_preset"](-1)
lines.append(f"presetdelete\t-1\t{enc_list(got)}")
got = he["delete_preset"](1)
lines.append(f"presetdelete\t1\t{enc_list(got)}")

out.write_text("\n".join(lines) + "\n")
print(len(lines), "cases")
