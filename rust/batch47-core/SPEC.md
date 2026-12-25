# batch47 SPEC — web/sftp 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25），合成路径/session，
路径/状态/时间作输入。影子池：未部署、未接执行、未推 GitHub。
文件只走中枢附件。列项共 19 个 op（老大称 18，按列项全做）。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（19）
- is_within(home,path)：posix normpath 后相等真，或 path startswith
  home.rstrip('/')+'/'（home=/ 时前缀 //，/etc 不在内）。
- safe_path(home,requested)：home None/非字符串/含 NUL
  [false,家目录非法]；normpath 非绝对 [false,家目录必须是绝对路径]；
  requested None/空 [true,home]；含 NUL [false,路径含非法字符]；
  绝对 normpath、相对 join home normpath；不在内
  [false,路径超出家目录范围]。
- validate_real_path(home,real)：不在内
  [false,403,目标路径超出家目录范围（符号链接）]，否则 [true,real]。
- parent_join_path(home,real_parent,safe)：real_parent 同上校验后
  posix join basename(safe)。
- reject_symlink(mode,errno)：errno 2/None [true]；mode int 且
  S_ISLNK [false,目标文件是符号链接，拒绝写入]；其他 errno
  [false,errno 原样]。mode None 且 errno 非空走 errno 分支。
- is_text_file(filename)：posix splitext ext 空真，否则 lower ext
  在 56 项白名单（txt/md/.../gradle，均带点，见规格文件）。
- entry_decision(exists,owned,username_given)：不存在
  [false,404,会话不存在]；given 且非 owned
  [false,403,该会话属于其他用户]；否则 [true]。
- sftp_error_response(kind,errno,action,sanitized)：[status,message]。
  Permission 403 action失败：没有权限（sanitized）；FileNotFound
  或 errno2 404 action失败：文件或目录不存在；errno13 403
  action失败：没有权限；39 400 目录非空，请先清空目录后再删除；
  17 400 action失败：目标已存在；SSH 502 SSH 连接已断开；
  其他 OSError 400 action失败：sanitized；未知 400 action失败。
- entry_info(attr,target_mode,real,home,stat_failed,
  normalize_failed)：name/size或0/mtime或0/mode或0/is_symlink/
  is_dir/broken/outside/permissions（stat.filemode 语义）。
  symlink 时 target 成功 is_dir 按 target_mode、stat 失败 broken；
  real 成功 outside=not within、normalize 失败 broken。
- sort_entries(entries)：is_dir 降序、name lower 升序稳定。
- upload_id_valid(id)：^[0-9a-f]{32}$，None/空假。
- total_chunks(size)：size≤0 0，否则 ceil(size/1048576)。
- received_bytes(parts)：exists 真累加 size（重复 index 重复计）
  并收 index，返回 [total, sorted unique indexes]。
- upload_progress(id,meta,parts)：uploadId/filename/receivedBytes/
  totalBytes/percent（banker round 1 位）/chunksReceived/
  totalChunks/status complete|uploading。
- stale_decision(name,created,mtime,now)：name 非 upload id skip；
  cutoff=now-86400；created 真且>cutoff keep；created 假且
  mtime>cutoff keep；否则 delete。
- upload_owner_decision(meta,session)：meta None 或 sessionId 不等
  [false,404,上传任务不存在]，否则 [true]。
- init_upload_validate(filename,size)：basename 空/./../含 NUL
  [false,400,文件名非法]；size None/≤0 [false,400,文件大小必须大于 0]；
  >104857600 [false,413,文件超过上传上限（100MB）]；否则
  [true,{filename,totalChunks,chunkSize:1048576}]。
- chunk_validate(total,index,data_len)：index 越界
  [false,400,chunkIndex 超出范围（0-{total_chunks-1}）]；
  expected 末块余量否则 1048576；data_len>expected
  [false,400,分块数据超过应有大小]；不等
  [false,400,分块数据不完整（应 expected 字节，收到 data_len 字节）]。
- request_validate(kind,home,safe,name,filename,size,content_len,
  is_dir)：mkdir name 含斜杠/./../NUL 400 目录名非法，
  safe/name 皆空 400 path 与 name 至少给一个；delete/rename
  safe==home 400 不能删除/重命名家目录本身；download is_dir
  400 不能下载目录；read 非 text 415 仅支持编辑文本文件，请下载查看、
  is_dir 400 不能编辑目录、size>1048576 413
  文件超过在线编辑上限（1024KB），请下载编辑；write 非 text 415
  仅支持编辑文本文件、content_len>1048576 413
  内容超过在线编辑上限（1MB）；upload basename 空/NUL 400
  文件名非法、size 真且>104857600 413 文件超过上传上限（100MB）。
  未知 kind [true]。
- sftp_constants()：max_upload 104857600、max_edit 1048576、
  chunk_size 65536、upload_chunk_size 1048576、stale_hours 24、
  text_ext_count 56。

## 重建歧义（待老大核原文）
- op 数 19 vs 老大称 18；输入字段名与返回形态
  （[true]/[false,status,msg]/stale 标记串/constants 键名）假设。
- normpath/splitext/filemode 按 Python posix/stat 语义手写近似；
  非字符串路径按空串（safe_path home 非字符串按非法）、
  requested/filename 非字符串 str() 近似。
- sftp_error kind 按子串含 Permission/FileNotFound/SSH/OSError
  判定，顺序 Permission→FileNotFound/2→13→39→17→SSH→OSError。
- entry_info mode 非 int permissions 空串、is_symlink/is_dir 假；
  real 假值不算 outside；sort name 非字符串 str()、lower Unicode 近似。
- 数值非数字按 0、bool 按 1/0、index/data_len 浮点截断；
  received size 浮点时 total 浮点；percent banker round。
- request_validate read 顺序 text→is_dir→size（按规格列序）；
  upload basename 为 ./.. 不拒绝（仅空/NUL）。
