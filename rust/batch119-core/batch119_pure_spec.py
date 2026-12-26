#!/usr/bin/env python3
"""Batch119 pure spec: scripts/auto_release (VERSION 3.56, zh).

Synthetic versions/tags/releases only. No network/file/env/system time;
subprocess results, HEAD and dates are inputs, side effects are calls/logs
markers. Reconstruction ambiguities are recorded in SPEC.md.
"""
import json
import re

VERSION = "3.56"
DEFAULT_REPO = "jimu2000/M_Bot"
VER_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
HEADING_RE = re.compile(r"^## \[(\d+\.\d+\.\d+)\][ \t]*-?[ \t]*(.*?)[ \t]*$")
TIDY_RE = re.compile(r"^\s*-\s*\*\*(?:升版到|Version bump)")


def s(v):
    return v if isinstance(v, str) else ""


def d(v):
    return v if isinstance(v, dict) else {}


def lst(v):
    return v if isinstance(v, list) else []


def truthy(v):
    return bool(v)


def strip(v):
    return s(v).strip()


def as_int(v, default=0):
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            return default
    return default


def arg_list(v):
    return [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
            for x in lst(v)]


def result_of(inp):
    r = d(inp.get("result"))
    return {
        "returncode": as_int(r.get("returncode"), 0),
        "stdout": s(r.get("stdout")),
        "stderr": s(r.get("stderr")),
    }


def ver_key_of(tag):
    m = VER_RE.match(tag)
    if not m:
        return None
    return [int(m.group(1)), int(m.group(2)), int(m.group(3))]


def version_key(inp):
    tag = strip(inp.get("tag") or inp.get("version") or inp.get("value"))
    key = ver_key_of(tag)
    return {"ok": True, "version": VERSION, "tag": tag,
            "matched": key is not None, "key": key,
            "calls": [], "logs": []}


def gh_failure(args, stderr):
    msg = "gh " + " ".join(args) + " failed"
    err = stderr.strip()
    if err:
        msg += ": " + err
    return msg


def gh_command(inp):
    args = arg_list(inp.get("args"))
    check = truthy(inp.get("check", True))
    r = result_of(inp)
    raises = None
    message = None
    if check and r["returncode"] != 0:
        raises = "RuntimeError"
        message = gh_failure(args, r["stderr"])
    return {"ok": raises is None, "version": VERSION,
            "argv": ["gh"] + args, "capture_output": True, "text": True,
            "check": check, "returncode": r["returncode"],
            "stdout": r["stdout"], "stderr": r["stderr"],
            "raises": raises, "message": message,
            "calls": [["gh"] + args], "logs": []}


def gh_json(inp):
    args = arg_list(inp.get("args"))
    r = result_of(inp)
    raw = r["stdout"].strip() or "null"
    value = None
    raises = None
    message = None
    if strip(inp.get("error_stage")) == "json":
        raises = "JSONDecodeError"
        message = "invalid JSON from gh"
    else:
        try:
            value = json.loads(raw)
        except ValueError:
            raises = "JSONDecodeError"
            message = "invalid JSON from gh"
    return {"ok": raises is None, "version": VERSION,
            "argv": ["gh"] + args, "returncode": r["returncode"],
            "stdout": r["stdout"], "value": value,
            "raises": raises, "message": message,
            "calls": [["gh"] + args], "logs": []}


# Hand-written validators (mirrors the Rust core; no regex): repo/path/ref
# are spliced into gh api paths and the release-notes bash install line, so
# anything outside a tight ASCII charset (newline, backtick, space, ?&#, ..)
# is rejected before any call or note is built.
def _ascii_alnum(c):
    return "a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9"


def valid_repo(repo):
    parts = repo.split("/")
    if len(parts) != 2:
        return False
    owner, name = parts
    if not owner or len(owner) > 39 or not name or len(name) > 100:
        return False
    if not all(_ascii_alnum(c) or c == "-" for c in owner):
        return False
    if owner.startswith("-") or owner.endswith("-") or "--" in owner:
        return False
    if name in (".", ".."):
        return False
    return all(_ascii_alnum(c) or c in "._-" for c in name)


