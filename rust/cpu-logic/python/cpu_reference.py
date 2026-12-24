#!/usr/bin/env python3
"""Reference semantics for cpu-logic ops (differential oracle).

Grounded in the public v3.9 spec package (tgbot/cpu_policy.py +
tgbot/cpu_model.py + tests/test_cpu_policy.py):
  - DEFAULT_ALLOWED_CPU_MODELS = ["7J13"]; load falls back to the
    default when the config is missing/corrupt/non-dict, when
    allowed_cpu_models is not a list, or when it normalizes to empty
    (items are str()-converted, stripped, empties dropped).
  - save_cpu_policy rejects non-list / empty-after-strip models.
  - cpu_filter_applies: only VM.Standard.E2.* shapes.
  - cpu_matches: substring match, empty/None model never matches.
  - parse_cpu_model: first "key: value" line, strip (R), collapse
    whitespace, AMD EPYC/Ampere/Intel short forms, Neoverse-N1 ->
    Ampere Altra, unknown truncated to 40 chars.
  - Unknown model on a filtered shape: keep for now (the check hook
    returns None and the grabber does not release an unverified box).

The four op names come from the task; rank_candidates/quota_check
have no direct counterpart in the spec package, so their semantics
are defined here (documented in README) and mirrored in Rust.
"""
import json

DEFAULT_ALLOWED = ["7J13"]
UNKNOWN_MODEL_MAX_LEN = 40


def _py_str(value):
    if value is None:
        return "None"
    if value is True:
        return "True"
    if value is False:
        return "False"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def _normalize_models(models):
    if not isinstance(models, list):
        return []
    return [s for s in (_py_str(m).strip() for m in models) if s]


def _effective_allowed(raw):
    normalized = _normalize_models(raw)
    if normalized:
        return normalized, False
    return list(DEFAULT_ALLOWED), True


def parse_cpu_model(text):
    if not text or not isinstance(text, str):
        return None
    value = None
    for line in text.splitlines():
        if ":" in line:
            value = line.split(":", 1)[1].strip()
            if value:
                break
    if not value:
        return None
    value = " ".join(value.replace("(R)", "").replace("(r)", "").split())
    if not value:
        return None
    tokens = value.split()
    if tokens[:2] == ["AMD", "EPYC"] and len(tokens) >= 3:
        return " ".join(tokens[:3])
    if tokens[:1] == ["Ampere"] and len(tokens) >= 2:
        return " ".join(tokens[:2])
    if tokens[:1] == ["Intel"] and len(tokens) >= 4:
        return " ".join(tokens[:4])
    if value == "Neoverse-N1":
        return "Ampere Altra"
    return value[:UNKNOWN_MODEL_MAX_LEN]


def cpu_filter_applies(shape):
    return _py_str(shape or "").startswith("VM.Standard.E2.")


def cpu_matches(model, allowed):
    if not model:
        return False
    return any(m in model for m in allowed)


def validate_cpu_config(config):
    errors = []
    normalized = []
    if not isinstance(config, dict):
        errors.append({"path": "config", "code": "config_not_object"})
    else:
        raw = config.get("allowed_cpu_models")
        if not isinstance(raw, list):
            errors.append({"path": "config.allowed_cpu_models",
                           "code": "allowed_cpu_models_not_list"})
        else:
            normalized = _normalize_models(raw)
            if not normalized:
                errors.append({"path": "config.allowed_cpu_models",
                               "code": "allowed_cpu_models_empty"})
    valid = not errors
    return {
        "valid": valid,
        "errors": errors,
        "normalized_models": normalized,
        "effective_models": normalized if valid else list(DEFAULT_ALLOWED),
        "used_default": not valid,
        "default_models": list(DEFAULT_ALLOWED),
    }


