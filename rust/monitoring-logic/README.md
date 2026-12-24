# monitoring-logic（老三 muse-3）

Rust 监控/状态判定纯逻辑模块，规格公开版 v3.9
（`tgbot/monitoring.py` + 三份 tests，规格包 sha256
`5c1ebe9df81122df82fb29c11abc11e97d8c909dbc0d379fb772758ffa521039`）。
任务原写 instance_state，该文件不存在，已按任务更正改
monitoring.py。std-only 零第三方依赖，JSON stdin/stdout schema
version=1，stdin 上限 1 MiB，不接执行、不部署、无网络与文件 IO。
远程命令生成（guard_*_command）与 IP 城市查询不在本模块内。

## Ops（37）

请求：`{"op": "...", "version": 1, ...}`；成功输出
`{"ok": true, "version": 1, "result": {...}}`；解析/schema/未知 op/
超限/非法输入输出 `{"ok": false, "version": 1, "error": {"code",
"message"}}` 且退出码 2，供 Python 薄封装回退参考实现。时间相关
op 必须传 `now`（ISO-8601 字符串），纯逻辑不取当前时间。

- 常量/阈值：`constants`、`fmt_threshold_gb`、
  `parse_custom_threshold_gb`、`traffic_guard_action_label`、
  `next_traffic_guard_action`。
- 流量看门狗：`normalize_traffic_guard_instance_ids`、
  `traffic_guard_in_scope`、`default_traffic_guard`、
  `normalize_traffic_guard`、`traffic_guard_profiles {data}`、
  `load_traffic_guard {data, profile}`、
  `merge_save_traffic_guard {data, cfg, profile}`（save 的纯合并
  半部，返回 stored 文档 + saved 租户 cfg，不写盘）、
  `should_trigger_traffic_guard {cfg, used_gb, now}`、
  `record_traffic_guard_trigger {cfg, now}`、
  `current_month_transfer_gb {items, now}`、
  `parse_vnstat_monthly_gb {json_text, now}`。
- 停机保活：`normalize_keepalive {data}`、
  `normalize_keepalive_state {data}`、
  `keepalive_enabled_instances {cfg}`（排序后数组）、
  `keepalive_record_failure {state, instance_id}`、
  `keepalive_record_success`、`keepalive_reset_instance`。
- SSL/域名：`normalize_ssl_watch {data}`、
  `ssl_reminder_due {days_left, reminded}`、
  `normalize_domain {text}`、`is_valid_domain {domain}`。
- 监控规则：`monitor_rule_kind_label`、`next_monitor_rule_id`、
  `normalize_monitor_rule {raw, rule_id?}`、
  `normalize_monitor_rules {data}`、
  `add_monitor_rule {rules, fields, now}`、
  `update_monitor_rule {rules, rule_id, fields}`、
  `delete_monitor_rule {rules, rule_id}`、
  `set_monitor_rule_enabled {rules, rule_id, enabled,
  acknowledged_capacity_risk}`、
  `record_monitor_rule_trigger {rules, rule_id, now}`、
  `monitor_rule_in_cooldown {rule, now}`、
  `evaluate_monitor_rules {rules, instances, prev_states, used_gb}`
  （auto_stop 已下线：存量规则保留但不评估，与 Python 一致）。

规则 CRUD 的 `rules` 入参是已存文档的行数组，内部先按
`load_monitor_rules` 归一化（坏行丢弃），返回 rule + 归一化后的
全表 rules，等价于 Python 版 load→改→save 后的文件内容。
`_normalize_monitor_rule` 的 ValueError 文案逐字保留在
error.message。

## 文件

- `src/main.rs`：stdin/stdout、错误码、1 MiB 上限。
- `src/json.rs`：最小 JSON 解析/序列化（复用 cpu-logic 版）。
- `src/monitoring.rs`：37 ops 纯逻辑。
- `python/monitoring_reference.py`：参考 oracle，加载规格包
  `tgbot/monitoring.py`（`$MONITORING_SPEC` 可指定路径），
  文件型函数跑临时文件走原 Python 代码路径。
- `tests/differential.py` + `tests/fixtures.json`：差分测试 76 例。

## 验证

```sh
cargo build --release
cargo clippy --release -- -D warnings   # 干净
python3 tests/differential.py           # cases=76 passed=76 failed=0
```
