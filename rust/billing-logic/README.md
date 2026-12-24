# billing-logic（老三 muse-3）

Rust 账单/发票解析与判定纯逻辑模块，规格公开版 v3.9
（`tgbot/billing.py` + `tests/test_billing.py` +
`tests/test_billing_daily_report_web.py`，规格包 `rust-billing.zip`，
file_id `ff2be04a5de615964158b6231e10cd4d`，24531 字节，sha256
`ea645e30a42b653d8d2bd5107c52b388c3a450b33b0ef8602d410820869408ec`）。
std-only 零第三方依赖，JSON stdin/stdout schema version=1，
stdin 上限 1 MiB，不接执行、不部署、无网络与系统调用：
不调 OCI CLI、不停机、不读写状态文件。调用方把 API 原始
`items`/实例 dict 与显式 `now`（ISO-8601 UTC）传入，纯逻辑
确定性输出；Python 原版 `now` 缺省取当前时间，这里必填以便差分。

## Ops

请求：`{"op": "...", "version": 1, ...}`；成功输出
`{"ok": true, "version": 1, "result": {...}}`；解析/schema/未知 op/
超限/非法输入输出 `{"ok": false, "version": 1, "error": {"code",
"message"}}` 且退出码 2，供 Python 薄封装回退参考实现。

- `clean_region` `{value}`：非空字符串 strip 后返回，否则 null。
- `cross_region_reason` / `unknown_home_reason`：中英双语判定理由，
  与 Python 版逐字一致。
- `is_protected_instance` `{instance}`：保护名单判定（公开版
  NEVER_STOP_OCIDS 为空，显示名名单照抄）；输出 `{protected, by}`。
- `month_bounds` `{now?, month?}`：UTC 月起止；month 格式不对报
  `month 格式不对：…，应为 YYYY-MM`（与 Python ValueError 文案一致）。
- `parse_mtd_cost` `{items}`：`fetch_mtd_cost` 的解析半段，严格校验
  computed-amount（None/空按 0，布尔/非数值/非有限数整单报错，
  文案 `computed-amount 异常：<repr>`），空白币种回退 SGD。
- `parse_daily_costs` `{items, now, month?}`：按日累加、补 0、
  amount 保留 4 位（Python round 半偶）。
- `usage_time_window` `{months=3, now}` / `six_months_start` `{now}`。
- `usage_currency` `{items, fallback}` / `usage_total` `{items}`
  （`fmt_usage_total` 的数值半段；i18n 文案不在规格包内，不做）。
- `to_float` `{value}`：布尔/非数值/非有限数记 0。
- `normalize_invoices` `{items}`：`fetch_invoices` 的归一化半段
  （kebab/camel 双字段名、币种对象、round4、按日期倒序稳定排序），
  输出 `{invoices, has_unpaid}`。
- `is_invoice_unpaid` `{invoice}`：OPEN/PAST_DUE 未缴、CLOSED 零
  余额不算、其余看余额。
- `list_subscribed_regions` `{data}`：READY 区域代码列表。
- `classify_instances` `{home_region, regions:[{region, instances|
  error}], stop_paid=true}`：`check_account_billing` 的判定核心
  （A1 租户总量按创建时间分配、跨区 disk_only/compute_and_disk/
  cross_e2_uncertain、home 区不明 uncertain、free_over 文案逐字），
  只输出 `would_stop` 名单，绝不执行停机。
- `collect_billing_alert_records` `{results, prev_state, checked_at,
  labels?, manual?}`：结构化告警记录 + 文案列表（label 缺省回退
  profile 名；原版走 profile_display_name，封装层传 labels）。
- `fmt_billing_alerts` `{alerts}`：告警通知全文。
- `public_billing_report` `{state, profiles, labels?}`：网页展示
  形状（兼容旧 state、状态判定、告警历史倒序）。
- `build_billing_state` `{results, prev_state, alert_records,
  checked_at, manual?, profiles?}`：新状态生成（失败账号保留旧
  快照、历史截断 50 条），只返回 state 对象不落盘。

容错差异（Python 版会抛异常的输入）：非数组按空数组、非对象
条目在发票归一化中跳过、truthy 非数值 ocpus/memory 按 0；
`now`/`checked_at` 必填。正常输入与 Python 版逐字段一致
（差分验证）。

## 文件

- `src/main.rs`：stdin/stdout、op 分发、错误码、1 MiB 上限。
- `src/json.rs`：最小 JSON 解析/序列化（复用 quota-logic 版）。
- `src/billing.rs`：20 ops 纯逻辑。
- `python/billing_reference.py`：参考 oracle，stub 掉
  tgbot.config/i18n/_secure_io 与 oci.instance 后直接加载规格包
  `tgbot/billing.py`（`$BILLING_SPEC` 可指定路径），假 cli 喂
  items，classify 走原版 `check_account_billing`（stop 只记录）。
- `tests/differential.py` + `tests/fixtures.json`：差分测试 56 例
  （含 5 例错误文案/退出码比对）。

## 验证

```sh
cargo build --release
cargo clippy --release -- -D warnings   # 干净
python3 tests/differential.py           # cases=56 passed=56 failed=0
```
