# batch28 SPEC — oci/boot_shrink 纯逻辑（VERSION 3.42）

规格来源：老大 2026-12-25 互联规格文本（公开版 VERSION 3.42），夹具全合成假设备。
信封：`schema_version=1`，op 分发，错误码 bad_json / bad_schema_version /
unknown_op / bad_input / internal，失败非零退出，Python 侧失败回退原实现。

## op
- `matches_size {actual, size_gb}` → GiB 容差 max(1GiB, 2%) 或十进制
  0.1% 容差命中为真；任一 None/转 float 失败为假
- `parse_lsblk {text}` → [{name, size_bytes, type, fstype, mountpoint}]
- `resolve_devices {entries, old_gb, new_gb}` →
  [true, /dev/old, /dev/new] 或 [false, 文案, None]
- `pick_root_partition {parts}` → ext4/xfs/btrfs 中最大者，否则 fstype
  真中最大者，否则 None
- `dd_commands {src, dst, nbytes, max_bytes}` → [true, [命令…]] 或
  [false, 文案]；bs=1M 整块，尾部整块向上或 bs=512 补齐
- `sh_quote {text}` → 单引号包裹，内部单引号 `'\''` 转义
- `parse_fs_size {text}` → Block count × Block size，缺失 None
- `ssh_result {exit_code, stdout, stderr, step}` →
  [true, stdout, stderr] 或 [false, 失败文案]

## 重建歧义（待老大核原文）
1. parse_lsblk name 去首部树形字符集 `│├└─|- `（含竖线/横线/空格）；
   分段少于 3 或 size 非整数跳过；fstype/mountpoint 缺失空串，
   第 5 段之后丢弃。
2. resolve_devices 返回三元组 [bool, 旧盘或文案, 新盘或 None]；
   free 判定为无任一 entry（自身分区含）mountpoint 真且 name 以盘名开头；
   候选格式 `/dev/name（size 字节）` 逗号空格连接，无候选写「无」；
   新盘错误文案与旧盘同形（新盘字样类推）。
3. pick_root_partition size 缺失/不可解析按 0，并列取首个最大，
   返回原 part dict；非 dict 条目忽略。
4. dd_commands 尾部 bs=512 命令带 `conv=fsync,notrunc status=none`
   （status=none 为假设）；nbytes 非数字按 0 报错，浮点截断；
   max_bytes 非数字按不满足整块向上处理。
5. matches_size 字符串数字可解析（float()），布尔按 1/0。
6. parse_fs_size 行首 strip 后须以 `Block count:` / `Block size:` 开头，
   冒号后首 token 整数化，失败保留旧值，后写覆盖。
7. ssh_result exit_code 数值 0 为成功；detail 取 stderr 或 stdout
   strip 后前 200 字符；stdout/stderr 假值回空串、真值原样。
8. sh_quote 非字符串先 str()。
