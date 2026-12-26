#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic only)."""
import copy
import itertools
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch118_pure_spec import OPS, PROVIDERS, METHODS

BASE = {
    "clouds_init_exports": {},
    "cloud_base_provider": {"config": {"region": "synthetic-1", "retries": 3}},
    "aws_provider": {"args_present": {"access_key_id": True},
                     "env": {"AWS_SECRET_ACCESS_KEY": True,
                             "AWS_REGION": "ap-southeast-1"}},
    "azure_provider": {"env": {"AZURE_SUBSCRIPTION_ID": True,
                               "AZURE_TENANT_ID": True,
                               "AZURE_CLIENT_ID": True,
                               "AZURE_CLIENT_SECRET": True}},
    "do_provider": {"token_present": True},
    "gcp_provider": {"args_present": {"credentials": True},
                     "project": "synthetic-project", "zone": "synthetic-zone-a"},
    "solusvm_provider": {"env": {"SOLUSVM_URL": True, "SOLUSVM_KEY": True,
                                 "SOLUSVM_HASH": True}},
    "virtfusion_provider": {"api_url_present": True,
                            "env": {"VIRTFUSION_API_TOKEN": True}},
    "cloud_provider_method": {"provider": "aws", "method": "list_instances",
                              "args_present": {"access_key_id": True,
                                               "secret_access_key": True}},
}

VARIANTS = [
    {},
    {"env": {}},
    {"kwargs": {}},
    {"args_present": {}},
    {"args_present": []},
    {"env": {"AWS_ACCESS_KEY_ID": True, "AWS_SECRET_ACCESS_KEY": True,
             "AWS_DEFAULT_REGION": "eu-west-1",
             "AZURE_SUBSCRIPTION_ID": True, "AZURE_TENANT_ID": True,
             "AZURE_CLIENT_ID": True, "AZURE_CLIENT_SECRET": True,
             "DIGITALOCEAN_TOKEN": True,
             "GOOGLE_APPLICATION_CREDENTIALS": True,
             "SOLUSVM_API_URL": True, "SOLUSVM_API_KEY": True,
             "SOLUSVM_API_HASH": True,
             "VIRTFUSION_URL": True, "VIRTFUSION_TOKEN": True}},
    {"kwargs": {"region": "synthetic-region", "project": "synthetic-project",
                "zone": "synthetic-zone-b", "timeout": 30, "retries": 2}},
    {"kwargs": {"api_token": "synthetic-fake", "client_secret": "synthetic-fake",
                "nested": {"password": "synthetic-fake", "note": "x"}}},
    {"config": {"api_key": "synthetic-fake", "items": [{"token": "synthetic-fake"}],
                "plain": [1, "two", None, True]}},
    {"config": None},
    {"config": "nope"},
    {"token_present": False},
    {"api_url_present": False},
    {"provider": "vf", "method": "quota"},
    {"provider": "unknown-cloud", "method": "list"},
    {"provider": "aws", "method": "unknown_method"},
    {"region": "  synthetic-region  ", "project": " synthetic-project ",
     "zone": ""},
]


def cases():
    out = []
    seen = set()

    def add(op, inp):
        key = (op, json.dumps(inp, sort_keys=True, ensure_ascii=False))
        if key in seen:
            return
        seen.add(key)
        out.append({"name": "%s-%d" % (op, len(out)), "op": op,
                    "input": copy.deepcopy(inp),
                    "expected": OPS[op](copy.deepcopy(inp))})

    for op, base in BASE.items():
        add(op, base)
        add(op, {})
        for variant in VARIANTS:
            merged = copy.deepcopy(base)
            merged.update(copy.deepcopy(variant))
            add(op, merged)
            add(op, variant)

    # per-provider presence/env/kwargs combinations
    op_of = {"aws": "aws_provider", "gcp": "gcp_provider",
             "azure": "azure_provider", "do": "do_provider",
             "solusvm": "solusvm_provider", "vf": "virtfusion_provider"}
    for p in PROVIDERS:
        op = op_of[p["key"]]
        secret_fields = [f for f in p["fields"] if f[1] == "secret"]
        for mask in range(1 << len(secret_fields)):
            args = {f[0]: bool(mask >> i & 1)
                    for i, f in enumerate(secret_fields)}
            add(op, {"args_present": args})
            add(op, {"args_present": [f[0] for i, f in enumerate(secret_fields)
                                      if mask >> i & 1]})
            env = {}
            for i, f in enumerate(secret_fields):
                if f[2]:
                    env[f[2][0]] = bool(mask >> i & 1)
            add(op, {"env": env})
            kwargs = {f[0] + "_present": bool(mask >> i & 1)
                      for i, f in enumerate(secret_fields)}
            add(op, {"kwargs": kwargs})
            kwargs_raw = {f[0]: ("synthetic-fake" if mask >> i & 1 else "")
                          for i, f in enumerate(secret_fields)}
            add(op, {"kwargs": kwargs_raw})
        # value fields / extras
        for extra in ({"region": "r1"}, {"region": ""}, {"project": "p1"},
                      {"zone": "z1"}, {"project": "p1", "zone": "z1"},
                      {"kwargs": {"extra": 1, "label": "synthetic"}},
                      {"kwargs": {"api_url": "", "api_token": ""}},
                      {"kwargs": {"api_url_present": True}},
                      {"token_present": True}, {"api_url_present": True},
                      {"env": {"AWS_REGION": "", "AWS_DEFAULT_REGION": "r2"}},
                      {"env": {"SOLUSVM_URL": "", "SOLUSVM_API_URL": True}},
                      {"env": {"VIRTFUSION_API_URL": "", "VIRTFUSION_URL": True}}):
            add(op, extra)

    # every provider x every method (canonical + short alias), configured + not
    aliases = ["base", "CloudProvider"] + [p["key"] for p in PROVIDERS] + \
              [p["display_name"] for p in PROVIDERS] + \
              [p["class_name"] for p in PROVIDERS] + \
              ["digitalocean", "virtfusion", " DO ", "Vf", "", "oci", None, 42]
    for provider in aliases:
        for canon, short, _t, _f in METHODS:
            add("cloud_provider_method", {"provider": provider, "method": canon})
            add("cloud_provider_method", {"provider": provider, "method": short})
    for provider in [p["key"] for p in PROVIDERS]:
        for canon, _s, _t, _f in METHODS:
            add("cloud_provider_method",
                {"provider": provider, "method": canon,
                 "token_present": True, "api_url_present": True,
                 "args_present": {"access_key_id": True,
                                  "secret_access_key": True,
                                  "credentials": True,
                                  "subscription_id": True, "tenant_id": True,
                                  "client_id": True, "client_secret": True,
                                  "api_url": True, "api_key": True,
                                  "api_hash": True, "api_token": True},
                 "project": "synthetic-project"})
    for bad_method in ["", "list_instance", "delete", None, 7, " LIST ", "Quota"]:
        add("cloud_provider_method", {"provider": "aws", "method": bad_method})

    # base config shapes
    for cfg in [{}, {"a": 1}, {"nested": {"deep": {"api_key": "synthetic-fake"}}},
                {"list": [1, [2, {"secret": "synthetic-fake"}]]},
                {"token_present": True}, {"access_key_id": "synthetic-fake"},
                {"credentials": ""}, {"name": "synthetic", "display_name": "Synthetic"}]:
        add("cloud_base_provider", {"config": cfg})
    return out


if __name__ == "__main__":
    all_cases = cases()
    pathlib.Path(__file__).with_name("fixtures.json").write_text(
        json.dumps(all_cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(all_cases), "fixtures")
