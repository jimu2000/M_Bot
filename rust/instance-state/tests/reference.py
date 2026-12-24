
def decide(s,a,p,c,f):
 if s=="terminated": return ("deny",s,"terminal")
 if s=="unknown": return ("deny",s,"unknown_state")
 if p and a=="terminate": return ("deny",s,"protected")
 if p and a in("stop","restart") and not c: return ("deny",s,"protected_unconfirmed")
 if a=="terminate" and not c: return ("deny",s,"unconfirmed")
 m={("stopped","start"):("allow","starting","start"),("running","start"):("noop","running","already_running"),("starting","start"):("noop","starting","already_starting"),("failed","start"):("deny","failed","failed_needs_reset"),("stopping","start"):("deny","stopping","busy_stopping"),("running","stop"):("allow","stopping","stop"),("stopped","stop"):("noop","stopped","already_stopped"),("stopping","stop"):("noop","stopping","already_stopping"),("failed","stop"):("noop","failed","already_failed"),("running","restart"):("allow","stopping","restart_via_stop"),("stopped","restart"):("allow","starting","restart_from_stopped"),("starting","restart"):("deny","starting","busy"),("stopping","restart"):("deny","stopping","busy"),("failed","restart"):("deny","failed","failed_needs_reset"),("failed","reset"):("allow","stopped","reset_failed"),("stopped","reset"):("noop","stopped","already_stopped")}
 if (s,a)==("starting","stop"): return ("allow","stopping","force_stop_starting") if f else ("deny","starting","busy_starting")
 if a=="terminate": return ("allow","terminated","terminate")
 if a=="reset": return m.get((s,a),("deny",s,"reset_only_failed"))
 return m.get((s,a),("deny",s,"invalid"))
