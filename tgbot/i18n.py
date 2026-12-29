#!/usr/bin/env python3
"""Telegram 机器人中英文切换（v2.01）。

语言偏好按 Telegram 用户 ID 持久化（与网页端 localStorage 的
mbot-lang 各自独立存，不强制同步）。默认简体中文。

存储：tgbot/data/user_lang.json，0600 权限，格式 {"<user_id>": "zh"|"en"}。
The language file path can be overridden with the MBOT_TGBOT_DATA_DIR
environment variable / 可用 MBOT_TGBOT_DATA_DIR 环境变量改数据目录。

用法：
  - lang_of(update, context)：当前用户的语言（先读 user_data 缓存，
    再读文件，默认 "zh"）；handler 里拿文案用 tr(update, context, key)。
  - t(lang, key, **kw)：按语言取字典文案并 format；缺键时回退中文，
    中文也没有时返回 key 本身（不崩）。
"""

import json
import os
import tempfile

from tgbot import config as bot_config

SUPPORTED_LANGS = ("zh", "en")
DEFAULT_LANG = "zh"
# 语言文件名 / Language preference file name.
LANG_FILENAME = "user_lang.json"

# Translation dict: key -> {zh, en}. English must be accurate and natural, not machine-translated. 翻译字典：键 -> {zh, en}。英文要准确自然，不要机翻腔。
STRINGS = {
    # ---- 通用 ----
    "common.cancel": {"zh": "已取消。", "en": "Cancelled."},
    "common.cancel_button": {"zh": "❌ 取消", "en": "❌ Cancel"},
    "common.back_oracle": {"zh": "◀ Oracle 菜单", "en": "◀ Oracle Menu"},
    "common.back": {"zh": "◀ 返回", "en": "◀ Back"},
    "common.confirm": {"zh": "✅ 确认执行", "en": "✅ Confirm"},
    "common.refresh": {"zh": "🔄 刷新", "en": "🔄 Refresh"},
    "common.on": {"zh": "开启", "en": "On"},
    "common.off": {"zh": "关闭", "en": "Off"},
    "common.none": {"zh": "无", "en": "None"},
    "common.unknown": {"zh": "未知", "en": "Unknown"},
    "common.detecting": {"zh": "检测中", "en": "Detecting…"},
    "common.not_implemented": {"zh": "该功能暂未实现。",
                               "en": "This feature is not implemented yet."},
    "common.unknown_command": {"zh": "未知命令，输入 /help 查看可用命令。",
                               "en": "Unknown command. Send /help to see "
                                     "available commands."},
    "common.denied": {"zh": "⛔ 未授权：你的 Telegram 账号不在白名单里，"
                            "无法使用本机器人。",
                      "en": "⛔ Unauthorized: your Telegram account is not "
                            "on the allowlist, so you can't use this bot."},
    "common.instance_gone": {"zh": "实例不存在或列表已过期，"
                                   "请重新打开实例列表。",
                             "en": "Instance not found or the list has "
                                   "expired. Please reopen the instance list."},
    "common.param_error": {"zh": "参数错误，请重试。",
                           "en": "Invalid parameter, please try again."},
    # ---- 语言切换 ----
    "lang.toggle_zh": {"zh": "🌐 语言：中文", "en": "🌐 Language: 中文"},
    "lang.toggle_en": {"zh": "🌐 Language: English",
                       "en": "🌐 Language: English"},
    "lang.switched_zh": {"zh": "✅ 已切换到中文。",
                         "en": "✅ Switched to Chinese."},
    "lang.switched_en": {"zh": "✅ 已切换到 English。",
                         "en": "✅ Switched to English."},
    "lang.command_hint": {"zh": "语言切换：点菜单里的“🌐 语言”按钮，"
                                "或发送 /lang 切换中英文。",
                          "en": "Switch language: tap the “🌐 Language” "
                                "button in the menu, or send /lang to toggle "
                                "between Chinese and English."},
    # ---- 欢迎 / 帮助 ----
    "welcome": {"zh": "👋 你好！我是 M-探长，M_Bot Oracle 开源管理面板的机器人。\n"
                      "\n"
                      "我可以帮你管理 Oracle Cloud 免费层实例：查看实例、启停、"
                      "换 IP、查配额、抢机等。\n"
                      "\n"
                      "GitHub 免费开源项目：https://github.com/jimu2000/M_Bot\n"
                      "\n"
                      "常用命令：\n"
                      "/oracle — Oracle 菜单（{count} 项功能）\n"
                      "/instances — 实例列表\n"
                      "/help — 命令清单",
                "en": "👋 Hi! I'm M-Detective, the bot for the M_Bot Oracle "
                      "open-source management panel.\n"
                      "\n"
                      "I can manage your Oracle Cloud free-tier instances: "
                      "list instances, start/stop, change IP, check quota, "
                      "grab instances, and more.\n"
                      "\n"
                      "GitHub Free Open Source Project: "
                      "https://github.com/jimu2000/M_Bot\n"
                      "\n"
                      "Common commands:\n"
                      "/oracle — Oracle menu ({count} features)\n"
                      "/instances — Instance list\n"
                      "/help — Command list"},
    "help": {"zh": "📖 命令清单：\n"
                   "\n"
                   "/start — 欢迎与主菜单\n"
                   "/help — 显示本清单\n"
                   "/oracle — Oracle 菜单（开机、实例、配额、流量等 {count} 项）\n"
                   "/instances — 列出当前账号的实例\n"
                   "/lang — 切换语言（中文 / English）\n"
                   "/bark — Bark 通知设置（地址 / 加密 Key / 测试推送 / 开关）\n"
                   "/rescue — 救机（前置检查 / 安全恢复 / 无盘救机 / 孤儿盘 / Netboot 向导 / 控制台）\n"
                   "/domain — 域名管理（Cloudflare DNS）\n"
                   "\n"
                   "其他云（需先配置对应账号）：\n"
                   "/aws — AWS 云管理\n"
                   "/gcp — GCP 云管理\n"
                   "/do — DigitalOcean 实例管理\n"
                   "/vf — VirtFusion 实例管理\n"
                   "/solusvm — SolusVM 面板管理\n"
                   "\n"
                   "客户端工具：\n"
                   "/oci — 上传甲骨文配置\n"
                   "/command — 在已保存主机上远程执行 Shell 命令\n"
                   "/pubkey — 管理 SSH 公钥（列表/添加/删除）\n"
                   "/oproxy — 查看/设置机器人出站代理\n"
                   "/uploadapi — 添加 OCI API 配置（上传 config 文件或粘贴文本）\n"
                   "\n"
                   "管理：\n"
                   "/clearlock — 清除面板登录失败锁定\n"
                   "/raninfo — 重置面板管理员密码\n"
                   "/me — 查看我的信息\n"
                   "/admin — 管理员菜单（面板状态 / 重启服务 / 版本）\n"
                   "\n"
                   "实例操作都在消息下方的按钮里完成：点实例进详情，"
                   "再点启动 / 停止 / 重启 / 换 IP / 升降配 / 终止。"
                   "危险操作（停止、终止）执行前会二次确认。",
             "en": "📖 Command list:\n"
                   "\n"
                   "/start — Welcome and main menu\n"
                   "/help — Show this list\n"
                   "/oracle — Oracle menu (boot, instances, quota, traffic, "
                   "{count} features in total)\n"
                   "/instances — List instances of the current account\n"
                   "/lang — Switch language (中文 / English)\n"
                   "/bark — Bark notification settings (URL / encryption key / "
                   "test push / on-off)\n"
                   "/rescue — Rescue (preflight / safe restore / diskless "
                   "rebuild / orphans / netboot guide / console)\n"
                   "/domain — Domain management (Cloudflare DNS)\n"
                   "\n"
                   "Other clouds (configure the account first):\n"
                   "/aws — AWS\n"
                   "/gcp — GCP\n"
                   "/do — DigitalOcean instances\n"
                   "/vf — VirtFusion instances\n"
                   "/solusvm — SolusVM panel\n"
                   "\n"
                   "Client tools:\n"
                   "/oci — Upload Oracle config\n"
                   "/command — Run a shell command on a saved host\n"
                   "/pubkey — Manage SSH public keys (list / add / delete)\n"
                   "/oproxy — View / set the bot's outbound proxy\n"
                   "/uploadapi — Add an OCI API config (upload a config file "
                   "or paste text)\n"
                   "\n"
                   "Admin:\n"
                   "/clearlock — Clear the panel login lockout\n"
                   "/raninfo — Reset the panel admin password\n"
                   "/me — My info\n"
                   "/admin — Admin menu (panel status / restart services / "
                   "version)\n"
                   "\n"
                   "Instance actions live in the buttons below the message: "
                   "tap an instance for details, then start / stop / restart / "
                   "change IP / resize / terminate. Dangerous actions (stop, "
                   "terminate) ask for confirmation first."},
    # ---- Oracle 菜单 ----
    "oracle.menu_title": {"zh": "☁️ Oracle 菜单（共 {count} 项，点按钮使用）：",
                          "en": "☁️ Oracle menu ({count} features, tap a "
                                "button to use):"},
    "oracle.switch_account": {"zh": "🔄 切换账号：{account}",
                              "en": "🔄 Switch account: {account}"},
    "oracle.prev_page": {"zh": "◀ 上一页", "en": "◀ Previous"},
    "oracle.next_page": {"zh": "下一页 ▶", "en": "Next ▶"},
    "menu.main_oracle": {"zh": "☁️ Oracle 菜单", "en": "☁️ Oracle Menu"},
    "menu.main_instances": {"zh": "🖥️ 实例列表", "en": "🖥️ Instances"},
    "menu.main_quota": {"zh": "📊 查询配额", "en": "📊 Quota"},
    "menu.main_traffic": {"zh": "📈 本月流量", "en": "📈 This Month's Traffic"},
    "menu.main_tasks": {"zh": "📋 任务管理", "en": "📋 Task Manager"},
    "menu.main_github": {"zh": "GitHub 免费开源项目",
                         "en": "GitHub Free Open Source Project"},
    # ---- /oracle 菜单项（编号与 keyboards.ORACLE_MENU_ITEMS 一致） ----
    "menu.boot": {"zh": "1. 开机(刷机)", "en": "1. Boot (Grab)"},
    "menu.ip": {"zh": "2. ip管理", "en": "2. IP Management"},
    "menu.resume": {"zh": "3. 被暂停开机", "en": "3. Resume Paused Boot"},
    "menu.ipv6": {"zh": "4. ipv6管理", "en": "4. IPv6 Management"},
    "menu.resize": {"zh": "5. 升/降级实例", "en": "5. Resize Instance"},
    "menu.instances": {"zh": "6. 实例管理", "en": "6. Instance Management"},
    "menu.volumes": {"zh": "7. 磁盘管理", "en": "7. Volume Management"},
    "menu.users": {"zh": "8. 云账户管理", "en": "8. Cloud Account Management"},
    "menu.monitor": {"zh": "9. 实例状态监控通知",
                     "en": "9. Instance Status Monitoring"},
    "menu.autostart": {"zh": "10. 实例状态监控自启",
                       "en": "10. Auto-Start on Monitor"},
    "menu.openport": {"zh": "11. 开放云面板端口", "en": "11. Open Panel Port"},
    "menu.workflows": {"zh": "12. 工作流错误", "en": "12. Workflow Errors"},
    "menu.clients": {"zh": "14. 客户端管理", "en": "14. Client Management"},
    "menu.health": {"zh": "15. 一键测活", "en": "15. One-Click Health Check"},
    "menu.autoip": {"zh": "16. GFW自动换IP", "en": "16. GFW Auto IP Change"},
    "menu.presets": {"zh": "17. 快捷开机", "en": "17. Quick Boot Presets"},
    "menu.subscription": {"zh": "18. 订阅信息", "en": "18. Subscription Info"},
    "menu.traffic": {"zh": "19. 本月流量", "en": "19. This Month's Traffic"},
    "menu.quota": {"zh": "20. 查询配额", "en": "20. Check Quota"},
    "menu.tasks": {"zh": "21. 任务管理", "en": "21. Task Manager"},
    "menu.load": {"zh": "22. 查看客户端负载", "en": "22. Client Load"},
    "menu.memballoon": {"zh": "23. 占用25%内存", "en": "23. Use 25% Memory"},
    "menu.memclear": {"zh": "24. 清除缓存和占用",
                      "en": "24. Clear Cache & Balloon"},
    "menu.cost": {"zh": "25. 近3月花费查询", "en": "25. Last 3 Months Cost"},
    "menu.mfa": {"zh": "26. 清除所有2FA设备", "en": "26. Clear All 2FA Devices"},
    "menu.disable": {"zh": "27. 一键禁用被封账户",
                     "en": "27. Disable Banned Account"},
    "menu.delapi": {"zh": "28. 删除当前API", "en": "28. Delete Current API Key"},
    "menu.daily": {"zh": "29. 每日报告", "en": "29. Daily Report"},
    "menu.emails": {"zh": "30. 批量查询邮箱", "en": "30. Batch Email Lookup"},
    "menu.restart": {"zh": "31. 重启", "en": "31. Restart"},
    "menu.upgrade": {"zh": "32. 升级客户端", "en": "32. Upgrade Client"},
    "menu.regions": {"zh": "33. 自动拓展子区域",
                     "en": "33. Auto-Expand Sub-Regions"},
    "menu.logs": {"zh": "34. 查询最新日志", "en": "34. Latest Logs"},
    "menu.batch": {"zh": "35. 批量操作", "en": "35. Batch Operations"},
    "menu.a1health": {"zh": "36. A1 配置体检",
                      "en": "36. A1 Config Health Check"},
    "menu.traffic_guard": {"zh": "37. 流量看门狗", "en": "37. Traffic Watchdog"},
    "menu.keepalive": {"zh": "38. 停机保活", "en": "38. Stop-Protection"},
    "menu.sslwatch": {"zh": "39. SSL 监控", "en": "39. SSL Monitor"},
    "menu.objectstorage": {"zh": "40. 对象存储", "en": "40. Object Storage"},
    "menu.email": {"zh": "41. Email 发件人", "en": "41. Email Sender"},
    "menu.plans": {"zh": "42. 抢机计划", "en": "42. Grab Plans"},
    "menu.bark": {"zh": "43. Bark 通知设置", "en": "43. Bark Notifications"},
    "menu.rescue": {"zh": "44. 救机", "en": "44. Rescue"},
    "menu.oracleping": {"zh": "45. Oracle 全球区域测速",
                        "en": "45. Oracle Global Region Speed Test"},
    "menu.cfip": {"zh": "46. Cloudflare 优选 IP",
                  "en": "46. Cloudflare Preferred IP"},
    "menu.monthly_cost": {"zh": "47. 本月消费",
                          "en": "47. This Month's Cost"},
    "menu.firewall": {"zh": "48. 防火墙一键放行",
                      "en": "48. Firewall One-Click Allow"},
    "menu.a1audit": {"zh": "49. A1 跨账号体检",
                     "en": "49. A1 Cross-Account Audit"},
    "menu.emaildomains": {"zh": "50. 邮件域名",
                          "en": "50. Email Domains"},
    "menu.tftp": {"zh": "51. TFTP 救砖节点",
                  "en": "51. TFTP Rescue Node"},
    "menu.cost_guard": {"zh": "52. 成本熔断",
                        "en": "52. Cost Guard"},
    "menu.inbox": {"zh": "53. Worker邮件",
                   "en": "53. Inbox"},
    "menu.security_guard": {"zh": "54. 安全防护",
                            "en": "54. Security Guard"},
    "menu.domains": {"zh": "55. 域名",
                     "en": "55. Domains"},
    # ---- 实例列表 / 详情 ----
    "instances.list_title": {"zh": "[{profile}] 实例列表（{count} 台）：",
                             "en": "[{profile}] Instances ({count}):"},
    "instances.list_empty": {"zh": "[{profile}] 该账号下没有实例。",
                             "en": "[{profile}] No instances in this account."},
    "instances.list_none_visible": {"zh": "[{profile}] 没有可显示的实例"
                                          "（已终止的实例已隐藏）。",
                                    "en": "[{profile}] No instances to show "
                                          "(terminated ones are hidden)."},
    "instances.list_hint": {"zh": "点下面按钮查看详情或操作。",
                            "en": "Tap a button below for details or actions."},
    "instances.group_running": {"zh": "🟢 运行中", "en": "🟢 Running"},
    "instances.group_stopped": {"zh": "🟡 已停止", "en": "🟡 Stopped"},
    "instances.group_terminated": {"zh": "⚫ 已终止", "en": "⚫ Terminated"},
    "instances.state_running": {"zh": "运行中", "en": "Running"},
    "instances.state_stopped": {"zh": "已停止", "en": "Stopped"},
    "instances.state_terminated": {"zh": "已终止", "en": "Terminated"},
    "instances.group_other": {"zh": "❓ 其他", "en": "❓ Other"},
    "instances.detail_state": {"zh": "状态", "en": "State"},
    "instances.detail_shape": {"zh": "规格", "en": "Shape"},
    "instances.detail_cpu": {"zh": "CPU 型号", "en": "CPU model"},
    "instances.detail_os_version": {"zh": "系统版本", "en": "OS version"},
    "instances.detail_ad": {"zh": "可用域", "en": "Availability domain"},
    "instances.detail_created": {"zh": "创建时间", "en": "Created"},
    "instances.detail_public_ip": {"zh": "公网 IP", "en": "Public IP"},
    "instances.detail_domain": {"zh": "域名", "en": "Domain"},
    "instances.detail_domain_unbound": {"zh": "未绑定（点下方🌐绑定域名）",
                                        "en": "Not bound (tap 🌐 Bind Domain below)"},
    "instances.detail_domain_unknown": {"zh": "未知（查不到绑定关系）",
                                        "en": "Unknown (bindings could not be checked)"},
    "instances.detail_domain_partial": {"zh": "（部分 Zone 查询失败，可能不完整）",
                                        "en": " (some zones failed, may be incomplete)"},
    "instances.detail_root_password": {"zh": "SSH连接密码",
                                       "en": "SSH password"},
    "instances.detail_root_password_missing": {"zh": "未保存",
                                               "en": "Not saved"},
    "instances.detail_root_password_saved": {"zh": "已保存",
                                            "en": "Saved"},
    "instances.detail_free_forever": {"zh": "永久免费",
                                      "en": "Free forever"},
    "instances.no_public_ip": {"zh": "无公网 IP", "en": "No public IP"},
    "instances.action_stop": {"zh": "⏹️ 停止", "en": "⏹️ Stop"},
    "instances.action_restart": {"zh": "🔄 重启", "en": "🔄 Restart"},
    "instances.action_start": {"zh": "▶️ 启动", "en": "▶️ Start"},
    "instances.action_change_ip": {"zh": "🔁 换 IP", "en": "🔁 Change IP"},
    "instances.action_resize": {"zh": "📐 升/降配", "en": "📐 Resize"},
    "instances.action_rename": {"zh": "✏️ 改名", "en": "✏️ Rename"},
    "instances.action_dd": {"zh": "⚡ 一键DD", "en": "⚡ One-click DD"},
    "instances.action_boot_backup": {"zh": "💾 引导卷备份",
                                     "en": "💾 Boot Volume Backup"},
    "instances.action_boot_restore": {"zh": "💾 引导卷恢复",
                                      "en": "💾 Boot Volume Restore"},
    "instances.action_boot_backup_del": {"zh": "🗑️ 删除历史备份",
                                         "en": "🗑️ Delete Old Backups"},
    "instances.action_console": {"zh": "🖥️ 串行控制台",
                                 "en": "🖥️ Serial Console"},
    "instances.action_bind_domain": {"zh": "🌐 绑定域名",
                                     "en": "🌐 Bind Domain"},
    "instances.action_terminate": {"zh": "🗑️ 终止实例",
                                   "en": "🗑️ Terminate Instance"},
    "instances.action_list": {"zh": "◀ 实例列表", "en": "◀ Instance List"},
    # ---- 绑定域名（实例详情） ----
    "bind_domain.no_ip": {"zh": "实例「{name}」没有公网 IP，无法绑定域名。",
                          "en": "Instance “{name}” has no public IP, so no "
                                "domain can be bound to it."},
    "bind_domain.no_credentials": {"zh": "Cloudflare 凭据未配置，请先配置凭据"
                                          "（/domain 里可添加）。",
                                   "en": "Cloudflare credentials are not "
                                         "configured. Please set them up first "
                                         "(you can add them in /domain)."},
    "bind_domain.no_zones": {"zh": "Cloudflare 里没有 Zone，无法绑定域名。",
                             "en": "No zones found in Cloudflare, so no "
                                   "domain can be bound."},
    "bind_domain.pick_zone": {"zh": "给实例「{name}」（{ip}）绑定域名："
                                    "先选主域名。",
                              "en": "Bind a domain to instance “{name}” "
                                    "({ip}): pick the main domain first."},
    "bind_domain.input_subdomain": {"zh": "已选主域名 {zone}。\n"
                                          "请输入二级域名（主机名），如 www、app；"
                                          "只输 @ 表示绑定根域名。\n"
                                          "（直接发文字即可，不用加任何命令）",
                                    "en": "Main domain selected: {zone}.\n"
                                          "Send the subdomain (hostname), e.g. "
                                          "www or app; send just @ to bind the "
                                          "root domain.\n"
                                          "(Just send the text, no command "
                                          "needed.)"},
    "bind_domain.invalid_subdomain": {"zh": "❌ 二级域名格式不对：只允许字母、"
                                            "数字、-、_、.，或单独一个 @。"
                                            "请重新输入。",
                                      "en": "❌ Invalid subdomain: only "
                                            "letters, digits, -, _ and . are "
                                            "allowed, or a single @. Please "
                                            "send it again."},
    "bind_domain.exists_same": {"zh": "✅ {fqdn} 已指向 {ip}，不用再建。",
                                "en": "✅ {fqdn} already points to {ip}; "
                                      "nothing to create."},
    "bind_domain.exists_conflict": {"zh": "⚠️ {fqdn} 已有一条 A 记录指向 "
                                          "{old_ip}。\n要改成指向 {ip} 吗？",
                                    "en": "⚠️ {fqdn} already has an A record "
                                          "pointing to {old_ip}.\nChange it to "
                                          "point to {ip}?"},
    "bind_domain.overwrite": {"zh": "✅ 确认覆盖", "en": "✅ Confirm Overwrite"},
    "bind_domain.done_created": {"zh": "✅ 已绑定：{fqdn} → {ip}\n"
                                       "DNS 传播需要一点时间（通常几分钟），"
                                       "请稍后再访问验证。",
                                 "en": "✅ Bound: {fqdn} → {ip}\n"
                                       "DNS propagation takes a while "
                                       "(usually a few minutes); please "
                                       "check again later."},
    "bind_domain.done_updated": {"zh": "✅ 已更新：{fqdn} → {ip}"
                                       "（原指向 {old_ip}）\n"
                                       "DNS 传播需要一点时间（通常几分钟），"
                                       "请稍后再访问验证。",
                                 "en": "✅ Updated: {fqdn} → {ip} "
                                       "(previously {old_ip})\n"
                                       "DNS propagation takes a while "
                                       "(usually a few minutes); please "
                                       "check again later."},
    "bind_domain.cancelled": {"zh": "已取消绑定域名。",
                              "en": "Domain binding cancelled."},
    "bind_domain.expired": {"zh": "绑定流程已过期，请重新点“绑定域名”。",
                            "en": "This binding session has expired. Please "
                                  "tap “Bind Domain” again."},
    "bind_domain.cf_auth": {"zh": "❌ Cloudflare 未配置或认证失败："
                                  "请检查 Token 配置。",
                            "en": "❌ Cloudflare is not configured or "
                                  "authentication failed. Please check the "
                                  "token."},
    "bind_domain.cf_not_found": {"zh": "❌ Zone 或 DNS 记录不存在，"
                                       "请刷新列表后再试。",
                                 "en": "❌ Zone or DNS record not found. "
                                       "Please refresh the list and try again."},
    "bind_domain.cf_rate_limit": {"zh": "❌ Cloudflare 限流（429）："
                                        "请求太频繁，请稍后再试。",
                                  "en": "❌ Cloudflare rate limit (429): too "
                                        "many requests, please try again later."},
    "bind_domain.cf_failed": {"zh": "❌ Cloudflare 调用失败，请稍后再试。",
                              "en": "❌ Cloudflare request failed. Please try "
                                    "again later."},
    "instances.confirm_start": {"zh": "确认启动实例「{name}」？",
                                "en": "Start instance “{name}”?"},
    "instances.confirm_stop": {"zh": "确认停止实例「{name}」？",
                               "en": "Stop instance “{name}”?"},
    "instances.confirm_restart": {"zh": "确认重启实例「{name}」？",
                                  "en": "Restart instance “{name}”?"},
    "instances.confirm_terminate": {"zh": "⚠️ 确认终止实例「{name}」？\n"
                                          "\n"
                                          "<b>终止后将永久删除引导卷，"
                                          "数据无法恢复！</b>",
                                    "en": "⚠️ Terminate instance “{name}”?\n"
                                          "\n"
                                          "<b>The boot volume will be "
                                          "permanently deleted and data cannot "
                                          "be recovered!</b>"},
    "instances.done_start": {"zh": "✅ 已启动实例「{name}」。",
                             "en": "✅ Instance “{name}” started."},
    "instances.done_stop": {"zh": "✅ 已停止实例「{name}」。",
                            "en": "✅ Instance “{name}” stopped."},
    "instances.done_restart": {"zh": "✅ 已重启实例「{name}」。",
                               "en": "✅ Instance “{name}” restarted."},
    "instances.done_terminate": {"zh": "✅ 已终止实例「{name}」，引导卷已永久删除。",
                                 "en": "✅ Instance “{name}” terminated; the "
                                       "boot volume has been permanently "
                                       "deleted."},
    "instances.verb_start": {"zh": "启动", "en": "Start"},
    "instances.verb_stop": {"zh": "停止", "en": "Stop"},
    "instances.verb_restart": {"zh": "重启", "en": "Restart"},
    "instances.verb_terminate": {"zh": "终止", "en": "Terminate"},
    # ---- 错误提示 ----
    "error.capacity": {"zh": "❌ 无容量（Out of host capacity）：机房暂时没货，"
                             "请稍后再试。",
                       "en": "❌ Out of host capacity: no capacity right now, "
                             "please try again later."},
    "error.rate_limit": {"zh": "❌ API 限流（429）：请求太频繁，机器人已自动退避，"
                               "请稍后再试。",
                         "en": "❌ API rate limited (429): too many requests, "
                               "the bot has backed off automatically. Please "
                               "try again later."},
    "error.quota": {"zh": "❌ 配额不足：免费额度已用完，继续重试也没用，"
                          "请先释放资源或换账号。",
                    "en": "❌ Quota exceeded: the free tier is exhausted. "
                          "Retrying won't help — free up resources or switch "
                          "accounts first."},
    "error.auth": {"zh": "❌ 认证失败：请检查 ~/oci_config 与 API 密钥是否正确。",
                   "en": "❌ Authentication failed: please check ~/oci_config "
                         "and your API key."},
    "error.not_found": {"zh": "❌ 资源不存在：可能已被删除，请刷新列表后再试。",
                        "en": "❌ Resource not found: it may have been "
                              "deleted. Please refresh the list and retry."},
    "error.oci_failed": {"zh": "❌ OCI 调用失败：{detail}",
                         "en": "❌ OCI call failed: {detail}"},
    "error.generic": {"zh": "❌ 出错了：{detail}",
                      "en": "❌ Something went wrong: {detail}"},
    "error.message_gone": {"zh": "⚠️ 你点的那条消息已经不在了（可能已被清理），"
                                 "请重新发送命令打开菜单再点。",
                           "en": "⚠️ That message is gone (it may have been "
                                 "cleaned up). Please send the command again "
                                 "to reopen the menu."},
    # ---- 开机表单（菜单 1） ----
    "boot.form_title": {"zh": "🚀 开机配置（按钮矩阵）：",
                        "en": "🚀 Boot configuration (button matrix):"},
    "boot.label_cpu": {"zh": "CPU", "en": "CPU"},
    "boot.label_os": {"zh": "系统", "en": "OS"},
    "boot.label_spec": {"zh": "规格", "en": "Shape"},
    "boot.label_ocpus": {"zh": "核心", "en": "Cores"},
    "boot.label_memory": {"zh": "内存", "en": "Memory"},
    "boot.label_disk": {"zh": "硬盘", "en": "Disk"},
    "boot.label_count": {"zh": "数量", "en": "Count"},
    "boot.label_delay": {"zh": "延迟", "en": "Delay"},
    "boot.label_ssh_key": {"zh": "公钥", "en": "SSH key"},
    "boot.label_root": {"zh": "root登录", "en": "Root login"},
    "boot.label_pubip": {"zh": "公网IP", "en": "Public IP"},
    "boot.pubip_ephemeral": {"zh": "临时 IP", "en": "Ephemeral IP"},
    "boot.pubip_reserved": {"zh": "已有保留 IP", "en": "Existing reserved IP"},
    "boot.pubip_new": {"zh": "新建保留 IP", "en": "New reserved IP"},
    "boot.pubip_mode_ephemeral": {"zh": "临时 IP（自动分配）",
                                  "en": "Ephemeral IP (auto-assigned)"},
    "boot.pubip_mode_reserved": {"zh": "保留 IP {ip}",
                                 "en": "Reserved IP {ip}"},
    "boot.pubip_mode_new": {"zh": "新建保留 IP",
                            "en": "Create a new reserved IP"},
    "boot.resip_pick": {"zh": "选一个保留 IP（{region}）：",
                        "en": "Pick a reserved IP ({region}):"},
    "boot.resip_none": {"zh": "该账号/区域没有未绑定的保留 IP，"
                        "请选“新建保留 IP”或“临时 IP”。",
                        "en": "No unbound reserved IP in this "
                        "account / region; pick “New reserved IP” "
                        "or “Ephemeral IP” instead."},
    "boot.resip_gone": {"zh": "这个保留 IP 已不在列表里（刚被占用或删除），"
                        "请重新打开选择器再选一个。",
                        "en": "That reserved IP is no longer in the "
                        "list (just taken or deleted); reopen the "
                        "picker and choose another."},
    "boot.label_ipv6": {"zh": "IPv6", "en": "IPv6"},
    "boot.label_script": {"zh": "开机脚本", "en": "Startup script"},
    "boot.label_ssh_port": {"zh": "SSH 端口", "en": "SSH port"},
    "boot.ssh_port_hint": {"zh": "默认 {port}，不填就是 {port}；改了端口后防火墙、fail2ban、看门狗、安全守护会自动跟着变，不用手动改。",
                           "en": "Default {port}; leave blank for {port}. After changing the port, the firewall, fail2ban, watchdog and security guard follow automatically — no manual change needed."},
    "boot.ssh_port_default": {"zh": "默认 {port}", "en": "Default {port}"},
    "boot.label_dd": {"zh": "DD重装", "en": "DD reinstall"},
    "boot.dd_on": {"zh": "开 Debian13", "en": "On Debian13"},
    "boot.dd_off": {"zh": "不开", "en": "Off"},
    "boot.label_sec": {"zh": "安全加固", "en": "Hardening"},
    "boot.sec_on": {"zh": "安装加固脚本", "en": "Install hardening"},
    "boot.sec_off": {"zh": "不安装", "en": "Skip"},
    "boot.sec_summary_on": {"zh": "安全加固：安装 VPS 安全加固脚本",
                            "en": "Hardening: install VPS hardening script"},
    "boot.sec_summary_off": {"zh": "安全加固：不安装（只跑初始化脚本）",
                             "en": "Hardening: skip (only init script runs)"},
    "boot.label_dpl": {"zh": "DD 后关密码登录", "en": "Password login after DD"},
    "boot.dpl_on": {"zh": "关密码（只留密钥）", "en": "Off (keys only)"},
    "boot.dpl_off": {"zh": "保留密码登录", "en": "Keep password login"},
    "boot.dpl_summary_on": {"zh": "DD 后密码登录：关闭（只留 SSH 密钥；未补回公钥时为防锁死自动保留）",
                            "en": "Password login after DD: off (SSH keys only; kept automatically if no key was re-added, to avoid lockout)"},
    "boot.dpl_summary_off": {"zh": "DD 后密码登录：保留开启",
                             "en": "Password login after DD: kept on"},
    "boot.dd_summary": {"zh": "DD重装：开（Debian13，SSH {port}，装完跑初始化脚本）",
                        "en": "DD reinstall: on (Debian13, SSH {port}, "
                              "then run init script)"},
    "boot.dd_requires_root": {"zh": "开 DD 重装时必须开 root 登录（DD 后的 "
                               "SSH 靠 root 密码进）",
                              "en": "DD reinstall requires root login on "
                                    "(SSH after DD uses the root password)"},
    "boot.not_selected": {"zh": "未选", "en": "Not selected"},
    "boot.default_disk": {"zh": "默认（47GB）", "en": "Default (47GB)"},
    "boot.delay_not_selected": {"zh": "未选（默认 25±5 秒）",
                                "en": "Not selected (default 25±5s)"},
    "boot.delay_fixed": {"zh": "固定 {seconds} 秒",
                         "en": "Fixed {seconds}s"},
    "boot.delay_range": {"zh": "区间 {low}–{high} 秒随机",
                         "en": "Random {low}–{high}s"},
    "boot.delay_default": {"zh": "默认 25±5 秒", "en": "Default 25±5s"},
    "boot.spec_e2_fixed": {"zh": "固定 1 核 / 1GB（E2.1.Micro）",
                           "en": "Fixed 1 OCPU / 1GB (E2.1.Micro)"},
    "boot.spec_a1": {"zh": "{ocpus} 核 / {memory}GB",
                     "en": "{ocpus} OCPU / {memory}GB"},
    "boot.script_none": {"zh": "无", "en": "None"},
    "boot.script_uploaded": {"zh": "已上传（{chars} 字符）",
                             "en": "Uploaded ({chars} chars)"},
    "boot.use_bot_key": {"zh": "使用机器人公钥", "en": "Use bot SSH key"},
    "boot.no_key": {"zh": "不用公钥", "en": "No SSH key"},
    "boot.key_paste": {"zh": "粘贴公钥", "en": "Paste public key"},
    "boot.key_generate": {"zh": "自动生成", "en": "Auto-generate"},
    "boot.key_use": {"zh": "机器人公钥", "en": "Bot SSH key"},
    "boot.key_none": {"zh": "不使用", "en": "No key"},
    "boot.ssh_key_hint": {"zh": "公钥三种方式：粘贴已有公钥、自动生成一对密钥"
                                "（私钥只发一次，请保存好）、使用机器人公钥；"
                                "全部留空即不用公钥，只用 root 密码登录。",
                          "en": "Three ways to set an SSH key: paste your own "
                                "public key, auto-generate a key pair (the "
                                "private key is sent only once — save it), or "
                                "use the bot's key. Leave all blank to skip "
                                "the key and log in with the root password only."},
    "boot.ssh_key_invalid": {"zh": "公钥格式无效：应为单行“类型 base64 体 [注释]”"
                                   "（如 ssh-ed25519 AAAA…），不要粘贴私钥，"
                                   "也不要带换行。",
                             "en": "Invalid public key: it must be a single "
                                   "line “type base64-body [comment]” (e.g. "
                                   "ssh-ed25519 AAAA…); do not paste a private "
                                   "key and do not include line breaks."},
    "boot.keygen_private_warning": {"zh": "⚠️ 私钥只发这一次，请立即保存好；"
                                          "机器人不保存私钥，丢了就找不回来，"
                                          "只能重建实例后换新密钥。",
                                    "en": "⚠️ This private key is sent only "
                                          "once — save it now. The bot does not "
                                          "store private keys; if you lose it, "
                                          "it cannot be recovered and the "
                                          "instance can only get a new key "
                                          "after a rebuild."},
    "boot.key_set": {"zh": "已设置（{keytype}，…{tail}）",
                     "en": "Set ({keytype}, …{tail})"},
    "boot.root_on": {"zh": "开启（密码随机）", "en": "On (random password)"},
    "boot.root_off": {"zh": "不开启", "en": "Off"},
    "boot.has": {"zh": "有", "en": "Yes"},
    "boot.has_not": {"zh": "无", "en": "No"},
    "boot.hint_toggle": {"zh": "点选项打 ✅ 选中，再点取消；延迟选一个=固定间隔，"
                               "选两个=区间随机。",
                         "en": "Tap an option to select it (✅), tap again to "
                               "deselect. One delay = fixed interval, two "
                               "delays = random interval."},
    "boot.hint_key_root": {"zh": "公钥和 root 登录至少选一项（不用公钥时必须开 "
                                "root 登录）。",
                           "en": "Pick at least one of SSH key or root login "
                                 "(root login is required when no SSH key is "
                                 "used)."},
    "boot.hint_centos": {"zh": "CentOS 已映射为 Oracle Linux（OCI 已无 CentOS "
                              "平台镜像）。",
                         "en": "CentOS is mapped to Oracle Linux (OCI no "
                               "longer offers CentOS platform images)."},
    "boot.custom": {"zh": "自定义", "en": "Custom"},
    "boot.default": {"zh": "默认", "en": "Default"},
    "boot.oneclick": {"zh": "🚀 一键开机（默认 AMD）",
                      "en": "🚀 One-click boot (default AMD)"},
    "boot.cpu_only": {"zh": "只抢 {models}", "en": "Only {models}"},
    "boot.cpu_any": {"zh": "什么 CPU 都可以", "en": "Any CPU is fine"},
    "boot.start_grab": {"zh": "🚀 开始抢机", "en": "🚀 Start Grabbing"},
    "boot.config_expired": {"zh": "配置已过期，请重新打开菜单 1（开机）。",
                            "en": "Configuration expired. Please reopen "
                                  "menu 1 (Boot)."},
    "boot.need_form": {"zh": "请先在菜单 1 里配好开机表单。",
                       "en": "Please set up the boot form in menu 1 first."},
    "boot.grab_started": {"zh": "🚀 抢机已启动：{label}。用菜单 21"
                                "（查看运行中的任务）查看进度。",
                          "en": "🚀 Grabbing started: {label}. Check progress "
                                "in menu 21 (Running Tasks)."},
    "boot.root_password_once": {"zh": "🔑 root 登录密码（只显示这一次，"
                                      "请立即记下）：",
                                "en": "🔑 Root password (shown only once — "
                                      "save it now):"},
    "boot.root_password_after": {"zh": "实例创建完成后用 root + 该密码登录。",
                                 "en": "Log in as root with this password "
                                       "after the instance is created."},
    "boot.root_password_rotate": {"zh": "⚠️ 该密码只显示这一次；记下后请立即删除本条消息，登录后请立即修改 root 密码。",
                                 "en": "⚠️ This password is shown only once; "
                                       "delete this message right after "
                                       "saving it, and change the root "
                                       "password right after first login."},
    "boot.confirm": {"zh": "✅ 确定开机", "en": "✅ Confirm Boot"},
    "boot.save_preset": {"zh": "💾 保存为快捷开机",
                         "en": "💾 Save as Quick Boot"},
    "boot.upload": {"zh": "上传", "en": "Upload"},
    "boot.summary_title": {"zh": "🚀 开机配置确认：",
                           "en": "🚀 Confirm boot configuration:"},
    "boot.summary_name": {"zh": "实例名", "en": "Instance name"},
    "boot.summary_names": {"zh": "实例名：{name}-1 ～ {name}-{count}"
                                  "（共 {count} 台）",
                           "en": "Instance names: {name}-1 to {name}-{count} "
                                 "({count} total)"},
    "boot.summary_os_custom": {"zh": "自定义镜像 …{tail}",
                               "en": "Custom image …{tail}"},
    "boot.summary_os_image": {"zh": "镜像 …{tail}", "en": "Image …{tail}"},
    "boot.summary_root_password": {"zh": "root密码：",
                                   "en": "Root password:"},
    "boot.summary_root_password_generated": {
        "zh": "已生成（点“确定开机”后只显示一次，请立即记下；"
              "登录后请立即修改密码）",
        "en": "Generated (shown only once after you confirm boot — "
              "save it now; change it right after first login)"},
    "boot.summary_root_password_note": {"zh": "注意📢：root密码机器人已保存，"
                                             "之后 SSH（开机后、DD 后）会用它登录；"
                                             "请你也自己保存一份",
                                        "en": "Note 📢: the bot has saved the "
                                              "root password and will use it for "
                                              "later SSH logins (after boot and "
                                              "after DD); please keep a copy "
                                              "yourself too"},
    "boot.summary_target_cpu_only": {"zh": "目标 CPU：只留 {models}，"
                                           "不符就释放继续抢",
                                     "en": "Target CPU: only keep {models}; "
                                           "release and keep grabbing otherwise"},
    "boot.summary_target_cpu_any": {"zh": "目标 CPU：什么 CPU 都可以，抢到就留",
                                    "en": "Target CPU: any CPU is fine, keep "
                                          "whatever is grabbed"},
    "boot.summary_quota_check": {"zh": "配额预检：{result}{reason}",
                                 "en": "Quota pre-check: {result}{reason}"},
    "boot.summary_quota_short": {"zh": "配额不足，抢机也会停下，"
                                       "请先释放资源或换账号。",
                                 "en": "Quota is insufficient — grabbing will "
                                       "stop too. Free up resources or switch "
                                       "accounts first."},
    "boot.form_incomplete": {"zh": "❌ 配置还没填完：\n{errors}\n\n请继续点选表单。",
                             "en": "❌ Configuration is incomplete:\n{errors}\n\n"
                                   "Please keep selecting options in the form."},
    "boot.start_grabbing": {"zh": "🚀 开始抢机：{label}\n后台任务已启动，抢到后会通知你。",
                            "en": "🚀 Grabbing started: {label}\nThe background "
                                  "task is running; you'll be notified when an "
                                  "instance is grabbed."},
    "boot.grab_success": {"zh": "✅ 抢机成功：{label}\n实例 {name} 已开出，"
                                "公网 IP：{ip}",
                          "en": "✅ Grab succeeded: {label}\nInstance {name} is "
                                "up, public IP: {ip}"},
    "boot.grab_failed": {"zh": "❌ 抢机失败：{label}\n{reason}",
                         "en": "❌ Grab failed: {label}\n{reason}"},
    # ---- 开机成功通知（v2.40.0：通知里含 root 密码明文与 SSH 端口，
    # 用户 2026-12-07 明确要求；另加 DD 状态行） ----
    "notify.boot_title": {"zh": "🎉 恭喜，开机成功！",
                          "en": "🎉 Congratulations, boot successful!"},
    "notify.boot_account": {"zh": "账号：{label}", "en": "Account: {label}"},
    "notify.boot_cpu_type": {"zh": "cpu类型：{cpu}", "en": "CPU type: {cpu}"},
    "notify.boot_cpu_count": {"zh": "cpu数量：{count} 核",
                              "en": "CPU count: {count} cores"},
    "notify.boot_memory": {"zh": "内存大小：{size} GB",
                           "en": "Memory: {size} GB"},
    "notify.boot_disk": {"zh": "硬盘选择：{disk}", "en": "Disk: {disk}"},
    "notify.boot_disk_default": {"zh": "默认", "en": "Default"},
    "notify.boot_root_password": {"zh": "root密码：{password}",
                                  "en": "Root password: {password}"},
    "notify.boot_ssh_port": {"zh": "SSH端口：{port}", "en": "SSH port: {port}"},
    "notify.boot_ssh_key": {"zh": "公钥：{status}", "en": "SSH key: {status}"},
    "notify.boot_ssh_key_set": {"zh": "已设置", "en": "Set"},
    "notify.boot_ssh_key_unset": {"zh": "未设置", "en": "Not set"},
    "notify.boot_count": {"zh": "开机数量：第 1/1 个", "en": "Instances: 1/1"},
    "notify.boot_instance": {"zh": "实例：{name}", "en": "Instance: {name}"},
    "notify.boot_elapsed": {"zh": "花费时间：{seconds} 秒",
                            "en": "Time elapsed: {seconds}s"},
    "notify.boot_attempts": {"zh": "抢机次数：{count} 次",
                             "en": "Grab attempts: {count}"},
    "notify.boot_region": {"zh": "开机地区：{region}", "en": "Region: {region}"},
    "notify.boot_account_home": {
        "zh": "账号：{label}（home 区 {home}）",
        "en": "Account: {label} (home region {home})"},
    "notify.boot_region_cross": {
        "zh": "开机地区：{region}（跨区，账号 home 区 {home}，"
              "跨区硬盘收费，计算按租户免费总量判定）",
        "en": "Region: {region} (cross-region; account home region "
              "{home}; boot volume billed, compute judged against "
              "the tenant free-quota total)"},
    "notify.ssh_port_unrecorded": {
        "zh": "未记录 SSH 端口，请在实例详情设置 SSH 端口后重试",
        "en": "No SSH port recorded; set the SSH port in the "
              "instance details and retry"},
    "notify.boot_ip": {"zh": "ip：{ip}", "en": "IP: {ip}"},
    "notify.boot_ip_pending": {"zh": "获取中，稍后在实例列表查看",
                               "en": "Assigning, check the instance list later"},
    "notify.boot_item": {"zh": "第 {i}/{total} 个：{name}",
                         "en": "No. {i}/{total}: {name}"},
    "notify.boot_cpu_unverified": {"zh": "⚠️ CPU 未验明，请人工核对",
                                   "en": "⚠️ CPU not verified, please check "
                                         "manually"},
    "notify.boot_dd_running": {"zh": "正在 DD，完成后会再通知",
                               "en": "DD in progress, you'll be notified "
                                     "when it's done"},
    "notify.boot_ready": {"zh": "可以正常登录了", "en": "You can log in now"},
    "notify.boot_password_note": {
        "zh": "注意📢：root密码已在上面给出并已保存到凭据库；登录后请立即修改密码",
        "en": "Note 📢: the root password is shown above and saved to the "
              "credential store; please change it immediately after "
              "logging in"},
    # ---- DD 完成通知（v2.40.0：与开机成功通知同一口径，含 root 密码
    # 明文与 SSH 端口，用户 2026-12-07 明确要求；密码/端口/“可以登录”
    # 三行复用开机通知的 notify.boot_* 文案） ----
    "notify.dd_done_title": {"zh": "🔄 DD 完成！", "en": "🔄 DD completed!"},
    "notify.dd_done_instance": {"zh": "实例：{name}", "en": "Instance: {name}"},
    "notify.dd_done_ip": {"zh": "IP：{ip}", "en": "IP: {ip}"},
    "notify.dd_done_init_running": {
        "zh": "初始化脚本开始执行，完成后会再通知",
        "en": "The init script is now running; you'll be notified when "
              "it finishes"},
    # ---- 配额 / 流量 / 花费 / 任务 ----
    "quota.title": {"zh": "[{profile}] 免费额度（{status}）：",
                    "en": "[{profile}] Free tier ({status}):"},
    "quota.ok": {"zh": "✅ 未超限", "en": "✅ Within limits"},
    "quota.over": {"zh": "⚠️ 已超限", "en": "⚠️ Over limits"},
    "quota.a1": {"zh": "A1.Flex：{used}/{limit} 核，{mem_used}/{mem_limit}GB",
                 "en": "A1.Flex: {used}/{limit} OCPUs, "
                       "{mem_used}/{mem_limit}GB"},
    "quota.e2": {"zh": "E2.1.Micro：{count}/{limit} 台",
                 "en": "E2.1.Micro: {count}/{limit} instances"},
    "quota.boot_volume": {"zh": "启动盘：{used}/{limit}GB",
                          "en": "Boot volumes: {used}/{limit}GB"},
    "quota.choose_account": {"zh": "免费额度：点下面账号查看：",
                             "en": "Free tier: tap an account below to view:"},
    "traffic.title": {"zh": "📈 本月流量", "en": "📈 This Month's Traffic"},
    "cost.title": {"zh": "💰 近 3 个月花费", "en": "💰 Last 3 Months Cost"},
    "tasks.title": {"zh": "📋 运行中的任务", "en": "📋 Running Tasks"},
    "tasks.none": {"zh": "当前没有运行中的任务。",
                   "en": "No tasks running right now."},
    "tasks.filter_running": {"zh": "▶️ 正在运行", "en": "▶️ Running"},
    "tasks.filter_failed": {"zh": "❌ 失败", "en": "❌ Failed"},
    "tasks.filter_success": {"zh": "✅ 成功", "en": "✅ Succeeded"},
    "tasks.filter_all": {"zh": "📋 全部任务", "en": "📋 All Tasks"},
    "tasks.title_failed": {"zh": "📋 失败的任务", "en": "📋 Failed Tasks"},
    "tasks.title_success": {"zh": "📋 成功的任务", "en": "📋 Successful Tasks"},
    "tasks.title_all": {"zh": "📋 全部任务", "en": "📋 All Tasks"},
    "tasks.none_failed": {"zh": "当前没有失败的任务。",
                         "en": "No failed tasks right now."},
    "tasks.none_success": {"zh": "当前没有成功的任务。",
                           "en": "No successful tasks right now."},
    "tasks.none_all": {"zh": "暂无任务。", "en": "No tasks yet."},
    "tasks.old_label": {"zh": "任务 {task_id}", "en": "Task {task_id}"},
    "tasks.cancelled": {"zh": "✅ 已取消：{label}。",
                        "en": "✅ Cancelled: {label}."},
    "tasks.cancel_failed": {"zh": "⚠️ {label} 不存在或已结束，无法取消。",
                            "en": "⚠️ {label} does not exist or has already "
                                  "finished; cannot cancel."},
    "tasks.cancel": {"zh": "❌ 取消 {label}", "en": "❌ Cancel {label}"},
    "health.title": {"zh": "❤️ 一键测活", "en": "❤️ One-Click Health Check"},
    "subscription.title": {"zh": "📋 订阅信息", "en": "📋 Subscription Info"},
    "subscription.title_single": {"zh": "📄 订阅信息",
                                  "en": "📄 Subscription Info"},
    "ip.title": {"zh": "🌐 IP 管理", "en": "🌐 IP Management"},
    "ipv6.title": {"zh": "🌐 IPv6 管理", "en": "🌐 IPv6 Management"},
    "resize.title": {"zh": "📐 升/降级实例", "en": "📐 Resize Instance"},
    "volumes.title": {"zh": "💾 磁盘管理", "en": "💾 Volume Management"},
    "users.title": {"zh": "👥 云账户管理", "en": "👥 Cloud Account Management"},
    "monitor.title": {"zh": "🔔 实例状态监控通知",
                      "en": "🔔 Instance Status Monitoring"},
    "profiles.title": {"zh": "🔄 切换账号", "en": "🔄 Switch Account"},
    "profiles.switched": {"zh": "✅ 已切换到账号：{account}",
                          "en": "✅ Switched to account: {account}"},
    "profiles.region_switched": {"zh": "✅ 已切换到账号：{account} · {region}",
                                 "en": "✅ Switched to account: {account} · {region}"},
    "profiles.choose_region": {"zh": "请选择工作区域：",
                               "en": "Please pick a working region:"},
    "profiles.current": {"zh": "当前账号：{label}\n点下面切换账号"
                               "（多区账号点开可切换工作区域）：",
                         "en": "Current account: {label}\nTap below to switch "
                               "accounts (multi-region accounts can also "
                               "switch working region):"},
    "profiles.choose_region2": {"zh": "账号：{label}\n点下面切换工作区域：",
                                "en": "Account: {label}\nTap below to switch "
                                      "the working region:"},
    "profiles.switch_failed": {"zh": "❌ 切换失败：{detail}",
                               "en": "❌ Switch failed: {detail}"},
    "profiles.invalid_region": {"zh": "❌ 无效的区域切换。",
                                "en": "❌ Invalid region switch."},
    "profiles.region_not_subscribed": {"zh": "❌ 账号未订阅该区域：{region}",
                                       "en": "❌ This account is not subscribed "
                                             "to region: {region}"},
    "quota.invalid_op": {"zh": "无效的额度操作。",
                         "en": "Invalid quota operation."},
    "quota.no_account": {"zh": "账号不存在，请重新打开免费额度。",
                         "en": "Account not found. Please reopen the quota "
                               "page."},
    "quota.choose_region": {"zh": "{label} 的订阅区域：点下面区域查看额度：",
                            "en": "{label} regions: tap a region to view its "
                                  "quota:"},
    "quota.back_regions": {"zh": "◀ 返回区域菜单",
                           "en": "◀ Back to Regions"},
    "quota.back_accounts": {"zh": "◀ 返回账号列表",
                            "en": "◀ Back to Accounts"},
    "traffic.empty": {"zh": "当前账号/区域没有运行中的实例。",
                      "en": "No running instances in the current "
                            "account/region."},
    "traffic.title_line": {"zh": "📈 本月流量（vnstat）：",
                           "en": "📈 This month's traffic (vnstat):"},
    "traffic.in_out": {"zh": "当月入站: {rx:.2f} GiB / 当月出站: {tx:.2f} GiB",
                       "en": "Inbound this month: {rx:.2f} GiB / Outbound: "
                             "{tx:.2f} GiB"},
    "traffic.no_data": {"zh": "流量：查不到（{reason}）",
                        "en": "Traffic: unavailable ({reason})"},
    "traffic.unknown_reason": {"zh": "未知原因", "en": "unknown reason"},
    "traffic.vnstat_fresh": {"zh": "（vnstat 刚自动安装，数据从现在开始统计）",
                             "en": "(vnstat was just installed; stats start "
                                   "from now)"},
    "traffic.total": {"zh": "合计：入站 {rx:.2f} GiB / 出站 {tx:.2f} GiB"
                            "（{count} 台）",
                      "en": "Total: inbound {rx:.2f} GiB / outbound "
                            "{tx:.2f} GiB ({count} instances)"},
    "traffic.guard_toggle": {"zh": "🛡️ {name}：{action}看门狗",
                             "en": "🛡️ {name}: Turn {action} watchdog"},
    "traffic.guard_off": {"zh": "关闭", "en": "off"},
    "traffic.guard_on": {"zh": "开启", "en": "on"},
    "cost.no_usage": {"zh": "近 {months} 个月没有用量记录。",
                      "en": "No usage records in the last {months} months."},
    "cost.total": {"zh": "💰 近 {months} 个月总花费：{total:.2f} {currency}",
                   "en": "💰 Total cost in the last {months} months: "
                         "{total:.2f} {currency}"},
    "cost.totals_title": {"zh": "💰 近 {months} 个月总花费（{count} 个账号）：",
                          "en": "💰 Total cost in the last {months} months "
                                "({count} accounts):"},
    "cost.failed": {"zh": "查询失败", "en": "Lookup failed"},
    "cost.grand_total": {"zh": "合计：{total:.2f} {currency}",
                         "en": "Grand total: {total:.2f} {currency}"},
    "cost.no_accounts": {"zh": "没有配置任何账号。",
                         "en": "No accounts configured."},
    "monthly_cost.title": {"zh": "💰 本月消费（{month}，{count} 个账号）：",
                          "en": "💰 This month's cost ({month}, "
                                "{count} accounts):"},
    "monthly_cost.line": {"zh": "• {label}：{cost:.2f} {currency}"
                                "（预算 {budget:.2f} {currency}）{status}",
                         "en": "• {label}: {cost:.2f} {currency} "
                               "(budget {budget:.2f} {currency}){status}"},
    "monthly_cost.over": {"zh": " ⚠️ 已超预算", "en": " ⚠️ Over budget"},
    "monthly_cost.within": {"zh": " ✅ 未超预算",
                           "en": " ✅ Within budget"},
    "monthly_cost.regions": {"zh": "订阅区域：{regions}",
                            "en": "Subscribed regions: {regions}"},
    "monthly_cost.grand_total": {"zh": "合计：{total:.2f} {currency}",
                                "en": "Grand total: {total:.2f} {currency}"},
    "monthly_cost.invoices_title": {"zh": "发票（近 6 个月）：",
                                    "en": "Invoices (last 6 months):"},
    "monthly_cost.invoices_none": {"zh": "发票：暂无发票记录",
                                   "en": "Invoices: none"},
    "monthly_cost.invoices_unavailable": {
        "zh": "发票：发票接口不可用",
        "en": "Invoices: invoice API unavailable"},
    "monthly_cost.invoice_line": {
        "zh": "  {date} {number} {amount:.2f} {currency} {status}",
        "en": "  {date} {number} {amount:.2f} {currency} {status}"},
    "monthly_cost.invoice_unpaid": {"zh": "⚠️ 未缴",
                                    "en": "⚠️ Unpaid"},
    "cost_guard.title": {"zh": "🛑 成本熔断（金额止损）：",
                         "en": "🛑 Cost guard (spending circuit breaker):"},
    "cost_guard.status": {"zh": "状态：{state}（默认关，开启须确认）",
                          "en": "Status: {state} (default off; enabling requires confirmation)"},
    "cost_guard.interval": {"zh": "检查频率：每 {hours} 小时（成本数据滞后几小时，只能定时查）",
                            "en": "Check interval: every {hours}h (cost data lags by hours; periodic checks only)"},
    "cost_guard.action": {"zh": "触发动作：{action}",
                          "en": "On trigger: {action}"},
    "cost_guard.scope": {"zh": "处理范围：{scope}",
                         "en": "Remediation scope: {scope}"},
    "cost_guard.stop_order": {
        "zh": "止损顺序：{order}（跨区优先、组内最新优先）",
        "en": "Remediation order: {order} (cross-region first, newest first in group)"},
    "cost_guard.protected_last": {
        "zh": "保护机最后降配：{state}（默认开；非保护手段用尽仍超额时降主力机，只降不删不停）",
        "en": "Protected last-resort downscale: {state} (default on; after non-protected options are exhausted, downscale main hosts; never stop/delete them)"},
    "cost_guard.depth": {"zh": "止损深度：释放未绑保留 IP {release} / 删除多余孤儿启动盘 {delete}（默认都关，删除须单独确认）",
                         "en": "Depth: release unbound reserved IPs {release} / delete excess orphan boot volumes {delete} (both default off; deletion needs separate confirmation)"},
    "cost_guard.threshold": {"zh": "• {label} 月度阈值：{threshold:.2f} SGD",
                             "en": "• {label} monthly threshold: {threshold:.2f} SGD"},
    "cost_guard.protected": {"zh": "保护名单：{count} 条 + 服务端主力机 IP {env} 个（永不降配/停机/删除，名单在网页本月消费页维护）",
                             "en": "Protected list: {count} entries + {env} server main-host IPs (never downscaled/stopped/deleted; edit the list on the web monthly-cost page)"},
    "cost_guard.last_checked": {"zh": "上次检查：{time}",
                                "en": "Last checked: {time}"},
    "cost_guard.note": {"zh": "默认先降配，仍超额则删除合格机器（跨区付费优先删除、组内最新优先；跨区 A1 计算在租户免费总量内免费、只收硬盘费，超总量计算+硬盘收费）；可改只停不删。判定不明只报警，保护机器永不删除/停机，非保护手段用尽后默认最后降配（可关）。触发记录在网页本月消费页可查。",
                        "en": "Default: downscale first; if still over quota, delete eligible instances (cross-region paid first, newest first in group; cross-region A1 compute is free within the tenant free-quota total and only the boot volume is billed; over the total both are billed). Switch to stop-only if unwanted. Unclear cases only alert; protected instances are never stopped/deleted; after non-protected options are exhausted they are downscaled last by default (can be turned off). Records are on the web monthly-cost page."},
    "cost_guard.confirm_enable": {"zh": "确认开启成本熔断？消费超阈值时将按当前动作/顺序/范围/深度自动执行。默认顺序先降配，仍超额会删除合格机器（跨区付费优先、组内最新优先）。\n{warning}",
                                  "en": "Enable the cost guard? When spending exceeds a threshold it acts automatically per the current action/order/scope/depth. The default order downscales first and deletes eligible instances if still over quota (cross-region paid first, newest first in group).\n{warning}"},
    "cost_guard.confirm_delete_instances": {
        "zh": "⚠️ 当前止损顺序会删机：先降配，仍超免费额度/仍会扣费时终止合格机器：跨区付费机器优先删除（组内最新优先），之后 home 区最新优先，删到回免费额度内为止。终止不可逆，实例及引导卷永久删除。保护名单永不删除。确认继续？",
        "en": "⚠️ The current remediation order deletes instances: downscale first; if still over the free quota / still billable, terminate eligible instances: cross-region paid first (newest first in group), then home-region newest first, until back within quota. Termination is irreversible and permanently deletes the instance and boot volume. Protected instances are never deleted. Continue?"},
    "cost_guard.confirm_protected_downscale": {
        "zh": "⚠️ 开启保护机最后降配？非保护机器降配+删除都用尽、金额仍超阈值时，会降配保护机器（如主力机 4 核/24GB 降下去会影响性能并重启），向最低 1 核/6GB 降。保护机器永不删除/停机。",
        "en": "⚠️ Enable protected last-resort downscale? After non-protected downscale/delete options are exhausted and spending is still over threshold, protected main hosts will be downscaled toward 1 OCPU/6 GB (for example 4 OCPU/24 GB down, hurting performance and restarting). Protected instances are never stopped/deleted."},
    "cost_guard.confirm_scope": {"zh": "处理范围改为含免费实例（含 A1）？\n{warning}",
                                 "en": "Widen the remediation scope to include free instances (incl. A1)?\n{warning}"},
    "cost_guard.confirm_release": {"zh": "开启“释放未绑定的保留 IP”？触发时未绑定的保留 IP 会被删除，找不回来（已绑定的不动）。",
                                   "en": "Enable releasing unbound reserved IPs? On trigger they are deleted permanently (bound IPs untouched)."},
    "cost_guard.confirm_delete": {"zh": "开启“删除多余孤儿启动盘”？触发时总量超 200GB 的孤儿启动盘会被删除，不可逆（只删未挂载的盘）。",
                                  "en": "Enable deleting excess orphan boot volumes? On trigger, orphans beyond the 200 GB total are deleted irreversibly (unattached only)."},
    "cost_guard.check_done": {"zh": "成本熔断检查完成：触发 {count} 个账号。{detail}",
                              "en": "Cost guard check done: {count} account(s) triggered. {detail}"},
    "cost_guard.check_skipped": {"zh": "成本熔断未开启，未检查。请先开启。",
                                 "en": "Cost guard is off; nothing checked. Enable it first."},
    "cost_guard.updated": {"zh": "成本熔断设置已更新。",
                           "en": "Cost guard settings updated."},
    "inbox.title": {"zh": "📬 Worker邮件：",
                    "en": "📬 Inbox:"},
    "inbox.private_only": {
        "zh": "📬 Worker邮件只能在私聊里使用：邮件与验证码不会发到群里，请私聊机器人打开菜单 53。",
        "en": "📬 The inbox is private-chat only: mail and verification codes are never shown in groups. Open menu 53 in a private chat with the bot."},
    "inbox.not_configured": {
        "zh": "📬 Worker邮件尚未配置。\n\n请先到网页管理面板的「Worker邮件」页填写 Worker 地址、域名与密码，保存后再回来使用。",
        "en": "📬 The inbox is not configured yet.\n\nOpen the Inbox page in the web panel first, fill in the Worker URL, domains and password, save, then come back."},
    "inbox.domains": {"zh": "域名：{domains}",
                      "en": "Domains: {domains}"},
    "inbox.notify_status": {"zh": "新邮件通知：{state}（每 60 秒检查一次，验证码优先推送）",
                            "en": "New-mail notifications: {state} (checked every 60 seconds; verification codes are pushed first)"},
    "inbox.note": {"zh": "随机生成一个地址用来收验证码；点「最近邮件」看最新来信，验证码会放在代码块里，点一下即可复制。",
                   "en": "Generate a random address to receive verification codes. Tap \"Recent mail\" for the latest messages; codes are shown in a code block — tap to copy."},
    "inbox.btn_new": {"zh": "🎲 随机生成地址",
                      "en": "🎲 Generate address"},
    "inbox.btn_mails": {"zh": "📥 最近邮件",
                        "en": "📥 Recent mail"},
    "inbox.btn_addrs": {"zh": "📋 地址列表",
                        "en": "📋 Addresses"},
    "inbox.btn_notify_on": {"zh": "✅ 关闭新邮件通知",
                            "en": "✅ Turn off notifications"},
    "inbox.btn_notify_off": {"zh": "🚀 开启新邮件通知",
                             "en": "🚀 Turn on notifications"},
    "inbox.btn_back": {"zh": "◀ Worker邮件",
                       "en": "◀ Inbox"},
    "inbox.pick_domain": {"zh": "📬 选一个域名生成地址：",
                          "en": "📬 Pick a domain for the new address:"},
    "inbox.created": {"zh": "✅ 已生成新地址（点代码块复制）：",
                      "en": "✅ New address created (tap the code block to copy):"},
    "inbox.create_failed": {"zh": "❌ 生成地址失败：{error}",
                            "en": "❌ Failed to create address: {error}"},
    "inbox.mails_title": {"zh": "📥 最近邮件（{count} 封）：",
                          "en": "📥 Recent mail ({count}):"},
    "inbox.mails_empty": {"zh": "📥 还没有邮件。生成一个地址，往它发一封试试。",
                          "en": "📥 No mail yet. Generate an address and send a test message to it."},
    "inbox.mail_code": {"zh": "验证码（点代码块复制）：",
                        "en": "Verification code (tap the code block to copy):"},
    "inbox.mail_from": {"zh": "发件人：{source}",
                        "en": "From: {source}"},
    "inbox.mail_subject": {"zh": "主题：{subject}",
                           "en": "Subject: {subject}"},
    "inbox.mail_to": {"zh": "收件地址：{address}",
                      "en": "To: {address}"},
    "inbox.mail_time": {"zh": "时间：{time}",
                        "en": "Time: {time}"},
    "inbox.mails_failed": {"zh": "❌ 读取邮件失败：{error}",
                           "en": "❌ Failed to load mail: {error}"},
    "inbox.addrs_title": {"zh": "📋 地址列表（{count} 个，点删除按钮删地址）：",
                          "en": "📋 Addresses ({count}; tap a delete button to remove one):"},
    "inbox.addrs_empty": {"zh": "📋 还没有地址，点「随机生成地址」建一个。",
                          "en": "📋 No addresses yet. Tap \"Generate address\" to create one."},
    "inbox.btn_delete_addr": {"zh": "🗑️ 删除 {address}",
                              "en": "🗑️ Delete {address}"},
    "inbox.addrs_failed": {"zh": "❌ 读取地址列表失败：{error}",
                           "en": "❌ Failed to load addresses: {error}"},
    "inbox.confirm_delete_addr": {
        "zh": "确认删除地址 {address}？删掉后这个地址收到的邮件将无法再查看。",
        "en": "Delete address {address}? Mail received by this address will no longer be viewable."},
    "inbox.btn_confirm_delete": {"zh": "🗑️ 确认删除",
                                 "en": "🗑️ Confirm delete"},
    "inbox.addr_deleted": {"zh": "✅ 已删除地址 {address}。",
                           "en": "✅ Address {address} deleted."},
    "inbox.addr_delete_failed": {"zh": "❌ 删除地址失败：{error}",
                                 "en": "❌ Failed to delete address: {error}"},
    "inbox.addr_gone": {"zh": "地址列表已过期，请重新打开地址列表。",
                        "en": "The address list has expired. Please reopen it."},
    "inbox.notify_updated": {"zh": "新邮件通知已{state}。",
                             "en": "New-mail notifications turned {state}."},
    "inbox.error": {"zh": "❌ Worker邮件出错：{error}",
                    "en": "❌ Inbox error: {error}"},
    "inbox.notify_code_title": {"zh": "验证码 {code} · {address}",
                                "en": "Code {code} · {address}"},
    "inbox.notify_mail_title": {"zh": "📬 新邮件 · {address}",
                                "en": "📬 New mail · {address}"},
    "inbox.qr_address_caption": {"zh": "📷 邮箱地址二维码（扫码复制）：{address}",
                                 "en": "📷 Email address QR code (scan to copy): {address}"},
    "inbox.qr_code_caption": {"zh": "📷 验证码二维码（扫码复制）：{code}",
                              "en": "📷 Verification code QR code (scan to copy): {code}"},
    "security_guard.pick": {"zh": "🛡️ 安全防护：先选实例（给已运行实例单独安装 / 重装加固：fail2ban、UFW、流量看门狗、安全守护、自动升级；SSH 端口保持当前连接端口不变）。",
                            "en": "🛡️ Security Guard: pick an instance first (install/reinstall hardening on a running instance: fail2ban, UFW, traffic watchdog, security guard, auto-updates; the SSH port stays unchanged)."},
    "security_guard.no_running": {"zh": "当前账号下没有运行中的实例，无法安装安全防护。",
                                  "en": "No running instances in this account; cannot install the security guard."},
    "security_guard.expired": {"zh": "实例已过期，请重新打开安全防护（菜单 54）。",
                               "en": "The instance list has expired. Please reopen Security Guard (menu 54)."},
    "security_guard.confirm": {"zh": "🛡️ 确认给「{name}」安装 / 重装安全防护？\n\nIP：{ip}\n将 apt 装包（fail2ban / UFW / rkhunter 等）并启用 UFW（放行当前 SSH 端口 + 80/443），可能耗时数分钟。SSH 端口保持当前连接端口不变，不会改端口。",
                               "en": "🛡️ Install/reinstall the security guard on \"{name}\"?\n\nIP: {ip}\nThis installs packages via apt (fail2ban / UFW / rkhunter, etc.) and enables UFW (current SSH port + 80/443 allowed); it may take several minutes. The SSH port stays unchanged."},
    "security_guard.protected_warn": {"zh": "\n\n⚠️ 该实例是受保护实例（面板本机 / 哨兵）：装防护不会清盘、不会改 SSH 端口，但会装包并改防火墙 / fail2ban 配置，请确认后再执行。",
                                      "en": "\n\n⚠️ This is a protected instance (panel host / sentinel): installing does not wipe the disk or change the SSH port, but it installs packages and changes firewall / fail2ban config. Please confirm carefully."},
    "security_guard.btn_confirm": {"zh": "🛡️ 确认安装",
                                   "en": "🛡️ Install now"},
    "security_guard.btn_back_list": {"zh": "« 重新选实例",
                                     "en": "« Pick another instance"},
    "security_guard.installing": {"zh": "🛡️ 正在给「{name}」安装安全防护（apt 装包可能数分钟），完成后回报结果，请勿重复点击…",
                                  "en": "🛡️ Installing the security guard on \"{name}\" (apt may take several minutes). The result will be reported here; please do not tap again…"},
    "security_guard.done": {"zh": "✅ 安全防护安装完成：「{name}」（{host}:{port}，SSH 端口保持不变）\n核查：done 标记 {done} · cron {cron} · guard 文件 {files} · 基线 {baselines}",
                            "en": "✅ Security guard installed: \"{name}\" ({host}:{port}, SSH port unchanged)\nChecks: done marker {done} · cron {cron} · guard files {files} · baselines {baselines}"},
    "security_guard.failed": {"zh": "❌ 安全防护安装失败：「{name}」\n{error}",
                              "en": "❌ Security guard install failed: \"{name}\"\n{error}"},
    "security_guard.log_tail": {"zh": "\n\n日志尾部：\n{log}",
                                "en": "\n\nLog tail:\n{log}"},
    "security_guard.unknown": {"zh": "未知操作，请重新打开安全防护（菜单 54）。",
                               "en": "Unknown action. Please reopen Security Guard (menu 54)."},
    "domains.title": {"zh": "🌐 域名绑定一览（A 记录指向实例公网 IP 即绑定）：",
                      "en": "🌐 Domain bindings (an A record pointing "
                            "at an instance's public IP is a binding):"},
    "domains.cf_not_configured": {
        "zh": "⚠️ Cloudflare 凭据未配置，查不到绑定关系（不是未绑定），请先配置凭据（/domain 里可添加）。",
        "en": "⚠️ Cloudflare credentials are not configured, so "
              "bindings cannot be checked (this does not mean "
              "unbound). Set them up first (in /domain)."},
    "domains.cf_error": {
        "zh": "⚠️ Cloudflare 查询失败，绑定关系未知（不是未绑定），请稍后重试。",
        "en": "⚠️ Cloudflare lookup failed; bindings are unknown "
              "(this does not mean unbound). Please retry later."},
    "domains.no_instances": {"zh": "当前账号下没有实例。",
                             "en": "No instances in this account."},
    "domains.unbound": {"zh": "未绑定", "en": "not bound"},
    "domains.unknown": {"zh": "未知（查不到）", "en": "unknown"},
    "domains.no_ip": {"zh": "无公网 IP，无法绑定",
                      "en": "no public IP, cannot bind"},
    "domains.hint": {"zh": "点下面实例可绑定新域名或解绑已有域名；修改域名 = 先绑新域名，再解绑旧域名。",
                     "en": "Tap an instance below to bind a new domain "
                           "or unbind an existing one. To change a "
                           "domain, bind the new one first, then "
                           "unbind the old one."},
    "domains.load_failed": {"zh": "❌ 查询实例失败，请稍后再试。",
                            "en": "❌ Failed to list instances. "
                                  "Please retry later."},
    "domains.expired": {"zh": "列表已过期，请重新打开域名（菜单 55）。",
                        "en": "The list has expired. Please reopen "
                              "Domains (menu 55)."},
    "domains.detail_title": {"zh": "🌐 实例「{name}」（{ip}）的绑定域名：",
                             "en": "🌐 Domains bound to instance "
                                   "\"{name}\" ({ip}):"},
    "domains.detail_hint": {"zh": "修改域名 = 先绑新域名，再解绑旧域名。",
                            "en": "To change a domain, bind the new "
                                  "one first, then unbind the old one."},
    "domains.unbind_btn": {"zh": "🗑️ 解绑 {fqdn}",
                           "en": "🗑️ Unbind {fqdn}"},
    "domains.unbind_confirm": {
        "zh": "🗑️ 确认解绑 {fqdn}？将删除它指向本实例的 A 记录，删除后该域名不再解析到本实例。",
        "en": "🗑️ Unbind {fqdn}? Its A record pointing at this "
              "instance will be deleted and the domain will no "
              "longer resolve to this instance."},
    "domains.unbind_confirm_btn": {"zh": "🗑️ 确认解绑",
                                   "en": "🗑️ Confirm unbind"},
    "domains.unbind_done": {"zh": "✅ 已解绑：{fqdn} 的 A 记录已删除。",
                            "en": "✅ Unbound: the A record for "
                                  "{fqdn} has been deleted."},
    "domains.back_list": {"zh": "« 域名一览", "en": "« All domains"},
    "subscription.title_count": {"zh": "📄 订阅信息（{count} 个账号）：",
                                 "en": "📄 Subscriptions ({count} accounts):"},
    "subscription.failed": {"zh": "查询失败。", "en": "Lookup failed."},
    "subscription.name": {"zh": "名称", "en": "Name"},
    "subscription.home_region": {"zh": "Home 区域", "en": "Home region"},
    "subscription.description": {"zh": "描述", "en": "Description"},
    "subscription.unparseable": {"zh": "订阅信息：无法解析返回结果。",
                                 "en": "Subscription info: could not parse "
                                       "the response."},
    "subscription.no_accounts": {"zh": "没有配置任何账号。",
                                 "en": "No accounts configured."},
    "health.title_line": {"zh": "❤️ 一键测活：",
                          "en": "❤️ One-click health check:"},
    "health.line": {"zh": "• {label}：{total} 台实例，{running} 台运行中 ✅",
                    "en": "• {label}: {total} instances, {running} running ✅"},
    "changeip.pick_first": {"zh": "请先在实例列表里选一台实例，"
                                  "再点“换 IP”。",
                            "en": "Please pick an instance from the list "
                                  "first, then tap “Change IP”."},
    "changeip.confirm_detail": {"zh": "🔁 确认给实例 {name} 换公网 IP？\n\n"
                                      "当前 IP：{ip}\n"
                                      "⚠️ 换 IP 后旧 IP 立即释放，无法找回；"
                                      "请同步更新 DNS 记录、反代与客户端配置。",
                                "en": "🔁 Change the public IP of instance "
                                      "{name}?\n\n"
                                      "Current IP: {ip}\n"
                                      "⚠️ The old IP is released immediately "
                                      "and cannot be recovered; please update "
                                      "DNS records, reverse proxies, and "
                                      "client configs."},
    "changeip.confirm_button": {"zh": "🔁 确认换 IP",
                                "en": "🔁 Confirm IP Change"},
    "changeip.prefix_prompt": {"zh": "💡 也可以撞段换 IP：直接回复目标段前缀"
                                      "（如 129.150.48. 或 129.150.48.0/24），"
                                      "随后会再问最多换几次；直接点“🔁 确认换 IP”"
                                      "只换一次，不撞段。回复 - 或“跳过”回到只换一次。",
                               "en": "💡 You can also hunt a subnet: just reply "
                                     "with the target prefix (e.g. 129.150.48. "
                                     "or 129.150.48.0/24); you'll then be asked "
                                     "how many tries at most. Tapping "
                                     "“🔁 Confirm IP Change” changes it once "
                                     "without hunting. Reply - or “skip” to go "
                                     "back to a single change."},
    "changeip.retries_prompt": {"zh": "目标段：{prefix}\n"
                                      "最多换几次？直接回复 1–200 的整数"
                                      "（默认 10；回复 - 或空用默认）。"
                                      "每次换 IP 都会短暂断网，未撞中也会停在"
                                      "最后一次换到的 IP 上。",
                                "en": "Target prefix: {prefix}\n"
                                      "How many tries at most? Reply an integer "
                                      "from 1 to 200 (default 10; reply - or "
                                      "leave empty for the default). Each change "
                                      "briefly disconnects the network, and if "
                                      "no match is found it stops at the last "
                                      "IP obtained."},
    "changeip.prefix_invalid": {"zh": "❌ 段前缀格式不对：{prefix}\n"
                                      "请回复段前缀（如 129.150.48.）或 CIDR"
                                      "（如 129.150.48.0/24），或回复 - 回到只换一次。",
                                 "en": "❌ Bad prefix format: {prefix}\n"
                                       "Please reply with a subnet prefix "
                                       "(e.g. 129.150.48.) or CIDR "
                                       "(e.g. 129.150.48.0/24), or reply - to go "
                                       "back to a single change."},
    "changeip.retries_invalid": {"zh": "❌ 请回复 1–200 的整数"
                                       "（默认 10；回复 - 或空用默认）。",
                                 "en": "❌ Please reply with an integer from 1 "
                                       "to 200 (default 10; reply - or leave "
                                       "empty for the default)."},
    "changeip.confirm_prefix": {"zh": "🎯 确认给实例 {name} 撞段换 IP？\n\n"
                                      "当前 IP：{ip}\n"
                                      "目标段：{prefix}\n"
                                      "最多换：{retries} 次\n"
                                      "⚠️ 每次换 IP 都会短暂断网；旧 IP 每次换完"
                                      "立即释放，无法找回；请同步更新 DNS 记录、"
                                      "反代与客户端配置。",
                                "en": "🎯 Hunt a new IP in {prefix} for instance "
                                      "{name}?\n\n"
                                      "Current IP: {ip}\n"
                                      "Target prefix: {prefix}\n"
                                      "Max tries: {retries}\n"
                                      "⚠️ Each change briefly disconnects the "
                                      "network; the old IP is released "
                                      "immediately after each change and cannot "
                                      "be recovered; please update DNS records, "
                                      "reverse proxies, and client configs."},
    "changeip.done_prefix_hit": {"zh": "✅ {name} 已撞中目标段，换了 {attempts} 次，"
                                       "新公网 IP：{ip}\n"
                                       "⚠️ 旧 IP 已释放，无法找回；"
                                       "请同步更新 DNS 记录、反代与客户端配置。",
                                 "en": "✅ {name} hit the target prefix after "
                                       "{attempts} change(s); new public IP: "
                                       "{ip}\n"
                                       "⚠️ The old IP has been released and "
                                       "cannot be recovered; please update DNS "
                                       "records, reverse proxies, and client "
                                       "configs."},
    # 撞中目标段的双通道通知文案（TG + Bark 共用同一标题/正文）：
    # 网页发起的 hit 由网页端调 notify_dual 发；机器人发起的 hit
    # TG 由进度消息原地编辑覆盖、只补 Bark（同一 hit 各只发一次）。
    "changeip.notify_prefix_hit_title": {
        "zh": "✅ {name} 已撞中目标段",
        "en": "✅ {name} hit the target prefix"},
    "changeip.notify_prefix_hit_body": {
        "zh": "换了 {attempts} 次：{old} → {new}（目标 {prefix}）\n"
              "⚠️ 旧 IP 已释放，无法找回；"
              "请同步更新 DNS 记录、反代与客户端配置。",
        "en": "Changed IP {attempts} time(s): {old} → {new} "
              "(target {prefix})\n"
              "⚠️ The old IP has been released and cannot be "
              "recovered; please update DNS records, reverse "
              "proxies, and client configs."},
    "changeip.done_prefix_miss": {"zh": "⚠️ {name} 已换 {attempts} 次，仍未撞中"
                                        "目标段 {prefix}，当前公网 IP：{ip}\n"
                                        "可以再点“换 IP”继续撞段。旧 IP 已释放，"
                                        "无法找回；请同步更新 DNS 记录、反代与"
                                        "客户端配置。",
                                  "en": "⚠️ {name} changed IP {attempts} time(s) "
                                        "but still missed the target prefix "
                                        "{prefix}; current public IP: {ip}\n"
                                        "You can tap “Change IP” again to keep "
                                        "hunting. The old IP has been released "
                                        "and cannot be recovered; please update "
                                        "DNS records, reverse proxies, and "
                                        "client configs."},
    "changeip.starting": {"zh": "⏳ 正在换 IP（撞段，最多 {retries} 次，"
                                "每次短暂断网）…",
                          "en": "⏳ Changing IP (hunting a prefix, up to "
                                "{retries} tries; each change briefly "
                                "disconnects)…"},
    "changeip.in_progress": {"zh": "🔁 正在更换 {name} 的公网 IP…"
                                   "（目标 {prefix}，最多 {retries} 次）",
                             "en": "🔁 Changing public IP for {name}… "
                                   "(target {prefix}, up to {retries} tries)"},
    "changeip.in_progress_single": {"zh": "🔁 正在更换 {name} 的公网 IP…",
                                    "en": "🔁 Changing public IP for {name}…"},
    "changeip.stop": {"zh": "⛔ 停止更换",
                      "en": "⛔ Stop Changing IP"},
    "changeip.stopped": {"zh": "已停止更换，当前 IP 是 {ip}"
                               "（已尝试 {count} 次）。",
                         "en": "IP change stopped. Current IP is {ip} "
                               "(tried {count} times)."},
    "changeip.dns_synced": {"zh": "\n🌐 绑定域名已同步到新 IP：{names}",
                            "en": "\n🌐 Bound domains synced to the new IP: {names}"},
    "changeip.dns_sync_failed": {"zh": "\n⚠️ 绑定域名同步失败：{names}（{error}），点下方按钮重试。",
                                 "en": "\n⚠️ Bound domain sync failed: {names} ({error}). Tap the button below to retry."},
    "changeip.dns_retry_button": {"zh": "🔁 重试域名同步",
                                  "en": "🔁 Retry Domain Sync"},
    "changeip.dns_retry_done": {"zh": "✅ 绑定域名已同步到新 IP：{names}",
                                "en": "✅ Bound domains synced to the new IP: {names}"},
    "changeip.dns_retry_still_failed": {"zh": "❌ 绑定域名同步仍失败：{names}（{error}），可再点重试。",
                                        "en": "❌ Bound domain sync still failing: {names} ({error}). You can retry again."},
    "changeip.not_running": {"zh": "没有正在进行的换 IP，无需停止。",
                             "en": "No IP change in progress."},
    "changeip.segments_hint": {"zh": "📍 本区域（{region}）的 Oracle 公网段，"
                                     "可直接点选当撞段目标（只列前 10 个，"
                                     "其余请手动输入）：",
                               "en": "📍 Oracle public ranges in this region "
                                     "({region}) — tap one to use it as the "
                                     "hunt target (showing the first 10; type "
                                     "any other prefix manually):"},
    "changeip.segment_expired": {"zh": "该段选择已过期，请重新点“换 IP”再选。",
                                 "en": "That range selection has expired. "
                                       "Please tap “Change IP” again to pick "
                                       "one."},
    "ip.create_button": {"zh": "➕ 创建保留 IP",
                         "en": "➕ Create Reserved IP"},
    "ip.delete_button": {"zh": "🗑 删除 {ip}", "en": "🗑 Delete {ip}"},
    "ip.overview_title": {"zh": "🌐 IP 管理：", "en": "🌐 IP Management:"},
    "ip.reserved": {"zh": "保留 IP：", "en": "Reserved IPs:"},
    "ip.no_reserved": {"zh": "• 无保留 IP", "en": "• No reserved IPs"},
    "ip.bound": {"zh": "已绑定", "en": "Attached"},
    "ip.unbound": {"zh": "未绑定", "en": "Unattached"},
    "ip.instance_ips": {"zh": "实例公网 IP：", "en": "Instance public IPs:"},
    "ip.no_instances": {"zh": "• 无实例", "en": "• No instances"},
    "ip.change_hint": {"zh": "换 IP：请在实例列表里选一台实例，点“换 IP”。",
                       "en": "To change an IP: pick an instance in the list "
                             "and tap “Change IP”."},
    "rename.pick_first": {"zh": "请先在实例列表里选一台实例，再点“改名”。",
                          "en": "Please pick an instance from the list "
                                "first, then tap “Rename”."},
    "console.pick_first": {"zh": "请先在实例列表里选一台实例，"
                                 "再点“串行控制台”。",
                           "en": "Please pick an instance from the list "
                                 "first, then tap “Serial Console”."},
    "console.title": {"zh": "🖥️ {name} 的串行控制台：",
                      "en": "🖥️ Serial console for {name}:"},
    "console.command": {"zh": "连接命令：", "en": "Connection command:"},
    "console.no_command": {"zh": "（未返回连接命令）",
                           "en": "(no connection command returned)"},
    "console.state": {"zh": "状态：", "en": "State:"},
    "console.fingerprint": {"zh": "指纹：", "en": "Fingerprint:"},
    "console.hint": {"zh": "用实例的 SSH 密钥连接；首次连接需接受主机密钥。",
                     "en": "Connect with the instance's SSH key; accept the "
                           "host key on first connection."},
    "boot.preset_title": {"zh": "🚀 开机配置：", "en": "🚀 Boot configuration:"},
    "boot.preset_name": {"zh": "实例名：", "en": "Instance name:"},
    "changeip.confirm": {"zh": "确认给实例「{name}」换一个新公网 IP？\n"
                               "旧 IP 会被释放。",
                         "en": "Change the public IP of instance “{name}”?\n"
                               "The old IP will be released."},
    "changeip.done": {"zh": "✅ {name} 已换 IP，新公网 IP：{ip}\n"
                            "⚠️ 旧 IP 已释放，无法找回；"
                            "请同步更新 DNS 记录、反代与客户端配置。",
                      "en": "✅ {name} got a new IP: {ip}\n"
                            "⚠️ The old IP has been released and cannot be "
                            "recovered; please update DNS records, reverse "
                            "proxies, and client configs."},
    "resize.expired": {"zh": "实例或目标规格已过期，请重新选择。",
                       "en": "The instance or target shape has expired. "
                             "Please select again."},
    "resize.done": {"zh": "✅ {name} 已改为 {ocpus} 核 / {memory}GB。\n"
                          "改规格时实例可能会重启，请稍后查看状态。",
                    "en": "✅ {name} resized to {ocpus} OCPUs / {memory}GB.\n"
                          "The instance may restart during the resize; "
                          "please check its status later."},
    "common.instance_gone_short": {"zh": "实例不存在或已过期，"
                                         "请重新打开实例列表。",
                                   "en": "Instance not found or expired. "
                                         "Please reopen the instance list."},
    "rename.empty": {"zh": "新实例名不能为空，改名已取消。",
                     "en": "The new instance name can't be empty; rename "
                           "cancelled."},
    "rename.too_long": {"zh": "新实例名不能超过 {max} 字符，改名已取消。",
                        "en": "The new instance name can't exceed {max} "
                              "characters; rename cancelled."},
    "rename.confirm": {"zh": "确认把实例「{name}」改名为「{new_name}」？",
                       "en": "Rename instance “{name}” to “{new_name}”?"},
    "rename.confirm_button": {"zh": "✅ 确认改名", "en": "✅ Confirm Rename"},
    "rename.prompt": {"zh": "✏️ 请回复这条消息，输入实例「{name}」的新名字：\n"
                            "（直接发文字即可，不用加任何命令）",
                      "en": "✏️ Please reply to this message with the new "
                            "name for instance “{name}”:\n"
                            "(just send text, no command needed)"},
    "rename.done": {"zh": "✅ 实例「{old_name}」已改名为「{new_name}」。",
                    "en": "✅ Instance “{old_name}” renamed to “{new_name}”."},
    "rename.expired": {"zh": "实例或新名字已过期，请重新改名。",
                       "en": "The instance or new name has expired. Please "
                             "rename again."},
    "dd.pick_first": {"zh": "请先在实例列表里选一台实例，"
                            "再点“一键DD”。",
                      "en": "Please pick an instance from the list first, "
                            "then tap “One-click DD”."},
    "dd.prompt": {"zh": "⚠️ 一键 DD 将把实例「{name}」原地重装为 Debian 13："
                        "系统盘数据全部清空，不可恢复；实例 OCID 与公网 IP "
                        "保留不变。默认值：密码登录保持开启、IPv6 关闭、"
                        "加 guard 公钥、装安全加固。DD 约需 ARM 10 分钟 / "
                        "AMD 20 分钟，完成后双通道通知。\n\n"
                        "确认无误请点“确认 DD”开始：",
                  "en": "⚠️ One-click DD will reinstall instance “{name}” "
                        "in place to Debian 13: all data on the boot volume "
                        "will be wiped and cannot be recovered; the instance "
                        "OCID and public IP stay the same. Defaults: password "
                        "login stays on, IPv6 off, guard public key added, "
                        "security hardening installed. DD takes about "
                        "10 min (ARM) / 20 min (AMD), and you will be "
                        "notified on both channels when done.\n\n"
                        "Tap “Confirm DD” to start:"},
    "dd.confirm_button": {"zh": "⚡ 确认 DD",
                          "en": "⚡ Confirm DD"},
    "dd.started": {"zh": "✅ 实例「{name}」一键 DD 已开始（任务 {task_id}），"
                         "正在重装为 Debian 13；完成后双通道通知，"
                         "进度可在任务管理里查看。",
                   "en": "✅ One-click DD started for instance “{name}” "
                         "(task {task_id}); reinstalling to Debian 13. "
                         "You will be notified on both channels when done; "
                         "progress is in Task Management."},
    "dd.protected": {"zh": "❌ 实例「{name}」是受保护实例（面板本机 / 哨兵），"
                           "绝不能 DD，已拒绝。",
                     "en": "❌ Instance “{name}” is a protected instance "
                           "(panel host / sentinel) and must never be DD'd; "
                           "refused."},
    "dd.busy": {"zh": "❌ 实例「{name}」正在跑 DD / 换 IP 任务，"
                      "请等任务结束后再 DD。",
                "en": "❌ Instance “{name}” already has a DD / change-IP "
                      "task running; please wait for it to finish."},
    "dd.need_password": {"zh": "凭据库里没有实例「{name}」的 root 密码。\n"
                               "请回复这条消息，输入当前 root 密码"
                               "（触发 DD 与 DD 后新系统共用同一份，"
                               "密码原文不会被记录）：",
                         "en": "No root password is stored for instance "
                               "“{name}”.\n"
                               "Please reply to this message with the current "
                               "root password (used both to trigger DD and as "
                               "the new system's password; it is never "
                               "logged):"},
    "common.wait": {"zh": "请稍等…", "en": "Please wait…"},
    "common.loading": {"zh": "正在查询…", "en": "Loading…"},
}


