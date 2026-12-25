# SPEC — batch9 task_store + _secure_io 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格（task_store 批，VERSION 3.42），重建 Python 规格 `batch9_pure_spec.py`，差分以重建规格为准，歧义待老大对原文核。
夹具全合成假 OCID/IP/令牌形态，无真实凭据。

## 接口
stdin 一行 JSON 信封 `{"schema_version":1,"op":...,"input":{...}}`，
stdout 一行 `{"schema_version":1,"ok":true,"result":...}`；
失败 `ok:false` + error.code（bad_json/bad_schema_version/unknown_op/bad_input/internal），非零退出，Python 回退原实现。
无网络/文件/环境/系统时间，now/time_text 走输入。

## 6 op
- `redact_sensitive_text {text}`：空原样；顺序 OCID→IPv4→键值脱敏。
  OCID `ocid1.[A-Za-z0-9._-]+` → `ocid1.…`+末4字；IPv4 四段数字 → `203.0.113.x`；
  键 token/api_key/api-key/apikey/password/passwd/secret/bearer（不分大小写）+可选空白+`:`/`=`+可选空白+可选引号，值吞到空白/引号/逗号/`}`/`]`，保留键与分隔，值→`[已脱敏]`。
- `normalize {record, now}`：只补缺失键，存在假值不补；默认 kind `?`、status `cancelled`、detail 空、label null、logs []、result null、created_at=now、origin `web`、cancel_requested false；其余字段保留。
- `public_record {record}`：假值原样；浅拷贝去 `grab_spec`；detail 为 str 脱敏；logs 为 list 逐项 str() 后脱敏。
- `grab_success_to_dict {result}`：五字段 instance_id/attempts/releases/elapsed_seconds/cpu_model。
- `grab_success_from_dict {data}`：instance_id 缺失空串；attempts/releases 缺失或假值 0；elapsed_seconds 缺失或假值 0.0；cpu_model 原样缺失 null。
- `stamp {message, time_text}`：`[time_text] message`。

## 重建歧义（待老大对原文核）
1. bearer 只认 `:`/`=` 分隔（规格如此）；`Authorization: Bearer xxx` 空格分隔不脱敏，待核原文是否另有空格形态。
2. 键值正则键名前无词边界（老大已核原文）：`my_token=`、`xtoken=` 中 token 部分命中并脱敏，夹具覆盖两例。
3. JSON 形态 `"token": "x"` 键后引号挡住冒号，不脱敏（夹具 redact-24），待核原文。
4. OCID 末 4 字按匹配全串末 4 字符（含点）；短匹配如 `ocid1.x.ab` 末4为 `x.ab`。
5. IPv4 不校验 0-255，`999.999.999.999` 也替换；五段数字前四段先替换。
6. normalize 非 dict record 按空 dict 补默认；public_record 非 dict 真值原样。
7. grab_to 其余字段缺失按 null（规格只明 cpu_model）；grab_from instance_id 假值也归空串。
8. stamp/message 非字符串按 Python str() 近似（null→`None`）。
9. redact 非字符串真值先 str() 再脱敏，假值原样返回（含 null/空串/0/false）。
