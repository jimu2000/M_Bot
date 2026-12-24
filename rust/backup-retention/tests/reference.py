"""Python reference implementing SPEC.md (extracted from M_Bot Python)."""
FREE_BACKUP_LIMIT = 5

def decide(inp):
    if inp.get("schema_version") != 1:
        raise ValueError("schema_version must be 1")
    paid = inp.get("paid") or False
    raw = inp.get("backup_type") or ""
    bt = raw.upper()
    if bt not in ("FULL", "INCREMENTAL"):
        raise ValueError(f"备份类型只能是 FULL 或 INCREMENTAL，收到：{raw}")
    limit = inp.get("limit", FREE_BACKUP_LIMIT)
    if limit is None:
        limit = FREE_BACKUP_LIMIT
    backups = inp["backups"]
    counted = [b for b in backups
               if b.get("lifecycle-state", b.get("state")) not in ("TERMINATED", "TERMINATING")]
    counted.sort(key=lambda b: b.get("time-created") or b.get("time_created") or "9999")
    count = len(counted)
    full = (not paid) and count >= limit
    def brief(b):
        return None if b is None else {
            "id": b.get("id"),
            "name": b.get("display-name", b.get("name")),
            "time_created": b.get("time-created", b.get("time_created"))}
    oldest = counted[0] if counted else None
    if paid:
        action, cand, reason = "create", None, "paid account: no free limit"
    elif not full:
        action, cand, reason = "create", None, f"free quota {count}/{limit} not full"
    elif bt != "FULL":
        action, cand = "refuse_incremental_full", None
        reason = (f"免费备份已满 {count}/{limit} 个，增量备份不能自动删最早"
                  "备份（会断链），请先手动删除不用的备份再创建。")
    elif oldest is None:
        action, cand, reason = "refuse_no_oldest", None, \
            "免费备份已满，但未找到可删除的最早备份，请手动清理。"
    else:
        action, cand = "delete_oldest_then_create_with_retry", oldest
        reason = f"free quota full {count}/{limit}: delete oldest, then create with retry"
    cleanup, blocked = [], []
    ret = inp.get("retention") or {}
    keep_latest, max_age = ret.get("keep_latest"), ret.get("max_age_seconds")
    protect = ret.get("protect_ids") or []
    if keep_latest is not None or max_age is not None:
        n = len(counted)
        for pos, b in enumerate(counted):
            if pos + 1 == n:
                continue
            reasons = []
            if keep_latest is not None and pos < n - max(keep_latest, 1):
                reasons.append("beyond_keep_latest")
            if (max_age is not None and b.get("created_epoch") is not None
                    and inp["now_epoch"] - b["created_epoch"] > max_age):
                reasons.append("older_than_max_age")
            if not reasons or b.get("id") in protect:
                continue
            chain = any((x.get("type") or "").upper() == "INCREMENTAL"
                        for x in counted[pos + 1:])
            entry = {**brief(b), "reasons": reasons, "chain_risk": chain}
            (blocked if chain else cleanup).append(entry)
    return {"schema_version": 1, "ok": True, "count": count,
            "limit": None if paid else limit, "full": full,
            "oldest": brief(oldest), "action": action,
            "delete_candidate": brief(cand),
            "cleanup_candidates": cleanup, "blocked_candidates": blocked,
            "reason": reason}
