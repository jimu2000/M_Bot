def decide(enabled,now,last,interval,tz_off,wstart,wend,grace,min_gap,runs_today,max_runs):
    if enabled not in (0,1) or now<=0 or last<0 or interval<=0 or not(-720<=tz_off<=840) or not(0<=wstart<1440) or not(0<wend<=1440) or wstart>=wend or grace<0 or min_gap<0 or runs_today<0 or max_runs<0 or last>now+300:
        return ("skip","invalid_input",0,0)
    local=now+tz_off*60; day=local//86400; minute=(local%86400)//60
    midnight_next=(day+1)*86400-tz_off*60
    if enabled==0: return ("skip","disabled",0,0)
    if max_runs>0 and runs_today>=max_runs: return ("skip","daily_cap",midnight_next,0)
    if minute<wstart or minute>=wend:
        nxt=day*86400+wstart*60-tz_off*60
        if nxt<=now: nxt+=86400
        return ("wait","outside_window",nxt,0)
    if last==0: return ("run","first_run",now,0)
    due=last+interval; overdue=max(0,now-due)
    if now<due: return ("wait","not_due",due,0)
    if min_gap>0 and now-last<min_gap: return ("wait","min_gap",last+min_gap,overdue)
    if grace>0 and overdue>grace:
        nxt=due+((now-due+interval-1)//interval)*interval
        return ("skip","missed_beyond_grace",nxt,overdue)
    return ("run","catch_up" if overdue>0 else "due",now+interval,overdue)
