# oci-readonly（Rust 第四批：外部调用 OCI 只读接线）

范围：OCI **只读**查询的纯计算——请求载荷/签名材料准备、响应解析、
分页判定。Rust 只判定/纯计算，Python 执行全部副作用。

## 安全边界（硬规则）

- 私钥只由 Python/SDK 从 `key_file` 读取，**永不进 Rust 的
  stdin/argv/日志**；Rust 不签名、不发请求、不碰网络。
- 任一字符串字段含私钥/密钥材料标记（`PRIVATE KEY`、`BEGIN RSA`
  等）直接拒绝 `secret_material_rejected`，且不回显原文。
- 写操作不碰：`build_request`/`signing_material` 只接受 GET/HEAD，
  其余 `method_not_readonly`。
- 签名失败/ Rust 任何失败（信封不符、超时、超限、非零退出）一律
  回退 Python 路径；shadow 以 Python 为准，不一致只记哈希。
- 开关：`MBOT_RUST_EXEC=off`（默认）/shadow/on；
  `MBOT_RUST_EXEC_MODULES` 显式放行才含 `oci-readonly`
  （未设=全部已接线模块，空串=fail-closed 全不放行）；off 回滚。

## Ops（桥信封 schema_version=1，顶层 op 回显 + result 内 op 回显）

| op | 输入 | 输出要点 |
|---|---|---|
| `build_request` | service/region/method/path/query | host、url_path、canonical_query、request_target |
| `signing_material` | method/request_target/host/date/tenancy_id/user_id/fingerprint[/opc_request_id] | key_id、headers、signing_string（Python 用私钥对 signing_string 做 RSA-SHA256） |
| `parse_response` | status/headers/body | category（ok/capacity/rate_limit/quota/not_found/auth/error）、retryable、request_id、next_page、item_count、error_code |
| `pagination_decision` | next_page/page/max_pages/seen_tokens | action（continue/stop）、reason |

- `parse_response` 分类顺序与 `oci/client.py` `_ERROR_PATTERNS`
  一致（`NotAuthorizedOrNotFound` 先于 `NotAuthorized`）；
  不返回 message 原文（可能含 OCID），只回白名单字符集的 error_code。
- 已接线调用点（v3.62）：`oci/client.py classify_error` 经
  `rust_bridge.dispatch("oci-readonly", "parse_response", ...)`
  双跑（status=0、非 JSON 文本；JSON 形文本只走 Python）。
  其余 3 op（build_request/signing_material/pagination_decision）
  无纯 Python 调用点（SDK/CLI 内部完成），保持 wired=False
  fail-closed，理由见仓根 `RUST-BRIDGE-WIRING.md`。
- install.sh 通用构建会把本 crate 编进 `rust-bin/oci-readonly`
  （目录名=二进制名），构建失败自动回退 Python，不中断安装。

## Cloudflare / 通知发送：设计清单（本批不实现）

Cloudflare（只读查询先行，与 OCI 同构）：
- [ ] Rust 纯计算：zone/record 查询的 method/host/path/query
  规范化、响应 envelope（success/errors/result_info 分页）解析、
  错误分类（auth/rate_limit/not_found）与重试判定。
- [ ] API Token 永不进 Rust stdin/argv/日志；Python 持 token
  组 `Authorization` 头并发送；Rust 只回 header *名字*清单。
- [ ] 写操作（DNS 增删改）不进本批；后续单独评审，须两步确认。

通知发送（Bark/Telegram）：
- [ ] Rust 纯计算：消息模板渲染、长度截断、去重键、重试退避
  判定、通道选择判定（双通道/静默时段）。
- [ ] Bark Key / TG Bot Token 永不进 Rust；加密（AES）与发送
  由 Python 做；Rust 输出不含任何凭据字段。
- [ ] 发送结果解析（HTTP 状态/错误码分类）可复用
  `parse_response` 的 category 模式。

## 验证

- `cargo build --release`（std-only，零第三方依赖）
- `python3 tests/differential.py`：62 例对 Python 参考实现
  （`python/oci_readonly_reference.py`）零不一致，错误信封 3/3
  （坏 JSON/未知 op/>1MiB stdin 均 exit 2 回退）。
- `python3 tests/fuzz.py 500`：种子随机差分 500/500。
- 桥与接线测试：`tests/test_rust_bridge.py`（oci-readonly 两例）、
  `tests/test_oci_classify_rust.py`（off/shadow/on/回退）。

## code_self_check（五维 11 项）

| 维度 | 项 | 结论 |
|---|---|---|
| 正确性 | 1 差分对参考实现 | 62/62 + fuzz 500/500 零不一致 |
| 正确性 | 2 边界/拒绝路径 | 写方法、坏 region/path/host/date/fingerprint、密钥材料均有稳定错误码 |
| 安全 | 3 凭据不进 Rust | 私钥/token 不入 stdin/argv/日志；密钥标记主动拒绝不回显 |
| 安全 | 4 副作用隔离 | Rust 无网络/文件写；签名发送全在 Python；result 无 calls/logs |
| 安全 | 5 输入上限 | stdin 1MiB 硬顶，超限 exit 2；桥侧 stdout/stderr/超时上限沿用 |
| 可靠性 | 6 失败回退 | 信封/op 回显/枚举校验不过即回退 Python；on 模式同样回退 |
| 可靠性 | 7 shadow 观察 | shadow 以 Python 为准、限频、只记哈希；默认 off |
| 可维护 | 8 单一事实来源 | 分类顺序镜像 `_ERROR_PATTERNS` 并注明；参考实现即规格 |
| 可维护 | 9 脱敏 | 示例全占位符（ocid1...example、aa:bb:... 指纹）；公开版 SSH 16789 不涉及本 crate |
| 供应链 | 10 依赖 | std-only 零第三方依赖；json.rs 复用仓内既有模块 |
| 发布 | 11 回滚 | `MBOT_RUST_EXEC=off` 或 MODULES 去掉 oci-readonly 即回滚；不部署不 on 由合并方控制 |

## 基线说明

任务基线为公开仓 v3.61（第二批合并中）；交付时 GitHub main 仍为
v3.60（0d5b635），本批以隔离新 crate + 桥注册 + 单调用点方式
实现，与第二批模块无耦合，可直接叠加到 v3.61。未部署、未 on、
未直推 main、未动 .160。
