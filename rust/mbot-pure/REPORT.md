# Rust 纯逻辑三模块交付报告（老四）

源码对齐：公开版 jimu2000/M_Bot VERSION 3.8（MIT）。零外部依赖
（Cargo.toml 无 dependencies），无执行层：不 SSH、不联网、不写文件、
不部署。工具链 rustc/cargo 1.100.1（rustup minimal，用户目录）。

## 模块与 Python 对应
- `src/dd.rs` DD 脚本生成：validate/normalize_ssh_port、
  ssh_ports_to_try、validate_dd_password（同禁用字符集）、
  dd_debian_codename、dd_installnet_mirror、dd_netboot_sums_base、
  rewrite_preseed_ipv6_auto（同状态/拒绝条件）、build_dd_script
  （4 组 ipv6×region 模板，模板由 Python 函数生成，差分逐字节一致）。
- `src/version.rs` 版本检查：VERSION 读取语义对齐
  read_panel_version（空/缺失→未知）与 _read_app_version（→空串）；
  head_update_available 对齐 install.sh HEAD≠钉死 tag 才升级、
  远端空→Unknown 跳过；compare_versions 点分数字比较
  （Python 侧无对应函数，nginx 侧用 dpkg --compare-versions，
  此为等价纯逻辑，无法解析→None fail-closed）。
- `src/logparse.rs` 日志解析：bot 日志格式
  `%(asctime)s %(levelname)s %(name)s: %(message)s` 解析与按
  level/logger 聚合、error 收集；log_tail 对齐 read_log_tail
  （默认 30 行）；dd_progress 对齐 _read_dd_progress 末行/SHA256 ok；
  dd_failed_marker 对齐 DD_FAILED: 前缀判定。聚合为新增纯逻辑，
  Python 侧无对应函数。

## 差分测试
`cargo test` 6/6 通过：DD 脚本 4 组合逐字节对 Python 输出、
端口试探顺序 7 例、密码/镜像、preseed 改写 7 例对 Python fixture、
版本比较/更新判定、日志解析聚合。fixture 可用
`tools/gen_fixtures.py <M_Bot-public 路径>` 从公开版重生成
（哑 UUID 密码，非真实凭据）。

## 已知差异/边界
- validate_ssh_port：Python int() 接受 `1_000` 下划线写法，Rust 拒绝。
- build_dd_script 模板钉死当前公开版脚本全文；Python 改脚本后须
  重跑 gen_fixtures 更新模板（差分测试会先红）。
- preseed 改写为手写匹配（无 regex 依赖），覆盖 Python 正则认的
  五段格式；真 TAB/\\t 变体靠段落定位兼容，fixture 覆盖 \\t 形式。
- 未接执行、未部署、未推 GitHub。依赖：无第三方 crate，无 License 问题；
  模板源自 MIT 公开版。
