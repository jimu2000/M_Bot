# tgroute SPEC

统一标准：纯逻辑 crate，输入标量/外部状态调用方传入，输出值类型，
Result/Option fail-closed，同名命名，差分标准见 rust/README.md。

- `route_callback(&str) -> Option<&'static str>`：bot.py 注册顺序首匹配，
  87 条路由，Pattern::Prefix/Exact/InstanceAction（INSTANCE_ACTIONS 11 项）。
- `parse_callback(Option<&str>) -> Vec<&str>`：同 split(":")。
- `callback_tail_index(&str) -> Option<i64>`：末段 int，失败 None。
- `callback_data_valid(&str) -> bool`：非空且 <=64 字节。
- ORACLE_MENU 54 项、MENU_PAGE_SIZE=22：
  menu_key/menu_number/menu_callback/menu_page_count/menu_page。

差分 145 例，cargo test 2/2。来源：老四 rust-modules 统一标准包
（dd/version/logparse/instance 已在 rust/mbot-pure，本模块为新增）。
