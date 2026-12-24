import itertools,os,subprocess,sys
sys.path.insert(0,os.path.join(os.path.dirname(__file__)))
from reference import decide
cases=[]
for uo,ro in [(0,1000),(2000,1000),(3000,700),(3000,1000),(3500,1000),(0,4000),(0,4001)]:
 for um,rm in [(0,6144),(18000,6144),(22000,6144)]:
  cases.append((uo,ro,4000,um,rm,24576,0,50,200))
for uv,rv in [(0,200),(150,50),(151,50),(190,20)]: cases.append((0,1000,4000,0,6144,24576,uv,rv,200))
cases+=[(0,0,4000,0,0,24576,0,0,200),(-1,1000,4000,0,1,24576,0,1,200),(0,1000,0,0,1,24576,0,1,200),
(0,1000,4000,0,-5,24576,0,1,200),(1000,2000,4000,10000,8000,24576,100,50,200),
(0,3000,4000,0,1,24576,0,1,200),(0,3600,4000,0,1,24576,0,1,200),(0,3599,4000,0,1,24576,0,1,200)]
seen=set();cases=[c for c in cases if not(c in seen or seen.add(c))]
exe=os.path.join(os.path.dirname(__file__),"..","target","debug","examples","cli");bad=0
for c in cases:
 exp=" ".join(map(str,decide(*c)))
 got=subprocess.check_output([exe]+list(map(str,c)),text=True).strip()
 if exp!=got: bad+=1;print("MISMATCH",c,exp,got)
print(f"differential {len(cases)-bad}/{len(cases)} passed");sys.exit(1 if bad else 0)
