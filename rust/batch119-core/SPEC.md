# Batch119 SPEC — scripts/auto_release 纯逻辑（VERSION 3.56，zh）

规格来源：老大圈定规格（2026-12-25，VERSION 3.56）；公开版原文未随包，
下列重建假设待老大核对。合成版本/标签/发布，凭据不进 fixture；
subprocess 结果、HEAD、日期作输入，副作用只以 calls/logs 标记表示。
统一标准：schema_version=1 信封、五错误码
（bad_json/bad_schema_version/unknown_op/bad_input/internal）、失败非零
退出、stdin 1MiB 上限、失败回退 Python；影子池，不接执行、不部署。

## Ops（8）
- `version_key`：ver 正则 `^v数字.数字.数字$`，命中回 key 三元组否则 None。
- `gh_command`：subprocess capture text；check 且非 0 → RuntimeError
  `gh <args> failed[: stderr]`。
- `gh_json`：stdout 空按 `null` 解析 JSON；解析错 → JSONDecodeError。
- `fetch_repo_file`：`gh api repos/{repo}/contents/{path}?ref={ref}` +
  raw Accept 头，check=False；rc0 回 stdout 否则空串。
- `changelog_section`：`## [x.y.z] 日期` 段，同版本多段合并（空行连接）、
  取首段日期、body strip。
- `tidy_changelog`：删 `- **升版到…` / `- **Version bump…` 行，折叠多余空行。
- `release_notes`：标题 `M.Bot {tag}`、meta（日期/标签/文档/双语 changelog
  链接）、中文/English 双段（缺一侧 fallback 另一侧、双缺占位）、安装
  wget + upgrade 段。
- 审计修复 2026-12-26：repo/path/ref 手写校验（owner 1-39 位字母数字
  连字符、仓名 1-100 位 `[A-Za-z0-9._-]` 且非 `.`/`..`；path 段
  `[A-Za-z0-9._~-]` 无空段/`.`/`..`；ref `[A-Za-z0-9._/-]` 无 `..`/`//`/
  首尾点斜杠/`.lock` 段/首连字符）。非法直接拒绝：`ok=false`、
  `raises=ValueError`、`message=invalid repo|path|ref`、无 calls/argv、
  notes 为空（auto_release_main 另 `action=INVALID_REPO, return_code=1`）；
  空 repo/ref 仍走原默认。校验在 fetch_repo_file/release_notes/
  auto_release_main 三入口，build_notes 只收已校验 repo。
- `auto_release_main`：repo 默认、dry/refresh；tags paginate 按 ver 排序；
  VERSION 三段（两段补 .0）缺 tag 则 `TAG {tag} {head7}` + POST git/refs；
  releases 查 latest，目标 release 已存在且非 refresh → NO_CHANGE；
  否则 REFRESH（edit）/RELEASE（create），dry 跳过写调用；notes 经
  tempfile `--notes-file`、标题 `M.Bot {tag}`，事后 view verify latest；
  actions/NO_CHANGE return_code 0，runtime 错 return_code 1。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、calls/logs 标记）。
- error_stage 枚举 runtime/json/other，未知 stage 落成功路径。
- 默认 repo 假设 `jimu2000/M_Bot`；fetch ref 默认 main、路径拼 `?ref=`。
- gh 失败文案、JSON 解析错文案（统一 `invalid JSON from gh`，不回显原文；
  Python 的 NaN/Infinity 等非标准 JSON 两侧不一致，fixture 不覆盖）。
- changelog 标题日期分隔符、合并连接符；tidy 折叠空行与 strip。
- notes 模板全文（meta 链接、安装 wget/upgrade 命令、fallback 占位文案）。
- main：args 接受 dict 或 argv 列表（--repo/--dry/--dry-run/--refresh）；
  tags/releases 接受字符串或 dict 列表；VERSION 两段补 .0、三段去前导零；
  dry 时仍列 TAG/RELEASE/REFRESH action 但不发写调用；verify 用
  `gh release view --json tagName` 并记 `LATEST {tag}` 日志；
  tempfile 路径以 `<tempfile>` 占位。
- strip/lower 近似，长度按 Unicode 码点计（head7），数值位接受数字字符串。
