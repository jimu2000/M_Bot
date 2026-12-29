
import itertools,os,subprocess,sys
HERE=os.path.dirname(os.path.abspath(__file__))
ROOT=os.path.dirname(HERE)
sys.path.insert(0,HERE)
from reference import decide
states=["stopped","starting","running","stopping","terminated","failed","unknown"]
actions=["start","stop","restart","terminate","reset"]
cases=[]
for s,a in itertools.product(states,actions): cases.append((s,a,0,1,0))
cases += [("running","terminate",1,1,0),("running","stop",1,0,0),("running","stop",1,1,0),("running","restart",1,0,0),("running","terminate",0,0,0),("starting","stop",0,1,1),("starting","stop",0,1,0),("stopped","terminate",1,1,0),("failed","terminate",0,1,0),("unknown","start",0,1,1)]
# dedup keep >=30 (35+extras)
seen=set();cases=[c for c in cases if not(c in seen or seen.add(c))]
exe=os.environ.get("INSTANCE_STATE_CLI",os.path.join(ROOT,"target","debug","examples","cli"))
if not os.path.isfile(exe):
    print(f"missing {exe}; build first: cargo build --example cli (in {ROOT})",file=sys.stderr);sys.exit(2)
bad=0
for s,a,p,c,f in cases:
 exp=" ".join(decide(s,a,bool(p),bool(c),bool(f)))
 got=subprocess.check_output([exe,s,a,str(p),str(c),str(f)],text=True).strip()
 if exp!=got: bad+=1;print("MISMATCH",s,a,p,c,f,exp,got)
print(f"differential {len(cases)-bad}/{len(cases)} passed")
sys.exit(1 if bad else 0)
