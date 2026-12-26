#!/usr/bin/env python3
"""Generate fixtures.json from the Python spec (synthetic only)."""
import copy
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from batch119_pure_spec import OPS

CN_LOG = ("# Changelog\n\n## [3.56.0] - 2026-12-25\n"
          "- **升版到 v3.56.0**\n- 新增甲\n- 修复乙\n\n"
          "## [3.56.0] - 2026-12-26\n- 补充丙\n\n"
          "## [3.55.0] - 2026-12-24\n- **升版到 v3.55.0**\n- 旧功能\n")
EN_LOG = ("# Changelog\n\n## [3.56.0] - 2026-12-25\n"
          "- **Version bump to v3.56.0**\n- Added A\n- Fixed B\n")

BASE = {
    "version_key": {"tag": "v3.56.0"},
    "gh_command": {"args": ["api", "repos/o/r/tags"],
                   "result": {"returncode": 0, "stdout": "[]", "stderr": ""}},
    "gh_json": {"args": ["api", "repos/o/r/tags"],
                "result": {"returncode": 0,
                           "stdout": "[{\"name\": \"v3.56.0\"}]"}},
    "fetch_repo_file": {"repo": "owner/synthetic", "path": "VERSION",
                        "ref": "main",
                        "result": {"returncode": 0, "stdout": "3.56.0\n"}},
    "changelog_section": {"text": CN_LOG, "version": "3.56.0"},
    "tidy_changelog": {"body": "- **升版到 v3.56.0**\n- 新增甲\n"
                               "- **Version bump to v3.56.0**\n- Added A"},
    "release_notes": {"repo": "owner/synthetic", "tag": "v3.56.0",
                      "cn": {"date": "2026-12-25",
                             "body": "- **升版到 v3.56.0**\n- 新增甲"},
                      "en": {"date": "2026-12-25", "body": "- Added A"},
                      "date": "2026-12-25"},
    "auto_release_main": {"args": {"repo": "owner/synthetic"},
                          "tags": ["v3.54.9", "v3.55.0", "junk"],
                          "version": "3.56.0", "head": "abcdef123456",
                          "releases": [{"tag_name": "v3.55.0"}],
                          "cn": "- 新增甲", "en": "- Added A",
                          "date": "2026-12-25"},
}

VARIANTS = [
    {},
    {"tag": "v0.0.1"},
    {"tag": "v10.20.30"},
    {"tag": "3.56.0"},
    {"tag": "v3.56"},
    {"tag": "v3.56.0.1"},
    {"tag": " v3.56.2 "},
    {"tag": ""},
    {"tag": None},
    {"version": "v3.55.0"},
    {"version": "3.55"},
    {"version": "03.055.00"},
    {"version": "bad"},
    {"version": ""},
    {"args": []},
    {"args": ["release", "view", "--json", "tagName"]},
    {"args": ["--dry"]},
    {"args": ["--refresh", "--repo", "owner/other"]},
    {"args": ["--repo=owner/third", "--dry-run"]},
    {"args": {"dry": True}},
    {"args": {"refresh": True}},
    {"args": {"repo": "owner/other", "dry_run": True, "refresh": True}},
    {"check": False, "result": {"returncode": 1, "stderr": "boom"}},
    {"check": True, "result": {"returncode": 2, "stderr": "  bad\n"}},
    {"result": {"returncode": 0, "stdout": ""}},
    {"result": {"returncode": 0, "stdout": "null"}},
    {"result": {"returncode": 0, "stdout": "{\"tag_name\": \"v3.56.0\", \"n\": 3}"}},
    {"result": {"returncode": 0, "stdout": "not json"}},
    {"result": {"returncode": 1, "stdout": "3.56.0\n", "stderr": "404"}},
    {"error_stage": "json"},
    {"error_stage": "runtime", "error": "synthetic failure"},
    {"error_stage": "other"},
    {"repo": "", "path": "CHANGELOG.md", "ref": ""},
    {"path": "CHANGELOG.en.md", "ref": "v3.56.0"},
    {"text": EN_LOG, "version": "v3.56.0"},
    {"text": CN_LOG, "version": "3.55.0"},
    {"text": CN_LOG, "version": "9.9.9"},
    {"text": "", "version": "3.56.0"},
    {"body": "- 普通行\n\n\n\n- 另一行"},
    {"body": ""},
    {"cn": "- 只有中文", "en": ""},
    {"cn": "", "en": "- English only"},
    {"cn": "", "en": ""},
    {"date": ""},
    {"tags": []},
    {"tags": ["v3.56.0"]},
    {"tags": [{"name": "v3.56.0"}, {"name": "v3.55.0"}]},
    {"tags": ["v3.57.0", "v3.56.0", "v3.56.1"]},
    {"releases": []},
    {"releases": [{"tag_name": "v3.56.0"}]},
    {"releases": {"tag_name": "v3.56.0"}},
    {"releases": ["v3.56.0", "v3.55.0"]},
    {"head": "1234567"},
    {"head": ""},
    {"dry": True},
    {"refresh": True},
    # audit P2: repo/path/ref validation, rejected with no calls/notes
    {"repo": "owner/repo\n```\necho pwned #`id`"},
    {"repo": "owner/repo`id`"},
    {"repo": "owner"},
    {"repo": "a/b/c"},
    {"repo": "-owner/repo"},
    {"repo": "own--er/repo"},
    {"repo": "owner/.."},
    {"repo": "owner/re po"},
    {"repo": "owner/repo?x=1"},
    {"repo": "a" * 40 + "/r"},
    {"repo": "o/.github"},
    {"repo": "a-b/c.d_e-f"},
    {"path": "../VERSION"},
    {"path": "VERSION?x=1#frag"},
    {"path": ""},
    {"path": "/VERSION"},
    {"path": "a//b"},
    {"path": "docs/a-b_c~d.txt"},
    {"ref": "main&per_page=1"},
    {"ref": "-main"},
    {"ref": "a..b"},
    {"ref": "a/.hidden"},
    {"ref": "feature/x-1.2"},
    {"args": ["--repo", "owner/repo\nbad"]},
    {"args": {"repo": "owner/repo`id`"}},
    {"args": ["--repo=owner/other", "--dry"]},
]


def main():
    cases = []
    for op in OPS:
        for i, variant in enumerate(VARIANTS):
            inp = copy.deepcopy(BASE[op])
            inp.update(copy.deepcopy(variant))
            cases.append({"name": "%s-%d" % (op, i), "op": op,
                          "input": inp,
                          "expected": OPS[op](copy.deepcopy(inp))})
    out = pathlib.Path(__file__).parent / "fixtures.json"
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(len(cases), "fixtures")


if __name__ == "__main__":
    main()