def _decide(shape, model, cpu_text, allowed_raw):
    allowed, used_default = _effective_allowed(allowed_raw)
    parsed = parse_cpu_model(cpu_text) if cpu_text else None
    if parsed is None and isinstance(model, str) and model:
        parsed = model
    applies = cpu_filter_applies(shape)
    matched_allowed = None
    if parsed:
        for m in allowed:
            if m in parsed:
                matched_allowed = m
                break
    matched = matched_allowed is not None
    if not applies:
        decision, keep, reason = "skip_filter", True, "shape_not_e2"
    elif not parsed:
        decision, keep, reason = "unknown_keep", True, "model_unknown"
    elif matched:
        decision, keep, reason = "keep", True, "model_allowed"
    else:
        decision, keep, reason = "release", False, "model_not_allowed"
    return {
        "decision": decision,
        "keep": keep,
        "reason": reason,
        "shape": shape if isinstance(shape, str) else None,
        "model": parsed,
        "filter_applies": applies,
        "matched": matched,
        "matched_allowed": matched_allowed,
        "allowed_cpu_models": allowed,
        "used_default": used_default,
    }


def cpu_strategy_decide(req):
    return _decide(req.get("shape"), req.get("model"),
                   req.get("cpu_text"), req.get("allowed_cpu_models"))


_CATEGORY = {"keep": 0, "skip_filter": 1, "unknown_keep": 2, "release": 3}


def rank_candidates(req):
    allowed, used_default = _effective_allowed(req.get("allowed_cpu_models"))
    raw = req.get("candidates")
    candidates = raw if isinstance(raw, list) else []
    rows = []
    counts = {"keep": 0, "skip_filter": 0, "unknown_keep": 0,
              "release": 0, "total": len(candidates)}
    for index, cand in enumerate(candidates):
        cand = cand if isinstance(cand, dict) else {}
        d = _decide(cand.get("shape"), cand.get("model"),
                    cand.get("cpu_text"), req.get("allowed_cpu_models"))
        counts[d["decision"]] += 1
        matched_index = (allowed.index(d["matched_allowed"])
                         if d["matched_allowed"] is not None else 999)
        rows.append(( _CATEGORY[d["decision"]], matched_index, index, {
            "id": cand.get("id"),
            "index": index,
            "shape": d["shape"],
            "model": d["model"],
            "decision": d["decision"],
            "keep": d["keep"],
            "matched": d["matched"],
            "matched_allowed": d["matched_allowed"],
            "filter_applies": d["filter_applies"],
            "category": _CATEGORY[d["decision"]],
        }))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    ranked = []
    for rank, (_, _, _, row) in enumerate(rows, start=1):
        ranked.append(dict({"rank": rank}, **row))
    return {
        "allowed_cpu_models": allowed,
        "used_default": used_default,
        "ranked": ranked,
        "counts": counts,
    }


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def quota_check(req):
    errors = []
    used = req.get("used", 0)
    requested = req.get("requested", 1)
    limit = req.get("limit")
    for name, value in (("used", used), ("requested", requested)):
        if not _is_number(value):
            errors.append({"path": name, "code": "not_a_number"})
        elif value < 0:
            errors.append({"path": name, "code": "negative"})
    if limit is not None:
        if not _is_number(limit):
            errors.append({"path": "limit", "code": "not_a_number"})
        elif limit < 0:
            errors.append({"path": "limit", "code": "negative"})
    valid = not errors
    unlimited = limit is None
    if valid and not unlimited:
        remaining_before = limit - used
        remaining_after = limit - used - requested
        over_by = max(0, used + requested - limit)
        allowed = used + requested <= limit
    elif valid:
        remaining_before = None
        remaining_after = None
        over_by = 0
        allowed = True
    else:
        remaining_before = None
        remaining_after = None
        over_by = None
        allowed = False
    return {
        "valid": valid,
        "errors": errors,
        "allowed": allowed,
        "unlimited": unlimited,
        "used": used if _is_number(used) else None,
        "limit": limit if _is_number(limit) else None,
        "requested": requested if _is_number(requested) else None,
        "remaining_before": remaining_before,
        "remaining_after": remaining_after,
        "over_by": over_by,
    }
