# Batch59 SPEC — web/routes/pages 纯逻辑（VERSION 3.42）

规格来源：老大在互联对话下发的 pages 规格（合成 cookie/文件）；现有 Python
行为为唯一规格，本包为影子池重建，未部署、未接执行、未推 GitHub。

## 接口
stdin/stdout JSON 信封：`{"schema_version":1,"op":...,"input":{...}}` →
`{"ok":true,"result":...}`；失败 `{"ok":false,"error":{"code","message"}}`
且非零退出。错误码：bad_json / bad_schema_version / unknown_op /
bad_input / internal（本实现不产生 internal）。失败时 Python 回退原实现。

## 12 op
templates_dir / read_app_version / asset_version / placeholder_html /
is_logged_in / current_username / render_context / render_decision /
require_login / page_route / page_routes_table / pages_constants。

- templates_dir：dirname(dirname(abspath(module_file)))/templates。
- read_app_version：path=dirname(dirname(templates_dir))/VERSION，
  version=text strip，error 真或 text 非字符串时空串。返回 {path,version}。
- asset_version：walk_entries 按输入顺序、每目录 files 按 name 排序，
  逐个 update relpath utf8 后 update 内容字节（error 真只跳内容仍
  update 路径）；sha256 hex 前 12。手写 SHA256，无新增依赖。
- placeholder_html：规格原文模板，title/name 原样不转义。
- is_logged_in=bool(token and username)；current_username token 真才给。
- render_context：request 标记、title、current_page（basename splitext
  首段）、username、app_version、asset_version、config 五项
  （clarity_id/matomo_url/matomo_site_id/minilytics_site_id/
  textverified_note），context dict update 覆盖。
- render_decision：render_error 真 → placeholder HTML；否则
  {status:200,template,title,context}。
- require_login：未登录 {status:302,redirect:/login}，已登录 null。
- page_route：/ → 302 /overview（不查登录）；/login 不查登录渲染
  login.html/登录，context 为 config 前四项；其余未登录 302 /login；
  已登录按 23 路由表渲染，instances/create context 带 dd_enabled；
  未知路径 404 标记。
- page_routes_table：23 条 {path,template,title,dd_context}。
- pages_constants：redirect_status=302、asset_version_len=12 等。

## 重建歧义（待老大核）
- 输入字段名与返回形态假设：read_app_version 返回 {path,version}、
  render_decision/page_route 统一 {status,template,title,context}、
  require_login 已登录返回 null、未知路径 404 {ok:false,error:"not found"}。
- 路径 posix 近似：abspath 相对路径按根目录拼接（无 cwd 输入）、
  normpath 折叠 . 与 ..、dirname/splitext 按 posix 语义手写
  （前导点文件无扩展名）；非字符串路径按空串。
- asset_version walk_entries 形态 {dir,files:[{name,content,error}]}；
  dir 为空或 "." 时 relpath=name，否则 dir.rstrip('/')+"/"+name；
  content 字符串按 utf8、字节数组按 &0xff（bool 按 1/0、浮点截断）；
  非 dict 条目跳过。
- config 缺项为 null（textverified_note 亦然，未用空串）；request 为
  "<request>" 标记串；dd_enabled bool 化。
- placeholder title/name 非字符串按空串。

## 差分
fixtures.json 由 gen_fixtures.py 从 Python 规格生成（103 例 ≥70 要求），
run_differential.py 逐例全等比较 + 错误信封 3 例；fuzz_differential.py
每 op 100 轮随机合成输入对 Python 规格。cargo test 4 例覆盖 SHA256
已知向量、路径、路由表、占位页。
