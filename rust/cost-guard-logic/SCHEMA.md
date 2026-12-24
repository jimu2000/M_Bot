# M.Bot 成本熔断决策核 Rust 二进制 JSON Schema（P0-1）

规格来源：公开版 v3.8 `cost_guard.py`（1747 行，sha256
`945ff14e867b82a27cfffc66b60e03f47ae983985f81df85c8ca1a3b730e717d`）
抽取的十个纯逻辑函数，见 `cost_guard_pure_spec.py`。现有 Python 是唯一
规格，Rust 行为与 Python 不一致时以 Python 为准改 Rust。

## 进程模型

- 独立二进制，一次调用处理一个请求：stdin 读入一个 JSON 对象，
  stdout 写出一个 JSON 对象后退出。无守护、无状态、不碰网络/文件/
  环境变量/系统时间——`now`、保护名单、profiles 一律由输入传入。
- Python 薄封装负责采集、配置读写、通知、执行；二进制失败（非零退出、
  超时、输出非法、schema 版本不符）时封装回退现有 Python 逻辑。
- stderr 只写诊断日志，不写结果；stdout 只写一个 JSON 对象。

## 请求信封

```json
{
  "schema_version": 1,
  "op": "classify_instances",
  "input": { }
}
```

- `schema_version`：整数，当前 `1`。二进制收到不认识的版本必须报错
  退出（见错误信封），不得猜测执行。
- `op`：下表十个操作之一，与 Python 函数一一对应。
- `input`：该 op 的参数对象。未知字段忽略；缺失字段按 Python 默认值
  语义处理（`None`/空），不得自行发明默认值。

## 响应信封

成功：

```json
{ "schema_version": 1, "ok": true, "result": { } }
```

失败：

```json
{ "schema_version": 1, "ok": false,
  "error": { "code": "bad_schema_version", "message": "..." } }
```

错误码：`bad_json` / `bad_schema_version` / `unknown_op` /
`bad_input` / `internal`。失败时退出码非零，封装据此回退 Python。

## 通用类型

- 实例记录（instance record）：JSON 对象，键名与 Python 原文一致，
  含连字符键：`id`、`display-name`、`name`、`shape`、
  `lifecycle-state`、`time-created`、`region`、`home_region`、
  `shape-config`（`{ocpus, memory-in-gbs}`）、`public-ip` /
  `public_ip`、`ip_unknown`。未知键原样透传（classify 输出保留输入
  全部键，再覆写判定字段）。
- classified 记录：实例记录 + `classification`
  （`paid|free|uncertain|not_running`）、`reason`、`reason_en`、
  `home_region`、`cross_region`，及按情形出现的 `billing_kind`
  （`disk_only|compute_and_disk|cross_e2_uncertain`）、`compute_free`。
  字段缺失与 `null` 的区别须与 Python 一致：Python 只在对应分支
  设置 `billing_kind`/`compute_free`，Rust 不得补默认键。
- cfg：`normalize_cost_guard` 输出的完整配置对象（字段见夹具
  `normal-01`）。后续 op 的 `cfg` 输入即此对象（或其子集，Python
  用 `.get` 读取，缺失按原文语义）。
- 时间：ISO 8601 字符串。输入 `now` 必须带时区偏移
  （如 `2026-12-11T12:00:00+00:00`）；记录内 `time-created` /
  `last_checked_at` / `at` 按 Python `_parse_time` 语义解析
  （无时区按 UTC，解析失败按缺失）。注意 Python 3.12
  `datetime.fromisoformat` 可解析 `Z` 后缀，Rust 须同样接受。
- 数字：OCPU/内存可为整数或浮点；阈值/金额为浮点。输出数字不得
  把 `1.0` 写成字符串；整数值浮点（如 `used_ocpu` 拼进 reason 的
  形式）只影响 reason 文案，见下方 reason 约定。
- 注入名单（凡涉及保护判定的 op 均可带，缺省空）：
  `env_protected_ips`（字符串数组，原环境变量
  `MBOT_PROTECTED_DD_IPS` 的解析结果）、`never_stop_ocids`、
  `never_stop_names`（旧保护名单）。Rust 不得写死任何真实
  OCID/IP/名称，名单只能来自输入。

## 十个 op

