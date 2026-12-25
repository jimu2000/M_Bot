#!/usr/bin/env python3
"""Generate fixtures.json from batch56_pure_spec (synthetic values only)."""
import json
import pathlib

import batch56_pure_spec as spec

HERE = pathlib.Path(__file__).parent
CASES = []


def add(op, case_name, **inp):
    CASES.append({"op": op, "name": case_name, "input": inp,
                  "expected": spec.OPS[op](json.loads(json.dumps(inp)))})


CACHE = [["DEFAULT", "r1"], ["P2", "r1"], ["DEFAULT", "r2"]]
add("clear_bucket_cache", "all", cache=CACHE, profile=None)
add("clear_bucket_cache", "one", cache=CACHE, profile="DEFAULT")
add("clear_bucket_cache", "none-match", cache=CACHE, profile="PX")
add("clear_bucket_cache", "empty", cache=[], profile="DEFAULT")
add("clear_bucket_cache", "bad-cache", cache=None, profile="DEFAULT")
add("clear_bucket_cache", "odd-keys", cache=[["P2"], "x", []], profile="P2")

add("stream_upload", "ok", chunks=["abc", "de"])
add("stream_upload", "bytes", chunks=[[1, 2, 3], [4]])
add("stream_upload", "empty-stop", chunks=["abc", "", "de"])
add("stream_upload", "empty-first", chunks=["", "abc"])
add("stream_upload", "over", chunks=["aaaa", "bbbb"], limit=5)
add("stream_upload", "exact", chunks=["aaaaa"], limit=5)
add("stream_upload", "error-at", chunks=["a", "b", "c"], error_at=1)
add("stream_upload", "error-first", chunks=["a"], error_at=0)
add("stream_upload", "utf8", chunks=["中文"])
add("stream_upload", "custom", chunks=["ab"], limit=2097152, chunk_size=1024)
add("stream_upload", "none", chunks=None)
add("stream_upload", "over-mb", chunks=["x" * 10], limit=1048576)

BK = [{"name": "b1"}]
add("buckets_route", "cache-hit", profile=None, region=None, refresh=False,
    default_profile="DEFAULT", cli_region="r1",
    entry={"expires": 100, "buckets": BK}, monotonic=50, buckets=[])
add("buckets_route", "cache-expired", profile="P2", refresh=False,
    default_profile="DEFAULT", cli_region="r2",
    entry={"expires": 100, "buckets": []}, monotonic=100, buckets=BK)
add("buckets_route", "refresh", profile="P2", refresh=True,
    default_profile="DEFAULT", cli_region="r2",
    entry={"expires": 100, "buckets": []}, monotonic=50, buckets=BK)
add("buckets_route", "value-error", profile=None, refresh=True,
    default_profile="DEFAULT", cli_region="r1", entry=None, monotonic=0,
    buckets=None, error_kind="ValueError", error_text="bad profile")
add("buckets_route", "oci-error", profile="P2", refresh=True,
    default_profile="DEFAULT", cli_region="r1", entry=None, monotonic=0,
    buckets=None, error_kind="OCIError", error_text="boom")
add("buckets_route", "no-entry", profile="", refresh=False,
    default_profile="DEFAULT", cli_region=None, entry=None, monotonic=7,
    buckets=BK)

add("bucket_create_route", "ok", name="b1", profile=None,
    default_profile="DEFAULT", bucket={"name": "b1"})
add("bucket_create_route", "profile", name="b2", profile="P2",
    default_profile="DEFAULT", bucket={"name": "b2"})
add("bucket_create_route", "value-error", name="b", profile="P2",
    default_profile="DEFAULT", bucket=None,
    error_kind="ValueError", error_text="name taken")
add("bucket_create_route", "oci-error", name="b", profile=None,
    default_profile="DEFAULT", bucket=None,
    error_kind="OCIError", error_text="quota")

