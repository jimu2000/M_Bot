def decide(uo,ro,lo,um,rm,lm,uv,rv,lv):
    vals=[uo,ro,lo,um,rm,lm,uv,rv,lv]
    if any(v<0 for v in vals) or lo<=0 or lm<=0 or lv<=0:
        return ("deny","invalid_input",0,lo-uo-ro,lm-um-rm,lv-uv-rv)
    if ro==0 and rm==0 and rv==0:
        return ("deny","empty_request",0,lo-uo,lm-um,lv-uv)
    after=[(uo+ro,lo,"ocpu"),(um+rm,lm,"memory"),(uv+rv,lv,"volume")]
    permille=max(a*1000//l for a,l,_ in after)
    heads=(lo-uo-ro,lm-um-rm,lv-uv-rv)
    for a,l,name in after:
        if a>l: return ("deny",f"quota_exceeded_{name}",permille,*heads)
    if permille>=900: return ("warn_allow","near_limit",permille,*heads)
    if permille>=750: return ("warn_allow","approaching_limit",permille,*heads)
    return ("allow","within_quota",permille,*heads)
