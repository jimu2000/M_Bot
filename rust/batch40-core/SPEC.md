# SPEC — batch40 oci/tftp_server 纯逻辑（VERSION 3.42）

影子池批次：未部署、未接执行、未推 GitHub。合成 IP/OCID
（文档网段 / ocid1.*.fake）。Python 规格 `batch40_pure_spec.py`
为行为基准，Rust 为镜像。字节一律整数数组（0–255）。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":<op>,"input":{...}}`。
成功 stdout `{"ok":true,"result":...}` 退出码 0；失败
`{"ok":false,"error":{"code":...}}` 非零退出，错误码
`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
`internal`（本批不产生 internal）。失败由 Python 薄封装回退原实现。
纯逻辑：无网络/文件/环境/系统时间（now_epoch 为入参）。

## op（规格列 14 项，老大称 13，按列项全做）

- `panel_security_list_id(value)`：`(value or '')` strip，空或含
  `xxxxxxxx` 返回空串，否则 strip 值。
- `panel_region(value)`：先 panel_id，空 None；split `.` 至少 4 段
  且前两段 `ocid1`/`securitylist` 返回第 4 段原样（可为空串），
  否则 None。不查第 3 段 oc1。
- `in_allowlist(ip, allowlist)`：ip 解析失败假；逐 entry 按 CIDR
  strict=false 解析，非法跳过，同版本且命中真；空假。
- `error_packet(code, message)`：`[0,5,code 高,code 低]` + message
  UTF-8 字节 + 0。
- `dispatch_packet(data)`：data 假或长度 <4 → `["ignore"]`；opcode
  前两字节大端，1 → `["rrq"]`，2 → `["error",4,"TFTP 写操作不允许
  （本节点只读）"]`，其余 ignore。
- `rrq_decision(data, client_ip, allowlist, file_exists)`：data 从
  第 2 字节起按 0 切分，filename 首段 UTF-8 ignore 解码，mode 次段
  lower（无次段空）。顺序 allow→mode→file→exists：allowlist 不命中
  `["error",2,"拒绝访问：你的 IP 不在本次 TFTP 允许来源里"]`；mode
  非 octet `["error",4,"只支持 octet 模式"]`；filename 不在
  netboot.xyz.efi / netboot.xyz-arm64.efi
  `["error",1,"文件不存在：filename"]`；file_exists 假
  `["error",1,"文件不可读：filename"]`；成功 `["serve",filename]`。
- `data_packets(content)`：512 字节块，block 从 1 递增模 65536，
  packet `[0,3,block 高,block 低]+chunk`；空内容一块空 chunk；
  恰 512 倍数末尾再一块空。
- `default_state()`：enabled 假，node_ip / started_at / expires_at /
  auto_off_minutes / allowed_source / allowed_source_kind /
  stop_after_run_id / firewall / operator 均 None，history 空。
- `merge_state(state)`：state dict 时 default 后 update 覆盖并保留
  额外键；非 dict 返回 default。
- `record_history(state, action, operator, detail, ts)`：entry
  ts/action/operator 或空/detail 或空；history 原或空转 list 追加，
  保留末 50，返回新 state 其余原样。
- `is_expired(state, now_epoch)`：enabled 假 → 假；expires_at 解析
  ISO（Z 近似、naive 按 UTC），解析失败真；now >= expires 真。
- `ufw_active(text)`：None → None；含 `Status: active` 真；含
  `Status: inactive` 假；否则 None。active 子串优先判。
- `ufw_already_allowed(text)`：任一行含 `69/udp` 且 upper 后含
  `ALLOW` 真。
- `tftp_constants()`：port 69、block_size 512、download_timeout 60、
  min_bytes 1024、rule_description「M_Bot TFTP 救砖节点：69/udp」、
  auto_off 默认/最小/最大 30/5/480、state_file tftp_state.json、
  state_dirname tftp、max_history 50、placeholder
  ocid1.securitylist.oc1..xxxxxxxx、missing_error「未配置面板安全组，
  无法自动放行 UDP 69：…」、files 两名与
  https://boot.netboot.xyz/ipxe/ URL、ack_timeout 5、retries 3。

## 重建歧义（待老大核）

- 输入字段名假设：value / ip+allowlist / code+message / data /
  data+client_ip+allowlist+file_exists / content / state /
  state+action+operator+detail+ts / state+now_epoch / text。
- op 数：规格两条共列 14 项（7+7），老大称 13，按 14 全做。
- 字节数组元素非 0–255 整数时按 int 截断 &0xff、bool 按 1/0、
  其他按 0；data/content 非 list 按空。原实现 bytes 语义近似。
- panel_id 非字符串真值 str() 后 strip，假值（0/False/None）按空。
- in_allowlist：ip/entry 非字符串按解析失败/跳过（ipaddress 原义
  接受 int/bytes，未镜像）；IPv6 zone id 仅 ip 侧接受、entry 侧
  拒绝（对齐 ipaddress 实测）；entry 支持 IPv4 netmask/hostmask
  点分形式，IPv6 仅数字前缀；不 strip 空白；前导零 IPv4 拒绝。
- error_packet code 按 int 后 &0xffff（负数/超界回绕），message
  非字符串 str() 近似（None → "None"）。
- rrq filename/mode UTF-8 ignore 解码按逐字节丢弃非法序列近似
  Python errors="ignore"；mode lower 为 Unicode lower。
- record_history：state 非 dict 按 {}（不 merge default，其余原样）；
  history 为 str 转字符 list、dict 转键 list、其他非 list 按空
  （Python list(标量) 原义报错，未镜像）。
- is_expired：expires_at 非字符串/缺失按解析失败 → 真（enabled 时）；
  now_epoch 非数字按真；ISO 仅扩展格式近似（基本格式/周日期未覆盖），
  小写 z 按 Z 处理，日期单独按午夜 UTC。
- ufw_active / ufw_already_allowed：text 非字符串非 None 时 str()
  近似；already 的 None 按假。
- tftp_constants 键名假设（auto_off_default_minutes 等）。
