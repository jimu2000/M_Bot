# batch46 SPEC — web/config 纯逻辑（VERSION 3.42）

规格来源：老大互联规格两条（2026-12-25），合成 profile/OCID/假 secret，
env 与文件行作输入。影子池：未部署、未接执行、未推 GitHub。
文件只走中枢附件。

## 信封
stdin JSON `{schema_version:1, op, input}` → stdout `{ok:true,result}`；
错误 `{ok:false,error:{code}}`，code ∈ bad_json/bad_schema_version/
unknown_op/bad_input/internal，失败非零退出，Python 侧失败回退原实现。

## op（13）
- env_defaults(env)：admin_user env 或 admin；note/hash/clarity/
  matomo_site/minilytics/panel 原样空默认；csrf env 非 "0" 真、缺省
  "1" 真；captcha/scheduler env=="1"；trusted_proxies env 或
  127.0.0.1,::1 按逗号 strip 非空列表；matomo_url/panel_url
  rstrip 斜杠，matomo_url 非空补尾斜杠。
- read_secret(lines)：逐行 strip，startswith MBOT_WEB_SECRET= 才取，
  首个 value strip 再 strip 双单引号字符集非空返回，否则空。
  无等号行不匹配。
- persist_secret(lines,secret,exists)：exists 假 [false,lines]；
  逐行该前缀 value 非空立即 [false,原 lines] 不改；空值首行替换为
  新行、后续空值行删除；无该行追加。返回 [true,新 lines]。
- resolve_compartment(name,file_profiles,env_value)：env 真且非
  ocid1.tenancy.oc1..xxxxxxxx 返回 env，否则
  file_profiles[name].tenancy 或空。缺 profile/tenancy 空。
- env_compartments(lines)：lines None 返回 None 标记；逐行 strip
  startswith MBOT_COMPARTMENT_ 且含等号，name 前缀后、value
  strip 引号，name/value 真入 dict 后覆盖。
- env_compartments_fallback(env)：env dict 中 key startswith 前缀且
  value 真，name 前缀后映射。
- effective_default_profile(profiles)：空空串；DEFAULT 在 DEFAULT；
  否则 region==ap-singapore-1 名字排序首个；否则名字排序首个。
- build_profiles(file_profiles,env_compartments)：DEFAULT 在 file
  或 env 真实非占位才入，region file 或 ap-singapore-1，
  compartment resolve 或占位。env 其他 sorted，resolve 空跳过，
  region file 或 legacy ACCOUNT2 us-sanjose-1 / ACCOUNT3
  us-chicago-1 否则 ap-singapore-1。file 其余 sorted 未入且
  resolve 真入，region 同。结果空补 DEFAULT 新加坡占位。保插入序，
  每项 {region, compartment_id}。
- profile_config(profiles,profile,default)：name profile 或 default，
  缺 [false,未知 profile：name（已配置：逗号空格连接 keys）]，
  否则 [true,cfg]。
- region_label(region)：ap-singapore-1 新加坡、ap-seoul-1 首尔、
  us-sanjose-1 圣何塞、us-chicago-1 芝加哥，未知原样。
- profile_needs_suffix(profiles,name)：name region 首个同 region
  profile 不是 name 真，无同 region 假。注意顺序。
- profile_display_name(profiles,name,count)：label region_label，
  needs_suffix 加 ·name，count 真且 >1 加（count 个区）。
- web_config_constants()：host 127.0.0.1、port 9527、
  lockout 5/1/30、session_hours 12、remember_days 30、
  cookie mbot_session、default_region ap-singapore-1、placeholder
  上述、legacy 三项（ACCOUNT2/ACCOUNT3 两条 + 默认区）、
  region_labels 四项。

## 重建歧义（待老大核原文）
- env 键名假设：MBOT_ADMIN_USER / MBOT_ADMIN_NOTE /
  MBOT_ADMIN_PASSWORD_HASH / MBOT_CLARITY_ID / MBOT_MATOMO_SITE_ID /
  MBOT_MINILYTICS_ID / MBOT_PANEL_NAME / MBOT_CSRF_ENABLED /
  MBOT_CAPTCHA_ENABLED / MBOT_SCHEDULER_ENABLED /
  MBOT_TRUSTED_PROXIES / MBOT_MATOMO_URL / MBOT_PANEL_URL；
  env_defaults 输出键名 admin_user/admin_note/admin_password_hash/
  clarity_id/matomo_site_id/minilytics_id/panel_name/csrf_enabled/
  captcha_enabled/scheduler_enabled/trusted_proxies/matomo_url/
  panel_url 假设；trusted_proxies 返回列表（原 tuple）。
- 输入字段名假设：env/lines/secret/exists/name/file_profiles/
  env_value/env_compartments/profiles/profile/default/region/count；
  build_profiles 每项键名 region/compartment_id、constants 键名
  lockout_threshold/lockout_base_minutes/lockout_max_minutes/
  cookie_name/placeholder/legacy_regions/region_labels 假设。
- persist_secret 前缀判定按 strip 后行（前导空白行也算），其余行
  原样保留；value 非空判定同 read_secret（strip 引号后）；
  secret 非字符串 str() 近似（None 写 None）。
- env_compartments 的 name 不 strip（等号前空格保留在 name 里）；
  fallback 空 name（key 恰为前缀）保留映射；lines 非 list 按空
  （None 除外返回 None 标记）。
- env_defaults 非字符串 env 值原样返回（admin 等），trusted/url
  非字符串 str() 近似；csrf 值数字 0 与字符串 "0" 不等按真。
- build_profiles 插入序 DEFAULT→env sorted→file sorted，
  差分按 dict 相等不验序；env 值占位但 file tenancy 真时
  resolve 取 file 并入选。
- profile_display_name name 缺失时 label 按 None 文案；
  count 非数字忽略、浮点原样写；needs_suffix region 缺失
  （None）也参与同 region 比较。