def valid_path(path):
    if not path or len(path) > 1024:
        return False
    return all(seg and seg not in (".", "..")
               and all(_ascii_alnum(c) or c in "._-~" for c in seg)
               for seg in path.split("/"))


def valid_ref(ref):
    if not ref or len(ref) > 255:
        return False
    if (ref.startswith("-") or ref.startswith("/") or ref.endswith("/")
            or ref.startswith(".") or ref.endswith(".")
            or ".." in ref or "//" in ref or "@{" in ref):
        return False
    return (all(seg and not seg.startswith(".")
                and not seg.endswith(".lock")
                for seg in ref.split("/"))
            and all(_ascii_alnum(c) or c in "._-/" for c in ref))


def fetch_repo_file(inp):
    repo = strip(inp.get("repo")) or DEFAULT_REPO
    path = strip(inp.get("path"))
    ref = strip(inp.get("ref")) or "main"
    invalid = None
    if not valid_repo(repo):
        invalid = "invalid repo"
    elif not valid_path(path):
        invalid = "invalid path"
    elif not valid_ref(ref):
        invalid = "invalid ref"
    if invalid:
        return {"ok": False, "version": VERSION, "repo": repo,
                "path": path, "ref": ref, "argv": [], "check": False,
                "returncode": 1, "text": "", "raises": "ValueError",
                "message": invalid, "calls": [], "logs": []}
    r = result_of(inp)
    argv = ["gh", "api", "repos/%s/contents/%s?ref=%s" % (repo, path, ref),
            "-H", "Accept: application/vnd.github.raw"]
    text = r["stdout"] if r["returncode"] == 0 else ""
    return {"ok": True, "version": VERSION, "repo": repo, "path": path,
            "ref": ref, "argv": argv, "check": False,
            "returncode": r["returncode"], "text": text,
            "calls": [argv], "logs": []}


def parse_changelog(text):
    sections = []
    current = None
    for line in s(text).split("\n"):
        m = HEADING_RE.match(line.rstrip("\r"))
        if m:
            current = {"version": m.group(1), "date": m.group(2).strip(),
                       "lines": []}
            sections.append(current)
        elif current is not None:
            current["lines"].append(line.rstrip("\r"))
    for sec in sections:
        sec["body"] = "\n".join(sec.pop("lines")).strip()
    return sections


def norm_version(v):
    t = strip(v)
    if t.startswith("v"):
        t = t[1:]
    return t


def changelog_section(inp):
    text = s(inp.get("text") or inp.get("changelog"))
    version = norm_version(inp.get("version") or inp.get("tag"))
    hits = [x for x in parse_changelog(text) if x["version"] == version]
    bodies = [x["body"] for x in hits if x["body"]]
    date = hits[0]["date"] if hits else ""
    return {"ok": True, "version": VERSION, "target_version": version,
            "found": bool(hits), "date": date or None,
            "body": "\n\n".join(bodies), "sections": len(hits),
            "calls": [], "logs": []}


def tidy_text(body):
    kept = []
    removed = 0
    for line in s(body).split("\n"):
        if TIDY_RE.match(line):
            removed += 1
        else:
            kept.append(line.rstrip("\r"))
    text = "\n".join(kept)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, removed


def tidy_changelog(inp):
    body = s(inp.get("body") or inp.get("text"))
    text, removed = tidy_text(body)
    return {"ok": True, "version": VERSION, "text": text,
            "removed": removed, "calls": [], "logs": []}


def section_body(v):
    if isinstance(v, dict):
        return strip(v.get("date")), tidy_text(s(v.get("body")))[0]
    return "", tidy_text(s(v))[0]


