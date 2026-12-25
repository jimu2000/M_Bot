# SPEC — batch41 oci/sftp_rescue 纯逻辑（VERSION 3.42）

影子池批次：未部署、未接执行、未推 GitHub。合成 IP（文档网段）。
Python 规格 `batch41_pure_spec.py` 为行为基准，Rust 为镜像。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":<op>,"input":{...}}`。
成功 stdout `{"ok":true,"result":...}` 退出码 0；失败
`{"ok":false,"error":{"code":...}}` 非零退出，错误码
`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
`internal`（本批不产生 internal）。失败由 Python 薄封装回退原实现。
纯逻辑：无网络/文件/环境/系统时间。

## op（14 个）

- `sftp_address(host, port, remote_dir)`：
  `sftp://root@{host}:{port}{remote_dir}`，remote_dir 为 None 用
  `/root/sftp-rescue`，空串原样。
- `arch_file_spec(value)`：value 假 → None；`str(value).strip().lower()`
  在 arm64/aarch64/arm → arm64 spec，amd64/x86_64/x86-64/x64/x86/amd
  → amd64 spec；upper 含 `A1` → arm64（优先于 E 型）；正则
  `\b(?:E2|E3|E4|E5|OPTIMIZED)\d*\b`（upper）→ amd64；否则 None。
  spec = `{arch, name, size, sha256}`：amd64 `netboot.xyz.efi`
  1197056 `41c0761e…ac1d`；arm64 `netboot.xyz-arm64.efi` 1198080
  `d1a3e053…8ed`（全文见规格文件）。
- `shape_arch(value)`：arch_file_spec 的 arch 或 None。
- `verify_file_decision(spec, actual_size, actual_sha)`：size 不等
  `[false, "{name} 大小不符：实测 {actual} 字节，期望 {size} 字节
  （文件可能未下全或被篡改）"]`；sha 不等 `[false, "{name} SHA256
  不符：实测 {actual}，期望 {sha}（文件可能被篡改，拒绝使用）"]`；
  成功 `[true, "ok"]`。
- `is_tcp_failure(chain)`：节点列表（kind/errno/errors）；kind 为
  ConnectionRefusedError/TimeoutError/ConnectionResetError/
  ConnectionAbortedError 真；OSError 且 errno 在
  111/110/113/101/112/100/104/103 真；errors dict 非空且全值递归真；
  任一节点真即真。
- `connect_decision(host, ports, results)`：results 与 ports 对齐
  （`{success, error, tcp}`）；success → `[true, port]`；tcp 失败继续；
  非 tcp → `[false, "SSH 连接目标机 {host}:{port} 失败（非 TCP 层
  失败，不换端口重试）：{error}"]`；全 tcp → `[false, "SSH 连不上
  目标机 {host}（试过端口 {ports!r}）：{last_error}"]`。
- `parse_ufw(out, port)`：`{active, allowed}`；active 含
  `Status: active`；allowed 任一行含 `{port}/tcp` 且 upper 含 ALLOW。
- `system_firewall_decision(results, port)`：results 按
  ufw/firewalld_state/firewalld_query/nft/iptables 的 `{rc, out}`。
  ufw rc0 且 active → manager ufw；firewalld_state rc0 且 out strip
  为 running → firewalld，allowed 为 query rc0；nft rc0 且 out 非空
  → nft，allowed 为 out 含 port 字符串且 lower 含 accept；iptables
  rc0 且 out 非空 → iptables，allowed 为任一行含 `--dport {port}`
  且含 ACCEPT；否则 manager none、allowed 真。detail 文案见规格文件
  （「{管理器} …，{port}/tcp 已放行/未放行」；none 为「未检测到
  系统层防火墙（…），{port}/tcp 默认放行」）。
- `fix_command(manager, port)`：ufw `ufw allow {port}/tcp`；
  firewalld `firewall-cmd --permanent --add-port={port}/tcp &&
  firewall-cmd --reload`；iptables `iptables -I INPUT -p tcp
  --dport {port} -j ACCEPT`；其余 None。
- `missing_ingress_rule(port)`：`{protocol:"6", source:"0.0.0.0/0",
  source-type:"CIDR_BLOCK", tcp-options:{destination-port-range:
  {min:port, max:port}}, description:"M_Bot SFTP rescue: allow
  {port}/tcp"}`。
- `port_range_covers(rule, port)`：destination-port-range 假 → 真；
  min 缺 0、max 缺 65535，int 化失败假；min ≤ port ≤ max。
- `rule_allows_port(rule, port)`：`str(protocol)` 在 `6`/`all`
  （数字 6 命中、None 不），source 或空在 `0.0.0.0/0`/`0.0.0.0`，
  再 covers。
- `is_permission_error(kind, raw, text)`：kind 为 AuthError 真；
  raw 或 text（raw 空用 text）含 NotAuthorized/NotAuthenticated 真。
- `sftp_constants()`：user root、remote_dir `/root/sftp-rescue`、
  firewall_port 16789、target_ports [16789, 22]、release_tag
  `netboot-efi-v1`、ssh_timeout 30、download_timeout 120、
  guard_key `/root/.ssh/rbot_guard`。

## 重建歧义（待老大核原文）

- 输入字段名假设（host/port/remote_dir、value、spec/actual_size/
  actual_sha、chain、ports/results、out、results、manager、rule、
  kind/raw/text）；connect results 项 `{success, error, tcp}` 假设；
  system_firewall results 项 `{rc, out}` 假设；constants/spec 键名假设。
- 值 str 化近似（None→"None"、True→"True"、浮点整数值带 .0）；
  arch 正则词边界按 Unicode 字母数字+下划线近似、`\d` 按 ASCII
  数字（Python `\d` 含 Unicode 数字）；lower/upper Unicode 近似。
- verify size/sha 按 Python `==`（1197056.0 与整数相等、True==1）；
  spec 非 dict 按空、name 缺失文案写 None。
- tcp_failure errors 值可为节点 dict 或节点列表；深度上限 100
  （JSON 无循环，防爆栈）；errno 浮点 111.0 命中、True 不命中。
- connect ports/results 非 list 按空、zip 截断、空 ports 走全 tcp
  文案 last_error 写 None；ports repr 按 Python list repr 近似。
- parse_ufw/system_firewall out 非字符串按 str(value or "") 近似；
  rc 按 Python `== 0`（False/0.0 算 0）；allowed 子串判定不做
  词边界（如 116789/tcp 含 16789/tcp）。
- port_range int 化近似：bool→1/0、浮点截断、字符串符号/单下划线
  （非 ASCII 数字与超 i64 失败）；port 本身也 int 化；range 真值
  非 dict 假；tcp-options 非 dict 按空。
- rule_allows protocol 6.0 → "6.0" 不命中；source 非字符串真值
  不命中、假值按空串不命中。
- permission raw 真值非字符串 str 化后查子串。
