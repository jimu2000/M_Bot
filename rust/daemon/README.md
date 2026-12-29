# daemon — Rust 长驻判定服务（第六批）

std-only（零 crates.io 依赖）、单进程、stdin/stdout NDJSON 行协议。
替代已接线纯判定 op 的「每次 exec 一个进程」传输；判定语义、桥校验、
三态开关（off/shadow/on）全部不变。默认关，`MBOT_RUST_DAEMON=on`
才启用，off 即回滚。MIT © 2026 jimu2000

## 为什么是 stdin/stdout 行协议，不是 Unix socket

- 生命周期归 Python 桥所有：桥 spawn、握手、超时杀进程组、atexit
  关闭；没有 socket 文件的残留清理、权限、抢占与「谁来拉起守护
  进程」的部署问题，web 与 bot 两进程各持一个 daemon，互不干扰。
- 信任模型与 exec 完全一致：二进制在 `rust-bin/` 白名单内、
  SHA256SUMS 验签后才执行（install.sh 自动构建 `rust/*/` 并按
  目录名落 `rust-bin/daemon`，无需改安装脚本）；最小 env、
  `start_new_session`、stderr 丢弃（防管道堵死）。
- Unix socket 只在「多进程共享一个 daemon」时才有收益；判定是
  微秒级纯计算，单进程串行足够（见下延迟），共享反而引入
  跨进程鉴权与版本协商。将来真需要共享时，行协议可原样搬到
  socket 上，信封不变。

## 协议

一行一请求、一行一响应，复用现有 op 信封，加 `module`（exec 靠
「spawn 了哪个二进制」区分模块，多路复用必须明说）与可选 `id`
（原样回显，桥据此发现流失步串话）：

```
-> {"schema_version":1,"module":"batch112","op":"parse_config_bool","input":{"value":"yes"},"id":7}
<- {"schema_version":1,"module":"batch112","op":"parse_config_bool","ok":true,"result":{"ok":true,"value":true},"id":7}
<- {"schema_version":1,"module":"...","op":"...","ok":false,"error":{"code":"unsupported_op","message":"..."},"id":7}
```

- 内嵌 op 是 `_WIRING` wired=True 的热路径子集 5 个：batch112
  `parse_config_bool`/`parse_chat_value`/`clean_config_value`、
  batch114 `normalize_lang`/`translate_text`（三/四/五批 25 个
  已接线 op 未内嵌、走 exec 核）。语义逐字对齐
  `rust/batch112-core`、`rust/batch114-core`（含 format-spec
  width/precision 上限）；文案表 `include_str!` 同一份
  `../batch114-core/strings_table.json`，启动后只解析一次
  （exec 是每进程重解析）。其余 op 一律 `unsupported_op` 拒绝，
  桥回退 exec——daemon 不扩大判定面，未接线 op 仍 fail-closed。
- 内部 op（module `_daemon`，dispatch 不可达）：`ping` 握手
  （回 protocol + 内嵌 ops 清单，桥核对清单为 wired 清单的非空
  子集并按清单路由：清单外已接线 op 直走 exec 核、不杀 daemon；
  多报未知 op 拒绝启用）、`shutdown`（答完退出 0）。
- 坏行/坏 JSON/未知 op：回错误信封、继续服务；请求行上限
  2MiB（桥侧信封上限 1MiB），超限回 `line_too_large` 并排空
  该行继续；EOF 退出 0；写失败（父进程没了）退出 1。
- JSON 是自写 std-only 解析器（`src/json.rs`）：整数保真
  （i64/u64，不走 f64）、对象保序、深度上限 64、孤代理拒绝。

## 桥侧行为（rust_bridge.py）

- `MBOT_RUST_DAEMON=on/off`，默认 off，未知值按 off 并告警；
  每次调用读 env，改 off 后下一次调用即关进程回 exec（回滚）。
- on 时先走 daemon：启动/握手/超时/EOF/协议错误/同步拒绝
  任一失败 → 回退每次 exec → 再失败回退 Python（与原三态
  语义一致；result 语义校验失败仍只回退 Python，不二次 exec，
  熔断计数口径不变）。
