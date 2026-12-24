import random, subprocess, sys
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reference import decide
BIN=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','target','debug','examples','cli')
random.seed(20261225)
cases=[("example.com","www","A","1.2.3.4",300,"-",0,False),
 ("example.com","@","CNAME","x.example.net",300,"-",0,False),
 ("bad","www","A","1.2.3.4",300,"-",0,False)]
zones=["example.com","Example.COM.","sub.example.co.uk","localhost","-bad.com","example.c"]
names=["www","@","","api","-bad","www.example.com","_dmarc","a.b"]
types=["A","AAAA","CNAME","TXT","MX","SRV"]
contents={"A":["1.2.3.4","999.1.1.1","0.0.0.0","10.0.0.1","224.0.0.1"],
 "AAAA":["2001:db8::1","::1","2001:::1","fe80::1%eth0"],
 "CNAME":["Target.Example.NET.","bad","x.example.com"],
 "TXT":["v=spf1 -all",'bad"q',"hello world",""],
 "MX":["10 mail.example.com","0 mx.example.net.","99999 mail.example.com","mail.example.com"],
 "SRV":["x"]}
for _ in range(400):
    t=random.choice(types); c=random.choice(contents[t])
    cur=random.choice(["-",c,random.choice(contents[t])])
    cases.append((random.choice(zones),random.choice(names),t,c,
        random.choice([1,30,60,300,86400,90000]),cur,
        random.choice([0,60,300,600]),random.choice([True,False])))
bad=0
for z,n,t,c,ttl,cur,cttl,p in cases:
    exp=decide(z,n,t,c,ttl,cur,cttl,p)
    out=subprocess.run([BIN,z,n,t,c,str(ttl),cur,str(cttl),"1" if p else "0"],
                       capture_output=True,text=True).stdout.rstrip("\n").split("\t")
    got=tuple(out)
    if got!=exp:
        bad+=1; print("MISMATCH",(z,n,t,c,ttl,cur,cttl,p),"rust",got,"py",exp)
print(f"differential: {len(cases)-bad}/{len(cases)} match")
sys.exit(1 if bad else 0)