def build_notes(repo, tag, cn, en, date):
    cn_date, cn_body = section_body(cn)
    en_date, en_body = section_body(en)
    when = strip(date) or cn_date or en_date
    if not cn_body:
        cn_body = en_body
    if not en_body:
        en_body = cn_body
    if not cn_body:
        cn_body = "- 本次发布无详细说明。"
        en_body = "- No detailed notes for this release."
    meta = "> 标签：%s" % tag
    if when:
        meta = "> 发布日期：%s · 标签：%s" % (when, tag)
    meta += (" · [文档](https://github.com/%s/blob/main/README.md)"
             " · [更新日志](https://github.com/%s/blob/main/CHANGELOG.md)"
             " · [Changelog](https://github.com/%s/blob/main/CHANGELOG.en.md)"
             % (repo, repo, repo))
    lines = [
        "# M.Bot %s" % tag,
        "",
        meta,
        "",
        "## 中文",
        "",
        cn_body,
        "",
        "## English",
        "",
        en_body,
        "",
        "## 安装 / Install",
        "",
        "```bash",
        "wget -O install.sh https://raw.githubusercontent.com/%s/main/install.sh" % repo,
        "bash install.sh",
        "# 已安装升级 / Upgrade an existing install:",
        "bash install.sh --upgrade",
        "```",
    ]
    return "\n".join(lines) + "\n", when


def release_notes(inp):
    repo = strip(inp.get("repo")) or DEFAULT_REPO
    tag = strip(inp.get("tag"))
    if not valid_repo(repo):
        return {"ok": False, "version": VERSION, "repo": repo, "tag": tag,
                "date": None, "title": "M.Bot %s" % tag, "notes": "",
                "raises": "ValueError", "message": "invalid repo",
                "calls": [], "logs": []}
    notes, when = build_notes(repo, tag, inp.get("cn"), inp.get("en"),
                              inp.get("date"))
    return {"ok": True, "version": VERSION, "repo": repo, "tag": tag,
            "date": when or None, "title": "M.Bot %s" % tag,
            "notes": notes, "calls": [], "logs": []}


def parse_main_args(inp):
    args = inp.get("args")
    repo = ""
    dry = False
    refresh = False
    if isinstance(args, dict):
        repo = strip(args.get("repo"))
        dry = truthy(args.get("dry")) or truthy(args.get("dry_run"))
        refresh = truthy(args.get("refresh"))
    elif isinstance(args, list):
        items = arg_list(args)
        i = 0
        while i < len(items):
            a = items[i]
            if a in ("--dry", "--dry-run"):
                dry = True
            elif a == "--refresh":
                refresh = True
            elif a == "--repo" and i + 1 < len(items):
                i += 1
                repo = items[i].strip()
            elif a.startswith("--repo="):
                repo = a[len("--repo="):].strip()
            i += 1
    if not repo:
        repo = strip(inp.get("repo"))
    if truthy(inp.get("dry")) or truthy(inp.get("dry_run")):
        dry = True
    if truthy(inp.get("refresh")):
        refresh = True
    return repo or DEFAULT_REPO, dry, refresh


def tag_names(inp):
    names = []
    for item in lst(inp.get("tags")):
        if isinstance(item, dict):
            name = strip(item.get("name") or item.get("tag_name"))
        else:
            name = strip(item)
        if name:
            names.append(name)
    return names


def release_tags(inp):
    rel = inp.get("releases")
    names = []
    if isinstance(rel, dict):
        name = strip(rel.get("tag_name") or rel.get("tag"))
        if name:
            names.append(name)
        for item in lst(rel.get("items")):
            if isinstance(item, dict):
                n = strip(item.get("tag_name") or item.get("tag"))
            else:
                n = strip(item)
            if n:
                names.append(n)
    else:
        for item in lst(rel):
            if isinstance(item, dict):
                n = strip(item.get("tag_name") or item.get("tag"))
            else:
                n = strip(item)
            if n:
                names.append(n)
    return names


def normalize_release_version(v):
    t = norm_version(v)
    parts = t.split(".")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        parts.append("0")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return ".".join(str(int(p)) for p in parts)
    return None


