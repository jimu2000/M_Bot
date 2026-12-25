# Batch64 SPEC — web/routes/firewall 纯逻辑

规格来源：老大 2026-12-25 互联对话下发的 firewall 路由规格（VERSION 3.42），合成 profile/IP/CIDR。影子池批量交付，未部署、未接执行、未推 GitHub。

统一信封：`{"schema_version":1,"op":...,"input":{...}}` → `{"ok":true,"result":...}`；错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，失败非零退出，Python 侧失败回退原实现。纯逻辑：无网络/文件/环境/系统时间，副作用只以标记表示。

## Ops（10）

- `target_label(type,id)`：security_list→安全列表，否则 NSG；id 末 8 真时「kind …tail」，否则 kind。
- `preview_response(rule,type,id,normalized,summary,shared)`：ok/needs_confirm，preview 含 target_type/id/label/rule/normalized/summary/shared_warning，外层 shared_warning。
- `validate_target(type,id)`：strip；type 不在 security_list/nsg → `[false,400,"target_type 非法（只支持 security_list / nsg）。"]`；id 空 → `[false,400,"缺少 target_id（要改规则的安全列表或 NSG）。"]`；否则 `[true,type,id]`。
- `rule_from_delete(raw,validated,error_text)`：raw 或 {}，validate call 取 protocol 或空/port_min/port_max/source 或空/description 或空/icmp_type/icmp_code/stateless=bool(is_stateless)/require_ports 假标记；error_text 真 → 400 原文带 call，否则 validated 透传。
- `firewall_list_route(instance,profile,region,cli_region,data,error_stage,error_text)`：ValueError 400、其他 OCI 标记 502；body ok 合并 data，profile 原样、region 取 cli_region 或 region。
- `firewall_add_route(body,rule,result,summary,error_stage,error_text,shared)`：validate_target；validate body 全字段 require 默认真标记，ValueError 400；未 confirmed → preview；resolve profile 或 None/add ValueError 400、其他 OCI；成功 ok/added=result.rule/target/summary/shared。
- `firewall_delete_route(body,rule,preview_rule,result,summary,error_stage,error_text,shared)`：validate_target；security_list 走 rule_from_delete、rule_id None、preview=rule；nsg rule None、rule_id strip 空 400「删除 NSG 规则时必须提供 rule_id。」、preview raw protocol/source 都真且 validate 成功时 dict+id=rule_id，ValueError 或缺字段 fallback id/protocol all/source 空/source-type CIDR_BLOCK；未 confirmed → preview；delete ValueError 400、其他 OCI；成功 ok/removed/target/summary/describe=preview/shared。
- `firewall_allow_route(body,client_ip,source,preview,result,summary,error_stage,error_text,shared)`：instance strip 空 400「缺少 instance_id。」；port None 400「缺少 port（要放行的端口）。」；kind strip 真且不在 browser/all/server/custom 400；resolve kind 或 None/source strip 或 None/client 标记 ValueError 400；kind 空 → custom（source strip 真）/browser；target strip 或 None 恰一空 400、type 真非法 400 同 validate 文案；resolve/preview ValueError 400、其他 OCI；rule/kind/target/already 取 preview；wide source 0.0.0.0/0 警告文案否则 None；未 confirmed → preview_response 后 preview 与外层加 already/source_kind/resolved_source，wide 真两处加；confirmed 且 already → ok/already 真/target/rule existing/summary/source_kind/resolved/shared 不写；allow ValueError 400、其他 OCI；成功 ok/already=result/target/rule=result/summary/source_kind/resolved/shared。顺序如上。
- `firewall_body_defaults`：Add target/protocol/source/description/profile 空、port/icmp/region None、stateless/confirmed 假；Delete target/profile 空、rule_id/rule/region None、confirmed 假；Allow instance/kind/profile 空、port/source/target/region None、confirmed 假。
- `firewall_constants`：targets security_list/nsg、kinds browser/all/server/custom、all 0.0.0.0/0、routes list/add/delete/allow。

## 重建歧义（待老大核）

- 输入字段名与返回形态假设：路由统一 `{status,body}` 带 call/write 标记；preview 字段名 target_type/target_id/target_label/shared_warning；list body 合并顺序 ok→data→profile/region（显式字段覆盖）；delete 成功 describe 取 preview；allow result 为 dict 时 already/rule 分开取、非 dict 时 already=bool(result) 且 rule 取 preview。
- error_stage 阶段枚举 validate/resolve/add/delete/preview/allow/list × value/oci，未知 stage 按无 stage；oci 502 标记串 `<oci_error:...>`。
- add normalized 缺省取 rule、显式 None 保留；validate call require_ports 缺省 add 真/delete 假、raw 显式值透传；非字符串字段 strip 按空串。
- allow resolved_source 缺省推导：all→0.0.0.0/0、browser→client_ip、custom→body.source、server→`<server_ip>` 标记；preview source_kind/target 覆盖 body 推导；target 双空时 label 按 NSG。
- constants routes 路径/method 为语义推导（/api/firewall/list|add|delete|allow）；body_defaults required 清单假设为空。
