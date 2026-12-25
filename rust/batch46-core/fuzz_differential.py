#!/usr/bin/env python3
"""Randomized differential: Rust binary vs Python spec."""
import copy
import json
import pathlib
import random
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch46_pure_spec import dispatch

HERE = pathlib.Path(__file__).parent
BIN = HERE / "target" / "release" / "mbot-batch46-core"
random.seed(46)
OPS = ["env_defaults", "read_secret", "persist_secret",
       "resolve_compartment", "env_compartments",
       "env_compartments_fallback", "effective_default_profile",
       "build_profiles", "profile_config", "region_label",
       "profile_needs_suffix", "profile_display_name"]
NAMES = ["DEFAULT", "ACCOUNT2", "ACCOUNT3", "prof-a", "prof-b", "prof-z",
         None, ""]
REGIONS = ["ap-singapore-1", "ap-seoul-1", "us-sanjose-1",
           "us-chicago-1", "eu-frankfurt-1", None, ""]
COMPS = ["comp-fake-a", "comp-fake-b", "ocid1.tenancy.oc1..xxxxxxxx",
         "", None]
VALUES = [None, 0, 1, False, True, "", "x", "1", "0"]


def rand_env():
    keys = ["MBOT_ADMIN_USER", "MBOT_ADMIN_NOTE",
            "MBOT_ADMIN_PASSWORD_HASH", "MBOT_CLARITY_ID",
            "MBOT_MATOMO_SITE_ID", "MBOT_MINILYTICS_ID", "MBOT_PANEL_NAME",
            "MBOT_CSRF_ENABLED", "MBOT_CAPTCHA_ENABLED",
            "MBOT_SCHEDULER_ENABLED", "MBOT_TRUSTED_PROXIES",
            "MBOT_MATOMO_URL", "MBOT_PANEL_URL",
            "MBOT_COMPARTMENT_prof-a", "MBOT_COMPARTMENT_DEFAULT",
            "MBOT_COMPARTMENT_", "OTHER"]
    pool = VALUES + ["203.0.113.1, ::1", "https://example.invalid/m/",
                     "https://example.invalid/p///", "comp-fake-a"]
    return {k: copy.deepcopy(random.choice(pool))
            for k in keys if random.random() < 0.4}


def rand_lines():
    pool = ["A=1", "MBOT_WEB_SECRET=", "MBOT_WEB_SECRET=fake-secret",
            "MBOT_WEB_SECRET='fake-quoted'", "MBOT_WEB_SECRET",
            "  MBOT_WEB_SECRET=  ", "MBOT_COMPARTMENT_prof-a=comp-fake-a",
            "MBOT_COMPARTMENT_ACCOUNT2='comp-fake-2'",
            "MBOT_COMPARTMENT_prof-b=", "MBOT_COMPARTMENT_=comp-fake-x",
            "MBOT_COMPARTMENT_prof-c", "", None, 1]
    return [copy.deepcopy(random.choice(pool))
            for _ in range(random.randint(0, 5))]


def rand_file_profiles():
    out = {}
    for name in NAMES[:6]:
        if random.random() < 0.5:
            prof = {}
            if random.random() < 0.8:
                prof["region"] = random.choice(REGIONS)
            if random.random() < 0.7:
                prof["tenancy"] = random.choice(COMPS)
            out[name] = prof
    return out


def rand_profiles():
    out = {}
    for name in ["prof-a", "prof-b", "prof-c", "DEFAULT"]:
        if random.random() < 0.6:
            out[name] = {"region": random.choice(REGIONS),
                         "compartment_id": random.choice(COMPS)}
    return out


def gen(op):
    if op == "env_defaults":
        return {"env": rand_env()}
    if op == "read_secret":
        return {"lines": random.choice([None, rand_lines()])}
    if op == "persist_secret":
        return {"lines": rand_lines(),
                "secret": random.choice(["fake-new", None, "", 1]),
                "exists": copy.deepcopy(random.choice(VALUES))}
    if op == "resolve_compartment":
        return {"name": random.choice(NAMES),
                "file_profiles": rand_file_profiles(),
                "env_value": random.choice(COMPS)}
    if op == "env_compartments":
        return {"lines": random.choice([None, rand_lines()])}
    if op == "env_compartments_fallback":
        return {"env": rand_env()}
    if op == "effective_default_profile":
        return {"profiles": rand_profiles()}
    if op == "build_profiles":
        env_comp = {}
        for name in NAMES[:6]:
            if random.random() < 0.5:
                env_comp[name] = random.choice(COMPS)
        return {"file_profiles": rand_file_profiles(),
                "env_compartments": env_comp}
    if op == "profile_config":
        return {"profiles": rand_profiles(),
                "profile": random.choice(NAMES),
                "default": random.choice(NAMES)}
    if op == "region_label":
        return {"region": random.choice(REGIONS + [1])}
    if op == "profile_needs_suffix":
        return {"profiles": rand_profiles(),
                "name": random.choice(NAMES)}
    if op == "profile_display_name":
        return {"profiles": rand_profiles(),
                "name": random.choice(NAMES),
                "count": random.choice([None, 0, 1, 2, 3, 2.5])}
    raise KeyError(op)


def main(rounds=100):
    fails = 0
    total = 0
    for _ in range(rounds):
        for op in OPS:
            inp = gen(op)
            expected = dispatch(op, copy.deepcopy(inp))
            payload = json.dumps(
                {"schema_version": 1, "op": op, "input": inp},
                ensure_ascii=False)
            proc = subprocess.run([str(BIN)], input=payload,
                                  capture_output=True, text=True, timeout=30)
            total += 1
            try:
                resp = json.loads(proc.stdout)
            except Exception:
                resp = {}
            if proc.returncode != 0 or resp.get("result") != expected:
                fails += 1
                print("FAIL", op, payload, proc.stdout.strip(),
                      "expected", expected)
    print(f"fuzz {total - fails}/{total} passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