def _rust(op, payload, python_fn, extract):
    try:
        import rust_bridge
    except Exception:
        return python_fn()
    return rust_bridge.dispatch("batch114", op, payload, python_fn, extract)


def normalize_lang(value):
    """语言值归一化：zh/zh-CN/中文 -> "zh"，en/en-US -> "en"，其余 None。"""
    def _py():
        if not isinstance(value, str):
            return None
        lowered = value.strip().lower()
        if lowered in ("zh", "zh-cn", "zh-tw", "zh-hans", "chinese", "中文"):
            return "zh"
        if lowered in ("en", "en-us", "en-gb", "english"):
            return "en"
        return None
    if isinstance(value, str):
        return _rust("normalize_lang", {"value": value}, _py, lambda r: r["lang"])
    return _py()


def get_lang_file():
    """语言偏好文件路径（数据目录 + LANG_FILENAME）。"""
    return os.path.join(bot_config.DATA_DIR, LANG_FILENAME)


def load_lang_map(path=None):
    """读语言偏好映射 {user_id(str): lang}；文件不存在或格式不对时 {}。"""
    path = path or get_lang_file()
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(user_id): normalize_lang(lang) or DEFAULT_LANG
            for user_id, lang in data.items()}


def save_lang_map(mapping, path=None):
    """原子写语言偏好映射，文件权限 0600。"""
    path = path or get_lang_file()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, mode=0o700, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=parent or ".", prefix=".user-lang-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(mapping, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise
    os.chmod(path, 0o600)
    return path


