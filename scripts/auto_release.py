#!/usr/bin/env python3
"""GitHub Release 自动更新（通用，可复用于其他项目）。

规则（2026-12-12 用户定：以后项目都做自动发布版本）：
1. 远程 main 的 VERSION 若无对应 vX.Y.Z 标签，自动在 main HEAD 打标签。
2. 所有 vX.Y.Z 标签若无 Release，自动建 Release，
   说明取该标签下 CHANGELOG.md / CHANGELOG.en.md 对应版本段落（中英双语）。
3. 最高版本标 Latest，其余 --latest=false；已有 Release 不动（幂等）。
4. 无变化时静默输出 NO_CHANGE，供定时任务判断是否汇报。

用法：auto_release.py [--repo owner/name] [--dry-run]
默认 repo=jimu2000/M_Bot。依赖 gh CLI 已登录。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

VER_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def _dispatch119(op, payload, python_fn, extract):
    """batch119 纯判定双跑入口（可选，默认关）。

    未设 MBOT_RUST_EXEC=shadow/on + MBOT_RUST_EXEC_MODULES
    含 batch119 时零导入走 Python（GitHub Actions 现状不变）。
    """
    if os.environ.get("MBOT_RUST_EXEC", "off").strip().lower() \
            not in ("shadow", "on"):
        return python_fn()
    modules = [m.strip() for m in os.environ.get(
        "MBOT_RUST_EXEC_MODULES", "").split(",")]
    if "batch119" not in modules:
        return python_fn()
    try:
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        if not os.path.isfile(os.path.join(root, "rust_bridge.py")):
            return python_fn()
        if root not in sys.path:
            sys.path.insert(0, root)
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("batch119", op, payload,
                                python_fn, extract)


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {r.stderr.strip()}")
    return r


def gh_json(*args):
    return json.loads(gh(*args).stdout or "null")


def ver_key(tag):
    def _py():
        m = VER_RE.match(tag)
        return [int(x) for x in m.groups()] if m else None

    # batch119/version_key：规格 strip tag；带空白/Unicode
    # 数字/超长分量只走 Python。
    if isinstance(tag, str) and tag.isascii() \
            and tag == tag.strip() and len(tag) <= 32:
        key = _dispatch119("version_key", {"tag": tag}, _py,
                           lambda r: r["key"])
    else:
        key = _py()
    return tuple(key) if key is not None else None


def fetch_file(repo, path, ref):
    r = gh("api", f"repos/{repo}/contents/{path}?ref={ref}",
           "-H", "Accept: application/vnd.github.raw+json", check=False)
    return r.stdout if r.returncode == 0 else ""


def changelog_section(text, version):
    """取 ## [x.y.z] - 日期 段落（同版本多段合并），返回 (日期, 正文)。"""
    def _py():
        parts, cur, date = [], None, ""
        for line in text.splitlines():
            m = re.match(
                r"^## \[([0-9]+\.[0-9]+\.[0-9]+)\]"
                r"(?:\s*-\s*(\S+))?", line)
            if m:
                cur = [] if m.group(1) == version else None
                if cur is not None:
                    parts.append(cur)
                    date = date or (m.group(2) or "")
                continue
            if cur is not None:
                cur.append(line)
        body = "\n\n".join(
            "\n".join(p).strip() for p in parts if any(p))
        return [date, body.strip()]

    # batch119/changelog_section 守卫：标题须标准形态
    # （规格日期取整段尾、实际取首个 token），目标段正文
    # 非空且首段带日期（规格取首段日期、实际取首个非空）。
    def _guard():
        if not isinstance(text, str) or len(text) > 262144 \
                or "\r" in text:
            return False
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",
                            version or ""):
            return False
        seen_target = False
        cur_target = False
        cur_body = []
        for line in text.splitlines() + ["## [0.0.0]"]:
            if line.startswith("## ["):
                m = re.fullmatch(
                    r"## \[([0-9]+\.[0-9]+\.[0-9]+)\]"
                    r"(?: - (\S+))?", line)
                if not m:
                    return False
                if cur_target and not "\n".join(
                        cur_body).strip():
                    return False
                cur_target = m.group(1) == version
                cur_body = []
                if cur_target and not seen_target:
                    seen_target = True
                    if not m.group(2):
                        return False
                continue
            if cur_target:
                cur_body.append(line)
        return True

    if _guard():
        # payload 顶层 version 是桥保留键，规格 tag 同义
        date, body = _dispatch119(
            "changelog_section",
            {"text": text, "tag": version}, _py,
            lambda r: [r["date"] or "", r["body"]])
        return date, body
    date, body = _py()
    return date, body


