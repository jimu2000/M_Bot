#!/usr/bin/env python3
import json, pathlib, random, subprocess
from batch10_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
BIN = HERE/"target"/"release"/"mbot-batch10-core"
random.seed(42)
shapes = ["VM.Standard.A1.Flex","VM.Standard.E2.1.Micro","VM.Standard.X9.Flex","",None]
def inst():
    return {"name": random.choice(["vm1","a",None,""]),
            "public_ip": random.choice(["203.0.113.10",None,""]),
            "elapsed_seconds": random.choice([0,10,60.5,61.5,125.6,None]),
            "attempts": random.choice([1,3,None])}
def make(op):
    if op=="cpu_type_label": return {"shape": random.choice(shapes)}
    if op=="is_not_configured":
        return {"err": random.choice(["未配置","未开启","x","",None])}
    if op=="fmt_notify_outcome":
        return {"outcome": {"telegram": random.choice([True,False,None]),
                "bark": random.choice([True,False]),
                "errors": random.choice([[],["Telegram：e"],["Bark：e"],["z"]])}}
    if op=="fmt_paid_instance_alert":
        return {"profile_label":"甲","region_label":"新加坡","shape":random.choice(shapes),
                "instances":[inst() for _ in range(random.randint(0,3))],
                "home_region_code":random.choice(["h1",None]),
                "region_code":random.choice(["h1","r2",None])}
    if op=="fmt_boot_success":
        return {"profile_label":"甲","home_region_code":random.choice(["h1",None]),
                "shape":random.choice(shapes),"cpu_model":random.choice([None,"FakeCPU"]),
                "ocpus":random.choice([1,4]),"memory_gb":random.choice([1,24]),
                "disk_gb":random.choice([47,None]),
                "root_password":random.choice(["fake-pass",None]),
                "ssh_port":random.choice([2222,None]),"ssh_key_set":random.choice([True,False]),
                "region_code":random.choice(["h1","r2",None]),
                "region_label":random.choice(["新加坡","h1",None]),
                "instances":[inst() for _ in range(random.randint(0,3))],
                "dd":random.choice([True,False]),"cpu_unverified":random.choice([True,False])}
    return {"instance_name":random.choice(["vm1",None,""]),
            "public_ip":random.choice(["203.0.113.10",None]),
            "root_password":random.choice(["fake-pass",None]),
            "ssh_port":random.choice([2222,None,0]),
            "has_init_script":random.choice([True,False])}
ops = ["cpu_type_label","is_not_configured","fmt_notify_outcome",
       "fmt_paid_instance_alert","fmt_boot_success","fmt_dd_done"]
fails = total = 0
for _ in range(100):
    for op in ops:
        inp = make(op); total += 1
        expected = dispatch(op, inp)
        p = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30,
            input=json.dumps({"schema_version":1,"op":op,"input":inp}, ensure_ascii=False))
        try: got = json.loads(p.stdout).get("result")
        except Exception: got = None
        if p.returncode != 0 or got != expected:
            fails += 1; print("FAIL", op, inp, "got", got, "want", expected)
print(f"fuzz {total-fails}/{total} matched")
raise SystemExit(1 if fails else 0)
