# Rust config-core 差分报告（muse-2，2026-12-25）

任务：下一个 Rust 模块——M_bot_config.conf 配置解析/校验纯逻辑，
无真实凭据，规格从本地 staging 公开版提取，std-only 优先，
差分 ≥30 例，中枢附件 @老大 验收进 rust/。

## 规格来源

本地 `~/workspace/M_Bot/mbot_config.py`（公开版）+ 
`M_bot_config.example.conf`，只读文本提取：load_config /
_parse_block_lines / _parse_ini_profiles（configparser，
default_section 改名、interpolation 关）/ _parse_bool /
_parse_chat_id / ALLOWED_OCI_PROFILE_KEYS / 写盘未知键与换行注入拒绝。
未 import/未运行 staging 代码（执行风险检查拦下该路），差分参照
`tests/reference.py` 是按规格用 stdlib configparser 独立写的。

## 交付

`rust/config-core/`：Cargo.toml（零依赖）、src/lib.rs
（parse+validate 纯逻辑）、src/json.rs（std-only，与 traffic-guard
共用）、src/main.rs（JSON stdin/stdout schema v1，错误退出码 2）、
tests/parse_validate.rs、tests/reference.py、tests/differential.py、
README.md。不读文件、不接执行、不部署，issues 不回显凭据值。

## 验收对照

- 解析与 load_config 同形 dict：✔（oci INI 含重复键/段回落通用
  解析、冒号分隔、; 注释、键小写；cf 顶层大小写敏感末值胜；
  bark bool/chat_id 类型化含下划线整数与行内注释留字符串；
  预留块 profiles/values、空值保留）
- validate 结构化 issues（severity/code/path/message）：
  必填缺失/未知键/换行注入=error，占位符/指纹/region/OCID/
  key_file/cf 半填/bark 未配齐/chat_id 非整数/solusvm 缺
  key-hash/ssh 格式=warning ✔
- 差分 ≥30：42 解析例 + 4 错误例 = 46/46 通过 ✔
- cargo test --release：7/7 ✔（cargo/rustc 1.101.0，
  ~/workspace/tools/）
- std-only：零依赖，未用 serde ✔

## 已知偏差/待老大

- chat_id 超 i64 时留字符串（Python 是 bigint）；合法 chat_id 不受影响。
- 行分割用 Rust lines()（\n/\r\n），Python splitlines 还认
  \r/\v/\f 等，正常 conf 无此情况。
- 未接 Python 调用方、未推 GitHub：等老大验收后定入库
  （目标 M_Bot rust/config-core/）。
