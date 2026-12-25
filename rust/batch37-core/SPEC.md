# SPEC — batch37 oci/network 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格两条（network 组），合成 IP
（文档网段 203.0.113.0/24、198.51.100.0/24、2001:db8::/32）。
Python 基准 `batch37_pure_spec.py`，Rust 镜像 `rust/src/main.rs`，
schema_version=1 信封，五错误码（bad_json / bad_schema_version /
unknown_op / bad_input / internal），失败非零退出、回退 Python。
纯逻辑：无网络/文件/环境/时间，IPv6 手写解析/规范化，无新增依赖。

## 13 op

| op | 输入 | 输出 |
|---|---|---|
| simplify_vnics | items | 逐项 id/display-name/public-ip/private-ip/is-primary，缺失 None |
| public_ip_of | vnics | 首个 is-primary 真的 public-ip，无 None |
| simplify_public_ips | items | id/ip-address/lifetime/lifecycle-state/assigned-entity(取 assigned-entity-id)/display-name |
| unbound_reserved | items | simplify 后 lifetime 精确 RESERVED 且 assigned-entity 假 |
| simplify_private_ips | items | id/ip-address/is-primary/display-name |
| primary_of | items, kind, id_value | [true, 首个 is-primary 原样]；无 [false, 文案] |
| instance_ipv6 | items | 首个真 ip-address，无 None |
| has_default_ipv6_route | rules | destination ::/0 且 (destination-type 或 CIDR_BLOCK)==CIDR_BLOCK |
| has_ipv6_egress | rules | destination ::/0 且 protocol 为 all/"0"/数字 0 |
| pick_free_64 | vcn_blocks, used_blocks | 首个不在 used 的 /64 规范字符串，无 None |
| ip_matches_prefix | ip, prefix | [bool, error_or_null] |
| validate_ipv6_create | vnic_id, ip | [true, args] 或 [false, 文案] |
| attach_public_ips | instances, results | 原序填 public-ip |

文案逐字：primary_of instance「实例 {id} 没有主 VNIC」、vnic
「VNIC {id} 没有主内网 IP」；ip_matches_prefix 非字符串「网段前缀须为
字符串，收到 {类型名}」、CIDR 非法「网段前缀格式非法：{repr} 不是
有效 CIDR（{原因}）」、IP 非法「IP 地址格式非法：{repr}（{原因}）」、
段数「须为 1–4 段点分十进制」、非数字「每段须为 0–255 的数字」、
超限「每段须在 0–255 之间」；validate_ipv6_create「IPv6 地址格式
非法：{repr}」。

## 重建歧义（待老大核原文）

- simplify 非 dict 项全 None、items 非 list 按空；public_ip_of 首个
  primary 的 public-ip 假值原样返回（不继续找）；primary_of 未知
  kind 按 instance 文案；primary 命中返回原 dict 全字段。
- has_egress protocol 布尔 False 按数字 0 命中（Python
  `False in (...,0)` 为真，老大已核原文）；数字 0.0 亦命中。
- pick_free_64：used 按 ip_network 严格解析规范化（主机位非零/
  非 IPv6/非法原样保留字符串，非字符串 str()）；vcn block 严格
  解析、非法或非 IPv6 跳过、前缀 >64 跳过；/64 规范化为 Python
  ipaddress 压缩小写形式（最长零段 ≥2 压缩、首个最长段优先）；
  zone id 保留在规范串中（addr%zone/64）近似。
- ip_matches_prefix：prefix strip 后判空/含斜杠，错误文案 repr 用
  strip 后值（待核）；CIDR strict=False（主机位掩掉），支持 v4
  netmask/hostmask 点分形式；原因文案按 Python ipaddress 顶层
  消息 `'{s}' does not appear to be an IPv4 or IPv6 network/address`
  近似；版本不匹配返回 [false, null]；无斜杠去末尾点用
  rstrip('.')（多点全去，待核）；段数错误优先于数字错误；
  isdigit 按 Unicode numeric 近似、int() 仅 Nd 数字成功（上标等
  digit 字符归数字错误），前导零段允许（0203=203）；ip 非字符串
  按非法 IP 处理；非 IPv4 且无斜杠返回 [false, null]。
- validate_ipv6_create：ip 非 None 先 str() 校验 IPv6（zone id
  接受），args 中 ip 原样（字符串）；vnic_id 非字符串 str() 近似；
  ip 空串跳过校验且不加 --ip-address。
- attach_public_ips：字段名 public-ip 假设；results 非 dict 按空；
  state 非字符串 str() 后 upper；id 非字符串查不到填 None；
  非 dict 实例按空 dict 填 public-ip None；已有 public-ip 覆盖
  且键位不变。
- 输入字段名假设：items/vnics/rules/vcn_blocks/used_blocks/ip/
  prefix/vnic_id/instances/results/kind/id_value。

## 验证

差分 fixtures 81 例（≥55），cargo test 4/4，fuzz 100 轮 × 13 op。
未部署、未接执行、未推 GitHub，包走中枢附件攒批影子池。
