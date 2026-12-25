# batch48 SPEC — web/ssh 组1 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25），合成 host/IP/fingerprint，
时间/字节作输入。影子池：未部署、未接执行、未推 GitHub。
文件只走中枢附件。列项共 26 个 op（老大称 24，按列项全做）。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（26）
- build_banner(sysinfo)：空行、ESC[1;36m+art（5 行，strip 首尾换行）
  +ESC[0m、ESC[1;35mM_Bot · Web SSH ESC[0m、空行；info splitlines
  strip 真行，首行 33 黄、次行 32 绿、余原样；无 info
  「(系统信息获取失败)」；末空行，join 换行+换行。
- session_username(session)：None→None，str 原样，dict 取 username，
  否则 None。
- session_owned(entry,username)：entry 非 dict 假；creator 假真；
  否则 creator==username。
- ws_origin_allowed(origin,netloc)：origin 非 str/strip 空真；否则
  urlparse netloc 近似（须 scheme://authority）与 netloc 相等。
- require_auth_decision(session)：None [false,401,未登录]，
  否则 [true,session]。
- ticket_create(tickets,ticket,username,now)：删 expires≤now，
  新增 {username,expires:now+60}，返回 [tickets,ticket]。
- ticket_consume(tickets,ticket,now)：ticket 假 [None,不改]；pop，
  缺/非 dict/expires≤now [None]，否则 username。返回 [user,tickets]。
- ws_auth_decision(cookie,protocols,sessions,tickets,now)：cookie 真
  [cookie,None,tickets]；offered 逗号 strip 非空；第一轮 sessions
  命中 [session,proto,tickets]；第二轮 mbot-ticket- 前缀 consume
  命中 [username,proto,新 tickets]；否则 [None,None,tickets]。
- host_key_error_message(kind,host,port,fp,key_type)：changed
  「主机密钥已变更：host:port（key_type fp），请核对后确认是否替换」；
  其余按 unknown「未知主机密钥：…，请核对指纹后确认」。
- host_key_fingerprints(raw_bytes,md5_bytes)：{sha256:
  SHA256:+base64(sha256(raw)) 去尾等号, md5: 每字节两位小写 hex
  冒号连接}。字节整数数组，手写 SHA256/base64。
- pending_filter(data,now)：data dict 时保留 rec dict 且 expires
  int/float（bool 不算）且 >now，否则空。
- pending_record(host,port,key_b64,key_type,fp,md5,now)：
  [host:port, {host,port,key_b64,key_type,fingerprint,
  md5_fingerprint,expires:now+600}]。
- pending_take(records,host,port,fp,rebuild_ok)：key 缺或 fp 不等
  [None,不改]；相等删记录，rebuild 假 [None]，成功 [record]。
  返回 [record_or_None, records]。
- pending_list(records,now)：sorted keys，每条 host/port/key_type/
  fingerprint/md5_fingerprint/expires_in_seconds int(expires-now)
  向零截断；非 dict 记录跳过。
- normalize_fingerprint(fp)：None 空；str strip；lower 以 sha256:
  开头去首个前缀；删冒号空格 lower。
- fingerprints_match(a,b)：a/b 真且 normalize 相等。
- expected_host_record(host,port,fp,source,instance,now)：host/fp
  假 [false,host 与 fingerprint 必填]；否则 [true,{host,port int
  近似,fingerprint,source 缺省 manual,instance,created_at:now}]。
- classify_mismatch(reinstalled)：三条 code/zh/en 原序
  reinstall/ip_reused/mitm，reinstalled 不改序。
- known_hosts_name(host,port)：port 22 host，否则 [host]:port。
- known_hosts_write(lines,name,key_type,key_b64,replace)：
  新行 name key_type key_b64+换行；existing strip 真且 split 首段
  ==name 命中；命中非 replace [false,不改]；replace 删全部命中后
  追加；无命中追加。返回 [bool,lines]。
- confirm_host_decision(taken,written,expected_fp,record_fp)：
  taken 假 [false]；written 假 [false]；expected 真且不 match
  [true,clear_expected]；否则 [true]。
- gateway_host_decision(stored,actual_name,actual_b64,first_fp)：
  stored 条目 name/b64 全等 [pass]；stored 非空 [changed,first_fp]；
  空 [unknown]。
- missing_host_decision(expected_fp,fp,auto_trust)：expected 真
  match [auto_write]，mismatch [pending,changed,reasons]；
  expected 假 auto_trust 真 [auto_write]，否则 [pending,unknown]。
- hosts_parse(data,exists)：exists 假空；dict 取 hosts（非 list 空）；
  list 原样；否则空。
- get_host(hosts,id)：str(record.id)==str(id) 首个，缺 id 按
  str(None) 参与。
- ssh_constants()：connect10 banner10 buffer1000 max_sessions20
  idle30 grace5 cleanup60 poll0.02 ticket_ttl60 前缀 mbot-ticket-
  pending_ttl600 banner_command uname -a; uptime; df -h /; free -h
  cookie mbot_session。

## 重建歧义（待老大核原文）
- op 数 26 vs 24；输入字段名与返回形态（[true]/[false]/
  clear_expected/pass/changed/unknown/auto_write/pending 标记串、
  pending_record/expected/constants 键名）假设。
- banner art 实列 5 行（规格称六行），按列出五行原文；
  sysinfo 非 str 按无 info。
- ws_origin urlparse 近似：无 scheme:// 时 netloc 空；
  origin 非 str 按空放行。
- tickets/pending records 非 dict 按空；now/expires 非数字按 0
  （pending_filter expires bool 不算数字、非数字丢弃）；
  ticket 键 str() 近似。
- host_key kind 非 changed 一律 unknown 文案；值 str() 近似。
- 字节数组元素 &0xff、bool 按 1/0、非 list 按空。
- pending_list 非 dict 记录跳过、expires 非数字按 0；
  pending_take fp 精确相等。
- normalize 非 str str() 近似；expected port int 近似
  （字符串数字/下划线/浮点截断，失败 None）。
- known_hosts_write name 精确相等、lines 非 list 按空；
  gateway stored 非 list 按空、条目字段名 name/b64 假设。
- get_host 非 dict 记录 id 按 None 参与匹配。
