# Batch117 SPEC — scripts/oracle_traffic_guard 纯逻辑（VERSION 3.56，zh）

来源：老大圈定规格（2026-12-25 21:34 CST），公开版 VERSION 3.56。合成流量/状态/IP，
Bark 凭据只传存在性，时间与 IV 作输入。未部署、未接执行、未推 GitHub，影子池攒批。

## 统一标准
- `schema_version=1` 信封，op 分工，错误码 `bad_json`/`bad_schema_version`/`unknown_op`/
  `bad_input`/`internal`，失败非零退出，失败回退 Python；stdin 1MiB 上限。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 calls/logs 标记表示。
- 唯一依赖 serde_json 1.0.157（preserve_order，crates.io，MIT OR Apache-2.0）+ std。

## 32 op
traffic_guard_constants / read_bark_config / load_bark_settings / traffic_log /
run_command / safe_iface / detect_iface / sshd_config_files / detect_ssh_port /
ip_geo_info / bark_notify / ip_tx_bytes / vnstat_month_row / monthly_tx_gib /
rx_tx_gib / iptables_backend / ensure_circuit_chain / ensure_circuit_chain6 /
circuit_chain_last / circuit_chain_broken / save_iptables_rules / bark_server_ips /
trip_circuit / reset_circuit / rate_limited / safe_rate_value / apply_rate_limit /
reset_rate_limit / run_selfheal / traffic_check / traffic_status / traffic_main

## 规则要点
- 常量：mode 0、limit 200 GiB、rate 1600kbit、stages 100/50/20/5、sounds 31、
  bark/state/log/circuit/selfheal 路径、api.day.app、health escalate 6、DNS v4/v6。
- Bark 配置：strip、空/#/无 = 跳、key/val strip 引号，OSError 回 {}+warning；
  server env→file→默认，device/enc env→file→缺失（只回存在性）。
- iface：regex 近似（≤15、字母数字 `_.-`、首字非 `.-`）；default dev 优先，
  候选顺序 eth0/ens3/enp0s3/enp1s0/ens5/wlan0，兜底 eth0。
- SSH 端口：ss sshd 行 → sshd -T → drop-in sorted+main 首个 port → 22。
- IP/geo：ipify→ip.sb（-4→无 -4），IP 校验；geo ip.sb→ipwho，success 假跳过，
  city+country 组合。
- Bark 通知：凭据缺/占位跳过；IV 16 字节 hex、payload group、openssl aes-256-cbc
  标记、POST /push、code 200 才算 sent，失败记日志。凭据不进 fixture。
- vnstat：interfaces 按 name、traffic.month 按 year/month 取 rx/tx；
  found 且 tx>0 才健康，否则 0+不健康日志；GiB round3。
- 熔断链：-N、-C OUTPUT 命中即 ensured、否则 -I OUTPUT 1；chain 末行 -j DROP
  与 state 不一致警告且以规则为准；save 缺工具警告。
- trip：ensure v4/v6，v4 缺/失败回 False，v6 缺警告仅熔断 v4；Bark 先发
  （IP/geo/RX/TX/SSH 端口），再下规则：lo、conntrack、ssh sport、私网
  10/8·172.16/12·192.168/16、DNS 53 udp/tcp、Bark 443、末行 DROP；
  v6：lo、conntrack、ssh、fc00::/7、fe80::/10、DNS、Bark、DROP。
  state 写 circuit.json 标记。SSH 仍可连入。
- reset：flush v4/v6、RETURN、unlink、save、log。
- 限速：tc tbf 检测、rate regex（kbit/mbit/gbit 正整数）否则 fallback 1600kbit、
  del/add burst 32kb latency 400ms、失败 Bark、成功 body 带 IP/geo/RX/TX；reset del。
- selfheal：路径缺跳过，bash timeout 120，错记日志。
- check：selfheal/ensure 标记、跨月重置 state、健康 streak 第 1 次与 ≥6 Bark、
  健康超限 mode0 trip / mode1 限速 / 其他只通知、stages 首个未通知 break、
  state tx/rx round3、healthy/checked_at 写回。
- status/main：status 七行；test/trip/reset/check 分发，默认 check。

## 验证
- 差分 1631/1631（≥560 要求），错误信封 3/3，cargo test 4/4，
  fuzz 100 轮 × 32 op = 3200/3200。脱敏扫描干净，夹具全合成。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、calls/logs 标记）。
- error_stage 枚举 os/value/network/other，未知 stage 落成功路径（显式匹配的阶段除外）。
- 常量假设：路径 /etc/oracle-traffic-guard/bark.env、/var/lib/oracle-traffic-guard/
  state.json 与 circuit.json、/var/log/oracle-traffic-guard.log、
  /usr/local/sbin/oracle-traffic-guard-selfheal.sh；chain 名 ORACLE_TRAFFIC_GUARD；
  sounds 31 项表；DNS 1.1.1.1/8.8.8.8 与 2606:4700:4700::1111/2001:4860:4860::8888；
  group 默认 oracle-traffic-guard；占位符集 CHANGE_ME 等。
- state 字段假设 month/notified_stages/health_streak/tripped/limited/tx_gib/rx_gib/
  healthy/checked_at/reason/tripped_at；results 队列形态 ensure_v4/ensure_v6/which；
  curl_results 键 ipify/ipsb/ipsb6/geo_ipsb/geo_ipwho。
- 文案（日志/Bark body/status 行）按圈定关键词重建；percent round1、GiB round3
  （half-up）；now 接受 epoch/ISO/dict，naive 按 UTC；strip/lower 近似，
  长度按 Unicode 码点计，数值位接受数字字符串。
