# batch18 instance_credentials 纯逻辑规格（VERSION 3.42）

来源：老大 2026-12-25 聊天规格（instance_credentials 纯逻辑）。Python 规格
`batch18_pure_spec.py` 为重建镜像，Rust `rust/src/main.rs` 逐 op 对齐。
信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
bad_input/internal，失败非零退出、回退 Python。夹具全合成假密码假 IP，
不做加解密。

## ops
- `is_encrypted {value}` → bool（字符串以 enc:v1: 开头）
- `validate_root_password_strength {password}` → [bool, 文案]
- `names_by_ip {data}` → {ip: instance_name}
- `credential_tail {instance_id}` → 末 4 字（假值 ?）
- `valid_port {port}` → int/null（1-65535）
- `save_credential {data, instance_id, password, ip, name, ssh_port,
  updated_at}` → data 纯变换
- `get_ssh_port {entry}` → int/null
- `update_ssh_port {data, instance_id, ssh_port, ip, name, updated_at}`
  → [data, bool]
- `update_ip {data, instance_id, ip, updated_at}` → data 纯变换
- `delete_credential {data, instance_id}` → data 纯变换
- `prune_credentials {data, keep_ids}` → [data, 删除数]
- `pending_key {ref}` → pending:ref
- `pending_expired {entry, now_epoch, max_age}` → bool
  （max_age 缺失 604800，无时区按 UTC，严格大于）
- `prune_pending {data, now_epoch, max_age}` → [data, 删除数]
- `valid_pending_ref {ref}` → bool（[A-Za-z0-9_-]{8,64}）

## 重建歧义（待老大核原文）
1. valid_port 按 Python int() 近似：布尔 True→1、浮点截断、数字串
   （含空白/符号/下划线分隔）可解析，失败或越界 null。
2. save 新 entry 只写 ip/root_password/updated_at/instance_name/
   ssh_port 五字段，旧 entry 其他字段（如 pending_grab）丢弃；
   ip/name/ssh_port 假值或无效时回退旧值。
3. update_ssh_port 已等值且 ip 假时原样返回真，name 与 updated_at
   均不改；entry 非 dict 新建 ip/root_password(null)/instance_name
   后继续写 ssh_port/updated_at。
4. data 非 dict：save/update_ssh_port 按空 dict 新建，其余变换
   原样返回（prune 类删除数 0）；instance_id 按字符串键。
5. pending_expired ISO 解析支持 Z/偏移/小数秒/无时区（UTC）；
   now_epoch/max_age 非数字返回假；恰等于 max_age 不过期。
6. prune 只看 entry.pending_grab 真值保条目，不看键前缀；
   prune_pending 只删 pending: 前缀且过期条目。
7. validate 长度按字符数；可打印 ASCII 非空白为 0x21-0x7E，
   反引号/反斜杠另行拒绝；字母数字按 ASCII。
