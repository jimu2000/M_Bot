#!/usr/bin/env python3
"""batch33 pure spec: oci/boot_swap (VERSION 3.42). Synthetic disks only."""


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else None


def _num(v):
    if isinstance(v, bool):
        return int(v)
    return v if isinstance(v, (int, float)) else 0


def pick_attachment(instance_id, attachments):
    if not isinstance(attachments, list):
        attachments = []
    mine = [a for a in attachments if _get(a, "instance-id") == instance_id]
    for want in ("ATTACHED", "ATTACHING"):
        for a in mine:
            if _get(a, "lifecycle-state") == want:
                return a
    return None


def check_space(used, needed):
    remaining = 200 - _num(used)
    return [remaining >= _num(needed), remaining]


def wait_state_decision(state, targets, elapsed, timeout):
    if isinstance(targets, str):
        targets = [targets]
    elif not isinstance(targets, list):
        targets = []
    if state in targets:
        return ["done", state]
    if _num(elapsed) >= _num(timeout):
        ordered = sorted(str(t) for t in targets)
        return [False, f"等待实例进入 {ordered!r} 超时（{timeout} 秒），"
                       f"当前状态：{state}"]
    return ["wait", state]


def wait_attachment_decision(attachment, boot_id, elapsed, timeout):
    if (isinstance(attachment, dict)
            and attachment.get("boot-volume-id") == boot_id
            and attachment.get("lifecycle-state") == "ATTACHED"):
        return ["done", attachment]
    if _num(elapsed) >= _num(timeout):
        return [False, f"等待实例挂上启动盘 …{str(boot_id)[-4:]} "
                       f"超时（{timeout} 秒）"]
    return ["wait", attachment]


def replace_failed_message(exc, attached_id, old_id, new_id, state,
                           was_running, cleanup_ok):
    if attached_id == new_id:
        return [False, f"替换启动盘失败：{exc}。新盘已经挂上，实例状态未知，"
                       f"请在控制台检查后再操作。", False]
    note = "" if cleanup_ok else \
        "新建的启动盘（未挂载）删除失败，请手动删除以释放额度。"
    prior = "RUNNING" if was_running else "STOPPED"
    if attached_id == old_id and state == prior:
        return [False, f"替换启动盘失败：{exc}。OCI 已自动回滚："
                       f"实例恢复{prior}，旧盘仍在使用。{note}", True]
    return [False, f"替换启动盘失败：{exc}。回滚状态不明"
                   f"（实例当前状态：{state or '未知'}），"
                   f"请在控制台手动处理。{note}", False]


def precheck_restore(backup, backup_id, detail, instance_id, attachment,
                     used_gb):
    bstate = _get(backup, "lifecycle-state")
    if bstate != "AVAILABLE":
        return [False, f"备份「{_get(backup, 'display-name') or backup_id}」"
                       f"当前状态是 {bstate or '未知'}，"
                       f"只有 AVAILABLE 状态的备份才能恢复。"]
    dstate = _get(detail, "lifecycle-state")
    if dstate not in ("RUNNING", "STOPPED"):
        return [False, f"实例当前状态是 {dstate or '未知'}，"
                       f"只有运行中或已停止的实例才能恢复引导卷。"]
    if attachment is None:
        return [False, "找不到该实例当前挂载的启动盘，无法换盘。"]
    size = _get(backup, "size-in-gbs") or 0
    size = _num(size)
    remaining = 200 - _num(used_gb)
    if remaining < size:
        return [False, f"启动盘额度不足：还剩 {remaining}GB，"
                       f"新盘需要 {size}GB。请先删除不用的启动盘再恢复。"]
    name = _get(detail, "display-name") or str(instance_id)[-4:]
    return [True, {
        "was_running": dstate == "RUNNING",
        "ad": _get(detail, "availability-domain")
              or _get(backup, "availability-domain"),
        "name": name,
        "old_volume_id": _get(attachment, "boot-volume-id"),
        "size_gb": size,
        "volume_name": f"{name}-restored-boot-volume",
    }]


def state_timeout_message(was_running):
    target = "RUNNING" if was_running else "STOPPED"
    return [False, f"新启动盘已挂上，但实例 600 秒未回到{target} 状态，"
                   f"请在控制台检查。"]


def swap_constants():
    return {"detach": 300, "attach": 300, "replace": 900, "state": 600,
            "poll": 10, "suffix": "-restored-boot-volume"}


def dispatch(op, inp):
    g = inp.get
    if op == "pick_attachment":
        return pick_attachment(g("instance_id"), g("attachments"))
    if op == "check_space":
        return check_space(g("used"), g("needed"))
    if op == "wait_state_decision":
        return wait_state_decision(g("state"), g("targets"),
                                   g("elapsed"), g("timeout"))
    if op == "wait_attachment_decision":
        return wait_attachment_decision(g("attachment"), g("boot_id"),
                                        g("elapsed"), g("timeout"))
    if op == "replace_failed_message":
        return replace_failed_message(g("exc"), g("attached_id"),
                                      g("old_id"), g("new_id"), g("state"),
                                      g("was_running"), g("cleanup_ok"))
    if op == "precheck_restore":
        return precheck_restore(g("backup"), g("backup_id"), g("detail"),
                                g("instance_id"), g("attachment"),
                                g("used_gb"))
    if op == "state_timeout_message":
        return state_timeout_message(g("was_running"))
    if op == "swap_constants":
        return swap_constants()
    raise ValueError(op)
