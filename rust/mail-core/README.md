# mail-rust — 邮件清洗纯逻辑（影子池）
构建：`cd rust && cargo build --release`（或 --offline 用本地缓存）
单测：`cd rust && cargo test`
差分：`python3 run_differential.py [binary] [mail-src-dir]`
调用：`echo '{"schema_version":1,"op":"extract_code","input":{"text":"验证码是 483920"}}' | rust/target/debug/mbot-mail-core`
规格见 SPEC.md，差分结果见 DIFFERENTIAL-REPORT.md。
不接执行、不部署；失败回退 Python。
