# batch20 SPEC — dd_init 二组纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格两条（公钥身份 + 镜像/preseed），
Python 重建 `batch20_pure_spec.py` 为差分基准。影子池，未部署未接执行。

## 接口
stdin JSON `{"schema_version":1,"op":...,"input":{...}}` →
stdout `{"ok":true,"result":...}`；失败 `{"ok":false,"error":{"code":...}}`
非零退出，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，
失败回退 Python。无网络/文件/环境/系统时间。

## op（8）
- `validate_ssh_public_key {key}` → `[bool, strip 后 key 或错误文案]`
- `ssh_public_key_identity {key}` → `[type, blob_hex]` 或 null
- `dedupe_ssh_public_keys {keys}` → 保序 strip 文本列表
- `dd_debian_codename {version}` → `[bool, "trixie" 或错误文案]`
- `dd_installnet_mirror {region}` → URL 或 null
- `dd_netboot_sums_base {region}` → https base
- `require_pinned {value}` → bool
- `rewrite_preseed_ipv6_auto {text}` → `[new_text, status, message]`
  status ∈ rewritten / already-auto / refused

## 公钥校验要点
类型白名单 7 种；base64 ≥16 字符至多两个 `=`；补 padding 严格解码；
重编码去 `=` 须与原体去 `=` 相等（规范编码）；blob ≤16384；
wire uint32 大端字段；首字段等于声明类型。
ed25519 32 字节非零；RSA mpint 空/负数/多余前导零、指数 ≥3 奇数
位长 ≤33、模数奇数 1024–16384 位；ECDSA 曲线名/未压缩点/坐标界/
点在曲线（NIST 参数，Rust 手写大整数 limb 运算，无新增依赖）；
sk 两类字段约束（32 非零或 nistp256 点 + application 1–255 无控制字符）。

## preseed 改写要点
Case A（netcfg 手动 IPv6）拒绝；无 late_command 拒绝；多 static 拒绝；
已 auto 返回 already-auto；五段追加格式（iface static + address/
netmask/gateway/dns-nameservers，段首 `$a` 后可跟 `\t` 字面/多反斜杠
+t/真制表/空格/无）认不出拒绝；替换为单段 inet6 auto 后复核
auto 恰一次且无 static；只替换原文 late 行首次出现。

## 重建歧义（待老大核原文）
1. identity 返回 `[type, blob_hex]` 二元组（规格「返回类型与 hex」）。
2. codename 仅字符串 `"13"` 命中，数字 13 走错误文案，repr 近似。
3. require_pinned 非字符串先 str()（True→"True" 不命中）。
4. dedupe 非字符串真值按 str() strip 走 raw 去重；keys 非 list 按空。
5. 注释允许制表分隔，注释内控制字符（含制表）判格式无效；
   注释可为空串（尾随分隔符 strip 后不出现）。
6. RSA mpint 错误文案「指数/模数 + 空格 + 为空/为负数/有多余前导零」。
7. preseed 五段中三段 key 顺序不限（address/netmask/gateway 各一
   的严格顺序未强制，任一组合三段即认）；IFACE 为非空白串；
   dns 值非单引号串可含空格；段间分号可带空白。
8. Case A 判定：`d-i netcfg/get_ipaddress string` 值 token 含冒号。
9. rewrite text 非字符串真值 str()、假值按空。
