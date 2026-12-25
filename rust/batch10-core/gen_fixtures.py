#!/usr/bin/env python3
import json, pathlib
from batch10_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(op, inp): cases.append({"name": f"{op}-{len(cases)}", "op": op, "input": inp,
                                "expected": dispatch(op, inp)})
for s in ["VM.Standard.A1.Flex","VM.Standard.E2.1.Micro","VM.Standard.X9.Flex","",None]:
    add("cpu_type_label", {"shape": s})
for e in ["Bark 未配置","功能未开启","网络错误","",None,"未配置且未开启"]:
    add("is_not_configured", {"err": e})
for o in [{"telegram":True,"bark":True},
          {"telegram":False,"bark":False,"errors":["Telegram：超时","Bark：403"]},
          {"telegram":True,"errors":["Bark：失败"]},
          {"errors":[]}, {}, None,
          {"telegram":False,"bark":True,"errors":["其他错误"]}]:
    add("fmt_notify_outcome", {"outcome": o})
inst = [{"name":"vm1","public_ip":"203.0.113.10"},{"public_ip":None},{}]
add("fmt_paid_instance_alert", {"profile_label":"账号甲","region_label":"新加坡",
    "shape":"VM.Standard.X9.Flex","instances":inst,"home_region_code":"ap-singapore-1",
    "region_code":"ap-singapore-1"})
add("fmt_paid_instance_alert", {"profile_label":"账号甲","region_label":"东京",
    "shape":"VM.Standard.X9.Flex","instances":inst[:1],"home_region_code":"ap-singapore-1",
    "region_code":"ap-tokyo-1"})
add("fmt_paid_instance_alert", {"profile_label":"乙","region_label":"首尔","shape":"S",
    "instances":[],"home_region_code":None,"region_code":None})
base = {"profile_label":"账号甲","home_region_code":"ap-singapore-1",
        "shape":"VM.Standard.A1.Flex","cpu_model":None,"ocpus":4,"memory_gb":24,
        "disk_gb":47,"root_password":"fake-pass","ssh_port":2222,"ssh_key_set":True,
        "region_code":"ap-singapore-1","region_label":"新加坡",
        "instances":[{"name":"ARM_1","public_ip":"203.0.113.10","elapsed_seconds":125.6,"attempts":3}],
        "dd":False,"cpu_unverified":False}
add("fmt_boot_success", base)
add("fmt_boot_success", {**base,"disk_gb":None,"root_password":None,"ssh_port":None,
    "ssh_key_set":False,"cpu_model":"FakeCPU X1","dd":True,"cpu_unverified":True,
    "instances":[{"name":"ARM_1","public_ip":None,"elapsed_seconds":60.5,"attempts":1}]})
add("fmt_boot_success", {**base,"region_code":"ap-tokyo-1","region_label":"东京",
    "instances":[{"name":"a","public_ip":"203.0.113.1","elapsed_seconds":10,"attempts":2},
                 {"name":"b","public_ip":None,"elapsed_seconds":20.4,"attempts":5}]})
add("fmt_boot_success", {**base,"instances":[],"home_region_code":None,
    "region_code":"ap-singapore-1","region_label":"ap-singapore-1"})
add("fmt_boot_success", {**base,"shape":"VM.Standard.E2.1.Micro","ocpus":1,"memory_gb":1,
    "instances":[{"name":"AMD_1","public_ip":"203.0.113.2","elapsed_seconds":0,"attempts":1}]})
for args in [("vm1","203.0.113.10","fake-pass",2222,True),
             (None,None,None,None,False),
             ("vm2","203.0.113.11",None,22,False),
             ("vm3",None,"fake-pass2",None,True)]:
    add("fmt_dd_done", {"instance_name":args[0],"public_ip":args[1],
        "root_password":args[2],"ssh_port":args[3],"has_init_script":args[4]})
add("cpu_type_label", {"shape": "BM.Standard.A1.160"})
add("is_not_configured", {"err": "Telegram 未配置，已跳过"})
add("fmt_notify_outcome", {"outcome": {"telegram": 1, "bark": 0, "errors": ["Bark：x"]}})
add("fmt_boot_success", {**base, "instances": [
    {"name": "x", "public_ip": "203.0.113.3", "elapsed_seconds": 61.5, "attempts": 9}]})
add("fmt_dd_done", {"instance_name": "", "public_ip": "", "root_password": "",
    "ssh_port": 0, "has_init_script": False})
add("fmt_paid_instance_alert", {"profile_label": "丙", "region_label": "大阪",
    "shape": "S2", "instances": [{"name": "n"}], "home_region_code": "h1",
    "region_code": "h1"})
(HERE/"fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(cases), "fixtures")
