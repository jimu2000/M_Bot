#!/usr/bin/env python3
"""Differential: Rust binary vs Python reference, full-JSON equality.
Usage: differential.py [path-to-auth-guard]"""
import json
import subprocess
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from reference import decide  # noqa: E402

NOW = 1766620800.0


def st(failures=0, locked_until=0.0, lock_level=0):
    return {"failures": failures, "locked_until": locked_until,
            "lock_level": lock_level}


def base(**kw):
    inp = {"schema_version": 1, "now": NOW, "op": "guard_check",
           "scope": "login", "username": "admin", "ip": "203.0.113.7",
           "user_state": None, "ip_state": None, "threshold": 5,
           "base_minutes": 1.0, "max_minutes": 30.0}
    inp.update(kw)
    return inp


def sess(**kw):
    inp = {"schema_version": 1, "now": NOW, "op": "session_check",
           "token_present": True, "session_exists": True,
           "session_username": "admin", "session_expires": NOW + 3600,
           "session_password_version": 3, "current_password_version": 3}
    inp.update(kw)
    return inp


CASES = [
    ("check no state", base()),
    ("check no ip", base(ip=None)),
    ("check empty ip", base(ip="")),
    ("check empty username", base(username="")),
    ("check user locked 60s", base(user_state=st(0, NOW + 60, 1))),
    ("check ip locked longer wins", base(user_state=st(0, NOW + 60, 1),
                                         ip_state=st(0, NOW + 600, 2))),
    ("check remaining trunc 0.5s unlocked", base(user_state=st(0, NOW + 0.5, 1))),
    ("check remaining trunc 1.9s", base(user_state=st(0, NOW + 1.9, 1))),
    ("check expired lock", base(user_state=st(2, NOW - 10, 1))),
    ("check lock exactly now", base(user_state=st(0, NOW, 1))),
    ("reauth keys", base(scope="reauth")),
    ("reauth keys no ip", base(scope="reauth", ip=None)),
    ("failure first", base(op="guard_failure")),
    ("failure no ip", base(op="guard_failure", ip=None)),
    ("failure 4th no lock", base(op="guard_failure", user_state=st(3),
                                 ip_state=st(3))),
    ("failure 5th locks 1min both", base(op="guard_failure",
                                         user_state=st(4), ip_state=st(4))),
    ("failure user locks ip counts", base(op="guard_failure",
                                         user_state=st(4), ip_state=st(1))),
    ("failure ip locks user counts", base(op="guard_failure",
                                         user_state=st(1), ip_state=st(4))),
    ("failure while both locked not counted",
     base(op="guard_failure", user_state=st(0, NOW + 60, 1),
          ip_state=st(0, NOW + 60, 1))),
    ("failure user locked ip counts",
     base(op="guard_failure", user_state=st(0, NOW + 60, 1), ip_state=st(2))),
    ("failure ip locked user locks",
     base(op="guard_failure", user_state=st(4), ip_state=st(0, NOW + 60, 1))),
    ("lock level1 doubles 2min", base(op="guard_failure",
                                      user_state=st(4, 0.0, 1), ip=None)),
    ("lock level4 16min", base(op="guard_failure",
                               user_state=st(4, 0.0, 4), ip=None)),
    ("lock level5 capped 30min", base(op="guard_failure",
                                      user_state=st(4, 0.0, 5), ip=None)),
    ("lock level20 capped", base(op="guard_failure",
                                 user_state=st(4, 0.0, 20), ip=None)),
    ("custom threshold 3", base(op="guard_failure", threshold=3,
                                user_state=st(2), ip=None)),
    ("custom base/cap", base(op="guard_failure", base_minutes=5.0,
                             max_minutes=12.0, user_state=st(4, 0.0, 2),
                             ip=None)),
    ("failure after lock expiry counts",
     base(op="guard_failure", user_state=st(0, NOW - 1, 1), ip=None)),
    ("failure at lock expiry instant",
     base(op="guard_failure", user_state=st(0, NOW, 1), ip=None)),
    ("reauth failure locks", base(op="guard_failure", scope="reauth",
                                  user_state=st(4), ip_state=st(4))),
    ("success login keeps ip", base(op="guard_success",
                                    user_state=st(3), ip_state=st(4))),
    ("success login keeps locked ip",
     base(op="guard_success", user_state=st(3), ip_state=st(0, NOW + 300, 1))),
    ("success reauth clears both", base(op="guard_success", scope="reauth",
                                        user_state=st(3), ip_state=st(4))),
    ("success no state", base(op="guard_success")),
    ("session valid", sess()),
    ("session no token", sess(token_present=False)),
    ("session not found", sess(session_exists=False)),
    ("session expired", sess(session_expires=NOW - 1)),
    ("session expires exactly now", sess(session_expires=NOW)),
    ("session version mismatch", sess(session_password_version=2)),
    ("session expired before version", sess(session_expires=NOW - 1,
                                            session_password_version=2)),
    ("session future version mismatch", sess(session_password_version=4)),
    ("ttl default 12h", {"schema_version": 1, "now": NOW, "op": "session_ttl"}),
    ("ttl remember 30d", {"schema_version": 1, "now": NOW, "op": "session_ttl",
                          "remember_me": True}),
    ("ttl custom fractional trunc", {"schema_version": 1, "now": NOW,
                                     "op": "session_ttl",
                                     "session_expire_hours": 1.5}),
    ("ttl remember custom days", {"schema_version": 1, "now": NOW,
                                  "op": "session_ttl", "remember_me": True,
                                  "remember_me_days": 7.0}),
]

ERROR_CASES = [
    ("not json", "{oops"),
    ("empty stdin", ""),
    ("bad schema", json.dumps({"schema_version": 2, "now": NOW})),
    ("bad op", json.dumps(base(op="explode"))),
    ("bad scope", json.dumps(base(scope="admin"))),
    ("threshold 0", json.dumps(base(threshold=0))),
    ("negative failures", json.dumps(base(user_state=st(-1)))),
]


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "target/release/auth-guard"
    passed = failed = 0
    for name, inp in CASES:
        proc = subprocess.run([binary], input=json.dumps(inp),
                              capture_output=True, text=True)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = None
        want = decide(inp)
        # JSON numbers: 1 vs 1.0 equal in Python; nested state floats ok.
        if proc.returncode == 0 and got == want:
            passed += 1
        else:
            failed += 1
            print(f"FAIL {name}: rc={proc.returncode}\n  got={got}\n  want={want}")
    for name, text in ERROR_CASES:
        proc = subprocess.run([binary], input=text,
                              capture_output=True, text=True)
        try:
            got = json.loads(proc.stdout)
        except ValueError:
            got = None
        if proc.returncode == 2 and got and got.get("ok") is False:
            passed += 1
        else:
            failed += 1
            print(f"FAIL error-case {name}: rc={proc.returncode} out={proc.stdout}")
    print(f"differential: {passed} passed, {failed} failed "
          f"({len(CASES)} cases + {len(ERROR_CASES)} error cases)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
