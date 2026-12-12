#!/usr/bin/env python3
"""流量看门狗设置路由（Oracle only）。

  - GET /api/monitor/rules：返回面板形状
    {monitorEnabled, autoOpenEnabled, rules, autoStopWarning}。
    rules 是三类规则的合并列表：
      * 流量守护（traffic_guard）：tgbot/monitoring.py 的
        traffic_guard.json 的投影，开关写回该配置；
      * 停机保活（keepalive）：keepalive.json 的投影，每实例一条，
        开关写回该配置（开启时清失败计数与停试标记，与 TG 菜单一致）；
      * 持久化规则（auto_stop / stop_notify）：monitor_rules.json
        里的行，支持增删改查与开关。
  - POST /api/monitor/rules：新增持久化规则（201）。
  - PUT /api/monitor/rules/{rule_id}：修改持久化规则。
  - DELETE /api/monitor/rules/{rule_id}：删除持久化规则。
  - POST /api/monitor/rules/{rule_id}/toggle：开关任意规则。

自动关机（auto_stop）规则：自愿开启、默认关闭。开启必须由用户
明确确认容量风险（acknowledged_capacity_risk=true，见
tgbot.monitoring.AUTO_STOP_WARNING）：实例关机后 A1 免费实例的容量
可能被 Oracle 回收，之后再开机可能要重新抢机。触发即关机，无二次
确认；动作是优雅停机（STOP），绝不终止/删除实例。流量守护原有的
notify / block / limit 动作保持不变（断网/限速，不断实例）。

规则引擎：复用 TG 侧每 10 分钟跑一次的 check_instances_job
（tgbot/handlers_extra.py），在该 job 内评估规则，不另起调度器。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from tgbot.monitoring import (
    AUTO_STOP_WARNING,
    add_monitor_rule,
    delete_monitor_rule,
    fmt_threshold_gb,
    load_keepalive,
    load_keepalive_state,
    load_monitor_rules,
    load_traffic_guard,
    normalize_traffic_guard_instance_ids,
    monitor_rule_kind_label,
    save_keepalive,
    save_keepalive_state,
    save_traffic_guard,
    set_monitor_rule_enabled,
    traffic_guard_action_label,
    update_monitor_rule,
)
from tgbot.monitoring import keepalive_reset_instance
from web.deps import error_response, get_current_user

router = APIRouter()


def _traffic_guard_rule(guard):
    """流量守护配置 → 面板规则（投影，id 固定为 traffic_guard）。"""
    return {
        "id": "traffic_guard",
        "kind": "traffic_guard",
        "kind_label": monitor_rule_kind_label("traffic_guard"),
        "enabled": bool(guard.get("enabled")),
        "name": "流量看门狗",
        "instance_id": None,
        "threshold_gb": guard.get("threshold_gb"),
        "action": guard.get("action") or "notify",
        "action_label": traffic_guard_action_label(guard.get("action")),
        "notify_enabled": bool(guard.get("notify_enabled", True)),
        "instance_ids": normalize_traffic_guard_instance_ids(
            guard.get("instance_ids")),
        "last_triggered": guard.get("last_triggered"),
        "source": "traffic_guard",
        "warning": None,
    }


def _keepalive_rule(instance_id, enabled):
    """停机保活每实例开关 → 面板规则（投影）。"""
    return {
        "id": f"keepalive:{instance_id}",
        "kind": "keepalive",
        "kind_label": monitor_rule_kind_label("keepalive"),
        "enabled": bool(enabled),
        "name": f"停机保活（…{instance_id[-4:]}）",
        "instance_id": instance_id,
        "threshold_gb": None,
        "action": None,
        "action_label": None,
        "last_triggered": None,
        "source": "keepalive",
        "warning": None,
    }


def _stored_rule(rule):
    """持久化规则 → 面板规则（带自动关机警告）。"""
    out = {
        "id": rule.get("id"),
        "kind": rule.get("kind"),
        "kind_label": monitor_rule_kind_label(rule.get("kind")),
        "enabled": bool(rule.get("enabled")),
        "name": rule.get("name"),
        "instance_id": rule.get("instance_id"),
        "threshold_gb": rule.get("threshold_gb"),
        "action": None,
        "action_label": None,
        "last_triggered": rule.get("last_triggered"),
        "source": "rules",
        "warning": (AUTO_STOP_WARNING
                    if rule.get("kind") == "auto_stop" else None),
    }
    if rule.get("kind") == "auto_stop":
        out["action_label"] = (
            f"流量超 {fmt_threshold_gb(rule.get('threshold_gb'))} 自动关机")
    return out


def get_monitor_rules(profile=None):
    """汇总监控开关与规则（读 tgbot 侧配置，读失败时按全部关闭处理）。"""
    try:
        guard = load_traffic_guard(profile=profile)
    except Exception:  # noqa: BLE001 - 配置损坏时降级为全关，不报错
        guard = {}
    try:
        keepalive = load_keepalive()
    except Exception:  # noqa: BLE001 - 同上
        keepalive = {}
    try:
        stored = load_monitor_rules()
    except Exception:  # noqa: BLE001 - 同上
        stored = {"rules": []}
    if not isinstance(guard, dict):
        guard = {}
    if not isinstance(keepalive, dict):
        keepalive = {}
    if not isinstance(stored, dict):
        stored = {"rules": []}
    auto_open = any(bool(value) for value in keepalive.values())
    monitor_enabled = bool(guard.get("enabled")) or auto_open
    rules = [_traffic_guard_rule(guard)]
    rules.extend(
        _keepalive_rule(instance_id, enabled)
        for instance_id, enabled in sorted(keepalive.items()))
    # 自动关机规则已下线：存量 auto_stop 不再展示/评估，避免与
    # 流量看门狗双重动作；停机通知保留。
    rules.extend(_stored_rule(rule) for rule in stored.get("rules") or []
                 if rule.get("kind") != "auto_stop")
    return {
        "monitorEnabled": monitor_enabled,
        "autoOpenEnabled": auto_open,
        "rules": rules,
        "trafficGuard": {
            "enabled": bool(guard.get("enabled")),
            "threshold_gb": guard.get("threshold_gb"),
            "action": guard.get("action") or "notify",
            "action_label": traffic_guard_action_label(
                guard.get("action")),
            "notify_enabled": bool(guard.get("notify_enabled", True)),
            "instance_ids": normalize_traffic_guard_instance_ids(
                guard.get("instance_ids")),
            "last_triggered": guard.get("last_triggered"),
            "profile": guard.get("profile") or profile or "DEFAULT",
        },
    }


@router.get("/api/monitor/rules")
def monitor_rules(profile: str = Query(default=None),
                  username: str = Depends(get_current_user)):
    """返回某租户监控规则（profile 缺省默认租户）。"""
    return {"ok": True, **get_monitor_rules(profile)}


class TrafficGuardBody(BaseModel):
    """流量看门狗设置：开关 / 阈值 / 阻断模式 / 通知 / 实例范围。

    instance_ids 留空 = 全部实例。动作只有 notify/block/limit，
    不关机、不删实例。
    """

    enabled: bool = False
    threshold_gb: float = 200
    action: str = "notify"
    notify_enabled: bool = True
    instance_ids: list = []
    profile: str = None


@router.put("/api/monitor/traffic-guard")
def update_traffic_guard(body: TrafficGuardBody,
                         username: str = Depends(get_current_user)):
    """保存流量看门狗设置（与机器人菜单 37 共用同一配置）。"""
    if body.action not in ("notify", "block", "limit"):
        return error_response("action 只能是 notify / block / limit",
                              status_code=400)
    try:
        threshold = float(body.threshold_gb)
    except (TypeError, ValueError):
        return error_response("threshold_gb 必须是正数", status_code=400)
    if threshold <= 0 or threshold != threshold or threshold in (
            float("inf"), float("-inf")):
        return error_response("threshold_gb 必须是正数", status_code=400)
    guard = load_traffic_guard(profile=body.profile)
    guard.update({
        "enabled": bool(body.enabled),
        "threshold_gb": int(threshold) if threshold.is_integer()
        else threshold,
        "action": body.action,
        "notify_enabled": bool(body.notify_enabled),
        "instance_ids": normalize_traffic_guard_instance_ids(
            body.instance_ids),
    })
    saved = save_traffic_guard(guard, profile=body.profile)
    return {"ok": True, "trafficGuard": {
        "enabled": bool(saved.get("enabled")),
        "threshold_gb": saved.get("threshold_gb"),
        "action": saved.get("action"),
        "action_label": traffic_guard_action_label(saved.get("action")),
        "notify_enabled": bool(saved.get("notify_enabled", True)),
        "instance_ids": saved.get("instance_ids") or [],
        "last_triggered": saved.get("last_triggered"),
        "profile": saved.get("profile"),
    }}


@router.post("/api/monitor/traffic-guard/apply-all")
def apply_traffic_guard_all(body: TrafficGuardBody,
                            username: str = Depends(get_current_user)):
    """一键应用到全部租户/全部实例：逐租户存配置、逐台下发单机设置。

    结果逐台回报成功/失败（未装脚本、无公网 IP、SSH 失败都单列），
    单台失败不中断其余。范围固定全部实例（instance_ids 清空）。
    """
    if body.action not in ("notify", "block", "limit"):
        return error_response("action 只能是 notify / block / limit",
                              status_code=400)
    try:
        threshold = float(body.threshold_gb)
    except (TypeError, ValueError):
        return error_response("threshold_gb 必须是正数", status_code=400)
    if threshold <= 0 or threshold != threshold or threshold in (
            float("inf"), float("-inf")):
        return error_response("threshold_gb 必须是正数", status_code=400)
    threshold = int(threshold) if threshold.is_integer() else threshold
    from web import config as web_config
    from web.routes.instances import list_all
    from tgbot.handlers_client import run_remote_command
    from tgbot.watchdog import apply_watchdog_settings_command
    from tgbot.cpu_model import host_for_ip
    web_config.reload_profiles()
    results = []
    for profile in list(web_config.PROFILES):
        guard = load_traffic_guard(profile=profile)
        guard.update({"enabled": bool(body.enabled),
                      "threshold_gb": threshold, "action": body.action,
                      "notify_enabled": bool(body.notify_enabled),
                      "instance_ids": []})
        save_traffic_guard(guard, profile=profile)
        try:
            payload = list_all(profile=profile, username=username)
            instances = payload.get("instances") or []
        except Exception as exc:  # noqa: BLE001 - 单租户失败不中断
            results.append({"profile": profile, "instance": None,
                            "ok": False, "message": f"查实例失败：{exc}"})
            continue
        if not instances:
            results.append({"profile": profile, "instance": None,
                            "ok": True, "message": "无运行中实例，配置已保存"})
        for inst in instances:
            name = inst.get("name") or inst.get("id")
            host = host_for_ip(inst.get("publicIp"), inst.get("id"))
            if host is None:
                results.append({"profile": profile, "instance": name,
                                "ok": False,
                                "message": "无公网 IP 或未配置 SSH 密钥"})
                continue
            try:
                code, out, err = run_remote_command(
                    host, apply_watchdog_settings_command(
                        threshold, body.action, body.notify_enabled))
                ok = code == 0 and "APPLIED" in (out or "")
                message = ("已应用" if ok else
                           ((err or out or "").strip().splitlines() or
                            ["下发失败"])[-1][:200])
            except Exception as exc:  # noqa: BLE001
                ok, message = False, str(exc)[:200]
            results.append({"profile": profile, "instance": name,
                            "ok": ok, "message": message})
    return {"ok": True, "results": results,
            "succeeded": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"])}


class RuleBody(BaseModel):
    """新增监控规则请求体。

    kind：auto_stop（流量超限自动关机）或 stop_notify（停机通知）。
    instance_id：目标实例 OCID，留空 = 全部实例。
    threshold_gb：auto_stop 必填，本月出站流量阈值（GB）。
    enabled：默认 False（自动关机默认关闭）；开启 auto_stop 时必须
    同时传 acknowledged_capacity_risk=true（已阅读容量风险警告）。
    """

    kind: str
    name: str = None
    instance_id: str = None
    threshold_gb: float = None
    enabled: bool = False
    acknowledged_capacity_risk: bool = False


class RuleUpdateBody(BaseModel):
    """修改监控规则请求体（只改传了的字段）。"""

    name: str = None
    instance_id: str = None
    threshold_gb: float = None
    enabled: bool = None
    acknowledged_capacity_risk: bool = None


class ToggleBody(BaseModel):
    """开关规则请求体。

    开启 auto_stop 规则时必须同时传 acknowledged_capacity_risk=true。
    """

    enabled: bool
    acknowledged_capacity_risk: bool = False


@router.post("/api/monitor/rules", status_code=201)
def create_monitor_rule(body: RuleBody,
                        username: str = Depends(get_current_user)):
    """新增持久化监控规则（流量守护/停机保活是投影，不能在这里新建）。"""
    fields = {
        "kind": body.kind,
        "name": body.name,
        "instance_id": body.instance_id,
        "threshold_gb": body.threshold_gb,
        "enabled": body.enabled,
        "acknowledged_capacity_risk": body.acknowledged_capacity_risk,
    }
    try:
        rule = add_monitor_rule(fields)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    return {"ok": True, "rule": _stored_rule(rule)}


@router.put("/api/monitor/rules/{rule_id}")
def update_monitor_rule_api(rule_id: str, body: RuleUpdateBody,
                            username: str = Depends(get_current_user)):
    """修改持久化监控规则（投影规则不能改，改开关请走 toggle）。"""
    if rule_id == "traffic_guard" or rule_id.startswith("keepalive:"):
        return error_response("流量守护 / 停机保活是已有配置的投影，"
                              "不能在这里修改，只能开关", status_code=400)
    fields = {key: value for key, value in {
        "name": body.name,
        "instance_id": body.instance_id,
        "threshold_gb": body.threshold_gb,
        "enabled": body.enabled,
        "acknowledged_capacity_risk":
            body.acknowledged_capacity_risk,
    }.items() if value is not None}
    try:
        rule = update_monitor_rule(rule_id, fields)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if rule is None:
        return error_response(f"监控规则不存在：{rule_id}", status_code=404)
    return {"ok": True, "rule": _stored_rule(rule)}


@router.delete("/api/monitor/rules/{rule_id}")
def delete_monitor_rule_api(rule_id: str,
                            username: str = Depends(get_current_user)):
    """删除持久化监控规则（投影规则不能删，只能关闭）。"""
    if rule_id == "traffic_guard" or rule_id.startswith("keepalive:"):
        return error_response("流量守护 / 停机保活是已有配置的投影，"
                              "不能删除，只能关闭", status_code=400)
    if not delete_monitor_rule(rule_id):
        return error_response(f"监控规则不存在：{rule_id}", status_code=404)
    return {"ok": True, "rule_id": rule_id}


@router.post("/api/monitor/rules/{rule_id}/toggle")
def toggle_monitor_rule(rule_id: str, body: ToggleBody,
                        username: str = Depends(get_current_user)):
    """开关规则：持久化规则写 monitor_rules.json；投影规则写回各自配置。"""
    if rule_id == "traffic_guard":
        guard = load_traffic_guard()
        guard["enabled"] = bool(body.enabled)
        saved = save_traffic_guard(guard)
        return {"ok": True, "rule": _traffic_guard_rule(saved)}
    if rule_id.startswith("keepalive:"):
        instance_id = rule_id[len("keepalive:"):]
        keepalive = load_keepalive()
        if instance_id not in keepalive:
            return error_response(f"停机保活实例不存在：{instance_id}",
                                  status_code=404)
        keepalive[instance_id] = bool(body.enabled)
        saved = save_keepalive(keepalive)
        if body.enabled:
            # 开启时清失败计数与停试标记，与 TG 菜单手动重开一致。
            state = load_keepalive_state()
            keepalive_reset_instance(state, instance_id)
            save_keepalive_state(state)
        return {"ok": True,
                "rule": _keepalive_rule(instance_id,
                                        saved.get(instance_id))}
    try:
        rule = set_monitor_rule_enabled(
            rule_id, body.enabled,
            acknowledged_capacity_risk=body.acknowledged_capacity_risk)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    if rule is None:
        return error_response(f"监控规则不存在：{rule_id}", status_code=404)
    return {"ok": True, "rule": _stored_rule(rule)}
