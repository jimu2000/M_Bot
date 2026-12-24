# 任务 2594eb24 报告（老三 muse-3）

- 任务：Rust 监控判定模块（带规格包）。原写 instance_state
  不存在，按任务更正改 `tgbot/monitoring.py`。规格包 VERSION=3.9，
  sha256 `5c1ebe9df81122df82fb29c11abc11e97d8c909dbc0d379fb772758ffa521039`，
  内容：`tgbot/monitoring.py` + `tests/test_monitoring.py` /
  `test_tgbot_monitoring.py` / `test_v24313_monitor.py`。
- 交付：`monitoring-logic/` Rust 纯逻辑模块，37 ops（常量/阈值
  解析、流量看门狗配置归一化/多租户 profile 合并/触发判定/冷却、
  vnstat 月流量解析、停机保活状态、SSL 提醒判定、域名归一化/校验、
  监控规则 CRUD/冷却/评估），std-only 零依赖，JSON schema v1，
  stdin 上限 1 MiB（超限 input_too_large + 退出码 2），时间由
  `now` 入参注入，不接执行、不部署、无网络/文件 IO。远程命令
  生成（guard_*_command）与 IP 城市查询未纳入。
- auto_stop 已下线语义与 Python 一致：新建 auto_stop 规则报错
  「自动关机规则已下线…」，存量规则保留但 evaluate 不评估。
- 验证：`cargo build --release` 成功；
  `cargo clippy --release -- -D warnings` 干净；差分测试以规格包
  `tgbot/monitoring.py` 本身为 oracle（文件型函数跑临时文件走
  原代码路径），76 例全过（cases=76 passed=76 failed=0），
  覆盖全部 37 ops，含中文文案/错误消息逐字比对、多租户合并、
  冷却边界、规则 CRUD 与停机跃迁评估。
