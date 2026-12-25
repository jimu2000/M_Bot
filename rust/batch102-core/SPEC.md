# Batch102 SPEC — handlers_client 中段二

- 规格来源：老大 2026-12-25 互联规格，VERSION 3.52，zh。
- 15 op：free_profile_name / profile_exists / is_default_target /
  remove_profile / has_section_ci / append_block / append_block_locked /
  commit_cf / append_profile / normalize_key_file / valid_pem /
  maybe_copy_key / prepare_profiles / commit_profiles /
  add_compartments。
- 信封 schema_version=1，错误码 bad_json/bad_schema_version/unknown_op/
  bad_input/internal，失败非零退出，stdin 1MiB 上限，失败回退 Python。
- 纯逻辑：stdin/stdout only，无网络/文件/环境/系统时间/unsafe；
  文件系统副作用以 calls 标记表示（atomic_write 0600、makedirs 0700、
  flock target.lock、copy/chmod 0600、cfg_save），文件内容以 lines/
  existing 输入。合成 profile，凭据只传存在性（pass_phrase/cf_token/
  cf_key/cf_email 不回显，写入行以 *** 占位），私钥只传首行类型。
- 文案/规则要点：free 名从 base_2 起且须过 profile regex；
  profile_exists 路径缺失/解析错跳过续查；is_default_target abspath
  相等、出错 False；remove_profile 段头精确匹配、跳过整段、其余原样、
  path None 且 default 时删 cfg profiles 并 save（OSError 吞）；
  has_section_ci 缺失/出错 False、lower 比较；append_block_locked
  与 legacy 同路径拒绝、legacy 优先于 sdk、default 目标不存在时从
  source 拷贝、sep 按 existing 结尾空行补齐、chmod 600；
  commit_cf token 或 key+email 才写、已存在 cloudflare 段不重复写、
  path None 且 target 缺失时查 legacy/sdk；append_profile 未知键/
  CR LF 值 ValueError、已存在不写、required 顺序后接 extra、
  path None 且 default 时 cfg profiles 缺加并 save（OSError 吞）；
  normalize_key_file 非 .pem 拒绝、home 内原样、否则 home/profile.pem；
  valid_pem 出错 False、BEGIN PRIVATE KEY；maybe_copy_key new 是
  link 不拷、new 已存在 True、original 缺/link/非 .pem/new 非 .pem/
  home 外/PEM 无效 False、copy chmod 600、OSError False；
  prepare_profiles 首个 missing 整体错、identity 已存在跳过、
  exists 且 known 改名 free、exists 未知跳过、taken 累加、normalize；
  commit_profiles 逐个 append、key_file 缺省空、maybe_copy original、
  出错抛（停）不回滚；add_compartments var=MBOT_COMPARTMENT_<profile>、
  env 已有跳过、tenancy 空跳过、existing 同 var 行过滤、OSError 吞。

## 重建歧义（待老大核）
- 输入字段名与返回形态（helper 扁平 dict 带 ok、calls 标记、
  cfg_profiles/updates/lines 回写形态）。
- error_stage 枚举 os/value/other；remove_profile 带 path 时 error
  按 write_error False、path None 时 os 只影响 cfg save；
  append_profile error 只在 cfg save 阶段吞。
- 路径常量假设：default target ~/.oci/config、legacy ./oci_config、
  sdk /root/.oci/config、home ~/.oci；abspath 为词法 normpath
  （~ 不展开、cwd 作输入），append_block_locked same-legacy 与
  is_default 均按词法 abspath 比较。
- free_profile_name 恒从 base_2 起（不先试 base 本身）；base 不过
  regex 时 name=None。
- profile_exists candidates 形态 dict{path: sections|{sections,error,
  missing}} 或 [{path,sections,error}]；sections 顶层输入作单 path 快捷。
- append_block 只回 makedirs/flock/locked 标记，不内嵌 locked 结果；
  append_block_locked sep：existing 空或以 \n\n 结尾为 ""、以 \n 结尾
  为 "\n"、否则 "\n\n"；block 补尾换行；source_content 模拟拷贝内容。
- commit_cf 写入行 cf_token/cf_key/cf_email=***（存在性占位）；
  has_target/has_legacy/has_sdk 为 has_section_ci 结果输入。
- append_profile profile 名 regex 不合法亦按 value_error；
  pass_phrase 存在时行 pass_phrase=***。
- normalize_key_file home 内判定先展开 ~/（home 父目录）再词法比较，
  命中回原样（含 ~/ 写法）。
- maybe_copy_key state 扁平字段或 state dict，original_exists 缺省真、
  valid 缺省真；new home 外判定同 normalize 展开规则。
- prepare_profiles profiles 列表或 parsed 单 profile；identities
  "tenancy|user" 字符串或 dict 列表；known bool/名单/dict；exists
  bool/dict；exists 或已在 taken 都走改名/跳过分支。
- commit_profiles append_results 列表（按序）或 dict（按 profile）；
  key_ready bool/dict/缺省真，copied=ready 且 original≠key_file 均非空。
- add_compartments var 后缀 profile 大写、非字母数字换 _；
  env_path 缺省 .env；写失败仍回 updates 且 saved=False。
- strip/lower/regex/format 近似：Unicode 空白/大小写近似。
