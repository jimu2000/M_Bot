# SPEC — batch54 web/routes/cloudreport+favorites+bark 纯逻辑（VERSION 3.42）

规格来源：老大互联规格（2026-12-25 17:43 CST），合成 profile/命令/假 Bark
地址与 Key。影子池：未部署、未接执行、未推 GitHub；文件只走中枢附件。
信封：`{schema_version:1, op, input}` → `{ok:true,result}` / `{ok:false,error:{code}}`，
错误码 bad_json / bad_schema_version / unknown_op / bad_input / internal，
失败非零退出，失败回退 Python。无网络/文件/环境/系统时间；
副作用只以 cached/save/audit/check 标记表示。base64 手写，不加依赖。

## 16 op
summarize_profile, summarize_one, build_report, report_route,
favorites_file, load_favorites, add_favorite, delete_favorite,
favorites_routes, bark_status_payload, bark_config_route,
bark_toggle_route, bark_generate_route, bark_test_route,
route2_body_defaults, route2_constants

## 关键顺序（按规格）
- summarize_profile：byState 按 lifecycle-state（缺/空 UNKNOWN）计数保序；
  instances.total 只数 live（排除 TERMINATING/TERMINATED）；
  volumes.count 为列表长、totalGB=sum(size-in-gbs 或 0)；
  quota a1{usedOcpu,capOcpu,usedMem,capMem}/e2{count,limit} 原样映射。
- summarize_one：OCIError/ValueError 返回 profile/profileLabel/error
  sanitize 标记；其他异常 raise 标记；成功 group 原样。
- build_report：0 组空、1 单个、>1 并行 max_workers=len 保序；
  generatedAtEpochSec=int(now)。
- report_route：refresh 假且 entry 真且 monotonic<expires 返回缓存；
  否则 ok 合并 payload，缓存 expires=monotonic+60。
- load_favorites：OSError/ValueError、非 dict、items 非 list → version1
  items 空；否则只留 dict 且 id 真，version 强制 1。
- add_favorite：strip 后校验顺序 name 空 → command 空 → name>100 →
  command>2000（文案原文）；item id=uuid 前 12、hostId 或空，append+save。
- delete_favorite：kept id!=，重复 id 全删，长度不变不 save。
- favorites_routes：GET ok 合并；POST ValueError 400 原文、成功 201 ok
  item；DELETE 假 404「收藏不存在：id」、真 ok id。
- bark_status_payload：ok/enabled bool/configured/url_masked/
  key_set=(len(key 或空)==32)。
- bark_config_route：strip；都空 400 → url scheme 非 http/https 400 →
  url blocked（fail_closed 真）400「Bark 地址被拒绝：reason」→ key 真且
  len!=32 400「加密 Key 必须是 32 位（你填的是 N 位）。」；只改真字段；
  save ValueError 400 原文；成功 status。
- bark_toggle_route：enabled 真且未 configured 400「还没配齐…」；
  cfg.enabled=bool，save 错 400，成功 status。
- bark_generate_route：cfg.key=key；save 错 400 不 audit/qr；成功 audit
  bark_generate_key（detail 原文、不记 key）；payload status+key+
  one_time 真+notice 原文+qr_png data:image/png;base64, 或 None。
- bark_test_route：未 configured 400 同上；ok 假 502「测试推送失败：err」；
  真 ok sent 真。

## 重建歧义（待老大核原文）
- 输入字段名与返回形态假设：路由决策统一 `{status, body}`，bark 三路由
  另带更新后 `cfg` 标记；add_favorite 返回 `[true,item,items,true]` /
  `[false,msg]`，delete_favorite 返回 `[deleted,kept,save]`；
  summarize_one sanitize 标记 `<sanitized:...>`、raise 标记 `{raise:kind}`。
- summarize_profile：instances.total 按 live 数（byState 含已终止）；
  volumes.count 按列表长（含无 size 项）、size 非数字/bool 按 0；
  state 非字符串按 str() 近似；a1/e2 缺字段按 None。
- build_report：execution/max_workers 为标记假设（0→empty/0、1→single/1、
  >1→parallel/len）；profiles 为空时 groups 强制空。
- report_route：entry 形态 `{expires,payload}` 假设，命中带 cached 真、
  未命中带 cache_expires；payload 非 dict 按 `{result:...}` 合并、ok 强制真。
- favorites：name/command 非字符串按空串；hostId 原样或空串；
  delete 时非 dict 项保留；favorites_routes kind 非 GET/POST/DELETE
  按 404「未知收藏操作」假设。
- bark：cfg 字段名 url/key/enabled 假设；config/toggle/generate 成功
  status 的 configured 按 url 真且 key 32 位推导、url_masked 用
  `<masked>` 标记（toggle 的 configured 用调用方给值）；blocked 时另带
  check{allow_loopback,fail_closed} 标记；generate 的 qr_png 同时出现在
  body 与顶层；key 长度按字符数。
- route2_constants 的 method/path 配对为语义推导（cloud-report GET、
  term-favorites GET+POST、{favorite_id} DELETE、bark status GET、
  config/toggle/generate-key/test POST）；constants/defaults 键名假设。
- 数值/真值按 Python 语义近似；int(now) 向零截断。
