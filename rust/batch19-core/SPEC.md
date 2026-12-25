# batch19 dd_init 纯逻辑规格（VERSION 3.42，影子池，未部署）

规格来源：老大 2026-12-25 互联对话 dd_init 规格一条（公开版 VERSION 3.42）。
夹具全合成假 IP（203.0.113.x）假密码。纯逻辑：stdin/stdout JSON，
schema_version=1 信封，错误码 bad_json/bad_schema_version/unknown_op/
bad_input/internal，失败非零退出、回退 Python。无网络/文件/环境/时间/unsafe。

## ops
- parse_protected_dd_env {raw} → [sorted_list, configured]
- is_protected_dd_ip {ip, protected} → bool
- validate_ssh_port {port} → [bool, int|error]
- normalize_ssh_port {port} → [bool, int|error]（None/空串 → 16789）
- ssh_ports_to_try {recorded} → [int]
- normalize_fingerprint {fingerprint} → str
- host_key_label {host, port} → str
- pin_host_key {store, host, port, fingerprint, expected} → [bool, fp|error, store]
- drop_host_key {store, ip, port} → [bool, store]
- validate_dd_password {password} → [bool, password|error]

## 重建歧义（待老大核原文）
1. parse 集合以排序列表返回（JSON 无集合）；非字符串 raw 按空未配置。
2. normalize_ssh_port 统一返回 [bool, 值] 二元组（与 validate 同形）。
3. validate_port 走 int(str(port).strip())：浮点 22.9 与 "22.9" 均无效、
   布尔非法；repr 字符串单引号、其余 Python 式近似。
4. normalize_fingerprint 字节列表按 bytes hex；非法字节值返回空串；
   其他类型 str() 后去冒号空格小写。
5. pin 返回三元组 [ok, fp 或文案, store]；expected 相等时 store 原样
   （含 None）；store 非 dict 非 None 按空 dict 新建；已有指纹比较
   先归一化，文案前 16 字取归一化值。
6. drop 键为 ip:port 字符串拼接（port None 拼 "None"）；store 假值或
   非 dict 返回 [false, 原样]。
7. validate_dd_password 禁用字符集含空白四种，坏字符去重后按码点
   排序连接（空白原样出现在文案里）；禁用检查先于控制字符。
8. is_protected protected 假设列表；ip 非字符串按空串。
