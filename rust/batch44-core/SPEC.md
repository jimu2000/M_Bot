# batch44 SPEC — web/oci_cache 纯逻辑（VERSION 3.42）

规格来源：老大互联规格一条（2026-12-25），合成 profile/IP，时间作输入。
影子池：未部署、未接执行、未推 GitHub。文件只走中枢附件。

cache 用条目列表，每条 `{key:[profile,region,compartment,kind],
expires, value, cli, compartment_id}`。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（11）
- make_key(profile, region, compartment, kind)：四元数组原样。
- cache_get(cache, key, refresh, now)：refresh 真返回 None；找 key
  精确相等首条，entry 真且 now<expires 返回 value，否则 None。
  value 假也返回，调用方以 None 判 miss。
- cache_put(cache, key, value, cli, compartment, now)：同 key 覆盖
  位置不变，无则追加，expires=now+30。返回新 cache。
- cache_clear(cache, profile)：profile None 全清，否则删 key[0]
  精确相等。返回剩余。
- cached_decision(cache, key, refresh, now)：get 非 None 返回
  ["hit", value]，否则 ["load"]。
- prewarm_due(cache, now)：cli 非 None 且 expires-now≤10 的条目，
  返回 [{key, cli, compartment_id}] 原序。已过期也 due。
- prewarm_success_count(results)：kind 在 instances/boot_volumes/
  vnic_attachments/vnic_public_ips 且 success 真计数；未知 kind、
  失败不计。
- vnic_ids(attachments)：vnic-id 真且未见，保序去重。
- vnic_mapping(ids, results)：results 对齐；success 时 vnic 或空，
  is-primary bool 化、public-ip 原样；failure is-primary 假、
  public-ip None。返回 id→{is-primary, public-ip} 映射。
- singleflight_decision(inflight, key)：key 不在返回
  ["leader", inflight+key]；key 在返回 ["waiter", inflight 不改]。
- cache_constants()：ttl30、prewarm_interval10、prewarm_ahead10、
  workers5、kinds 四名上述。

## 重建歧义（待老大核原文）
- 输入字段名假设：profile/region/compartment/kind/cache/key/refresh/
  now/value/cli/results/attachments/ids/inflight；cache 条目字段名
  key/expires/value/cli/compartment_id 照规格；constants 键名假设
  ttl/prewarm_interval/prewarm_ahead/workers/kinds。
- key 精确相等按 Python == 近似：bool/数字数值相等（1==True==1.0），
  数组逐项、dict 按键值；cache_get 只看首条同 key，首条过期不看
  后续重复条目。
- cache 非 list 按空；条目非 dict 跳过/保留（clear 时保留，get/due
  跳过）；expires/now 非数字时 get 不命中、due 不入选（bool 按
  1/0）；cache_put now 非数字按 0，整数 now 的 expires 保持整数、
  浮点保持浮点；put 覆盖时整条替换（含 cli/compartment_id）。
- cache_clear profile 空串只删 key[0] 为空串者；key 非数组/空数组
  条目保留。
- prewarm_due cli 空列表算非 None 入选；返回项只含
  key/cli/compartment_id 三键。
- vnic_mapping ids/results zip 对齐截断（多余 id 不入映射）；
  重复 id 后写覆盖、位置保留首次；id 非字符串作映射键 str() 近似
  （None→"None"、True→"True"）；vnic 非 dict 按空；success 真值判定。
- singleflight inflight 列表形态假设（元素为 key 数组或字符串）；
  非 list 按空；成员判定同 key 相等近似。
- prewarm_success_count success 真值判定，kind 精确字符串。
