# i18n

文案查找/回退/占位符格式化纯逻辑（影子运行，未接执行）。std-only 零第三方依赖。

- `normalize_lang` / `lookup`：zh/en 归一，lang 文案→中文回退→None。
- `format_text` / `t` / `menu_item_label`：{name}、{name:.Nf}、{{}} 转义；缺键→key、失败→原文。
- STRINGS 表 533 键由 tools/gen_i18n_fixtures.py 从公开版 tgbot/i18n.py 生成（src/i18n_table.rs，勿手改）；不抽文件加载/发送。

差分：`cargo test`（fixture 52 例：norm 15 + t 20 + menu 4 + fmt 13）。
已知差异：{name:d}/{name!r} 等 STRINGS 未用规格不支持→原文回退；Float 指数形显示可能与 Python str() 不同。
