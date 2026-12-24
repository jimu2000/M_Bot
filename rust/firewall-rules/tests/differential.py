#!/usr/bin/env python3
"""Differential: Rust binary vs original M_Bot oci/firewall.py."""
import json, subprocess, sys, types
# stub oci.client
oci = types.ModuleType("oci"); client = types.ModuleType("oci.client")
class OCIError(Exception): pass
client.OCIError = OCIError; oci.client = client
sys.modules["oci"] = oci; sys.modules["oci.client"] = client
import importlib.util
spec=importlib.util.spec_from_file_location("fw",__import__("os").path.join(__import__("os").path.dirname(__file__),"..","..","..","oci","firewall.py"))
fw=importlib.util.module_from_spec(spec); spec.loader.exec_module(fw)
validate_rule_input, describe_rule, SHARED_GROUP_WARNING = fw.validate_rule_input, fw.describe_rule, fw.SHARED_GROUP_WARNING

import os
BIN = os.path.join(os.path.dirname(__file__),"..","target","release","firewall-rules")
def ufw_ref(proto, lo, hi, source):
    if proto not in ("tcp","udp") or lo is None: return None
    ports = str(lo) if lo == hi else f"{lo}:{hi}"
    return f"ufw allow {ports}/{proto}" if source == "0.0.0.0/0" else f"ufw allow proto {proto} from {source} to any port {ports}"

CASES = [
 dict(protocol="tcp",port_min=22,port_max=22,source="0.0.0.0/0"),
 dict(protocol="TCP",port_min=9527,port_max=9527,source="203.0.113.10"),
 dict(protocol="tcp",port_min=8000,port_max=8010,source="203.0.113.0/24",description="web"),
 dict(protocol="udp",port_min=53,port_max=53,source="0.0.0.0/0"),
 dict(protocol="udp",port_min=10000,port_max=20000,source="198.51.100.0/25",stateless=True),
 dict(protocol="icmp",source="0.0.0.0/0",icmp_type=8,icmp_code=0),
 dict(protocol="icmp",source="203.0.113.0/24"),
 dict(protocol="icmp",source="0.0.0.0/0",icmp_type=3),
 dict(protocol="all",source="0.0.0.0/0",description="全部"),
 dict(protocol="tcp",port_min=1,port_max=65535,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=443,port_max=443,source="2001:db8::1"),
 dict(protocol="tcp",port_min=443,port_max=443,source="2001:db8:0:0::/32"),
 dict(protocol="tcp",port_min=22,port_max=22,source="203.0.113.99/24"),  # host bits masked
 dict(protocol="tcp",source="0.0.0.0/0",require_ports=False),
 dict(protocol="tcp",port_min=22,port_max=22,source=" 203.0.113.0/24 ",description="  SSH  "),
 dict(protocol="tcp",port_min=22,port_max=22,source="0.0.0.0/0",description="M_Bot 一键放行：22/tcp"),
 # errors
 dict(protocol="gre",port_min=1,port_max=1,source="0.0.0.0/0"),
 dict(protocol=None,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=0,port_max=22,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=22,port_max=65536,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=100,port_max=50,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=22,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min="22",port_max=22,source="0.0.0.0/0"),
 dict(protocol="tcp",port_min=True,port_max=22,source="0.0.0.0/0"),
 dict(protocol="icmp",port_min=22,port_max=22,source="0.0.0.0/0"),
 dict(protocol="icmp",source="0.0.0.0/0",icmp_type=256),
 dict(protocol="icmp",source="0.0.0.0/0",icmp_code=-1),
 dict(protocol="all",port_min=1,port_max=1,source="0.0.0.0/0"),
 dict(protocol="all",source="0.0.0.0/0",icmp_type=8),
 dict(protocol="tcp",port_min=22,port_max=22,source=""),
 dict(protocol="tcp",port_min=22,port_max=22,source="999.1.1.1"),
 dict(protocol="tcp",port_min=22,port_max=22,source="203.0.113.0/33"),
 dict(protocol="tcp",port_min=22,port_max=22,source="203.0.113.0/24",description="x"*256),
 dict(protocol="tcp",port_min=22,port_max=22,source="0.0.0.0/0",stateless="yes"),
 dict(protocol="udp",port_min=53,port_max=53,source="::/0"),
 dict(protocol="tcp",port_min=8080,port_max=8080,source="10.0.0.0/8",stateless=True,description="内网"),
]
fails=0
for i,c in enumerate(CASES):
    inp=dict(c); inp["schema_version"]=1
    r=subprocess.run([BIN],input=json.dumps(inp),capture_output=True,text=True)
    try: out=json.loads(r.stdout)
    except Exception: out={"ok":False,"error":r.stdout+r.stderr}
    kw={k:c.get(k) for k in ("port_min","port_max","source","description","icmp_type","icmp_code")}
    kw["stateless"]=c.get("stateless",False); kw["require_ports"]=c.get("require_ports",True)
    try:
        rule=validate_rule_input(c.get("protocol"),**kw); exp_err=None
    except Exception as e: rule=None; exp_err=str(e)
    if exp_err:
        ok = (not out.get("ok")) and r.returncode==2
        # error category must match key phrase
        if ok:
            for phrase in ["协议","端口","ICMP","全部协议","来源","描述","stateless"]:
                if phrase in exp_err and phrase not in out.get("error",""): ok=False
        print(i,"ERR", "OK" if ok else f"FAIL rust={out} py={exp_err}")
    else:
        proto=c["protocol"].lower()
        exp_ufw=ufw_ref(proto,kw["port_min"],kw["port_max"],rule["source"])
        ok = out.get("ok") and out["security_list_rule"]==rule and out["describe"]==describe_rule(rule) \
             and out["ufw_command"]==exp_ufw and out["shared_warning"]==SHARED_GROUP_WARNING \
             and json.loads(out["security_list_rule_text"])==rule
        print(i,"OK" if ok else f"FAIL rust={out} py={rule} desc={describe_rule(rule)} ufw={exp_ufw}")
    fails += 0 if ok else 1
print(f"{len(CASES)-fails}/{len(CASES)} passed")
sys.exit(1 if fails else 0)
