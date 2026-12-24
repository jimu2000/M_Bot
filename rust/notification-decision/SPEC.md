# 通知决策规格抽取（Bark/TG 触发·去重·限流）

来源（M_Bot 本地仓，2026-12-25 抽取）：`tgbot/notify.py`、
`tgbot/bark.py`、`web/auth.py`（TelegramCodeStore.reserve_send）、
`tgbot/handlers_extra.py`（_is_duplicate_switch）、
`tgbot/monitoring.py`（should_trigger_traffic_guard / 冷却）。

## 通道资格（notify.py / bark.py）
- TG 与 Bark 独立判定，任一可用即发；未配置是静默跳过
  （`_is_not_configured`：错误含「未配置/未开启」），不记 error；
  白名单外 chat_id 是真实错误（blocked）。
- TG：token 缺失或 chat_id 为 None → not_configured；
  白名单为空谁都不允许；chat_id 按 int() 解析（字符串可）。
- Bark：enabled=false → not_enabled（未开启类）；
  url 空或 Key 长度 ≠32 → not_configured。
  payload group 默认 `m-bot`、level `active`；
  body 首行恰等于 title 且后面有内容时去掉首行（防标题重复），
  body==title 不动。
- TG 正文 `title\n\nbody`；pin 仅 TG 可发时为真
  （原版 pin 在 TG 发送成功后，失败只记 error 不影响 Bark）。

## 去重（handlers_extra）
- 同 key 且 `now-last < 5s`（严格小于）= 重复；恰 5s 放行。
  本模块 dedup_window_seconds 默认 5，可配、0 关闭；
  仅 send 时记录 (key, now)，被抑制不延长窗口。

## 限流/冷却（web/auth.py reserve_send）
- 顺序：cooldown → hourly → daily。
- cooldown 60s：`remaining=int(60-(now-last))`，>0 才拦
  （截断语义：剩 0.5s 时 int=0 放行，逐字保留）。
- 小时 10 / 日 30，固定窗口 `now//3600`、`now//86400`，
  过窗计数归零；超限 retry=`int(窗口末-now)+1`（至少 1）。
- 预留语义：send 决策即消费（last_sent=now、计数+1）；
  调用方全部发送失败必须 release（回滚冷却与计数），
  与 reserve_send/release_send 对齐。被抑制不消费。

## 触发冷却（monitoring.py，可选）
- trigger_cooldown_seconds>0 时（如流量守护 24h=86400）：
  `now-last_triggered < 冷却` 抑制，恰满放行。默认 0 关闭，
  是否启用由调用方按事件类型传（现有 notify_dual 无此冷却）。

## 判定顺序（本模块统一）
not_triggered → trigger_cooldown → duplicate → cooldown →
hourly_limit → daily_limit → no_eligible_channel → send。
注：现有 Python 各入口顺序不一（发码走 reserve、通知走
notify_dual 无去重/限流）；统一顺序是本模块的整合决策，
待老大验收是否接入及各事件 policy 取值。

## 安全边界
- 不发送、不联网、不读文件；入参只传 token_present /
  url_present / key_len，密钥永不进本模块。
- 解析/schema 错误：stdout 错误对象 + stderr + exit 2，
  Python 回退原逻辑。
