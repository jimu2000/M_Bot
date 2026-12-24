import itertools,os,subprocess,sys
sys.path.insert(0,os.path.dirname(__file__))
from reference import decide
base=1767225600 # 2026-01-01 00:00 UTC
cases=[]
for enabled,last_off,interval,grace in itertools.product([0,1],[0,100,3600,7200,100000],[60,3600],[0,600]):
    cases.append((enabled,base+43200,0 if last_off==0 else base+43200-last_off,interval,480,0,1440,grace,0,0,0))
for w in [(0,60),(600,660),(0,1440),(1439,1440)]:
    for tz in [-720,0,480,840]: cases.append((1,base+43200,base+39600,3600,tz,w[0],w[1],600,0,0,0))
cases+=[(1,base,base-10,60,0,0,1440,0,3600,0,0),(1,base,base-3600,3600,0,0,1440,0,0,3,3),
(1,base,0,3600,0,0,1440,0,0,0,0),(2,base,0,3600,0,0,1440,0,0,0,0),(1,base,base+301,3600,0,0,1440,0,0,0,0),
(1,base,0,0,0,0,1440,0,0,0,0),(1,base,0,3600,999,0,1440,0,0,0,0),(1,base,0,3600,0,600,600,0,0,0,0),
(1,base+86340,base+82740,3600,0,0,1440,0,0,0,0)]
exe=os.path.join(os.path.dirname(__file__),"..","target","debug","examples","cli");bad=0
for c in cases:
    exp=" ".join(map(str,decide(*c)));got=subprocess.check_output([exe]+list(map(str,c)),text=True).strip()
    if exp!=got:bad+=1;print("MISMATCH",c,exp,got)
print(f"differential {len(cases)-bad}/{len(cases)} passed");sys.exit(1 if bad else 0)
