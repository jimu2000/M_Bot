#!/usr/bin/env python3
"""Reference oracle: load the spec package's tgbot/monitoring.py
(public v3.9) with stub tgbot.config / tgbot._secure_io, and run one
JSON-schema-v1 op against the original Python logic.

File-backed Python functions (load/save traffic guard, monitor rule
CRUD) run against a temp file seeded with the request's stored
document, so the oracle is the real Python code path, not a copy.
Remote-command builders and the IP-city lookup are deliberately not
exposed: the Rust module is decision logic only, no execution.
"""
import copy
import importlib.util
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_SPEC = os.path.join(
    os.path.dirname(ROOT), "spec", "unzipped", "tgbot", "monitoring.py")


def load_monitoring(spec_path=None):
    path = spec_path or os.environ.get("MONITORING_SPEC") or DEFAULT_SPEC
    # Stub the two tgbot imports monitoring.py needs at import/save time.
    tgbot = types.ModuleType("tgbot")
    config = types.ModuleType("tgbot.config")
    config.DATA_DIR = tempfile.mkdtemp(prefix="monitoring-oracle-")
    secure_io = types.ModuleType("tgbot._secure_io")

    def atomic_write_json(p, data, mode=0o600):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    secure_io.atomic_write_json = atomic_write_json
    secure_io.ensure_dir_mode = lambda p: os.makedirs(p, exist_ok=True)
    tgbot.config = config
    sys.modules.setdefault("tgbot", tgbot)
    sys.modules["tgbot.config"] = config
    sys.modules["tgbot._secure_io"] = secure_io
    spec = importlib.util.spec_from_file_location("spec_monitoring", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _now(req):
    return datetime.fromisoformat(req["now"])


def _seeded_file(data):
    fd, path = tempfile.mkstemp(prefix="monitoring-oracle-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return path


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_op(m, req):
    op = req["op"]
    try:
        return _run(m, op, req)
    except ValueError as e:
        return {"__error__": str(e)}


def _run(m, op, req):
    if op == "constants":
        return {
            "default_threshold_gb": m.TRAFFIC_GUARD_DEFAULT_THRESHOLD_GB,
            "preset_levels": [
                {"threshold_gb": t, "name": n, "action": a, "hint": h}
                for t, n, a, h in m.TRAFFIC_GUARD_PRESET_LEVELS],
            "threshold_presets": list(m.TRAFFIC_GUARD_THRESHOLD_PRESETS),
            "actions": list(m.TRAFFIC_GUARD_ACTIONS),
            "action_labels": dict(m.TRAFFIC_GUARD_ACTION_LABELS),
            "rate_limit": m.TRAFFIC_GUARD_RATE_LIMIT,
            "cooldown_hours": m.TRAFFIC_GUARD_COOLDOWN_HOURS,
            "keepalive_max_failures": m.KEEPALIVE_MAX_FAILURES,
            "ssl_remind_days": list(m.SSL_REMIND_DAYS),
            "rule_kinds": list(m.MONITOR_RULE_KINDS),
            "rule_kinds_all": list(m.MONITOR_RULE_KINDS_ALL),
            "rule_kind_labels": dict(m.MONITOR_RULE_KIND_LABELS),
            "rule_check_interval_minutes":
                m.MONITOR_RULE_CHECK_INTERVAL_MINUTES,
            "auto_stop_cooldown_hours": m.AUTO_STOP_COOLDOWN_HOURS,
            "auto_stop_warning": m.AUTO_STOP_WARNING,
        }
    if op == "fmt_threshold_gb":
        return {"text": m.fmt_threshold_gb(req.get("value"))}
    if op == "parse_custom_threshold_gb":
        return {"value": m.parse_custom_threshold_gb(req.get("text"))}
    if op == "traffic_guard_action_label":
        return {"label": m.traffic_guard_action_label(req.get("action"))}
    if op == "next_traffic_guard_action":
        return {"action": m.next_traffic_guard_action(req.get("action"))}
    if op == "normalize_traffic_guard_instance_ids":
        return {"instance_ids":
                m.normalize_traffic_guard_instance_ids(req.get("value"))}
    if op == "traffic_guard_in_scope":
        return {"in_scope": m.traffic_guard_in_scope(
            req.get("cfg"), req.get("instance_id"))}
    if op == "default_traffic_guard":
        return {"cfg": m.default_traffic_guard()}
    if op == "normalize_traffic_guard":
        return {"cfg": m._normalize_guard(req.get("data"))}
    if op == "traffic_guard_profiles":
        path = _seeded_file(req.get("data") or {})
        return {"profiles": m.traffic_guard_profiles(path=path)}
    if op == "load_traffic_guard":
        path = _seeded_file(req.get("data") or {})
        return {"cfg": m.load_traffic_guard(
            path=path, profile=req.get("profile"))}
    if op == "merge_save_traffic_guard":
        path = _seeded_file(req.get("data") or {})
        saved = m.save_traffic_guard(
            copy.deepcopy(req.get("cfg") or {}), path=path,
            profile=req.get("profile"))
        return {"stored": _read(path), "saved": saved}
    if op == "should_trigger_traffic_guard":
        return {"trigger": m.should_trigger_traffic_guard(
            req.get("cfg") or {}, req.get("used_gb"), now=_now(req))}
    if op == "record_traffic_guard_trigger":
        path = _seeded_file({})
        cfg = m.record_traffic_guard_trigger(
            copy.deepcopy(req.get("cfg") or {}), now=_now(req), path=path)
        return {"cfg": cfg}
    if op == "current_month_transfer_gb":
        return {"used_gb": m.current_month_transfer_gb(
            req.get("items"), now=_now(req))}
    if op == "parse_vnstat_monthly_gb":
        out = m.parse_vnstat_monthly_gb(req.get("json_text"), now=_now(req))
        if out is None:
            return {"rx_gb": None, "tx_gb": None}
        return {"rx_gb": out[0], "tx_gb": out[1]}
    if op == "normalize_keepalive":
        path = _seeded_file(req.get("data") or {})
        return {"cfg": m.load_keepalive(path=path)}
    if op == "normalize_keepalive_state":
        path = _seeded_file(req.get("data") or {})
        return {"state": m.load_keepalive_state(path=path)}
    if op == "keepalive_enabled_instances":
        return {"instances":
                sorted(m.keepalive_enabled_instances(req.get("cfg")))}
    if op == "keepalive_record_failure":
        state = copy.deepcopy(req.get("state") or {})
        count, gave_up = m.keepalive_record_failure(
            state, req.get("instance_id"))
        return {"state": state, "count": count,
                "gave_up_reached": gave_up}
    if op == "keepalive_record_success":
        state = copy.deepcopy(req.get("state") or {})
        m.keepalive_record_success(state, req.get("instance_id"))
        return {"state": state}
    if op == "keepalive_reset_instance":
        state = copy.deepcopy(req.get("state") or {})
        m.keepalive_reset_instance(state, req.get("instance_id"))
        return {"state": state}
    if op == "normalize_ssl_watch":
        path = _seeded_file(req.get("data") or {})
        return {"cfg": m.load_ssl_watch(path=path)}
    if op == "ssl_reminder_due":
        due, reminded = m.ssl_reminder_due(
            req.get("days_left"), req.get("reminded"))
        return {"due": due, "reminded": reminded}
    if op == "normalize_domain":
        return {"domain": m.normalize_domain(req.get("text"))}
    if op == "is_valid_domain":
        return {"valid": m.is_valid_domain(req.get("domain"))}
    if op == "monitor_rule_kind_label":
        return {"label": m.monitor_rule_kind_label(req.get("kind"))}
    if op == "next_monitor_rule_id":
        return {"id": m._next_monitor_rule_id(req.get("rules") or [])}
    if op == "normalize_monitor_rule":
        return {"rule": m._normalize_monitor_rule(
            req.get("raw"), rule_id=req.get("rule_id"))}
    if op == "normalize_monitor_rules":
        path = _seeded_file(req.get("data") or {})
        return {"rules": m.load_monitor_rules(path=path)["rules"]}
    if op == "add_monitor_rule":
        path = _seeded_file({"rules": req.get("rules") or []})
        fixed = _now(req)

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        real = m.datetime
        m.datetime = FakeDatetime
        try:
            rule = m.add_monitor_rule(
                copy.deepcopy(req.get("fields") or {}), path=path)
        finally:
            m.datetime = real
        return {"rule": rule, "rules": _read(path)["rules"]}
    if op == "update_monitor_rule":
        path = _seeded_file({"rules": req.get("rules") or []})
        rule = m.update_monitor_rule(
            req.get("rule_id"), copy.deepcopy(req.get("fields") or {}),
            path=path)
        rules = (_read(path)["rules"] if rule is not None
                 else m.load_monitor_rules(path=path)["rules"])
        return {"rule": rule, "rules": rules}
    if op == "delete_monitor_rule":
        path = _seeded_file({"rules": req.get("rules") or []})
        deleted = m.delete_monitor_rule(req.get("rule_id"), path=path)
        rules = (_read(path)["rules"] if deleted
                 else m.load_monitor_rules(path=path)["rules"])
        return {"deleted": deleted, "rules": rules}
    if op == "set_monitor_rule_enabled":
        path = _seeded_file({"rules": req.get("rules") or []})
        rule = m.set_monitor_rule_enabled(
            req.get("rule_id"), req.get("enabled"), path=path,
            acknowledged_capacity_risk=bool(
                req.get("acknowledged_capacity_risk")))
        rules = (_read(path)["rules"] if rule is not None
                 else m.load_monitor_rules(path=path)["rules"])
        return {"rule": rule, "rules": rules}
    if op == "record_monitor_rule_trigger":
        path = _seeded_file({})
        rules = m.record_monitor_rule_trigger(
            copy.deepcopy(req.get("rules") or []), req.get("rule_id"),
            now=_now(req), path=path)
        return {"rules": _read(path)["rules"]}
    if op == "monitor_rule_in_cooldown":
        return {"in_cooldown": m._monitor_rule_in_cooldown(
            req.get("rule") or {}, _now(req))}
    if op == "evaluate_monitor_rules":
        return {"actions": m.evaluate_monitor_rules(
            req.get("rules"), req.get("instances"),
            req.get("prev_states"), used_gb=req.get("used_gb"),
            now=datetime(2026, 12, 24, tzinfo=timezone.utc))}
    raise ValueError(f"unknown op in oracle: {op}")
