#!/usr/bin/env python3
"""Reference oracle: run the spec package's oci/quota.py pure logic.

The spec module is loaded from $QUOTA_SPEC (default: ../../spec/oci/quota.py
relative to this file, i.e. the unpacked spec package next to quota-logic/).
A fake cli serves the request's instances/volumes, so no SDK/network runs.
"""
import importlib.util
import os
import sys


def load_quota(spec_path=None):
    path = spec_path or os.environ.get("QUOTA_SPEC") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "..", "spec", "oci", "quota.py")
    spec = importlib.util.spec_from_file_location("quota_spec", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeCli:
    def __init__(self, instances, volumes):
        self._instances = instances
        self._volumes = volumes

    def sdk_list_instances(self, compartment_id, region=None):
        return list(self._instances)

    def sdk_list_boot_volumes(self, compartment_id, region=None):
        return list(self._volumes)


def run_op(quota, req):
    cli = FakeCli(req.get("instances") or [], req.get("volumes") or [])
    op = req["op"]
    if op == "a1_usage":
        return quota.get_a1_usage(cli, "x", instances=req.get("instances") or [])
    if op == "e2_usage":
        return quota.get_e2_usage(cli, "x", instances=req.get("instances") or [])
    if op == "boot_volume_usage":
        return quota.get_boot_volume_usage(cli, "x", volumes=req.get("volumes") or [])
    if op == "free_tier_summary":
        return quota.get_free_tier_summary(
            cli, "x", instances=req.get("instances") or [],
            volumes=req.get("volumes") or [])
    if op == "a1_health_check":
        return quota.a1_health_check(cli, "x")
    if op == "check_a1_single_instance_cap":
        err = quota.check_a1_single_instance_cap(
            req.get("ocpus"), req.get("memory_gb"))
        return {"ok": err is None, "error": err}
    if op == "can_launch":
        ok, reason = quota.can_launch(
            cli, "x", req.get("shape") or "",
            ocpus=req.get("ocpus") or 0, memory_gb=req.get("memory_gb") or 0)
        return {"can_launch": ok, "reason": reason}
    if op == "can_launch_batch":
        ok, reason = quota.can_launch_batch(
            cli, "x", req.get("shape") or "",
            ocpus=req.get("ocpus") or 0, memory_gb=req.get("memory_gb") or 0,
            count=req.get("count", 1),
            boot_volume_size_gbs=req.get("boot_volume_size_gbs"))
        return {"can_launch": ok, "reason": reason}
    raise ValueError(f"unknown op: {op}")


if __name__ == "__main__":
    print("library module; use tests/differential.py", file=sys.stderr)