- 失败后 60 秒冷却（冷却期内直走 exec），防坏二进制逐请求
  重 spawn；`daemon_stats()` 计数 served/refused/failed/
  fallback_exec/spawned/cooldown_skips。
- 请求串行化（一把锁）：判定微秒级，串行无吞吐问题，且
  id 回显 + 串行使失步可判定；超时杀进程组后回退。注意
  on 路径既有的并发闸（`_on_sem`=4 非阻塞）仍在：8 线程
  ×50 并发实测 daemon served 200、其余 skipped_busy 回退
  Python（结果正确、单 spawn）。daemon 下放宽该闸是后续
  可选项，本批不改既有熔断/计数语义。
- fork 安全：记录 owner pid，子进程继承的管道直接丢弃另起，
  不杀父进程的 daemon。

延迟实测（本机，translate_text welcome，200 次，桥 `_run` 全程
含验签/信封校验）：exec 中位 2.454ms → daemon 中位 0.044ms
（约 56 倍；exec 每调用含 SHA256 验签 + spawn + 文案表解析）。

## 剩余 Python 行数盘点（v3.62 staging，2026-12-29 实测）

全树 .py 858 文件 / 276,146 行，其中生产代码 131 文件 /
87,415 行（其余：tests/ 195 文件 102,702 行；rust/ 下
spec+差分 Python 532 文件 86,029 行，不随生产运行）：

| 目录 | 文件 | 行数 | 占比（生产） |
|---|---|---|---|
| tgbot/ | 39 | 38,597 | 44.2% |
| web/（routes/ 14,506 + 其余 9,875） | 48 | 24,381 | 27.9% |
| oci/ | 30 | 19,762 | 22.6% |
| 根目录（mbot_config 1,017 / mcp_server 629 / rust_bridge 823） | 3 | 2,469 | 2.8% |
| scripts/ | 2 | 1,118 | 1.3% |
| clouds/ | 9 | 1,088 | 1.2% |

对照：rust/ 已有 149 个 crate、218 个 .rs、107,555 行判定核，
但生产实际接线（wired=True）只有 batch112/batch114 的 5 个 op；
其余判定核是 shadow 证据池，Python 仍是唯一执行者。最大单文件
tgbot/handlers_extra.py 14,055 行。结论：长驻 daemon 解决的是
「已接线热路径的传输成本」（translate_text 是 t() 全站热调用），
不改变 Python 仍占生产 87k 行的事实；后续批次的杠杆在逐模块
接线（wired 化）而非传输，daemon 的 ops 清单随接线逐个内嵌
（握手核对保证旧二进制不会静默吞掉新 op）。

## 扩展新 op 的步骤

1. 先在 exec 核 + Python 调用点完成接线证明（`_WIRING`
   wired=True，见 RUST-BRIDGE-WIRING.md），shadow 零不一致。
2. 把该 op 的纯逻辑按 exec 核语义内嵌进 `src/lib.rs` dispatch，
   加进 `OPS` 清单。
3. `run_differential.py` 语料加该 op，差分全过再发版；
   桥握手会自动要求新二进制覆盖新清单，旧二进制走 exec。

## 测试

- `cargo test`：5 个单元测试（信封/错误形状/5 op/文案表/
  JSON 保真）。
- `python3 run_differential.py`：2,270 条语料，daemon 单进程
  vs exec 逐请求比对 result（类型严格）。结果 2,269 全等 +
  1 条已知分歧：纯浮点渲染时 exec 的 serde/ryu 与 Python repr
  末位不同，daemon 与 Python 一致（900 个随机浮点 fuzz：
  daemon≠exec 150、daemon≠Python 5 且仅指数零填充）。shadow
  比对的基准是 Python，故 daemon 是更忠实的一侧。
- `tests/test_rust_daemon.py`：10 个桥测试（默认关不 spawn、
  复用单进程、未内嵌已接线 op 直走 exec 且 daemon 存活、缺失/
  崩溃/拒绝/垃圾/错 id/握手多报未知 op/挂死超时全部回退 exec、
  冷却、off 回滚关进程、shadow 计数、未验签不执行、真二进制
  5 op）。
