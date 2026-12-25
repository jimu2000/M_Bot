# SPEC — batch36 oci/grabber 纯逻辑

规格来源：老大 2026-12-25 互联对话规格（两条），VERSION 3.42，合成实例。
统一标准：schema_version=1 信封，op 分工，错误码
bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出、回退 Python。纯逻辑：无网络/文件/环境/系统时间
（now_epoch 为输入）。文件只走中枢附件。

## op 清单（9）

| op | 输入 | 输出 |
|---|---|---|
| normalize_targets | target | 目标列表 |
| delay_range | min_delay, max_delay | [true, interval, jitter] / [false, 文案] |
| assign_public_decision | reserved_id, reserved_create, assign | bool / assign 原样 |
| find_existing | items, now_epoch | 已有实例 id 或 null |
| grabber_launch_args | cfg | OCI CLI launch 参数列表 |
| quota_checks | shape, ocpus, memory, boot_size | 配额核实项列表 |
| verify_quota | shape, checks_results | [true, lines] / [false, 文案] |
| normalize_caps | max_attempts, max_seconds | [attempts, seconds]（null 为不限） |
| grabber_constants | — | 常量 dict |

## 规则要点

- normalize_targets：字符串真单元素、假空；列表去假保序；其他空。
- delay_range：两者真时 min > max 假「min_delay（min）不能大于
  max_delay（max）」，否则 interval = (min+max)/2、jitter = (max-min)/2；
  任一假 interval 25、jitter 5。
- assign_public_decision：reserved_id / reserved_create 任一真返回假，
  否则 assign 原样。
- find_existing：候选为 dict、id 真、lifecycle-state upper 为空或
  RUNNING/PROVISIONING/STARTING；time-created 解析 ISO（Z 转 +00:00、
  无时区按 UTC、失败 None）；排序键 (created is None, created) 升序
  取最后，解析失败排最后优先且直接返回其 id；否则 age = now - created
  在 0..900（含）返回 id，否则 null。
- grabber_launch_args：compute instance launch --compartment-id
  --availability-domain --shape --image-id --subnet-id
  --assign-public-ip true/false --display-name；ssh_keys_file 真加
  --ssh-authorized-keys-file；shape 以 .Flex 结尾且 ocpus/memory_gb
  非 null 加 --shape-config JSON（ocpus/memoryInGBs）；boot size
  非 null 加 --boot-volume-size-in-gbs 字符串；assign_ipv6 真加
  --assign-ipv6-ip true；user_data_file 真加 --user-data-file；
  尾 --no-retry --query data.id --raw-output。
- quota_checks：E2.1.Micro 一项 limits compute
  standard-e2-micro-core-count need 1 核；A1 两项
  standard-a1-core-count need ocpus 或 1 核、
  standard-a1-memory-count need memory 或 1 GB；未列空；
  列出时尾加 storage block-storage boot-volume-gb
  need boot_size 或 47 GB。
- verify_quota：shape 未列假「形状 {shape} 未列入可核实清单，
  无法核实配额」；storage error 假「硬盘额度核实失败：{error}」，
  avail = limit_gb - used_gb，line「硬盘：已用 {used}GB / 上限
  {limit}GB，余 {avail}GB，需 {need}GB」，avail < need 假
  lines 分号连加「；硬盘余量不足」；limits error 假
  「{limit_name} 核实失败：{error}」，avail 或 0，line
  「{limit_name}：余 {avail}{unit}，已用 {used}{unit}，
  需 {need}{unit}」，avail < need 假加「；{limit_name} 已用完」；
  全过真 lines 分号（；）连。
- normalize_caps：None 先按 0；假、"inf" 标记、负数归 null，
  正数原样。
- grabber_constants：interval 25、jitter 5、backoff 60/600、
  target 7J13、public polls 30 interval 20、terminate 40/15、
  dedup 900、transient 3、suffix -ip。

## 重建歧义（待老大核原文）

- grabber_launch_args cfg 键名假设：compartment_id、
  availability_domain、shape、image_id、subnet_id、assign_public_ip、
  display_name、ssh_keys_file、ocpus、memory_gb、
  boot_volume_size_gb、assign_ipv6、user_data_file；
  参数值非字符串按 str() 近似（null→"None"），cfg 非 dict 按空；
  shape-config 按 json.dumps 默认分隔符。
- quota_checks 字段名假设 {kind, service, limit_name, need, unit}；
  shape 分类按含 "E2.1.Micro" / 含 "A1" 子串（E2 优先）假设，
  verify_quota 未列判定同口径。
- verify_quota checks_results 非 list 按空、非 dict 项按空；
  kind 非 "storage" 一律走 limits 分支假设；error 分支只回错误文案、
  不带已累积 lines；数值非数字按 0、bool 按 1/0 近似，
  文案中缺失字段按 str(None)="None" 近似；storage avail
  整数保持整数、含浮点显浮点。
- find_existing ISO 解析近似：仅扩展格式 YYYY-MM-DD[分隔符
  HH:MM[:SS[.ffffff]]]、Z 或 ±HH:MM/±HHMM/±HH 偏移；
  Python fromisoformat 的基本格式（YYYYMMDD、周日期）未覆盖；
  state 非字符串按 str(v or "") upper 近似；now_epoch 非数字按 0。
- delay_range 非数字真值按 0 计算、文案按 str() 近似；
  interval/jitter 恒浮点（25.0 形态）。
- normalize_caps "inf" 仅精确小写字符串标记；非数字真值
  （如 "5"）原样返回近似；bool True 原样、False 归 null。
- grabber_constants 键名假设：interval/jitter/backoff_initial/
  backoff_max/target/public_ip_polls/public_ip_interval/
  terminate_polls/terminate_interval/dedup_window/
  transient_retries/reserved_suffix。
