# Batch81 SPEC — web/security_install (VERSION 3.42)

规格来源：老大 2026-12-25 19:09 CST 互联规格（合成 profile/实例/IP，凭据只传存在性）。
影子池攒批：未部署、未接执行、未推 GitHub。

## 接口
- stdin/stdout JSON，`schema_version=1` 信封 `{schema_version, op, input}`，
  成功 `{ok:true, result}`，失败非零退出 `{ok:false, error:{code,message}}`。
- 错误码：`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` / `internal`。
- 纯逻辑：无网络/文件/环境/系统时间；SSH/SFTP/exec/probe 只以输入与 call 标记表示；
  密码/密钥/Bark key 只传存在性，scrub 夹具只用假 secret（SECRET/FAKEPW）。

## Ops（18）
install_error / scrub_secrets / install_log_tail / resolve_install_target /
install_preview / guard_pkey / connect_install_ssh / exec_install_command /
local_support_bytes / bark_payloads / upload_install_files / probe_command /
parse_probe_output / probe_install_client / probe_install_status /
install_security / install_security_locked / security_install_constants

## 关键文案（逐字）
缺少 instance_id、查公网 IP 失败、无公网 IP 预览/探测、受保护实例与未设固定密码
警告、恒有 apt/UFW 警告、无可用 SSH 凭据、主机密钥未知/已变更/不符、认证失败、
未记录端口后缀、命令启动失败/超时、本地配套文件缺失、Bark 未配置警告、
哈希校验失败、探针失败、正在安装、临时目录/bash -n/配套文件/dd 执行/基线删除
失败、安装未完成 problems、核查通过。

## 重建歧义（待老大核）
- 输入字段名与返回形态：helper 扁平 dict、错误统一
  `{ok:false,error,log_tail,checks}` 带 attempts/logs/call 标记；
  target `{id,host,recorded_port,password_present,protected}`。
- support 五文件与 bark 二文件的文件名/remote 路径为设计
  （模式 755/755/755/700/700 与 600/600 按规格）；baseline 四/persist 二
  路径为设计；probe_command 原文形状为重建（file=1/0、done/failed/cron、
  baseline:<path>）。
- error_stage 枚举 resolve/host/credential/start/upload/exec；
  connect attempt_results 按 (port,auth) 顺序消费或 dict 键 `port:auth`，
  kind 枚举 ok/unknown/changed/bad/auth/ssh/os/timeout，auth 继续、
  ssh/os/timeout 断 port、unknown/changed/bad 立即拒绝；
  端口默认 recorded→16789→22 去重，auth 顺序 guard→password。
- exec chunks bytes 整数数组 decode replace 近似（非 ASCII → �）；
  log_tail 8000 字符尾部；scrub 按 secrets 顺序 replace `***`。
- bark_payloads rendered 内容只记 content_present/size，不回内容；
  upload 以 payload hash 与 exec_results remote_hash/out 首词比对。
- install_locked exec_results 顺序消费六步
  mkdir/bash-n/install-files/dd/rm-baseline/guard，checks 缺省由 probe_out 解析，
  problems 顺序 done/failed/cron/guard/baselines；
  port 回退 inp.port→recorded→16789。
- strip/split/quote 近似；constants timeouts connect15/exec120/
  install1800/guard300/probe60、log_limit 8000。