| op | Python 函数 | input | result |
|---|---|---|---|
| `normalize_cost_guard` | `normalize_cost_guard(raw, profiles)` | `{raw, profiles}` | cfg 对象 |
| `is_protected_instance` | `is_protected_instance(inst, cfg)` | `{instance, cfg, env_protected_ips?, never_stop_ocids?, never_stop_names?}` | bool |
| `classify_instances` | `classify_instances(instances, home_region)` | `{instances, home_region}` | classified 数组（顺序同输入） |
| `prioritize_targets` | `_prioritize_targets(records, home_region)` | `{records, home_region}` | 记录数组（跨区付费→home 付费→免费，组内最新优先） |
| `select_stop_targets` | `select_stop_targets(classified, cfg, home_region)` | `{classified, cfg, home_region, 注入名单?}` | `{targets, skipped_protected, uncertain}` |
| `plan_cost_guard_downscale` | `plan_cost_guard_downscale(classified, targets, protected, home_region)` | `{classified, targets, protected, home_region}` | actions 数组 |
| `select_final_targets` | `_select_final_targets(classified, cfg, initial_targets, home_region)` | `{classified, cfg, initial_targets, home_region, 注入名单?}` | 记录数组 |
| `cost_guard_due` | `cost_guard_due(cfg, now)` | `{cfg, now}` | bool |
| `protected_downscale_candidates` | `_protected_downscale_candidates(classified, cfg, home_region)` | `{classified, cfg, home_region, 注入名单?}` | 记录数组 |
| `trigger_decision` | `_trigger_decision(cfg, profile, now, cost, classified, targets, force, home_region)` | `{cfg, profile, now, cost, classified, targets, force, home_region, 注入名单?}` | `{should_trigger, info}` |

actions 元素：`{instance_id, name, region, home_region, cross_region,
from_ocpu, from_memory_gb, to_ocpu, to_memory_gb, reason, reason_en}`。
Python 动作里的内部 `_record` 引用不进 JSON，封装按 `instance_id`
映射回原记录。

`trigger_decision.info`：`{cost_increased, new_targets, reason}`，
非首次分支另有 `can_progress`；`reason` 取值
`first_or_forced|same_cycle_guard|continuous|no_new_cost_or_target`。
首次/强制分支没有 `can_progress` 键，不得补。

## 语义红线（与 Python 逐条对齐）

- 判定不明（`uncertain`）永不进入 targets / 降配 / 最终步；
  保护机永不进 targets，只可能进保护降配候选。
- A1 免费额度按租户总量（含跨区）按创建时间先后占用
  4 OCPU / 24GB；跨区额度内 `disk_only` 跳过降配、直接进最终步；
  E2 只算 home 区前 2 台。
- 降配任一维度绝不升配，下限 1 OCPU / 6GB；保护机最后降配在
  总量已回额度内时只降最新一台。
- 旧版已开启配置（无 `stop_order`）归一化保持
  `downscale_stop` + 保护机不降，不得静默升级为删机默认。
- 排序稳定性：同组同创建时间保持输入顺序（Python `sorted` 稳定），
  缺创建时间排最后；Rust 须用稳定排序并复刻键语义。
- `_select_final_targets` 会把重判结果同步回原记录字段
  （classification/reason/reason_en/cross_region/billing_kind/
  compute_free/home_region）：JSON 边界上表现为 result 记录携带
  重判后字段，封装负责写回。

## reason 文案约定

`reason`/`reason_en` 由 Python 生成、通知层直接展示。
`cross_region_reason` / `unknown_home_reason` 已按 billing.py 原文
模板逐字锁定，Rust 须逐字复刻全文，差分夹具全文逐值比对
（`reason_substrings` 保留作附加断言）。

## 差分夹具

`fixtures.json`（schema_version 1）：五类共 32 例——正常 5、边界 7、
保护机 8、跨区 6、触发/不触发 6，覆盖全部十个 op。期望输出由
`cost_guard_pure_spec.py` 原函数实际运行生成。
`python3 run_fixtures.py` 可重跑验证（当前 32/32）。
Rust 实现须对每例以相同 input 调用对应 op，result 与 expected
逐值相等（reason 全文比对），并把该校验做成可重跑的测试。

## 依赖约束

优先 Rust 标准库。JSON 解析/序列化如需 crate，须先报来源、版本、
License 经确认后再引入；其余逻辑（排序、时间解析、浮点比较）
先用标准库实现，确需 crate 同样先报。影子运行与差分通过前，
不接执行层、不部署。