add("bucket_delete_route", "ok", bucket_name="b1", empty=True, profile=None,
    default_profile="DEFAULT")
add("bucket_delete_route", "not-empty", bucket_name="b1", empty=False,
    profile="P2", default_profile="DEFAULT")
add("bucket_delete_route", "error", bucket_name="b1", empty=None,
    profile="P2", default_profile="DEFAULT",
    error_kind="OCIError", error_text="busy")

add("objects_route", "ok", bucket_name="b1", objects=[{"name": "o1"}])
add("objects_route", "empty", bucket_name="b1", objects=[])
add("objects_route", "error", bucket_name="b1", objects=None,
    error_kind="ValueError", error_text="no bucket")

add("upload_route", "ok-name", bucket_name="b1", name="dir/o.txt",
    filename="o.txt", content_type="text/plain", result={"name": "dir/o.txt"},
    tmp_exists=True)
add("upload_route", "ok-filename", bucket_name="b1", name=None,
    filename="o.txt", content_type="", result={"name": "o.txt"},
    tmp_exists=False)
add("upload_route", "no-name", bucket_name="b1", name="", filename=None,
    content_type=None, result=None, tmp_exists=True)
add("upload_route", "too-big", bucket_name="b1", name="o", filename=None,
    content_type=None, result=None, tmp_exists=True,
    error_kind="ValueError", error_text="上传文件超过 100MB 上限")
add("upload_route", "value-error", bucket_name="b1", name="o", filename=None,
    content_type=None, result=None, tmp_exists=False,
    error_kind="ValueError", error_text="bad name")
add("upload_route", "oci-error", bucket_name="b1", name="o", filename=None,
    content_type=None, result=None, tmp_exists=True,
    error_kind="OCIError", error_text="denied")

add("object_delete_route", "ok", bucket_name="b1", object_name="dir/o.txt")
add("object_delete_route", "error", bucket_name="b1", object_name="o",
    error_kind="OCIError", error_text="gone")

add("truncate_output", "none", text=None)
add("truncate_output", "short", text="abc", limit=5)
add("truncate_output", "exact", text="abcde", limit=5)
add("truncate_output", "over", text="abcdef", limit=5)
add("truncate_output", "default", text="x" * 20001)
add("truncate_output", "unicode", text="中文中文", limit=2)
add("truncate_output", "zero", text="abc", limit=0)

add("batch_create", "ok", host_ids=["h1", "h2"], command="uptime",
    uuid_hex="abcdef0123456789", now=1700000000)
add("batch_create", "empty", host_ids=[], command="", uuid_hex="abc", now=None)
add("batch_create", "bad", host_ids=None, command=None, uuid_hex=None, now=0)

B1 = {"id": "b1", "command": "uptime", "host_ids": ["h1"], "status": "running",
      "cancel_requested": False, "results": {}, "created_at": 1,
      "stop_event": "<stop_event>"}
B2 = dict(B1, id="b2", status="done")
add("batch_get_cancel", "get", batches=[B1, B2], batch_id="b2", action="get")
add("batch_get_cancel", "get-missing", batches=[B1], batch_id="zz",
    action="get")
add("batch_get_cancel", "cancel-running", batches=[B1, B2], batch_id="b1",
    action="cancel")
add("batch_get_cancel", "cancel-done", batches=[B1, B2], batch_id="b2",
    action="cancel")
add("batch_get_cancel", "cancel-missing", batches=[], batch_id="b1",
    action="cancel")

add("batch_public_view", "full", batch=B1)
add("batch_public_view", "none", batch=None)
add("batch_public_view", "partial", batch={"id": "x"})

HOSTS = {"h1": "web", "h2": {"name": "db"}, "h3": "cache"}
OUT = {"h1": {"kind": "done", "exit": 0, "stdout": "ok\n", "stderr": ""},
       "h2": {"kind": "error", "error": "ssh boom"},
       "h3": {"kind": "done", "exit": 2, "stdout": "x" * 20001,
              "stderr": "warn"}}
