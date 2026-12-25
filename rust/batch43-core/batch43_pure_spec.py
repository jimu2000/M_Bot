#!/usr/bin/env python3
"""batch43 pure spec: web/captcha (VERSION 3.42). Synthetic data only.

Randomness/time are inputs; no network/file/env/time access.
"""
import copy

CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz"


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(v, default=0):
    return v if _is_num(v) else default


def _int_like(v, default=0):
    if isinstance(v, bool):
        return int(v)
    if _is_num(v):
        return int(v)
    return default


def answer_from_indices(indices, length=None):
    if not isinstance(indices, list) or not indices:
        return ""
    n = len(indices) if length is None else _int_like(length, len(indices))
    if n <= 0:
        return ""
    out = []
    for i in range(n):
        idx = _int_like(indices[i % len(indices)], 0)
        out.append(CHARS[idx % len(CHARS)])
    return "".join(out)


def captcha_svg(answer, randoms):
    text_answer = answer if isinstance(answer, str) else str(answer)
    vals = randoms if isinstance(randoms, list) else []
    pos = 0

    def nxt():
        nonlocal pos
        v = vals[pos] if pos < len(vals) else 0
        pos += 1
        return v

    def coord(v):
        return str(v) if _is_num(v) or isinstance(v, bool) else str(v)

    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="160" height="60" '
             'viewBox="0 0 160 60">',
             '<rect width="160" height="60" fill="#ffffff"/>']
    for _ in range(3):
        x1, y1, x2, y2 = nxt(), nxt(), nxt(), nxt()
        parts.append(f'<line x1="{coord(x1)}" y1="{coord(y1)}" '
                     f'x2="{coord(x2)}" y2="{coord(y2)}" '
                     f'stroke="#cccccc" stroke-width="1"/>')
    step = (160 - 28) // max(1, len(text_answer))
    for i, ch in enumerate(text_answer):
        r, g, b, y = nxt(), nxt(), nxt(), nxt()
        color = "#%02x%02x%02x" % (_int_like(r) % 256, _int_like(g) % 256,
                                   _int_like(b) % 256)
        parts.append(f'<text x="{14 + i * step}" y="{coord(y)}" '
                     f'font-family="monospace" font-size="32" '
                     f'font-weight="bold" fill="{color}">{ch}</text>')
    parts.append("</svg>")
    return {"text": "".join(parts), "mime": "image/svg+xml"}


def _records(records):
    return copy.deepcopy(records) if isinstance(records, dict) else {}


def _expired_row(row, now):
    return (isinstance(row, dict) and _is_num(row.get("expires"))
            and _is_num(now) and row["expires"] <= now)


def cleanup_captchas(records, now):
    recs = _records(records)
    kept = {k: v for k, v in recs.items() if not _expired_row(v, now)}
    return [kept, len(recs) - len(kept)]


def create_decision(records, now, expire_seconds=None, max_stored=None,
                    new_id=None, answer=None):
    expire = 300 if expire_seconds is None else expire_seconds
    limit = 1000 if max_stored is None else max_stored
    kept, _ = cleanup_captchas(records, now)
    if _is_num(limit) and len(kept) >= limit:
        return [False, f"验证码存储已满（{len(kept)} 条），请稍后再试", kept]
    kept[str(new_id)] = {"answer": answer, "expires": _num(now) + _num(expire)}
    return [True, new_id, answer, kept]


def verify_decision(records, captcha_id, answer, now):
    recs = _records(records)
    if not captcha_id or not answer:
        return [False, recs]
    row = recs.pop(str(captcha_id), None)
    if not isinstance(row, dict):
        return [False, recs]
    if not _is_num(row.get("expires")) or (_is_num(now)
                                           and row["expires"] <= now):
        return [False, recs]
    expected = row.get("answer")
    if not isinstance(expected, str):
        return [False, recs]
    # Constant-time compare on lowercased strings (length leak only).
    a, b = expected.lower(), str(answer).lower()
    diff = len(a) ^ len(b)
    for i in range(max(len(a), len(b))):
        diff |= (ord(a[i]) if i < len(a) else 0) ^ \
                (ord(b[i]) if i < len(b) else 0)
    return [diff == 0, recs]


def cleanup_rate(records, now, window=None):
    win = 60 if window is None else window
    recs = _records(records)
    kept = {}
    for k, row in recs.items():
        ws = row.get("window_start") if isinstance(row, dict) else None
        if _is_num(ws) and _is_num(now) and _is_num(win) \
                and ws <= now - win:
            continue
        kept[k] = row
    return [kept, len(recs) - len(kept)]


def rate_decision(records, key, now, limit=None, window=None):
    lim = 20 if limit is None else limit
    win = 60 if window is None else window
    key = str(key) if key else ""
    kept, _ = cleanup_rate(records, now, win)
    row = kept.get(key)
    ws = row.get("window_start") if isinstance(row, dict) else None
    if not isinstance(row, dict) or not _is_num(ws) or (
            _is_num(now) and _is_num(win) and now - ws >= win):
        kept[key] = {"window_start": now, "count": 1}
        return [True, 0, kept]
    count = row.get("count")
    if _is_num(count) and _is_num(lim) and count >= lim:
        retry = int(win - (now - ws)) if _is_num(win) and _is_num(now) else 0
        return [False, retry, kept]
    row["count"] = _num(count) + 1
    return [True, 0, kept]


def captcha_constants():
    return {"chars": CHARS, "length": 5, "expire_seconds": 300,
            "rate_limit": 20, "rate_window": 60, "max_stored": 1000,
            "width": 160, "height": 60}


def dispatch(op, inp):
    if op == "answer_from_indices":
        return answer_from_indices(inp.get("indices"), inp.get("length"))
    if op == "captcha_svg":
        return captcha_svg(inp.get("answer"), inp.get("randoms"))
    if op == "create_decision":
        return create_decision(inp.get("records"), inp.get("now"),
                               inp.get("expire_seconds"), inp.get("max_stored"),
                               inp.get("new_id"), inp.get("answer"))
    if op == "verify_decision":
        return verify_decision(inp.get("records"), inp.get("captcha_id"),
                               inp.get("answer"), inp.get("now"))
    if op == "rate_decision":
        return rate_decision(inp.get("records"), inp.get("key"),
                             inp.get("now"), inp.get("limit"),
                             inp.get("window"))
    if op == "cleanup_captchas":
        return cleanup_captchas(inp.get("records"), inp.get("now"))
    if op == "cleanup_rate":
        return cleanup_rate(inp.get("records"), inp.get("now"),
                            inp.get("window"))
    if op == "captcha_constants":
        return captcha_constants()
    raise KeyError(op)
