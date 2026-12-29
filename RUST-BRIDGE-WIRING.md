# Rust 桥接线清单与纯判定证明（P1-5，基线 v3.60/0d5b635）

机器可查版在 `rust_bridge.py` 的 `_WIRING` 注册表：`_OPS` 中每个 op
必须有接线条目（测试 `test_wiring_registry_covers_all_ops` 断言集合相等）；
`wired=False` 的 op 在 off/shadow/on 三态一律只走 Python、绝不执行 Rust
二进制（测试 `test_unwired_op_never_runs_rust`）。只有下表 wired=True 的
5 个 op 允许 shadow/on。

## 已接线（wired=True）：逐 op 纯判定证明

| module/op | Python 调用点 | python_fn（_py 闭包） | 纯度依据 | 副作用归属 |
|---|---|---|---|---|
| batch112/parse_config_bool | mbot_config._parse_bool | isinstance + str.strip().lower() 集合成员判断 | 只读参数，无 I/O、无全局写、无日志 | 调用方拿到 bool 后写配置（Python） |
| batch112/parse_chat_value | mbot_config._parse_chat_id | str.strip() + int() 解析，失败回字符串 | 只读参数，异常被捕获为返回值 | 调用方写 chat_id（Python） |
| batch112/clean_config_value | mbot_config._clean_value | str.strip() + 去 \r/\n | 纯字符串变换 | 调用方拼配置行写盘（Python） |
| batch114/normalize_lang | tgbot.i18n.normalize_lang | strip/lower + 表查 zh/en/None | 只读参数与常量表 | 调用方存语言偏好（Python） |
| batch114/translate_text | tgbot.i18n.t → _t_py | STRINGS dict 查表 + str.format(**kwargs) | 只读 STRINGS，format 失败回原文；kwargs 须 JSON 可序列化才走桥 | 调用方发消息（Python） |

共同契约（桥强制，非口头约定）：payload 须纯 JSON 数据 dict、拒保留键
（schema_version/version/op/ok/result/error）与 calls/logs 标记；result
键集与类型按 _RESULT_SPEC 白名单、值域按 _semantic_ok（含本补包 P1-4
界）；extract 输出须纯数据；信封 schema_version 严格 int 1 且 op 回显
必带并与请求一致（P2-2）。任一违反：on 回退 Python、shadow 计数丢弃。

## 未接线（wired=False）：fail-closed

- batch112/unquote_env_value：mbot_config._unquote_env_value 目前直调、
  不经 dispatch，无接线点纯度证明，故三态只走 Python；接线时先补本表
  与 _WIRING 再改 wired=True。
- instance-state/quota-guard/scheduler-decision 各 decide、tgroute 9 ops：
  第二批判定核已有 main 与差分证据，但尚无 Python 调用点接线；接线前
  不得 shadow/on（桥强制），逐模块 shadow 零不一致后才可 on、off 回滚。

## 三态副作用计数（与审计原文口径对齐）

审计原文「off=1/shadow=1/on=1 且只由 Python 产生、判定与执行分离」指
**执行器副作用**：调用方在 dispatch 返回后应用结果（写配置/发消息），
三态均恰 1 次、只由 Python 产生，Rust 只回纯数据判定。旧测试断言的
on 时 python_fn=0 次是**纯计算**计数，与副作用计数是两个量，已修正
测试分别断言（test_pure_contract_three_state_side_effects）：
- 执行器副作用：off 1 / shadow 1 / on 1
- python_fn 纯计算：off 1 / shadow 1 / on 校验通过 0、on 回退 1
纯计算被 Rust 判定替代不丢任何副作用，正因上表逐 op 已证明 python_fn
无副作用；若某 op 的 python_fn 将来引入副作用，必须先改 wired=False。