RB = {"id": "b1", "command": "uptime", "host_ids": ["h1", "h2", "h3"],
      "status": "running", "cancel_requested": False, "results": {},
      "created_at": 1, "stop_event": "<stop_event>"}
add("run_batch", "mixed", batch=RB, hosts=HOSTS, outcomes=OUT, stop_at=None)
add("run_batch", "missing-host", batch=dict(RB, host_ids=["h1", "zz"]),
    hosts=HOSTS, outcomes=OUT, stop_at=None)
add("run_batch", "stop-mid", batch=RB, hosts=HOSTS, outcomes=OUT, stop_at=1)
add("run_batch", "stop-first", batch=RB, hosts=HOSTS, outcomes=OUT, stop_at=0)
add("run_batch", "cancelled-init", batch=dict(RB, cancel_requested=True),
    hosts=HOSTS, outcomes=OUT, stop_at=None)
add("run_batch", "dup-hosts", batch=dict(RB, host_ids=["h1", "h1"]),
    hosts=HOSTS, outcomes=OUT, stop_at=None)
add("run_batch", "dup-stop", batch=dict(RB, host_ids=["h1", "h1", "h2"]),
    hosts=HOSTS, outcomes=OUT, stop_at=2)
add("run_batch", "empty", batch=dict(RB, host_ids=[]), hosts={},
    outcomes={}, stop_at=None)
add("run_batch", "no-outcome", batch=dict(RB, host_ids=["h1"]),
    hosts=HOSTS, outcomes={}, stop_at=None)

add("batch_exec_route", "unavailable", available=False, confirm=True,
    host_ids=["h1"], command="uptime", batch_id="b1", username="admin")
add("batch_exec_route", "no-confirm", available=True, confirm=False,
    host_ids=["h1"], command="uptime", batch_id="b1", username="admin")
add("batch_exec_route", "no-hosts", available=True, confirm=True,
    host_ids=[], command="uptime", batch_id="b1", username="admin")
add("batch_exec_route", "too-many", available=True, confirm=True,
    host_ids=["h%d" % n for n in range(21)], command="uptime",
    batch_id="b1", username="admin")
add("batch_exec_route", "empty-command", available=True, confirm=True,
    host_ids=["h1"], command="  ", batch_id="b1", username="admin")
add("batch_exec_route", "blocked", available=True, confirm=True,
    host_ids=["h1"], command="rm -rf /", blocked="rm -rf", batch_id="b1",
    username="admin")
add("batch_exec_route", "missing", available=True, confirm=True,
    host_ids=["h1", "zz", "zz"], command="uptime", missing=["zz", "zz"],
    batch_id="b1", username="admin")
add("batch_exec_route", "ok", available=True, confirm=True,
    host_ids=["h1", "h2"], command="uptime", batch_id="b1",
    username="admin")
add("batch_exec_route", "ok-long", available=True, confirm=True,
    host_ids=["h1"], command="echo 'x' " + "y" * 300, batch_id="b1",
    username="admin")
add("batch_exec_route", "order-confirm-first", available=True, confirm=False,
    host_ids=[], command="", batch_id="b1", username="admin")

add("batch_get_route", "ok", batch=B1, batch_id="b1")
add("batch_get_route", "missing", batch=None, batch_id="zz")
add("batch_cancel_route", "running", batch=B1, batch_id="b1",
    username="admin")
add("batch_cancel_route", "done", batch=B2, batch_id="b2", username="admin")
add("batch_cancel_route", "missing", batch=None, batch_id="zz",
    username="admin")

add("batch_import_fallback", "ok", import_ok=True)
add("batch_import_fallback", "fallback", import_ok=False)
add("object_batch_body_defaults", "defaults")
add("object_batch_constants", "constants")

if __name__ == "__main__":
    (HERE / "fixtures.json").write_text(
        json.dumps(CASES, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(CASES), "fixtures")