def get_user_lang(user_id, path=None):
    """某用户的语言偏好；未设置时默认中文。"""
    if user_id is None:
        return DEFAULT_LANG
    return load_lang_map(path).get(str(user_id), DEFAULT_LANG)


def set_user_lang(user_id, lang, path=None):
    """设置某用户的语言偏好并持久化；返回归一化后的语言。"""
    lang = normalize_lang(lang) or DEFAULT_LANG
    mapping = load_lang_map(path)
    mapping[str(user_id)] = lang
    save_lang_map(mapping, path)
    return lang


def toggle_user_lang(user_id, path=None):
    """切换某用户的语言（zh <-> en）并持久化；返回切换后的语言。"""
    current = get_user_lang(user_id, path)
    new_lang = "en" if current == "zh" else "zh"
    return set_user_lang(user_id, new_lang, path)


def lang_of(update, context=None):
    """当前更新对应用户的语言。

    优先读 context.user_data["lang"] 缓存（切换后立即生效，不用等
    下次读文件）；没有缓存时按 effective_user.id 读文件；都拿不到
    时默认中文。
    """
    if context is not None:
        try:
            cached = context.user_data.get("lang")
        except AttributeError:
            cached = None
        lang = normalize_lang(cached)
        if lang is not None:
            return lang
    user = getattr(update, "effective_user", None) if update is not None else None
    user_id = getattr(user, "id", None) if user is not None else None
    return get_user_lang(user_id)


