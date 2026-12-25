#!/usr/bin/env python3
"""notify pure logic spec (VERSION 3.42 zh), reconstructed. Fake values only."""
A1 = "VM.Standard.A1.Flex"
E2 = "VM.Standard.E2.1.Micro"

def cpu_type_label(shape):
    if shape == A1: return "ARM"
    if shape == E2: return "AMD"
    return shape or "未知"

def is_not_configured(err):
    err = err or ""
    return "未配置" in err or "未开启" in err

def fmt_notify_outcome(outcome):
    outcome = outcome if isinstance(outcome, dict) else {}
    errors = outcome.get("errors") or []
    def one(key, name):
        if outcome.get(key): return f"{name} 已发送"
        if any(isinstance(e, str) and e.startswith(f"{name}：") for e in errors):
            return f"{name} 发送失败"
        return f"{name} 未配置，已跳过"
    return f"通知：{one('telegram','Telegram')}，{one('bark','Bark')}"

def fmt_paid_instance_alert(profile_label, region_label, shape, instances,
                            home_region_code, region_code):
    home = home_region_code
    lines = [f"账号：{profile_label}" + (f"（home 区 {home}）" if home else "")]
    region = f"地区：{region_label}"
    if region_code and home and region_code != home:
        region += f"（{region_code}，跨区）"
    lines += [region, f"形状：{shape}（不在免费层内，会产生费用）", ""]
    for inst in instances or []:
        inst = inst if isinstance(inst, dict) else {}
        lines.append(f"• {inst.get('name') or '?'}：{inst.get('public_ip') or '获取中'}")
    lines += ["", "不需要请尽快停止或释放，避免持续扣费。"]
    return "\n".join(lines)

def fmt_boot_success(inp):
    inp = inp if isinstance(inp, dict) else {}
    home = inp.get("home_region_code")
    lines = ["🎉 恭喜，开机成功！",
             f"账号：{inp.get('profile_label')}" + (f"（home 区 {home}）" if home else ""),
             f"cpu类型：{inp.get('cpu_model') or cpu_type_label(inp.get('shape'))}",
             f"cpu数量：{inp.get('ocpus')} 核",
             f"内存大小：{inp.get('memory_gb')} GB",
             "硬盘选择：默认" if inp.get("disk_gb") is None else f"硬盘选择：{inp.get('disk_gb')} GB"]
    if inp.get("root_password"):
        lines.append(f"root密码：{inp.get('root_password')}")
    if inp.get("ssh_port") is not None:
        lines.append(f"SSH端口：{inp.get('ssh_port')}")
    lines.append("公钥：" + ("已设置" if inp.get("ssh_key_set") else "未设置"))
    rc, rl = inp.get("region_code"), inp.get("region_label")
    region_text = f"{rc}（{rl}）" if rc and rl and rc != rl else (rc or rl)
    if rc and home and rc != home:
        region_line = f"开机地区：{region_text}（跨区，账号 home 区 {home}，跨区硬盘收费，计算按租户免费总量判定）"
    else:
        region_line = f"开机地区：{region_text}"
    instances = inp.get("instances") or []
    def ip_line(inst):
        return f"ip：{inst.get('public_ip') or '获取中，稍后在实例列表查看'}"
    if len(instances) == 1:
        inst = instances[0] if isinstance(instances[0], dict) else {}
        lines += ["开机数量：第 1/1 个", f"实例：{inst.get('name')}",
                  f"花费时间：{round(inst.get('elapsed_seconds') or 0)} 秒",
                  f"抢机次数：{inst.get('attempts')} 次", region_line, ip_line(inst)]
    else:
        lines.append(region_line)
        total = len(instances)
        for i, inst in enumerate(instances, 1):
            inst = inst if isinstance(inst, dict) else {}
            lines += ["", f"第 {i}/{total} 个：{inst.get('name')}", ip_line(inst),
                      f"花费时间：{round(inst.get('elapsed_seconds') or 0)} 秒",
                      f"抢机次数：{inst.get('attempts')} 次"]
    lines.append("正在 DD，完成后会再通知" if inp.get("dd") else "可以正常登录了")
    if inp.get("cpu_unverified"):
        lines.append("⚠️ CPU 未验明，请人工核对")
    if inp.get("root_password"):
        lines.append("注意📢：root密码已在上面给出并已保存到凭据库；登录后请立即修改密码")
    return "\n".join(lines)

def fmt_dd_done(instance_name, public_ip, root_password, ssh_port, has_init_script):
    lines = ["🔄 DD 完成！", f"实例：{instance_name or '?'}",
             f"IP：{public_ip or '获取中，稍后在实例列表查看'}"]
    if root_password:
        lines.append(f"root密码：{root_password}")
    if ssh_port is not None:
        lines.append(f"SSH端口：{ssh_port}")
    lines.append("可以正常登录了")
    if has_init_script:
        lines.append("初始化脚本开始执行，完成后会再通知")
    return "\n".join(lines)

def dispatch(op, inp):
    inp = inp or {}
    if op == "cpu_type_label": return cpu_type_label(inp.get("shape"))
    if op == "is_not_configured": return is_not_configured(inp.get("err"))
    if op == "fmt_notify_outcome": return fmt_notify_outcome(inp.get("outcome"))
    if op == "fmt_paid_instance_alert":
        return fmt_paid_instance_alert(inp.get("profile_label"), inp.get("region_label"),
            inp.get("shape"), inp.get("instances"), inp.get("home_region_code"),
            inp.get("region_code"))
    if op == "fmt_boot_success": return fmt_boot_success(inp)
    if op == "fmt_dd_done":
        return fmt_dd_done(inp.get("instance_name"), inp.get("public_ip"),
            inp.get("root_password"), inp.get("ssh_port"), inp.get("has_init_script"))
    raise KeyError(op)
