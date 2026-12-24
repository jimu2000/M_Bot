import os, random, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reference import decide
BIN=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','target','debug','examples','cli')
random.seed(20261225)
cases=[("10.0.0.0/16",24,"-"),("8.8.0.0/16",24,"-"),("10.0.0.1/16",24,"-"),
 ("192.168.1.0/28",28,"192.168.1.0/28"),("10.0.0.0/16",31,"-"),("bad",24,"-")]
for _ in range(300):
    base=random.choice(["10.0.0.0/16","10.1.0.0/20","172.16.0.0/16","192.168.0.0/24","10.0.0.0/24","172.32.0.0/16"])
    req=random.randint(14,32)
    ex=[]
    for _ in range(random.randint(0,4)):
        ex.append(f"10.0.{random.randint(0,5)}.{random.choice([0,128])}/{random.choice([24,25,23])}")
    cases.append((base,req,",".join(ex) if ex else "-"))
bad=0
for vcn,req,ex in cases:
    exp=decide(vcn,req,ex)
    out=subprocess.run([BIN,vcn,str(req),ex],capture_output=True,text=True).stdout.split()
    got=(out[0],out[1],out[2],int(out[3]))
    if got!=exp:
        bad+=1; print("MISMATCH",vcn,req,ex,"rust",got,"py",exp)
print(f"differential: {len(cases)-bad}/{len(cases)} match")
sys.exit(1 if bad else 0)