def auto_release_main(inp):
    repo, dry, refresh = parse_main_args(inp)
    if not valid_repo(repo):
        return {"version": VERSION, "repo": repo, "dry_run": dry,
                "refresh": refresh, "tags_sorted": [], "latest_tag": None,
                "ok": False, "release_version": None, "tag": None,
                "tag_exists": False, "release_exists": False,
                "latest_release": None, "action": "INVALID_REPO",
                "actions": ["INVALID_REPO"], "notes": None, "title": None,
                "return_code": 1, "raises": "ValueError",
                "message": "invalid repo", "calls": [],
                "logs": ["INVALID_REPO"]}
    calls = []
    logs = []
    actions = []
    tags_argv = ["gh", "api", "repos/%s/tags?per_page=100" % repo,
                 "--paginate"]
    calls.append(tags_argv)
    all_tags = tag_names(inp)
    version_tags = sorted([t for t in all_tags if ver_key_of(t)],
                          key=ver_key_of)
    latest_tag = version_tags[-1] if version_tags else None
    rel_version = normalize_release_version(inp.get("version"))
    head = strip(inp.get("head"))
    base = {"version": VERSION, "repo": repo, "dry_run": dry,
            "refresh": refresh, "tags_sorted": version_tags,
            "latest_tag": latest_tag}
    if rel_version is None:
        logs.append("NO_CHANGE")
        return dict(base, ok=True, release_version=None, tag=None,
                    tag_exists=False, release_exists=False,
                    latest_release=None, action="NO_CHANGE",
                    actions=["NO_CHANGE"], notes=None, title=None,
                    return_code=0, raises=None, message=None,
                    calls=calls, logs=logs)
    tag = "v" + rel_version
    tag_exists = tag in all_tags
    if not tag_exists:
        actions.append("TAG %s %s" % (tag, head[:7]))
        logs.append("TAG %s %s" % (tag, head[:7]))
        if not dry:
            calls.append(["gh", "api", "repos/%s/git/refs" % repo,
                          "-f", "ref=refs/tags/%s" % tag,
                          "-f", "sha=%s" % head])
    rel_argv = ["gh", "api", "repos/%s/releases?per_page=100" % repo,
                "--paginate"]
    calls.append(rel_argv)
    rel_tags = release_tags(inp)
    latest_release = rel_tags[0] if rel_tags else None
    release_exists = tag in rel_tags
    if release_exists and not refresh:
        if not actions:
            actions.append("NO_CHANGE")
        logs.append("NO_CHANGE")
        return dict(base, ok=True, release_version=rel_version, tag=tag,
                    tag_exists=tag_exists, release_exists=True,
                    latest_release=latest_release, action="NO_CHANGE",
                    actions=actions, notes=None,
                    title="M.Bot %s" % tag, return_code=0, raises=None,
                    message=None, calls=calls, logs=logs)
    verb = "REFRESH" if release_exists else "RELEASE"
    actions.append("%s %s" % (verb, tag))
    logs.append("%s %s" % (verb, tag))
    notes, _when = build_notes(repo, tag, inp.get("cn"), inp.get("en"),
                               inp.get("date"))
    if strip(inp.get("error_stage")) == "runtime" and not dry:
        msg = gh_failure(["release", "edit" if release_exists else "create",
                          tag], strip(inp.get("error")))
        return dict(base, ok=False, release_version=rel_version, tag=tag,
                    tag_exists=tag_exists, release_exists=release_exists,
                    latest_release=latest_release, action=verb,
                    actions=actions, notes=notes,
                    title="M.Bot %s" % tag, return_code=1,
                    raises="RuntimeError", message=msg,
                    calls=calls, logs=logs)
    if not dry:
        sub = "edit" if release_exists else "create"
        calls.append(["gh", "release", sub, tag, "--repo", repo,
                      "--title", "M.Bot %s" % tag,
                      "--notes-file", "<tempfile>"])
        calls.append(["gh", "release", "view", "--repo", repo,
                      "--json", "tagName"])
        logs.append("LATEST %s" % tag)
    return dict(base, ok=True, release_version=rel_version, tag=tag,
                tag_exists=tag_exists, release_exists=release_exists,
                latest_release=latest_release, action=verb,
                actions=actions, notes=notes, title="M.Bot %s" % tag,
                return_code=0, raises=None, message=None,
                calls=calls, logs=logs)


OPS = {
    "version_key": version_key,
    "gh_command": gh_command,
    "gh_json": gh_json,
    "fetch_repo_file": fetch_repo_file,
    "changelog_section": changelog_section,
    "tidy_changelog": tidy_changelog,
    "release_notes": release_notes,
    "auto_release_main": auto_release_main,
}
