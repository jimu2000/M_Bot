# batch49 SPEC — web/ssh 组2 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25 17:26 CST），合成 host/IP/OCID，
密码只传有无（password_present），绝不传密码值。影子池：未部署、
未接执行、未推 GitHub，文件只走中枢附件。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":...,"input":{...}}`；
stdout `{"ok":true,"result":...}`，失败 `{"ok":false,"error":{"code":...}}`
且非零退出。错误码：bad_json / bad_schema_version / unknown_op /
bad_input / internal（internal 预留，本批不产生）。Python 失败回退原实现。

## op 清单（32）

组2列项全做（老大称 26，实列 32，SPEC 注明）：
connect_kwargs、bad_host_key_decision、console_banner、
fetch_sysinfo_text、send_decision、recv_decision、session_is_active、
manager_capacity、session_record、console_reuse_decision、list_sessions、
cleanup_idle、append_output、output_snapshot、ticket_response、
confirm_request、expected_request、expected_list、host_key_response、
connect_request、connect_error、instance_password_decision、
instance_attempts、parse_console_command、console_key_path、
console_key_candidates、console_error、session_access、ws_decision、
ws_message_decision、ws_output_payload、ws_closed_payload。

## 关键语义

- connect_kwargs：key_path 真且不存在先拒；key 优先于密码有无标记；
  皆无不加认证字段。timeout/banner_timeout 均 10。
- bad_host_key：got 空 rethrow；非 console 且 pinned 指纹匹配
  （normalize：去首个 sha256: 前缀、删冒号空格、lower）auto_replace_retry；
  否则 pending+changed+expected_fp+reasons，console 时 reasons 为 null。
- session manager：容量上限 20；console reuse 首个活的决定，
  死条目进 drops；list 按 created_at 稳定升序、username 非 None 时
  过滤非 owned（creator 空视为 owned）；cleanup idle>30 分钟、
  ws 断开 grace>5 分钟、或非 active，均为 victim，原序。
- 输出缓冲 splitlines keepends 末 1000 行（Rust 近似仅 \n 边界）。
- connect_request：host_id 真且 record 缺失 404；username 取 body，
  否则 record.username（空也不回 root），无 record 才 root；
  blocked 只查 body.host 真时。
- instance_attempts：host_key 立即 409；auth/ssh_error 记录 last 继续；
  success 返回 port 与 recorded!=port 回填标记；全失败 auth 401 否则
  502，recorded 为 None 追加未记录端口后缀。
- parse_console_command：ProxyCommand='...' 取内层；-p 数字否则 443；
  首个 user@host；host 须 instance-console.<region>.oci.oraclecloud.com；
  全文搜实例 OCID（合成假 OCID）。
- ws_decision 关闭码 4401/4403/4404/4403/accept；ws_message input
  非空 send、resize 缺省 80x24 int 近似失败忽略、ping pong、未知忽略。

## 重建歧义（待老大核原文）

- 输入字段名与返回形态假设：[true]/[false,status,msg] 二/三元组、
  pending/auto_replace_retry/rethrow/create/reuse 标记串、
  ticket_response/host_key_response/session_record 键名、
  host_key code 取 host_key_changed/host_key_unknown。
- console_banner 末尾无换行（规格未明示）。
- fetch_sysinfo bytes 按 UTF-8 replace 解码；send str 按 UTF-8 字节数。
- splitlines keepends Rust 仅按 \n 切（Python 还切 \r 等）。
- list_sessions iso 由调用方给（created_iso/last_iso），active/ws
  bool 化；cleanup 数值非数字按 0。
- connect_error/console_error kind 按精确字符串
  FileNotFound/Auth/SSH/OSError/timeout 与 parse/auth/ssh，
  未知 connect kind 按 502、console kind 按 ssh。
- session_access 的 closed/output 判定按输入直接应用
  （closed 真 404、output 为 None 404）。
- parse_console 正则手写近似：user@host 取首个空白分段含 @ 者，
  OCID 区域段可选、尾段小写字母数字。
- 数值/真值按 Python 语义近似（bool 1/0、空容器假）。

## 验证

差分 fixtures ≥100 例（gen_fixtures.py 生成，Python 规格为期望），
cargo test 单元测试，fuzz 100 轮×32 op 随机差分。脱敏：夹具全合成
（文档网段 IP、fake fingerprint/OCID、密码只有有无标记）。
