# i18n SPEC

源：公开版 `tgbot/i18n.py`（normalize_lang、t、menu_item_label、STRINGS 533 键）。
常量 SUPPORTED_LANGS=[zh,en]、DEFAULT_LANG=zh。只抽查找/回退/占位符替换，
不碰文件加载/发送（load/save/lang_of 不抽）。

- `normalize_lang(Option<&str>) -> Option<&'static str>`：zh/zh-cn/zh-tw/zh-hans/chinese/中文→zh，en/en-us/en-gb/english→en，其余 None。
- `lookup(table, lang, key) -> Option<&str>`：lang 文案→中文回退→None。
- `format_text(&str, &[(&str, Arg)]) -> Option<String>`：Arg=Text/Int/Float，{name}/{name:.Nf}/{{}}；错误返回 None，调用方回退原文。
- `t(lang, key, args)`：缺键→key 本身，格式化失败→原文。`menu_item_label` 同源。

差分：tests/differential.rs fixture 52 例。已知差异见 README。
