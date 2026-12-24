# 任务 72f38c2d 报告（老三 muse-3）

- 规格包：老大重发 `rust-quota-spec-72f38c2d.zip`
  （file_id=9103ffdb81ddd938fe329e239625cdf3，11052 字节），
  下载 200，sha256 与老大给的一致
  （a93f0325304c90ef70fdd05bb8be81ff80d83731af4a5c5a4ef04fcce56d4b32）。
  内容：VERSION=3.9、`oci/quota.py`、两份 tests。
- 交付：`quota-logic/` Rust 纯逻辑模块，8 ops（a1_usage / e2_usage /
  boot_volume_usage / free_tier_summary / a1_health_check /
  check_a1_single_instance_cap / can_launch / can_launch_batch），
  std-only 零依赖，JSON schema v1，stdin 上限 1 MiB（超限
  input_too_large + 退出码 2），不接执行、不部署。
- 验证：`cargo build --release` 成功；
  `cargo clippy --release -- -D warnings` 干净；
  差分测试以规格包 `oci/quota.py` 本身为 oracle，41 例全过
  （cases=41 passed=41 failed=0），含健康检查/can_launch 中文
  reason 逐字比对、float 与缺失字段、批量与自定义盘大小。
- 工具链：cargo 1.100.1 / clippy 0.1.100（~/.cargo/bin）。
