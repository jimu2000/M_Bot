#!/usr/bin/env python3
"""Regenerate tgroute fixture from public M_Bot (bot.py routes + keyboards menu).
Usage: gen_tgroute_fixtures.py <M_Bot-public> <out.tsv>"""
import ast, re, sys, pathlib
base = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2])
tree = ast.parse((base/"tgbot/bot.py").read_text()); routes=[]
for n in ast.walk(tree):
    if isinstance(n, ast.Call) and getattr(n.func,'id','')=='CallbackQueryHandler':
        pat=[ast.literal_eval(k.value) for k in n.keywords if k.arg=='pattern'][0]
        routes.append((ast.unparse(n.args[0]), pat))
kb=(base/"tgbot/keyboards.py").read_text()
items=ast.literal_eval('['+re.search(r'ORACLE_MENU_ITEMS = \[(.*?)\n\]',kb,re.S).group(1)+']')
def route(data):
    for h,p in routes:
        if re.search(p, data): return h
    return "-"
cases=["o:menu","o:boot","o:profiles","i:list","i:listx","i:noop","i:detail:0","i:start:3","i:terminate:2","i:bootbackup-del:1","i:bootbackup:1","i:dd:1","i:unknown:1","c:terminate:0","raninfo:retrieved","cip:2","x","xx","b:boot:e2","b:go","b:go:x","b:cpu:a1","b:load:0","b:edit:1","b:del:1","b:delok:1","bf:cpu:amd","bf:confirm","t:cancel:g1","t:filter:all","t:list","pr:acct:region-1","p:acct","q:acct:name","r:preset","v:noop","v:detail:0","v:volsize:0:100","bb:list","bb:mst:2","bb:msdel","sh:inst:0","sh:toggle-delbackup","bs:x","wd:toggle:0","ib:mst:0","ipv6_create:0","ip_create","ip_delete:0","u:list","domain:zone:abc","dom:list","bd:start:0","ba:toggle:1","ba:next","ba:action:start","g:toggle","cg:menu","mb:menu","mb:new:0","gfw:list","k:toggle:0","s:refresh","bark:test","em:list","fw:list","sg:go:0","tf:list","a1:audit","os:back","pl:toggle:p1","cl:restart:0","cmd:host:0","hk:yes","pk:list","px:list","ua:confirm","mh:go","mc:go","rs:menu","oci:confirm","adm:status","","m:menu","o:","i:detail:","i:detail:-1","unknown:1"]
lines=[f"route\t{c}\t{route(c)}" for c in cases]
for key,text in items:
    num=text.split(".")[0]
    lines.append(f"menu\t{num}\t{key}")
lines.append("menu\t13\t-"); lines.append("menu\t0\t-"); lines.append("menu\t56\t-")
out.write_text("\n".join(lines)+"\n")
print(len(lines),"cases")
