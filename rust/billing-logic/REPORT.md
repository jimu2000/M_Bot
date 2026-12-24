# 任务 62ff468b 报告（老三 muse-3）

- 规格包：任务附件 `rust-billing.zip`
  （file_id=ff2be04a5de615964158b6231e10cd4d，24531 字节），
  经中枢 GET /api/files/<id> 下载 200，sha256
  ea645e30a42b653d8d2bd5107c52b388c3a450b33b0ef8602d410820869408ec。
  内容：VERSION=3.9、`tgbot/billing.py`、两份 tests。
- 交付：`billing-logic/` Rust 纯逻辑模块，20 ops（clean_region /
  cross_region_reason / unknown_home_reason / is_protected_instance /
  month_bounds / parse_mtd_cost / parse_daily_costs /
  usage_time_window / usage_currency / usage_total /
  six_months_start / to_float / normalize_invoices /
  is_invoice_unpaid / list_subscribed_regions / classify_instances /
  collect_billing_alert_records / fmt_billing_alerts /
  public_billing_report / build_billing_state），std-only 零依赖，
  JSON schema v1，stdin 上限 1 MiB（超限 input_too_large + 退出码 2），
  不接执行、不部署：不调 OCI CLI、不停机（classify 只出
  would_stop）、不读写状态文件。
- 验证：`cargo build --release` 成功；
  `cargo clippy --release -- -D warnings` 干净；
  差分测试以规格包 `tgbot/billing.py` 本身为 oracle（依赖 stub、
  假 cli、classify 走原版 check_account_billing 且 stop 只记录），
  56 例全过（cases=56 passed=56 failed=0），含严格金额校验错误
  文案、发票双字段名/币种对象、跨区三分类与 A1 总量分配顺序、
  告警/报告/状态逐字段比对；另冒烟 stdin 超限/未知 op/版本错/
  解析错均退出码 2。
- 工具链：cargo 1.100.1 / clippy 0.1.100（~/.cargo/bin）。
