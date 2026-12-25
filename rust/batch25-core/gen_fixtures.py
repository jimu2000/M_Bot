#!/usr/bin/env python3
import json, pathlib
from batch25_pure_spec import dispatch
HERE = pathlib.Path(__file__).parent
cases = []
def add(name, op, inp):
    cases.append({"name": name, "op": op, "input": inp,
                  "expected": dispatch(op, inp)})

A = "ocid1.user.oc1..fakeadmin1"
B = "ocid1.user.oc1..fakeuser22"
# capability_dict
add("cap-full", "capability_dict", {"caller": A, "role": "super_admin",
    "is_admin": True, "can_manage": True, "can_list": True,
    "can_billing": True, "known": True, "source": "protected_list",
    "groups": ["Operators", "Administrators", "Operators"]})
add("cap-low", "capability_dict", {"caller": B, "role": "readonly",
    "is_admin": False, "can_manage": False, "can_list": True,
    "can_billing": False, "known": True, "source": "probes", "groups": []})
add("cap-no-caller", "capability_dict", {"caller": None, "role": None,
    "source": "unknown"})
add("cap-short-caller", "capability_dict", {"caller": "abc", "role": "x",
    "is_admin": 1, "source": "s", "groups": None})
add("cap-four-caller", "capability_dict", {"caller": "abcd", "role": "x",
    "source": "s"})
add("cap-five-caller", "capability_dict", {"caller": "abcde", "role": "x",
    "can_manage": "yes", "source": "s", "groups": ["b", "a", "b", 1]})
add("cap-groups-nonlist", "capability_dict", {"caller": A, "role": "r",
    "source": "s", "groups": "Administrators"})

# detect_capability
def det(name, **kw):
    base = {"actor": B, "role": "readonly", "protected": [A],
            "list_corrupt": False, "bootstrap": False, "has_cli": True,
            "tenancy": "ocid1.tenancy.oc1..fake", "can_list": True,
            "groups": []}
    base.update(kw)
    add(name, "detect_capability", base)
det("detect-actor-none", actor=None)
det("detect-actor-blank", actor="  ")
det("detect-actor-nonstring", actor=123)
det("detect-corrupt", list_corrupt=True)
det("detect-corrupt-bootstrap", protected=[], list_corrupt=True, bootstrap=True)
det("detect-empty-no-bootstrap", protected=[])
det("detect-empty-bootstrap", protected=[], bootstrap=True)
det("detect-protected-hit", actor=A)
det("detect-protected-spaces", actor=" " + A + " ")
det("detect-no-cli", has_cli=False)
det("detect-no-tenancy", tenancy=None)
det("detect-admin-group", groups=["Administrators", "Operators"])
det("detect-managers", groups=["MBOT_User_Managers"])
det("detect-billing", groups=["MBOT_Billing_Readers"], can_list=False)
det("detect-both-groups",
    groups=["MBOT_Billing_Readers", "MBOT_User_Managers", "MBOT_User_Managers"])
det("detect-no-groups", can_list=False)
det("detect-groups-none", groups=None)

# require
add("req-admin-ok", "require_admin", {"cap": {"is_admin_profile": True}})
add("req-admin-low", "require_admin", {"cap": {"is_admin_profile": False}})
add("req-admin-none", "require_admin", {"cap": None})
add("req-admin-empty", "require_admin", {"cap": {}})
add("req-manage-ok", "require_manage_users", {"cap": {"can_manage_users": 1}})
add("req-manage-low", "require_manage_users",
    {"cap": {"can_manage_users": False, "is_admin_profile": True}})
add("req-manage-nonstring", "require_manage_users", {"cap": "x"})

# is_authz_failure
for i, t in enumerate([
        "NotAuthorizedOrNotFound", "User is not authorized to perform",
        "Authorization failed for request", "not authorised",
        "NOT AUTHORIZED", "some other error", "", None, 0,
        "prefix NotAuthorizedOrNotFound suffix"]):
    add(f"authz-{i}", "is_authz_failure", {"text": t})

# config_user
INI = "[DEFAULT]\nuser = ocid1.user.oc1..default1\nregion = ap-singapore-1\n" \
      "[ACCOUNT2]\nuser=ocid1.user.oc1..acct2\nfingerprint = aa:bb\n"
add("cfg-default", "config_user", {"profile": "DEFAULT", "text": INI})
add("cfg-acct2", "config_user", {"profile": "ACCOUNT2", "text": INI})
add("cfg-missing-profile", "config_user", {"profile": "ACCOUNT3", "text": INI})
add("cfg-no-fallback", "config_user",
    {"profile": "ACCOUNT2", "text": "[DEFAULT]\nuser = ocid1.user.oc1..d1\n"})
add("cfg-colon", "config_user",
    {"profile": "P", "text": "[P]\nuser: ocid1.user.oc1..colon\n"})
add("cfg-key-case", "config_user",
    {"profile": "P", "text": "[P]\nUSER = ocid1.user.oc1..upper\n"})
add("cfg-comments", "config_user",
    {"profile": "P", "text": "; hi\n# hi\n[P]\n;user = wrong\nuser = right1\n"})
add("cfg-empty-value", "config_user",
    {"profile": "P", "text": "[P]\nuser =\n"})
add("cfg-no-user", "config_user", {"profile": "P", "text": "[P]\nregion = x\n"})
add("cfg-profile-falsy", "config_user", {"profile": "", "text": INI})
add("cfg-text-none", "config_user", {"profile": "P", "text": None})
add("cfg-dup-section", "config_user",
    {"profile": "P", "text": "[P]\nuser = a1\n[P]\nuser = a2\n"})
add("cfg-dup-key", "config_user",
    {"profile": "P", "text": "[P]\nuser = a1\nuser = a2\n"})
add("cfg-malformed", "config_user", {"profile": "P", "text": "user = a1\n"})
add("cfg-bad-section", "config_user", {"profile": "P", "text": "[P\nuser = a1\n"})
add("cfg-section-spaces", "config_user",
    {"profile": "P", "text": "[ P ]\nuser = spaced1\n"})
add("cfg-value-spaces", "config_user",
    {"profile": "P", "text": "[P]\nuser =   ocid1.user.oc1..trim  \n"})
add("cfg-inline-semicolon", "config_user",
    {"profile": "P", "text": "[P]\nuser = abc ; note\n"})

(HERE/"fixtures.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
print(len(cases), "fixtures")
