import json, pathlib, random, subprocess, sys, copy
base = pathlib.Path(__file__).parent
sys.path.insert(0, str(base))
import run_fixtures
BIN = base/"target/release/mbot-cost-guard-core"
random.seed(20261225)
SHAPES=["VM.Standard.A1.Flex","VM.Standard.E2.1.Micro","VM.Standard3.Flex",None]
REGIONS=["ap-singapore-1","ap-seoul-1",None," ap-singapore-1 ",""]
TIMES=["2026-01-01T00:00:00Z","2026-06-01T00:00:00Z","2025-06-01T00:00:00+00:00",None,"2026-03-01T12:00:00"]
def inst(i):
    r={"id":f"ocid1.instance.oc1..x{i}","display-name":random.choice(["main","extra",f"n{i}",None]),
       "shape":random.choice(SHAPES),"lifecycle-state":random.choice(["RUNNING","RUNNING","STOPPED"]),
       "time-created":random.choice(TIMES),"region":random.choice(REGIONS)}
    if random.random()<0.85:
        r["shape-config"]={"ocpus":random.choice([1,2,4,0.5,None]),"memory-in-gbs":random.choice([6,12,24,1,None])}
    if random.random()<0.5: r["public-ip"]=random.choice(["203.0.113.10","203.0.113.99"])
    if random.random()<0.2: r["home_region"]=random.choice(["ap-singapore-1",None])
    if random.random()<0.15: r["ip_unknown"]=True
    return r
def cfg():
    return {"enabled":random.choice([True,False]),"check_interval_hours":random.choice([1,2,6,24]),
      "action":random.choice(["alert_only","alert_stop"]),"scope":random.choice(["paid_only","include_free"]),
      "stop_order":random.choice(["downscale_delete","downscale_stop","stop_direct","downscale_only"]),
      "protected_last_downscale":random.choice([True,False]),"protected":random.choice([[],["main"],["203.0.113.10"]]),
      "thresholds":{"DEFAULT":1.0},"last_checked_at":random.choice([None,"2026-12-11T10:00:00+00:00","bad"]),
      "last_triggered_by_profile":random.choice([{},{"DEFAULT":{"month":"2026-12","cost":random.choice([1.0,"x",None]),"at":"2026-12-11T11:55:00+00:00","target_ids":["ocid1.instance.oc1..x0"]}}])}
def strip(v):
    if isinstance(v,dict): return {k:strip(x) for k,x in v.items() if k!="_record"}
    if isinstance(v,(list,tuple)): return [strip(x) for x in v]
    return v
fails=0; total=0
for trial in range(300):
    instances=[inst(i) for i in range(random.randint(0,6))]
    home=random.choice(["ap-singapore-1",None])
    classified=run_fixtures.dispatch("classify_instances",{"instances":copy.deepcopy(instances),"home_region":home})
    c=cfg()
    cases=[
      ("classify_instances",{"instances":instances,"home_region":home}),
      ("prioritize_targets",{"records":classified,"home_region":home}),
      ("select_stop_targets",{"classified":classified,"cfg":c,"home_region":home,"env_protected_ips":["203.0.113.10"],"never_stop_names":["extra"]}),
      ("protected_downscale_candidates",{"classified":classified,"cfg":c,"home_region":home}),
      ("cost_guard_due",{"cfg":c,"now":"2026-12-11T12:00:00+00:00"}),
      ("trigger_decision",{"cfg":c,"profile":"DEFAULT","now":"2026-12-11T12:00:00+00:00","cost":random.choice([0.5,1.0,2.5]),"classified":classified,"targets":classified[:2],"force":random.choice([True,False]),"home_region":home}),
    ]
    sel=run_fixtures.dispatch("select_stop_targets",copy.deepcopy(cases[2][1]))
    cases.append(("plan_cost_guard_downscale",{"classified":classified,"targets":sel["targets"],"protected":random.choice([True,False]),"home_region":home}))
    cases.append(("select_final_targets",{"classified":classified,"cfg":c,"initial_targets":sel["targets"],"home_region":home}))
    cases.append(("normalize_cost_guard",{"raw":random.choice([{},c,{"enabled":True},{"enabled":1,"check_interval_hours":"2","thresholds":{"DEFAULT":"0.12345"},"protected":[" a ","a",123,True,None],"records":list(range(60))},None,"x"]),"profiles":["DEFAULT","ACCOUNT2"]}))
    cases.append(("is_protected_instance",{"instance":instances[0] if instances else {},"cfg":c,"env_protected_ips":["203.0.113.99"],"never_stop_ocids":["ocid1.instance.oc1..x1"]}))
    for op,inp in cases:
        total+=1
        try:
            expected=strip(run_fixtures.dispatch(op,copy.deepcopy(inp)))
            expected=json.loads(json.dumps(expected))
            py_err=None
        except Exception as e:
            expected=None; py_err=f"{type(e).__name__}: {e}"
        req={"schema_version":1,"op":op,"input":inp}
        p=subprocess.run([str(BIN)],input=json.dumps(req),capture_output=True,text=True)
        try: resp=json.loads(p.stdout)
        except Exception: resp={}
        if py_err:
            if resp.get("ok") is True:
                fails+=1; print("PY-ERR/RUST-OK",trial,op,py_err)
            continue
        if resp.get("ok") is not True or strip(resp.get("result"))!=expected:
            fails+=1
            print("MISMATCH",trial,op)
            print(" input",json.dumps(inp)[:500])
            print(" exp",json.dumps(expected)[:500])
            print(" got",p.stdout[:500],p.stderr[:200])
            if fails>5: sys.exit(1)
print(f"fuzz {total-fails}/{total} matched, fails={fails}")
