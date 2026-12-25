# batch32 SPEC — oci/volume 纯逻辑

规格来源：老大 2026-12-25 发的规格一条，VERSION 3.42，合成盘。
Python 规格 `batch32_pure_spec.py` 为唯一行为基准，Rust 镜像之。

## 信封
- 入：`{"schema_version":1,"op":...,"input":{...}}`，stdin 一行 JSON。
- 出：成功 `{"ok":true,"result":...}` 退出 0；失败
  `{"ok":false,"error":{"code":...}}` 非零退出。
- 错误码：`bad_json` / `bad_schema_version` / `unknown_op` /
  `bad_input` / `internal`（本批不产生 internal）。失败回退 Python。
- 纯逻辑：无网络/文件/环境/系统时间；合成夹具。

## op（7）
1. `simplify_boot_volume(item)`：留 id、display-name、size-in-gbs、
   lifecycle-state、availability-domain、time-created（缺失 None）；
   instance-id 真才加；vpus-per-gb 非 None 才加（0 也加）。
2. `simplify_volumes(items)`：逐项 id、display-name、size-in-gbs、
   lifecycle-state。
3. `simplify_attachments(items, include_id)`：boot-volume-id、
   instance-id、lifecycle-state；include_id 真加 id。
4. `orphan_volumes(volumes, attachments)`：attachments 中
   ATTACHED/ATTACHING 的 boot-volume-id 集合；保留 lifecycle-state
   精确 AVAILABLE、id 不在集合、instance-id 假的盘，原序原样返回。
5. `total_gb(volumes)`：lifecycle-state 非 TERMINATING/TERMINATED
   的 size-in-gbs 或 0 求和。
6. `validate_resize(size)`：Python int() 近似；失败或 ≤0 返回
   `[false, "size_in_gbs 必须为正整数，收到 {repr}"]`；否则 `[true, 整数]`。
7. `validate_vpus(value)`：int 失败
   `[false, "vpus_per_gb 必须是整数，收到 {repr}"]`；不在 10/20/30
   `[false, "vpus_per_gb 必须是 (10, 20, 30) 之一，收到 {整数}"]`；
   否则 `[true, 整数]`。

## 重建歧义（待老大核原文）
- validate_resize 转换失败与 ≤0 共用同一文案（规格只给了 ≤0 文案）。
- int() 近似：bool True→1/False→0、浮点截断、字符串 strip 后
  可带符号、数字间单个下划线（如 1_000）；首尾/连续下划线失败；
  非 ASCII 数字失败；超 i64 失败。
- repr 按 Python repr 近似（字符串单引号、含单引号切双引号、转义）。
- simplify 非 dict 按空（字段全 None）；items 非 list 按空。
- orphan 返回原盘 dict 原样（不 simplify）；attachments 非 list 按空；
  boot-volume-id 为 None 的挂载记录入集合（id 为 None 的盘会被挡）。
- total_gb：size 非数字（字符串等）按 0；bool True 按 1；含浮点时
  返回浮点和，全整数返回整数。
- include_id 按真值判定（1 也加 id）。
