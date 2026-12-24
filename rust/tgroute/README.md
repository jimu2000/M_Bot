# tgroute

TG 菜单路由/回调解析纯逻辑（影子运行，未接执行）。std-only 零第三方依赖。

- `route_callback`：按 tgbot/bot.py CallbackQueryHandler 注册顺序首匹配，87 条路由，只返回 handler 名。
- `parse_callback` / `callback_tail_index` / `callback_data_valid`：回调 data 解析与 64 字节校验。
- ORACLE_MENU 54 项编号↔key（13 缺席不重排）、MENU_PAGE_SIZE=22 分页。

差分：`python3 tools/gen_tgroute_fixtures.py ../.. tests/fixtures/tgroute.tsv && cargo test`
fixture 145 例（88 回调 + 57 菜单），对公开版 Python 抽取生成。
已知差异：Python int() 下划线写法 Rust 拒绝；Python 新增回调须重跑 gen 脚本同步 ROUTES。
