#!/usr/bin/env python3
"""Reference oracle: run the spec package's tgbot/billing.py pure logic.

The spec module is loaded from $BILLING_SPEC (default:
../../spec/unzipped/tgbot/billing.py relative to this file). Its
imports (tgbot.config / tgbot.i18n / tgbot._secure_io / oci.instance)
are stubbed in sys.modules before loading, and CLI-touching functions
are fed fake cli objects, so no SDK/network/file IO runs.
profile_display_name stub is the identity (label fallback = profile).
"""
import importlib.util
import os
import sys
import types
from datetime import datetime, timezone


def _install_stubs():
    tgbot = types.ModuleType("tgbot")
    config = types.ModuleType("tgbot.config")
    config.DATA_DIR = "/tmp"
    config.PROFILES = []
    config.get_profile_config = lambda profile: {}
    config.profile_display_name = lambda profile: profile
    config.get_oci_client = lambda profile=None, region=None: None
    i18n = types.ModuleType("tgbot.i18n")
    i18n.t = lambda lang, key, **kw: key
    secure = types.ModuleType("tgbot._secure_io")
    secure.atomic_write_json = lambda *a, **k: None
    secure.ensure_dir_mode = lambda *a, **k: None
    tgbot.config = config
    tgbot.i18n = i18n
    oci = types.ModuleType("oci")
    instance = types.ModuleType("oci.instance")
    instance.list_instances = lambda cli, tenancy: []
    instance.stop_instance = lambda cli, iid: None
    oci.instance = instance
    sys.modules.update({
        "tgbot": tgbot,
        "tgbot.config": config,
        "tgbot.i18n": i18n,
        "tgbot._secure_io": secure,
        "oci": oci,
        "oci.instance": instance,
    })