def set_lang_context(context, lang):
    """把语言写进 context.user_data 缓存（切换后立即生效用）。"""
    try:
        context.user_data["lang"] = normalize_lang(lang) or DEFAULT_LANG
    except AttributeError:
        pass


def t(lang, key, **kwargs):
    """按语言取文案并 format；缺键回退中文，中文也没有返回 key。"""
    def _py():
        return _t_py(lang, key, **kwargs)
    if isinstance(lang, str) and isinstance(key, str):
        try:
            json.dumps(kwargs)
        except (TypeError, ValueError):
            return _py()
        return _rust("translate_text",
                     {"lang": lang, "key": key, "kwargs": kwargs},
                     _py, lambda r: r["text"])
    return _py()


def _t_py(lang, key, **kwargs):
    lang = normalize_lang(lang) or DEFAULT_LANG
    entry = STRINGS.get(key)
    if entry is None:
        return key
    text = entry.get(lang)
    if text is None:
        text = entry.get(DEFAULT_LANG)
    if text is None:
        return key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def tr(update, context, key, **kwargs):
    """handler 里的快捷取文案：按当前用户的语言取 key。"""
    return t(lang_of(update, context), key, **kwargs)


def menu_item_label(key, lang="zh"):
    """Oracle 菜单项 key -> 显示文字（带编号）；未知 key 返回 key。"""
    def _py():
        return t(lang, "menu." + key, **{})
    # batch114 menu_label（54 菜单键 x zh/en 差分零不一致）。
    if isinstance(key, str) and isinstance(lang, str):
        return _rust("menu_label", {"key": key, "lang": lang},
                     _py, lambda r: r["text"])
    return _py()