def _tidy(body):
    """去掉升版同步类噪声条目，其余原样保留。"""
    def _py():
        lines = [l for l in body.splitlines()
                 if not re.match(r"^- \*\*(升版到|Version bump)", l)]
        return "\n".join(lines).strip()

    # batch119/tidy_changelog：规格折叠连续空行且删除行
    # 容忍前导空白，含此类形态只走 Python。
    if isinstance(body, str) and len(body) <= 262144 \
            and "\r" not in body and "\n\n\n" not in body \
            and not any(
                re.match(r"\s+-", line)
                or re.match(r"-\s{2,}\*\*", line)
                or re.match(r"-\*\*", line)
                for line in body.splitlines()):
        return _dispatch119(
            "tidy_changelog", {"body": body}, _py,
            lambda r: r["text"])
    return _py()


def release_notes(repo, tag):
    """美观双语排版：标题徽章行 + 中文 + English + 安装/升级。"""
    version = tag[1:]
    date, cn = changelog_section(fetch_file(repo, "CHANGELOG.md", tag), version)
    _, en = changelog_section(fetch_file(repo, "CHANGELOG.en.md", tag), version)
    cn, en = _tidy(cn), _tidy(en)
    out = [f"# 🚀 M.Bot Oracle管理面板 {tag}", ""]
    meta = " · ".join(x for x in [
        f"📅 {date}" if date else "",
        f"🏷️ `{tag}`",
        "[📖 使用文档](https://github.com/jimu2000/M_Bot#readme)",
        "[📝 更新日志](https://github.com/jimu2000/M_Bot/blob/main/CHANGELOG.md)",
    ] if x)
    out += [f"> {meta}", ""]
    if cn:
        out += ["## 🇨🇳 中文更新", "", cn, ""]
    if en:
        out += ["## 🇬🇧 English", "", en, ""]
    if not cn and not en:
        out += [f"M.Bot Oracle管理面板 {tag}，详见更新日志。", ""]
    out += [
        "---", "",
        "## 📦 安装 / 升级 · Install / Upgrade", "",
        "```bash",
        "wget -O install.sh https://raw.githubusercontent.com/jimu2000/M_Bot/main/install.sh && chmod +x install.sh && bash install.sh",
        "```", "",
        "已安装的升级：`bash install.sh upgrade` · "
        "Upgrade an existing install: `bash install.sh upgrade`", "",
    ]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="jimu2000/M_Bot")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh", action="store_true",
                    help="重写已有版本 Release 的标题与说明排版")
    args = ap.parse_args()
    repo = args.repo
    actions = []

    tags = [t["name"] for t in
            gh_json("api", f"repos/{repo}/tags", "--paginate")]
    ver_tags = sorted((t for t in tags if ver_key(t)), key=ver_key)

    # 1) main VERSION 无标签则打标签
    version = fetch_file(repo, "VERSION", "main").strip()
    if re.fullmatch(r"\d+\.\d+\.\d+", version or ""):
        tag = f"v{version}"
        if tag not in tags:
            head = gh_json("api", f"repos/{repo}/commits/main")["sha"]
            actions.append(f"TAG {tag} -> {head[:7]}")
            if not args.dry_run:
                gh("api", f"repos/{repo}/git/refs", "-X", "POST",
                   "-f", f"ref=refs/tags/{tag}", "-f", f"sha={head}")
            ver_tags.append(tag)
            ver_tags.sort(key=ver_key)

    # 2) 标签无 Release 则建 Release
    releases = {r["tag_name"] for r in
                gh_json("api", f"repos/{repo}/releases", "--paginate")}
    latest = ver_tags[-1] if ver_tags else None
    for tag in ver_tags:
        exists = tag in releases
        if exists and not args.refresh:
            continue
        verb = "REFRESH" if exists else "RELEASE"
        actions.append(f"{verb} {tag}" + (" (latest)" if tag == latest else ""))
        if args.dry_run:
            continue
        notes = release_notes(repo, tag)
        with tempfile.NamedTemporaryFile(
                "w", suffix=".md", delete=False) as f:
            f.write(notes)
            notes_file = f.name
        title = f"{tag} · M.Bot Oracle管理面板"
        if exists:
            gh("release", "edit", tag, "--repo", repo,
               "--title", title, "--notes-file", notes_file,
               f"--latest={'true' if tag == latest else 'false'}")
        else:
            gh("release", "create", tag, "--repo", repo,
               "--title", title, "--notes-file", notes_file, "--verify-tag",
               f"--latest={'true' if tag == latest else 'false'}")

    if actions:
        print("\n".join(actions))
    else:
        print("NO_CHANGE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
