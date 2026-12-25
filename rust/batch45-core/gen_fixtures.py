#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic data only)."""
import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch45_pure_spec import dispatch

SUPER = {"role": "super_admin", "label": "超级管理员",
         "low_privilege": False, "known": True}
IAM = {"role": "iam_admin", "label": "IAM 低权限管理员",
       "low_privilege": True, "known": True}
READONLY = {"role": "readonly", "label": "只读用户",
            "low_privilege": True, "known": False}
BOT = {"role": "bot_api", "label": "Bot API 用户",
       "low_privilege": True, "known": True}
REGIONS = {"prof-a": ["ap-singapore-1", "us-chicago-1"], "prof-b": []}
CACHE = [{"key": ["prof-a", "ap-singapore-1"], "client": "c1"},
         {"key": ["prof-b", "us-chicago-1"], "client": "c2"},
         {"key": ["prof-a", "us-chicago-1"], "client": "c3"},
         {"nokey": True}, "junk"]

CASES = [
    ("user-ok", "current_user_decision", {"username": "prof-a"}),
    ("user-empty", "current_user_decision", {"username": ""}),
    ("user-none", "current_user_decision", {"username": None}),
    ("user-zero", "current_user_decision", {"username": 0}),
    ("reauth-fresh", "recent_auth_decision",
     {"username": "prof-a", "fresh": True}),
    ("reauth-stale", "recent_auth_decision",
     {"username": "prof-a", "fresh": False}),
    ("reauth-nouser", "recent_auth_decision",
     {"username": None, "fresh": True}),
    ("reauth-fresh-1", "recent_auth_decision",
     {"username": "prof-a", "fresh": 1}),
    ("role-super", "actor_role_info",
     {"role": "super_admin", "actor": "actor-1", "failed": False}),
    ("role-iam", "actor_role_info",
     {"role": "iam_admin", "actor": "actor-1", "failed": False}),
    ("role-readonly", "actor_role_info",
     {"role": "readonly", "actor": None, "failed": False}),
    ("role-bot", "actor_role_info",
     {"role": "bot_api", "actor": "actor-1", "failed": False}),
    ("role-unknown", "actor_role_info",
     {"role": "custom_role", "actor": "", "failed": False}),
    ("role-failed", "actor_role_info",
     {"role": "super_admin", "actor": "actor-1", "failed": True}),
    ("role-none", "actor_role_info",
     {"role": None, "actor": None, "failed": None}),
    ("priv-super", "require_privileged", {"info": SUPER}),
    ("priv-iam", "require_privileged", {"info": IAM}),
    ("priv-readonly", "require_privileged", {"info": READONLY}),
    ("priv-bot", "require_privileged", {"info": BOT}),
    ("priv-nolabel", "require_privileged", {"info": {"role": "readonly"}}),
    ("priv-none", "require_privileged", {"info": None}),
    ("admin-super", "require_admin", {"info": SUPER}),
    ("admin-iam", "require_admin", {"info": IAM}),
    ("admin-readonly", "require_admin", {"info": READONLY}),
    ("admin-none", "require_admin", {"info": None}),
    ("cache-hit", "regions_cache_hit",
     {"regions": REGIONS, "at": 1000, "now": 4599}),
    ("cache-eq-ttl", "regions_cache_hit",
     {"regions": REGIONS, "at": 1000, "now": 4600}),
    ("cache-empty", "regions_cache_hit",
     {"regions": {}, "at": 1000, "now": 1001}),
    ("cache-none", "regions_cache_hit",
     {"regions": None, "at": 1000, "now": 1001}),
    ("cache-future", "regions_cache_hit",
     {"regions": REGIONS, "at": 2000, "now": 1000}),
    ("codes-basic", "region_codes",
     {"data": [{"region-name": "ap-singapore-1"},
               {"region-name": "us-chicago-1"}]}),
    ("codes-mixed", "region_codes",
     {"data": [{"region-name": ""}, {"other": 1}, "junk", None,
               {"region-name": "ap-seoul-1"}]}),
    ("codes-notlist", "region_codes", {"data": {"region-name": "x"}}),
    ("codes-none", "region_codes", {"data": None}),
    ("counts-basic", "region_counts", {"regions": REGIONS}),
    ("counts-mixed", "region_counts",
     {"regions": {"prof-a": ["r1"], "prof-b": "nope", "prof-c": None}}),
    ("counts-none", "region_counts", {"regions": None}),
    ("eff-region", "effective_region",
     {"region": "us-chicago-1", "home": "ap-singapore-1"}),
    ("eff-home", "effective_region",
     {"region": None, "home": "ap-singapore-1"}),
    ("eff-empty", "effective_region",
     {"region": "", "home": "ap-singapore-1"}),
    ("validate-ok", "validate_region",
     {"name": "prof-a", "region": "ap-singapore-1",
      "subs": ["ap-singapore-1", "us-chicago-1"]}),
    ("validate-unsub", "validate_region",
     {"name": "prof-a", "region": "eu-frankfurt-1",
      "subs": ["ap-singapore-1"]}),
    ("validate-noregion", "validate_region",
     {"name": "prof-a", "region": None, "subs": ["ap-singapore-1"]}),
    ("validate-nosubs", "validate_region",
     {"name": "prof-a", "region": "eu-frankfurt-1", "subs": []}),
    ("validate-subs-none", "validate_region",
     {"name": "prof-a", "region": "eu-frankfurt-1", "subs": None}),
    ("key-region", "client_key",
     {"name": "prof-a", "region": "us-chicago-1",
      "home": "ap-singapore-1"}),
    ("key-home", "client_key",
     {"name": "prof-a", "region": None, "home": "ap-singapore-1"}),
    ("clear-profile", "client_cache_clear",
     {"cache": CACHE, "profile": "prof-a"}),
    ("clear-all", "client_cache_clear", {"cache": CACHE, "profile": None}),
    ("clear-missing", "client_cache_clear",
     {"cache": CACHE, "profile": "prof-z"}),
    ("status-chain", "oci_status",
     {"kind": "AuthError", "chain": ["NotFoundError", "OCIError"]}),
    ("status-chain-order", "oci_status",
     {"kind": "NotFoundError", "chain": ["OCIError", "NotFoundError"]}),
    ("status-kind-only", "oci_status",
     {"kind": "RateLimitError", "chain": []}),
    ("status-unknown", "oci_status",
     {"kind": "WeirdError", "chain": ["WeirdError"]}),
    ("status-capacity", "oci_status",
     {"kind": "OutOfCapacityError", "chain": ["OutOfCapacityError"]}),
    ("err-basic", "error_response",
     {"message": "raw", "status": 500, "extra": None,
      "sanitized": "操作失败"}),
    ("err-extra", "error_response",
     {"message": "raw", "status": 403,
      "extra": {"code": "reauth_required"}, "sanitized": "需要重新认证"}),
    ("err-extra-override", "error_response",
     {"message": "raw", "status": None,
      "extra": {"ok": True, "error": "覆盖"}, "sanitized": "原错误"}),
    ("err-status-none", "error_response",
     {"message": "raw", "status": None, "extra": None, "sanitized": "x"}),
    ("sanitized-basic", "sanitized_error_response",
     {"status": 502, "fallback": "OCI 调用失败"}),
    ("sanitized-default", "sanitized_error_response",
     {"status": None, "fallback": None}),
    ("sanitized-empty", "sanitized_error_response",
     {"status": 400, "fallback": ""}),
    ("oci-err-exact", "oci_error_response",
     {"kind": "QuotaExceededError", "chain": ["OCIError"]}),
    ("oci-err-chain", "oci_error_response",
     {"kind": "SubError", "chain": ["SubError", "AuthError", "OCIError"]}),
    ("oci-err-notfound", "oci_error_response",
     {"kind": "NotFoundError", "chain": ["NotFoundError", "OCIError"]}),
    ("oci-err-unknown", "oci_error_response",
     {"kind": "WeirdError", "chain": ["WeirdError"]}),
    ("oci-err-none", "oci_error_response", {"kind": None, "chain": None}),
    ("constants", "deps_constants", {}),
]


def main():
    out = []
    for name, op, inp in CASES:
        out.append({"name": name, "op": op, "input": copy.deepcopy(inp),
                    "expected": dispatch(op, copy.deepcopy(inp))})
    path = pathlib.Path(__file__).parent / "fixtures.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    print(f"{len(out)} fixtures -> {path.name}")


if __name__ == "__main__":
    main()