def load_billing(spec_path=None):
    path = spec_path or os.environ.get("BILLING_SPEC") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "..", "spec", "unzipped", "tgbot", "billing.py")
    _install_stubs()
    spec = importlib.util.spec_from_file_location("billing_spec", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_now(req):
    text = req.get("now")
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class FakeCli:
    def __init__(self, result=None, region=None):
        self._result = result
        self.region = region

    def run(self, args):
        return self._result


def _classify(bill, req):
    regions = req.get("regions") or []
    by_region = {e["region"]: e for e in regions}
    stopped = []
    orig = (bill.bot_config.get_profile_config,
            bill.bot_config.get_oci_client, bill.fetch_mtd_cost,
            bill.list_subscribed_regions, bill.list_instances,
            bill.stop_instance)
    try:
        bill.bot_config.get_profile_config = lambda profile: {
            "compartment_id": "tenancy", "region": req.get("home_region")}
        bill.bot_config.get_oci_client = (
            lambda profile=None, region=None: region)
        bill.fetch_mtd_cost = lambda cli, tenancy, now=None: (0.0, "SGD")
        bill.list_subscribed_regions = (
            lambda cli, tenancy: [e["region"] for e in regions])

        def fake_list(region_cli, tenancy):
            entry = by_region[region_cli]
            if entry.get("error"):
                raise RuntimeError(entry["error"])
            return entry.get("instances") or []

        bill.list_instances = fake_list
        bill.stop_instance = lambda cli, iid: stopped.append(iid)
        res = bill.check_account_billing(
            "p", stop_paid=req.get("stop_paid", True))
    finally:
        (bill.bot_config.get_profile_config,
         bill.bot_config.get_oci_client, bill.fetch_mtd_cost,
         bill.list_subscribed_regions, bill.list_instances,
         bill.stop_instance) = orig
    return {
        "home_region": res["home_region"],
        "regions": res["regions"],
        "instances": res["instances"],
        "paid_running": res["paid_running"],
        "uncertain": res["uncertain"],
        "would_stop": stopped,
        "a1_ocpus": res["a1_ocpus"],
        "a1_mem": res["a1_mem"],
        "e2_count": res["e2_count"],
        "free_over": res["free_over"],
        "stop_paid": res["stop_paid"],
    }


def run_op(bill, req):
    op = req["op"]
    if op == "clean_region":
        return {"region": bill.clean_region(req.get("value"))}
    if op == "cross_region_reason":
        reason, reason_en = bill.cross_region_reason(
            req.get("shape"), req.get("region"), req.get("home_region"),
            over_quota=bool(req.get("over_quota")))
        return {"reason": reason, "reason_en": reason_en}
    if op == "unknown_home_reason":
        reason, reason_en = bill.unknown_home_reason(
            req.get("shape"), req.get("region"))
        return {"reason": reason, "reason_en": reason_en}
    if op == "is_protected_instance":
        inst = req.get("instance")
        protected = bill.is_protected_instance(inst)
        by = None
        if protected:
            by = "ocid" if (isinstance(inst, dict)
                            and inst.get("id") in bill.NEVER_STOP_OCIDS) \
                else "name"
        return {"protected": protected, "by": by}
    if op == "month_bounds":
        start, end = bill.month_bounds(parse_now(req), req.get("month"))
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        return {"start": start.strftime(fmt), "end": end.strftime(fmt)}
    if op == "parse_mtd_cost":
        cli = FakeCli({"data": {"items": req.get("items") or []}})
        total, currency = bill.fetch_mtd_cost(cli, "tenancy")
        return {"total": total, "currency": currency}
    if op == "parse_daily_costs":
        cli = FakeCli({"data": {"items": req.get("items") or []}})
        return {"daily": bill.fetch_daily_costs(
            cli, "tenancy", now=parse_now(req), month=req.get("month"))}
    if op == "usage_time_window":
        start, end = bill.usage_time_window(
            req.get("months", 3), now=parse_now(req))
        return {"start": start, "end": end}
    if op == "usage_currency":
        return {"currency": bill.usage_currency(
            req.get("items") or [], fallback=req.get("fallback") or "")}
    if op == "usage_total":
        items = req.get("items") or []
        return {
            "empty": not items,
            "total": sum(bill._to_float(i.get("computed-amount"))
                         for i in items),
            "currency": bill.usage_currency(items),
        }
    if op == "six_months_start":
        start = bill._six_months_start(parse_now(req))
        return {"start": start.strftime("%Y-%m-%dT%H:%M:%SZ")}
    if op == "to_float":
        return {"value": bill._to_float(req.get("value"))}
    if op == "normalize_invoices":
        cli = FakeCli({"data": {"items": req.get("items") or []}},
                      region="home")
        invoices, available = bill.fetch_invoices(
            cli, "tenancy", now=datetime(2026, 12, 24, tzinfo=timezone.utc))
        assert available
        return {"invoices": invoices,
                "has_unpaid": any(i.get("unpaid") for i in invoices)}
    if op == "is_invoice_unpaid":
        return {"unpaid": bill._is_invoice_unpaid(req.get("invoice") or {})}
    if op == "list_subscribed_regions":
        cli = FakeCli({"data": req.get("data") or []})
        return {"regions": bill.list_subscribed_regions(cli, "tenancy")}
    if op == "classify_instances":
        return _classify(bill, req)
    if op == "collect_billing_alert_records":
        records = bill.collect_billing_alert_records(
            req.get("results") or [], req.get("prev_state") or {},
            checked_at=req.get("checked_at"), labels=req.get("labels"),
            manual=bool(req.get("manual")))
        return {"records": records,
                "alerts": [r["message"] for r in records]}
    if op == "fmt_billing_alerts":
        return {"text": bill.fmt_billing_alerts(req.get("alerts") or [])}
    if op == "public_billing_report":
        return bill.public_billing_report(
            state=req.get("state") or {}, profiles=req.get("profiles") or [],
            labels=req.get("labels"))
    if op == "build_billing_state":
        return {"state": bill._build_billing_state(
            req.get("results") or [], req.get("prev_state") or {},
            req.get("alert_records") or [], req.get("checked_at"),
            manual=bool(req.get("manual")), profiles=req.get("profiles"))}
    raise ValueError(f"unknown op: {op}")


if __name__ == "__main__":
    print("library module; use tests/differential.py", file=sys.stderr)
