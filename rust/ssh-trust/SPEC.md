# SSH 信任判定规格抽取（ssh-trust，P0 第 11 个）

来源（M_Bot 本地仓，2026-12-25 抽取）：`oci/dd_init.py`
（_normalize_fingerprint / _pin_host_key / _drop_host_key /
_require_pinned_fingerprint / validate_ssh_public_key /
_format_fingerprint）。

自选理由：P0 安全纯逻辑（防中间人 + 公钥注入），与已交付十类
traffic/config/capacity/DD/firewall/backup/notification/auth/
instance/quota 不重复；DD 决策包只含镜像/分区/超时/保护，
未含 host key 钉住。状态转移可完整差分。

## Host key 钉住（pin_check）
- 指纹归一化：去冒号/空格、转小写。按 (host, port) 分开钉：
  22（旧系统）与 DD 端口（新系统）指纹本就不同，分开才不把
  重装误报中间人。
- require_pinned 且无 expected → reject/require_pinned_missing
  （强制钉住开关，连接前阻断，优先于 presented 检查）。
- presented 归一化为空 → reject/missing_fingerprint。
- expected 非 null 以它为准：一致 accept/expected_match，
  不一致 reject/expected_mismatch，store 不动（next_pinned 原样）。
  expected="" 视为不一致（非 null 即生效）。
- 无 store（store_present=false）且无 expected → accept/no_store、
  pin_action=none（旧兼容路径，调用方不应在无锚点时走此路）。
- store 无此键（pinned=null）→ accept/first_pin，next_pinned=指纹，
  调用方持久化并告警待核对。
- pinned 一致 → accept/pinned_match；不一致（含 pinned=""）
  → reject/pinned_changed，next_pinned 保留旧值，调用方停轮询告警。

## 清除旧钉（drop_pin）
- 只清精确 (host, port) 一把，同 IP 其他端口不动（DD 后新系统
  那把必须留）。无此键/空 store → noop/not_found。

## 强制钉住开关（require_pinned_env）
- env 值 strip+lower 后 ∈ {1,true,yes,on} → require；其余/null
  → allow_tofu（首次钉住+告警的无人值守流程）。

## SSH 公钥校验（validate_public_key）
- 类型白名单 ssh-rsa/ssh-ed25519/ecdsa-sha2-nistp{256,384,521}/
  sk-ssh-ed25519@openssh.com/sk-ecdsa-sha2-nistp256@openssh.com；
  base64 体 ≥16 字符、严格解码、解出 ≥4 字节；可选注释；
  拒绝换行/控制字符（防拼进远程 shell 注入）。

## 接口（schema v1，JSON stdin/stdout，统一信封）
op：pin_check / drop_pin / require_pinned_env /
validate_public_key / format_fingerprint。
输出统一 {schema_version:1, ok:true, op, decision, reason_code, ...}。
本模块不联网、不连 SSH、不读文件、不接触密码/私钥；
调用方传指纹/公钥行，持久化 next_pinned/remaining_entries。
解析/schema 错误：stdout 错误对象 + stderr + exit 2，Python 回退。
