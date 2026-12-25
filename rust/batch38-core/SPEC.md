# SPEC — batch38 oci/client 纯逻辑（VERSION 3.42）

影子池批次：未部署、未接执行、未推 GitHub。合成 OCID/IP（fake / 文档网段）。
Python 规格 `batch38_pure_spec.py` 为行为基准，Rust 为镜像。

## 信封

stdin 单个 JSON：`{"schema_version":1,"op":<op>,"input":{...}}`。
成功 stdout `{"ok":true,"result":...}` 退出码 0；失败
`{"ok":false,"error":{"code":...}}` 非零退出，错误码
`bad_json` / `bad_schema_version` / `unknown_op` / `bad_input` /
`internal`（本批不产生 internal）。失败由 Python 薄封装回退原实现。
纯逻辑：无网络/文件/环境/系统时间。

## op（7）

- `validate_cli_args(args, allow_insecure)` → `[true, args]` 或
  `[false, 文案]`。空/非 list →「OCI CLI 参数不能为空」；逐项非字符串或
  空 →「OCI CLI 参数非法：repr」；不以 `-` 开头跳过；按首个 `=` 分
  name/value。`--no-check-certificate`：allow 假 →
  「--no-check-certificate 已禁用（关闭 TLS 证书校验，中间人可顶替 API
  端点）；确需调试时设环境变量 MBOT_ALLOW_INSECURE_OCI_TLS=1」；allow 真
  跳过且不校验等号值。name 不在白名单（值型 84 + 布尔 12，清单见规格
  源码）→「不允许的 OCI CLI 参数：repr(原 arg)」。有等号且值以 `-`
  开头 →「参数 name 的值不得以 - 开头：repr(值)」（布尔带等号负值也拒；
  值型等号空值放行）。值型无等号：缺下一项 →「参数 name 缺少值」；
  下一项非字符串或以 `-` 开头 → 同值错误（repr 下一项）；否则消费下一项。
- `sanitize_error(text)` → 脱敏字符串。text 或空；顺序替换：
  `ocid1\.[a-z0-9._-]+`（不分大小写）→ `ocid1.<redacted>`；词边界四段
  1–3 位数字 → `xxx.xxx.xxx.xxx`；`Bearer\s+[A-Za-z0-9._-]+`
  （不分大小写，保留 Bearer 与空白原文）→ Bearer + 空白 + `<redacted>`。
- `classified_message(name)` → 文案。OutOfCapacityError「无容量（Out of
  host capacity），可稍后重试。」RateLimitError「请求过于频繁（429
  限流），请稍后重试。」QuotaExceededError「配额不足，请检查免费额度。」
  AuthError「认证失败，请检查 OCI 配置与 API 密钥。」NotFoundError
  「资源不存在。」OCIError/未知「OCI 调用失败。」
- `classify_error(text)` → 分类名。按序子串（大小写敏感）：
  Out of host capacity/OutOfCapacity→OutOfCapacityError；
  TooManyRequests/429→RateLimitError；
  LimitExceeded/QuotaExceeded/service limits→QuotaExceededError；
  NotAuthorizedOrNotFound→NotFoundError；
  NotAuthenticated/NotAuthorized→AuthError；NotFound/404→NotFoundError；
  无→OCIError。
- `validate_proxy(proxy)` → `[bool, 错误或空串]`。非字符串或 strip 空
  →「代理地址为空」；strip 后不以 `http://`/`https://`/`socks5://` 开头
  →「代理协议只支持 http/https/socks5」（大写 scheme 先拒）；username 或
  password 真 →「代理地址不得携带账号密码（userinfo）」（空 userinfo
  `@` 按假处理）；hostname 空 →「代理地址缺少 host」；port 解析失败或
  不在 1–65535 →「代理端口必须在 1-65535 之间」；成功 `[true, ""]`。
- `snake_to_kebab(value)` → dict 键下划线全换连字符、递归值，后键覆盖
  前键；list 递归；其余原样。
- `proxy_env_decision(proxy, valid, use_ok)` → proxy 假或 valid/use_ok
  任假 → `{}`；成功四键 `HTTPS_PROXY`/`HTTP_PROXY`/`https_proxy`/
  `http_proxy` 同值，proxy 原样不 strip。

## 重建歧义（待老大核原文）

- validate_cli_args 非 list（如字符串）按空处理报「参数不能为空」；
  值型下一项为空字符串时消费放行（空项检查被消费跳过）；`-`/`--`
  不在白名单拒绝；allow_insecure 按真值判定；repr 按 Python repr 近似
  （引号选择/转义，控制字符 `\xNN`，非 ASCII 原样）。
- sanitize 非字符串 text 真值按 str() 近似、假值按空串；IPv4 正则
  `\d` 与 `\b` 在 Python 为 Unicode 语义，Rust 按 ASCII 数字 +
  `is_alphanumeric` 词边界近似；Bearer 前无词边界（`xBearer tok`
  也脱敏）；OCID 字符类贪婪含点/下划线/连字符（尾随标点一并吞）。
- classified_message 非字符串 name 按未知处理。
- validate_proxy urlparse 近似：authority 取首个 `/`/`?`/`#` 前，
  userinfo 按最后一个 `@` 切、username/password 按首个 `:` 切；
  非括号 host 按首个 `:` 切 hostname/port（`host:80:90` port 非法）；
  括号 IPv6 缺 `]` 或 `]` 后非空非 `:port` 按「缺少 host」；
  尾随冒号空 port 放行（urlparse port=None）；port 前导零放行、
  `+80` 拒绝；urlparse 去除内嵌 tab/newline 等行为未镜像。
- snake_to_kebab tuple JSON 无此类型，不处理；键冲突后键覆盖且保留
  首次插入位置（Python dict 与 serde_json preserve_order 一致）。
- proxy_env_decision valid/use_ok 按真值判定；proxy 非字符串真值原样
  填入四键。
- 输入字段名假设：validate_cli_args{args,allow_insecure}、
  sanitize_error/classify_error{text}、classified_message{name}、
  validate_proxy{proxy}、snake_to_kebab{value}、
  proxy_env_decision{proxy,valid,use_ok}。

## 验证

差分 fixtures 96 例（≥55）+ 错误信封 3 例；cargo test 4/4；
fuzz 100 轮 × 7 op = 700/700。命令见 README。
