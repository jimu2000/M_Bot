# Batch97 SPEC — handlers_extra 后段四 对象存储/防火墙/安全守护（VERSION 3.52，zh）

规格来源：老大 2026-12-25 互联规格（handlers_extra 后段四，VERSION 3.52，合成 profile/实例，凭据只传存在性）。Python 规格 `batch97_pure_spec.py` 为差分基准，Rust 为镜像；影子池，未部署、未接执行。

## 信封
- 请求 `{"schema_version":1,"op":...,"input":{...}}`，stdin 上限 1MiB。
- 成功 `{"ok":true,"result":{...}}`；失败非零退出，错误码 bad_json/bad_schema_version/unknown_op/bad_input/internal，失败回退 Python。
- 纯逻辑：无网络/文件/环境/系统时间/unsafe；副作用只以 calls/logs/text/keyboard/store/pending/register 标记表示；合成 IP 全为 203.0.113.x 文档段。

## Ops（20）
add_ingress_rule / fmt_bucket_list / fmt_object_list / fmt_plan_list / fmt_client_status / bucket_keyboard / object_keyboard / plan_keyboard / client_keyboard / handle_objectstorage / objectstorage_callback / handle_email_prompt / fw_source_kinds / handle_firewall / firewall_callback / fw_kind_keyboard / fw_preview / handle_security_guard / sg_checks_summary / security_guard_callback。
返回统一扁平 dict：`{ok, action, text, keyboard:[[{text,callback_data}]], calls:[], logs:[], ...}`。

## 关键文案
规则已存在/已添加（TCP port ← source、protocol "6"、is-stateless 假、update json force 真）、空桶面板创建、对象 total size、计划面板任务页/shape 去 VM.Standard./enabled ✅⏸️、服务 active✅其他❌、os:objects/delbucket/delobj 负索引 Python、delbucket ⚠️清空 confirm target register、email_sender prompt SMTP 面板、fw 四种来源 browser/all/server/custom、🛡️ 选实例 RUNNING upper、fw:inst pending fw_port、browser fw_browser_ip/custom fw_cidr/server egress /32、preview 实例端口来源 label 规则/already ✅/all ⚠️全网/shared_warning/confirm firewallallow、sg no_running i18n/back_oracle/pick、checks done/cron/guard_files/baselines 空 dict all values ✅❌、sg confirm name ip protected warn、go installing/SecurityInstall failed log_tail[-1500:] text[:4000]/checks summary host port marks。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict、键盘 `[[{text,callback_data}]]`、calls/logs/store/pending/register 标记、confirm 流程 `confirm:<kind>:<target>`）。
- error_stage 枚举 egress/normalize/preview/security_install/other；未知 stage 按通用 fmt_error；handle_* 任一 error/error_stage 即失败文案。
- add_ingress_rule：current unwrap data、rules 键 ingress-security-rules（下划线别名亦接受）、同规则判定 source+protocol str6+tcp min/max int（解析错续查）、port 非 1..65535 整数拒绝、source 缺省 0.0.0.0/0、update payload 形态。
- SERVICES 常量假设 mbot-web=WEB 面板 / mbot-bot=机器人，statuses dict（值 str 或 {state}）或列表，state 缺省 unknown。
- fmt 文案行格式、size 原始字节 B、total 求和、created[:10]、tier 空省略、plan memory_gb/memory/memoryInGBs 别名。
- 回调形态 os:back/objects/delobj/delbucket、fw:list/inst/kind、sg:list/inst/go、o:menu/os:back；fw/sg inst 索引严格 0<=idx<len（int 错/负数过期），os 负索引按 Python。
- fw pending {instance_id,name,profile,region,port,kind,source_kind,source}；server source 由 server_ip 加 /32（已有 / 不加）；preview {describe/rule,already,shared_warning,error}、normalized 覆盖 source、kind label 缺省 source_label 或 ?。
- sg checks 标签假设、空 dict all_done 真、额外键追加行；result {checks,host,port,log_tail}、protected 由输入或实例标记、lang en 仅 no_running/pick/back/expired 四文案、go 成功文案含 installing 行。
- strip/upper/format 近似；数值 s() 浮点整数化。
