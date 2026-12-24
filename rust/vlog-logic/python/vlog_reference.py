#!/usr/bin/env python3
"""Reference semantics for version-check / log-aggregate pure logic.

NOTE: the public v3.9 package supplied to muse-3 so far contains only
the firewall modules (oci/firewall.py, oci/ssh_firewall.py,
web/routes/firewall.py, VERSION=3.9); no version/log reference file
was included. This module therefore documents the assumed interface
(from the 2026-12-24 design draft: version_compare / log_aggregate)
and serves as the differential oracle until muse-main supplies the
v3.9 version/log reference, at which point fixtures must be
regenerated against it. Pure logic only: no network, no execution.
"""
import re
from collections import Counter

_LEVELS = ["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL", "UNKNOWN"]
_LEVEL_ALIAS = {"WARNING": "WARN", "ERR": "ERROR", "FATAL": "CRITICAL"}
_LEVEL_RE = re.compile(
    r"\b(DEBUG|INFO|WARNING|WARN|ERROR|ERR|CRITICAL|FATAL)\b", re.IGNORECASE)
_TS_RE = re.compile(
    r"^\[?(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})")


def parse_version(text):
    """Return (core tuple, prerelease tuple, normalized) or None."""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    if not s:
        return None
    s = s.split("+", 1)[0]  # build metadata ignored for comparison
    if "-" in s:
        core_text, pre_text = s.split("-", 1)
    else:
        core_text, pre_text = s, None
    if not core_text:
        return None
    core = []
    for part in core_text.split("."):
        if not part.isdigit():
            return None
        core.append(int(part))
    pre = ()
    if pre_text is not None:
        if not pre_text:
            return None
        ids = []
        for ident in pre_text.split("."):
            if not ident or not re.fullmatch(r"[0-9A-Za-z-]+", ident):
                return None
            ids.append(int(ident) if ident.isdigit() else ident)
        pre = tuple(ids)
    normalized = ".".join(str(n) for n in core)
    if pre:
        normalized += "-" + ".".join(str(i) for i in pre)
    return tuple(core), pre, normalized


def _cmp(a, b):
    return (a > b) - (a < b)


def compare_parsed(a, b):
    core_a, pre_a, _ = a
    core_b, pre_b, _ = b
    width = max(len(core_a), len(core_b))
    padded_a = core_a + (0,) * (width - len(core_a))
    padded_b = core_b + (0,) * (width - len(core_b))
    if padded_a != padded_b:
        return _cmp(padded_a, padded_b)
    if not pre_a and not pre_b:
        return 0
    if not pre_a:
        return 1  # release > prerelease
    if not pre_b:
        return -1
    for x, y in zip(pre_a, pre_b):
        if x == y:
            continue
        if isinstance(x, int) and isinstance(y, int):
            return _cmp(x, y)
        if isinstance(x, int):
            return -1  # numeric < alphanumeric
        if isinstance(y, int):
            return 1
        return _cmp(x, y)
    return _cmp(len(pre_a), len(pre_b))


def version_compare(a, b):
    pa, pb = parse_version(a), parse_version(b)
    if pa is None:
        return {"valid": False, "error": f"invalid version: {a}"}
    if pb is None:
        return {"valid": False, "error": f"invalid version: {b}"}
    return {"valid": True, "cmp": compare_parsed(pa, pb),
            "a_normalized": pa[2], "b_normalized": pb[2]}


def version_check(current, latest):
    pc, pl = parse_version(current), parse_version(latest)
    if pc is None:
        return {"valid": False, "error": f"invalid version: {current}"}
    if pl is None:
        return {"valid": False, "error": f"invalid version: {latest}"}
    cmp_ = compare_parsed(pc, pl)
    return {"valid": True, "cmp": cmp_, "update_available": cmp_ < 0,
            "current_normalized": pc[2], "latest_normalized": pl[2]}


def _message_of(line, ts_match, level_match):
    text = line
    if ts_match:
        text = text[ts_match.end():]
    text = text.strip(" \t[]():-")
    if level_match:
        # Remove the first level token wherever it now appears.
        m = _LEVEL_RE.search(text)
        if m:
            text = (text[:m.start()] + " " + text[m.end():])
    text = re.sub(r"\s+", " ", text).strip(" \t[]():-")
    return text[:120]


def log_aggregate(lines):
    by_level = {level: 0 for level in _LEVELS}
    by_date = {}
    messages = Counter()
    blank = 0
    first_ts = None
    last_ts = None
    for line in lines:
        if not line.strip():
            blank += 1
            continue
        ts_match = _TS_RE.match(line.strip())
        if ts_match:
            date, clock = ts_match.group(1), ts_match.group(2)
            ts = f"{date} {clock}"
            first_ts = ts if first_ts is None else min(first_ts, ts)
            last_ts = ts if last_ts is None else max(last_ts, ts)
            by_date[date] = by_date.get(date, 0) + 1
        level_match = _LEVEL_RE.search(line)
        if level_match:
            level = level_match.group(1).upper()
            level = _LEVEL_ALIAS.get(level, level)
        else:
            level = "UNKNOWN"
        by_level[level] += 1
        message = _message_of(line.strip(), ts_match, level_match)
        if message:
            messages[message] += 1
    top = [{"message": msg, "count": count}
           for msg, count in sorted(messages.items(),
                                    key=lambda kv: (-kv[1], kv[0]))[:5]]
    return {
        "total": len(lines),
        "blank": blank,
        "by_level": by_level,
        "errors": by_level["ERROR"] + by_level["CRITICAL"],
        "first_ts": first_ts,
        "last_ts": last_ts,
        "by_date": {d: by_date[d] for d in sorted(by_date)},
        "top_messages": top,
    }
