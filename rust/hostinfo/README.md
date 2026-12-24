# hostinfo-logic（老三 muse-3）

Rust 主机信息解析纯逻辑模块，规格公开版 v3.9
（`tgbot/os_version.py`、`tgbot/cpu_model.py`）。std-only 零第三方
依赖，JSON stdin/stdout schema version=1，stdin 上限 1 MiB，
不接执行、不部署、无网络与系统调用。缓存/SSH/文件 IO 未移植。

## Ops

请求：`{"op": "...", "version": 1, ...}`；成功输出
`{"ok": true, "version": 1, "result": {...}}`；解析/schema/未知 op/
超限输出 `{"ok": false, "version": 1, "error": {"code", "message"}}`
且退出码 2，供 Python 薄封装回退参考实现。

- `parse_os_version` `{text}` → `{os_version}`：镜像规格函数。
  输入为 os-release + `---DEBIAN_VERSION---` 标记 + debian_version
  的命令输出；Debian 优先小版本（如 13.7），其他用 VERSION_ID；
  VERSION_ID 非纯数字取数字头（`22.04 LTS`→`22.04`）；无可用版本
  用 PRETTY_NAME 兜底（去尾部括号代号）；结果截断 40 字符；
  解析不出为 null。falsy text → null，truthy 非字符串按
  Python `str(text)` 处理。
- `parse_cpu_model` `{text}` → `{cpu_model}`：镜像规格函数。
  取第一行冒号后非空值，去 `(R)`/`(r)` 压空白；AMD EPYC 取前
  3 token、Ampere 取前 2、Intel 取前 4（不足 token 数则整串
  截断 40 字符）；`Neoverse-N1`→`Ampere Altra`；解析不出 null。
- `short_distro_name` `{name, distro_id?}` → `{short_name}`：
  镜像 `_short_distro_name`（规格忽略 distro_id）；已知发行版
  子串匹配（debian/ubuntu/oracle/rocky/almalinux/centos/fedora/
  alpine/arch/opensuse，顺序同规格），未知取首词；非字符串/
  缺失 name → null（JSON schema 定义，规格函数本身会抛错）。
- `parse_host_info` `{os_text, cpu_text}` →
  `{os_version, cpu_model}`：组合便利 op，规格无对应单函数，
  语义由 `python/hostinfo_reference.py` 定义。

- `cpu_error_labels` `{error}` → `{zh, en}`：镜像 `cpu_error_labels`，空→双 null，否则双语检测失败文案（老四 host-info 新增函数，其余与已入仓重复未收）。

已知差异（真实检测命令输出不触发）：版本号数字只认 ASCII
（Python `re \d` 还认 Unicode 十进制数字）；分行只认 `\n`/`\r\n`
（Python `splitlines` 还认更多边界）。

## 文件

- `src/main.rs`：stdin/stdout、op 分发、错误码、1 MiB 上限。
- `src/json.rs`：最小 JSON 解析/序列化（复用 cpu-logic 版）。
- `src/hostinfo.rs`：四 ops 纯逻辑。
- `python/hostinfo_reference.py`：参考语义（差分 oracle）。
- `python/hostinfo_logic_rust.py`：薄封装，Rust 失败回退参考实现。
- `tests/differential.py` + `tests/fixtures.json`：差分测试，路径
  参数化（`--binary/--reference/--fixtures` + `HOSTINFO_LOGIC_*`
  环境变量）。

## 验证

```sh
cargo build --release
cargo clippy --release -- -D warnings
python3 tests/differential.py   # cases=62 passed=62 failed=0
```
