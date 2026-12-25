# Batch60 SPEC — web/routes/tftp 纯逻辑（VERSION 3.42）

规格来源：老大在互联对话下发的 tftp 路由规格（合成 profile/IP/CIDR）；
现有 Python 行为为唯一规格，本包为影子池重建，未部署、未接执行、
未推 GitHub。

## 接口
stdin/stdout JSON 信封：`{"schema_version":1,"op":...,"input":{...}}` →
`{"ok":true,"result":...}`；失败 `{"ok":false,"error":{"code","message"}}`
且非零退出。错误码：bad_json / bad_schema_version / unknown_op /
bad_input / internal（本实现不产生 internal）。失败时 Python 回退原实现。

## 9 op
panel_cli / instance_subnet / resolve_source / tftp_preview /
tftp_status_route / tftp_start_route / tftp_stop_route /
tftp_body_defaults / tftp_constants。

- panel_cli(region,profiles,missing_error)：region 假 → [false,
  missing_error]；profiles 保序首个 region（或 cfg.region）==region →
  [true,{name,region}]；无 → [false,「面板安全组在区域 …，但面板未配置
  该区域的账号，无法自动放行 UDP 69」]。
- instance_subnet：subnet_id 假 → [false,「实例 id 没有主 VNIC 所在
  子网」]；cidr 取 cidr-block 或 cidr_block，假 → [false,「子网 id 没有
  CIDR，无法作允许来源」]；[true, normalized 或 cidr]。
- resolve_source(body,cli_present,instance_cidr,resolved_source,
  client_ip)：instance strip 真时 cli 缺 → [false,「按实例子网解析来源
  需要 OCI 客户端…」]，否则 [true,{source:instance_cidr,kind:instance}]；
  kind 真且不在 browser/all/server/custom → [false,「来源种类非法…
  收到 kind!r」]；kind/source 都缺 → 0.0.0.0/0/all；kind=all →
  0.0.0.0/0；否则 resolved_source 透传，kind 或 custom(source 真)/
  browser。
- tftp_preview：body {ok,needs_confirm,preview,shared_warning}；preview
  含 node_ip/allowed_source/kind/auto_off_minutes/expires_at/stop_after/
  firewall_actions/shared_warning；安全组动作带 …末8 与来源，未配置
  文案；UFW 真/假/其他三文案；source=0.0.0.0/0 加 wide_open_warning
  原文。expires_iso 为输入（now+minutes 的 iso 由调用方给）。
- tftp_status_route：{status:200,body:{ok:true,...status}}。
- tftp_start_route：minutes 非 int/bool/不在 5..480 → 400「自动关时长
  须为 5–480 的整数分钟，收到 minutes!r」（缺省 30）；preview/confirm
  都假 → 400 两步确认文案；instance/source ValueError 400、instance
  OCI 502 标记；preview 真 confirm 假 → 预览（node ValueError 时
  node_ip 置 None，stop_after strip 或 None）；confirm 时 node 重试
  ValueError → 400「无法获取面板服务器本机出口 IP…」，panel
  ValueError 400 / OCI 502 标记，start ValueError 400 / 其他 502
  「开启 TFTP 节点失败：exc」；成功 log 标记 + ok 合并 status。
  preview+confirm 真直接执行。
- tftp_stop_route：都假 → 400 关闭两步确认文案；preview 真 confirm
  假 → actions（停止服务、收回安全组 …末8 规则、UFW delete、清除
  MBOT_TFTP_NODE；已关闭单条文案）与 preview enabled/node_ip/
  allowed_source；confirm 已关闭 → ok+already_off 合并 status；stop
  异常 502「关闭 TFTP 节点失败：exc」；成功 log 标记 + ok 合并 stopped。
- tftp_body_defaults：Start minutes30、kind/source/instance/stop_after/
  profile 空、region None、preview/confirm 假；Stop preview/confirm 假。
- tftp_constants：port69、minutes 30/5/480、kinds 五项、all 来源
  0.0.0.0/0、routes status/start/stop。

## 重建歧义（待老大核）
- 输入字段名与返回形态假设：panel_cli/instance_subnet/resolve_source
  返回 [bool, 值或文案]；路由决策统一 {status,body} 带 log 标记
  {action,username,minutes}；preview 字段名 auto_off_minutes/expires_at；
  oci 错误为 502 `<oci_error:text>` 标记。
- error_stage 阶段枚举假设：node_value/instance_value/instance_oci/
  source_value/node_retry_value/panel_value/panel_oci/start_value/
  start_other；顺序 minutes→两步确认→instance/source→preview→
  node 重试→panel→start。
- resolve_source：resolved_source 透传（browser/server/custom 的实际
  解析在调用方），缺时回退 source，browser 再回退 client_ip；kind=all
  忽略 source。repr 单引号近似（字符串转义、None/True/False/数字）。
- panel_cli profiles 形态 {name,region} 或 {name,cfg:{region}}；
  instance_subnet normalized 透传（normalize 标记）；tftp_preview
  expires_iso 输入替代 now 计算，ufw 非 bool 按未知，sl_id 末 8 字符。
- body_defaults 的 stop 字段名取 stop_after；constants routes 路径
  /api/tftp/status|start|stop 与 method 为语义推导。

## 差分
fixtures.json 由 gen_fixtures.py 从 Python 规格生成（≥80 要求），
run_differential.py 逐例全等比较 + 错误信封 3 例；fuzz_differential.py
每 op 100 轮随机合成输入对 Python 规格。cargo test 4 例覆盖 repr、
末8、宽开放警告、来源种类。
