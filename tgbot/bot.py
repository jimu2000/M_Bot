#!/usr/bin/env python3
"""Telegram 机器人入口（M_Bot阶段 2）。

用法：
    export MBOT_TELEGRAM_TOKEN="<BotFather 给的 Token>"
    export MBOT_ALLOWED_USERS="<你的 Telegram 用户 ID>"
    python3 -m tgbot.bot

机器人用 polling 方式收消息（不需要公网端口、不需要域名）。
白名单是硬规则：不在 MBOT_ALLOWED_USERS 里的用户发任何命令都直接拒绝。
"""

import datetime
import logging
import os
import sys
from zoneinfo import ZoneInfo

from telegram import BotCommand
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

# Prepend the project root to sys.path so `import oci` resolves to this project's oci/ package (not a same-named OCI Python SDK that may be installed system-wide). 把项目根目录加到 sys.path 开头（保证 `import oci` 解析到本项目的 oci/ 包，而不是系统里可能装的 OCI Python SDK 同名包）。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Unified JSON config: load it before importing tgbot.config (which
# reads os.environ at import time for the Token/allowlist), apply it to
# os.environ, and regenerate the OCI INI from JSON. Idempotent.
# 统一 JSON 配置：在 import tgbot.config 之前加载（它在 import 时就从
# os.environ 读 Token 与白名单），写进 os.environ，并从 JSON 生成
# OCI INI。幂等。
import mbot_config  # noqa: E402

mbot_config.bootstrap()

from tgbot import bind_domain  # noqa: E402
from tgbot import config as bot_config  # noqa: E402
from tgbot import handlers, handlers_client, handlers_extra  # noqa: E402
from tgbot import handlers_menu  # noqa: E402
from tgbot import rescue as rescue_module  # noqa: E402
from tgbot._secure_io import ensure_dir_mode  # noqa: E402
from tgbot.services import run_sync  # noqa: E402

# ================= 配置区（改这里） =================
# Instance monitoring interval (minutes): check_instances_job checks this often. 实例状态监控间隔（分钟）：check_instances_job 每隔这么久检查一次。
MONITOR_INTERVAL_MINUTES = 10
# Daily report time (24-hour clock, local timezone of the machine the bot runs on). 每日报告发送时间（24 小时制，机器人所在机器的本地时区）。
DAILY_REPORT_TIME = datetime.time(hour=8, minute=0)
# SSL cert expiry check time (once a day, local timezone of the machine the bot runs on). SSL 证书到期检查时间（每天一次，机器人所在机器的本地时区）。
SSL_CHECK_TIME = datetime.time(hour=8, minute=30)
# Billing alert check time (once a day, 08:00 Beijing time; timezone-aware, unaffected by the timezone of the machine the bot runs on). 账单预警检查时间（每天一次，北京时间早上 8 点；带时区，不受机器人所在机器时区影响）。
BILLING_CHECK_TIME = datetime.time(hour=8, minute=0,
                                   tzinfo=ZoneInfo("Asia/Shanghai"))
# Log level. 日志级别。
LOG_LEVEL = "INFO"
# =====================================================


def _setup_logging():
    """日志同时写文件（供"查询最新日志"命令读）与控制台。"""
    log_file = bot_config.LOG_FILE
    # Log dir 0700 (a plain makedirs would leave the default 0755/umask
    # mode on a fresh dir). 日志目录 0700（直接 makedirs 会留默认
    # 0755/umask 权限）。
    ensure_dir_mode(os.path.dirname(log_file))
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    # httpx / telegram DEBUG logs are too noisy; suppress them to WARNING. httpx / telegram 的 DEBUG 日志太多，压到 WARNING。
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)


async def _post_init(application):
    """启动后注册命令菜单（Telegram 客户端"菜单"按钮显示全部命令）。

    菜单内容见 tgbot/handlers_menu.py 的 BOT_COMMANDS；测试保证
    菜单列表与已注册的 CommandHandler 一致。同时后台预热订阅区域
    缓存（菜单顶行与切换菜单的“（N 个区）”后缀读缓存，预热后首次
    打开菜单就能带区数；失败只记日志）。
    """
    await application.bot.set_my_commands(
        [BotCommand(command, description)
         for command, description in handlers_menu.BOT_COMMANDS])
    logging.getLogger(__name__).info(
        "已注册 %d 个机器人命令到 Telegram 菜单",
        len(handlers_menu.BOT_COMMANDS))

    async def _warm_region_cache():
        try:
            await run_sync(handlers_extra.get_profile_regions)
        except Exception as exc:  # noqa: BLE001 - 预热失败不影响启动
            logging.getLogger(__name__).warning(
                "预热订阅区域缓存失败：%s", exc)

    application.create_task(_warm_region_cache())


def build_application():
    """构建 Application 并注册全部命令/回调/定时任务。返回 Application。"""
    token = bot_config.get_token()  # Raises RuntimeError when unconfigured, so startup fails immediately. 未配置时抛 RuntimeError，启动即失败。
    if not bot_config.ALLOWED_USER_IDS:
        raise RuntimeError(
            "未配置白名单：请设置环境变量 MBOT_ALLOWED_USERS（逗号分隔的 "
            "Telegram 用户 ID），否则谁都无法使用机器人。")

    # concurrent_updates(4): updates are processed up to 4 at a time
    # instead of one by one (PTB default SimpleUpdateProcessor with
    # max_concurrent_updates=1). Without this, tapping "instances"
    # (~3s of OCI calls) blocks every other tap behind it and rapid
    # taps feel like the bot froze. 4 is conservative; user_data is
    # per-user so handlers don't share mutable state, and the shared
    # TaskRegistry is already lock-protected.
    application = (Application.builder().token(token)
                   .concurrent_updates(4)
                   .post_init(_post_init).build())

    # ---- 命令 ----
    application.add_handler(CommandHandler("start", handlers.start_command))
    application.add_handler(CommandHandler("help", handlers.help_command))
    application.add_handler(CommandHandler("oracle", handlers.oracle_command))
    application.add_handler(CommandHandler("instances",
                                           handlers.instances_command))
    application.add_handler(CommandHandler("lang", handlers.lang_command))
    application.add_handler(CommandHandler("bark",
                                           handlers_extra.bark_command))
    application.add_handler(CommandHandler("rescue",
                                           rescue_module.rescue_command))
    application.add_handler(CommandHandler("domain",
                                           handlers_extra.handle_domain))
    # ---- 客户端工具命令（阶段 5 工作包 B） ----
    application.add_handler(CommandHandler("command",
                                           handlers_client.command_command))
    application.add_handler(CommandHandler("pubkey",
                                           handlers_client.pubkey_command))
    application.add_handler(CommandHandler("oproxy",
                                           handlers_client.oproxy_command))
    application.add_handler(CommandHandler("uploadapi",
                                           handlers_client.uploadapi_command))
    # ---- 配置 / 管理命令（handlers_menu） ----
    application.add_handler(CommandHandler("oci",
                                           handlers_menu.oci_command))
    application.add_handler(CommandHandler("clearlock",
                                           handlers_menu.clearlock_command))
    application.add_handler(CommandHandler("raninfo",
                                           handlers_menu.raninfo_command))
    application.add_handler(CommandHandler("me",
                                           handlers_menu.me_command))
    application.add_handler(CommandHandler("admin",
                                           handlers_menu.admin_command))

    # ---- 回调（按 callback_data 前缀路由，见 keyboards.py 的规范） ----
    application.add_handler(CallbackQueryHandler(
        handlers.oracle_menu_callback, pattern=r"^o:"))
    application.add_handler(CallbackQueryHandler(
        handlers.instance_list_callback, pattern=r"^i:list$"))
    application.add_handler(CallbackQueryHandler(
        handlers.noop_callback, pattern=r"^i:noop$"))
    application.add_handler(CallbackQueryHandler(
        handlers.instance_detail_callback, pattern=r"^i:detail:"))
    application.add_handler(CallbackQueryHandler(
        handlers.instance_action_callback,
        pattern=r"^i:(start|stop|restart|terminate|ip|resize|rename|console|bootswap|bootbackup-del|bootbackup):"))
    application.add_handler(CallbackQueryHandler(
        handlers.confirm_callback, pattern=r"^c:"))
    application.add_handler(CallbackQueryHandler(
        handlers_menu.raninfo_callback, pattern=r"^raninfo:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.changeip_segment_callback, pattern=r"^cip:"))
    application.add_handler(CallbackQueryHandler(
        handlers.cancel_callback, pattern=r"^x$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_preset_callback, pattern=r"^b:boot:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_go_callback, pattern=r"^b:go$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_cpu_callback, pattern=r"^b:cpu:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_preset_load_callback, pattern=r"^b:load:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_preset_edit_callback, pattern=r"^b:edit:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_preset_delete_callback, pattern=r"^b:del:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_preset_delete_confirm_callback,
        pattern=r"^b:delok:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_form_callback, pattern=r"^bf:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.task_cancel_callback, pattern=r"^t:cancel:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.task_filter_callback, pattern=r"^t:filter:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.profile_region_callback, pattern=r"^pr:"))
    # Note: pr: must be registered before p: ("pr:..." also matches ^p:, and the first registered handler wins). 注意：pr: 必须注册在 p: 之前（"pr:..." 也匹配 ^p:，先注册的先处理）。
    application.add_handler(CallbackQueryHandler(
        handlers_extra.profile_callback, pattern=r"^p:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.quota_callback, pattern=r"^q:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.resize_preset_callback, pattern=r"^r:"))
    application.add_handler(CallbackQueryHandler(
        handlers.noop_callback, pattern=r"^v:noop$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.volume_detail_callback, pattern=r"^v:detail:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.volume_resize_callback, pattern=r"^v:resize:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.volume_size_callback, pattern=r"^v:volsize:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.volume_delete_callback, pattern=r"^v:delete:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.volume_backup_callback, pattern=r"^v:backup:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backups_callback, pattern=r"^bb:list$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_paid_callback, pattern=r"^bb:paid$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_multiselect_callback, pattern=r"^bb:ms$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_mstoggle_callback, pattern=r"^bb:mst:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_msdelete_callback, pattern=r"^bb:msdel$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_mscancel_callback, pattern=r"^bb:mscancel$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_restore_callback, pattern=r"^bb:restore:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_backup_delete_callback, pattern=r"^bb:delete:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_start_callback, pattern=r"^bb:shrink$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_pick_instance_callback,
        pattern=r"^sh:inst:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_pick_helper_callback,
        pattern=r"^sh:helper:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_pick_new_volume_callback,
        pattern=r"^sh:newvol:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_pick_backup_callback,
        pattern=r"^sh:backup:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.boot_shrink_toggle_delete_backup_callback,
        pattern=r"^sh:toggle-delbackup$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.bootswap_callback, pattern=r"^bs:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.watchdog_callback, pattern=r"^wd:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.instance_boot_backup_mstoggle_callback,
        pattern=r"^ib:mst:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.instance_boot_backup_msdelete_callback,
        pattern=r"^ib:msdel$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.instance_boot_backup_mscancel_callback,
        pattern=r"^ib:mscancel$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ipv6_create_callback, pattern=r"^ipv6_create:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ipv6_delete_callback, pattern=r"^ipv6_delete:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ipv6_disable_callback, pattern=r"^ipv6_disable:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ipv6_enable_callback, pattern=r"^ipv6_enable:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ip_create_callback, pattern=r"^ip_create$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ip_delete_callback, pattern=r"^ip_delete:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.user_callback, pattern=r"^u:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.domain_callback, pattern=r"^domain:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.cf_callback, pattern=r"^cf:"))
    application.add_handler(CallbackQueryHandler(
        bind_domain.bind_domain_callback, pattern=r"^bd:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.batch_toggle_callback, pattern=r"^ba:toggle:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.batch_next_callback, pattern=r"^ba:next$"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.batch_action_callback, pattern=r"^ba:action:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.traffic_guard_callback, pattern=r"^g:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.cost_guard_callback, pattern=r"^cg:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.inbox_callback, pattern=r"^mb:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.gfw_callback, pattern=r"^gfw:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.keepalive_callback, pattern=r"^k:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.ssl_watch_callback, pattern=r"^s:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.bark_callback, pattern=r"^bark:"))
    # ---- 工作包 D 回调（对象存储 / 抢机计划 / 客户端管理） ----
    application.add_handler(CallbackQueryHandler(
        handlers_extra.email_domains_callback, pattern=r"^em:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.firewall_callback, pattern=r"^fw:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.tftp_callback, pattern=r"^tf:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.a1_audit_callback, pattern=r"^a1:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.objectstorage_callback, pattern=r"^os:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.plan_callback, pattern=r"^pl:"))
    application.add_handler(CallbackQueryHandler(
        handlers_extra.client_callback, pattern=r"^cl:"))
    # ---- 客户端工具回调（阶段 5 工作包 B） ----
    application.add_handler(CallbackQueryHandler(
        handlers_client.command_host_callback, pattern=r"^cmd:"))
    # 主机密钥确认（v2.43.11）：只留一个“✅ 确认并连接”按钮，
    # 不点确认，该主机的后续命令一律拦截。
    application.add_handler(CallbackQueryHandler(
        handlers_client.hostkey_callback, pattern=r"^hk:"))
    application.add_handler(CallbackQueryHandler(
        handlers_client.pubkey_callback, pattern=r"^pk:"))
    application.add_handler(CallbackQueryHandler(
        handlers_client.oproxy_callback, pattern=r"^px:"))
    application.add_handler(CallbackQueryHandler(
        handlers_client.uploadapi_callback, pattern=r"^ua:"))
    application.add_handler(CallbackQueryHandler(
        handlers_client.memballoon_callback, pattern=r"^mh:"))
    application.add_handler(CallbackQueryHandler(
        handlers_client.memclear_callback, pattern=r"^mc:"))
    # ---- 菜单命令回调（handlers_menu：/oci 确认 / /admin 菜单） ----
    application.add_handler(CallbackQueryHandler(
        rescue_module.rescue_callback, pattern=r"^rs:"))
    application.add_handler(CallbackQueryHandler(
        handlers_menu.oci_callback, pattern=r"^oci:"))
    application.add_handler(CallbackQueryHandler(
        handlers_menu.admin_callback, pattern=r"^adm:"))

    # ---- 文字输入（改名 / 重装确认，见 handlers_extra.text_input_callback） ----
    # Only plain text messages are handled here; commands still go to unknown_command below. 只处理纯文字消息；命令仍走下面的 unknown_command。
    # 三个文字输入 handler 必须分在不同 group：PTB 每 group 只跑第一个
    # 匹配的 handler，同 group 下后注册的永远收不到消息（v2.01 的教训：
    # 绑定域名输二级域名后无反馈，就是 text_input_callback 在同 group
    # 先注册、把消息吞了）。各 handler 只认自己的 user_data 状态。
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handlers_extra.text_input_callback))
    # ---- Bind-domain subdomain input (group 1) ----
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        bind_domain.bind_domain_text_input), group=1)
    # ---- 客户端工具的待输入消息（阶段 5 工作包 B，group 2） ----
    # Plain text is dispatched by the pending-input state in user_data (silently ignored when there is no state; coexists with text_input_callback above, each handling only its own state); 纯文本按 user_data 里的待输入状态分发（无状态时静默忽略，与上面的 text_input_callback 共存，各自只处理自己的状态）；
    # files are only handled while /uploadapi is waiting for an upload. 文件只在 /uploadapi 等待上传时处理。
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handlers_client.handle_client_text_input), group=2)
    application.add_handler(MessageHandler(
        filters.Document.ALL, handlers_client.handle_client_document))
    # ---- 开机表单的脚本文件上传（菜单 1 表单） ----
    # Boot-script file upload for the menu-1 boot form: only handled while pending_input is boot_script, coexisting with handle_client_document above (each recognizes only its own state). 开机表单的脚本文件上传（菜单 1 表单）：只在 pending_input 是 boot_script 时处理，与上面的 handle_client_document 共存（各自只认自己的状态）。
    application.add_handler(MessageHandler(
        filters.Document.ALL, handlers_extra.boot_form_document_callback))
    # ---- /oci 的 config 文件上传与粘贴文本（文字输入 group 3） ----
    # /oci config file upload and pasted text: only handled in the oci_awaiting state, coexisting with the document/text handlers above (each recognizes only its own state; ua_awaiting takes priority over oci_awaiting). /oci 的 config 文件上传与粘贴文本：只在 oci_awaiting 状态时处理，与上面的 document/text 处理共存（各自只认自己的状态；ua_awaiting 优先于 oci_awaiting）。文字输入放 group 3：同 group 下先注册的 text_input_callback 会吞掉它（与绑定域名同一根因）。
    application.add_handler(MessageHandler(
        filters.Document.ALL, handlers_menu.handle_oci_document))
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handlers_menu.handle_oci_text_input), group=3)

    # ---- 未知命令 / 未知消息 ----
    application.add_handler(MessageHandler(filters.COMMAND,
                                           handlers.unknown_command))

    # ---- 错误处理 ----
    application.add_error_handler(handlers.error_handler)

    # ---- 定时任务（开关在 job 函数内部判断，见 handlers_extra） ----
    job_queue = application.job_queue
    if job_queue is not None:
        job_queue.run_repeating(
            handlers_extra.check_instances_job,
            interval=datetime.timedelta(minutes=MONITOR_INTERVAL_MINUTES),
            first=datetime.timedelta(seconds=30),
            name="check_instances")
        job_queue.run_daily(
            handlers_extra.daily_report_job,
            time=DAILY_REPORT_TIME,
            name="daily_report")
        job_queue.run_daily(
            handlers_extra.ssl_check_job,
            time=SSL_CHECK_TIME,
            name="ssl_check")
        job_queue.run_daily(
            handlers_extra.billing_check_job,
            time=BILLING_CHECK_TIME,
            name="billing_check")
        job_queue.run_repeating(
            handlers_extra.gfw_check_job,
            interval=datetime.timedelta(
                minutes=handlers_extra.GFW_CHECK_INTERVAL_MINUTES),
            first=datetime.timedelta(seconds=60),
            name="gfw_check")
        # 收信邮箱（菜单 53）：每 60 秒轮询新邮件，验证码优先双通道推送；
        # 未配置/通知关时 job 内部静默跳过。
        job_queue.run_repeating(
            handlers_extra.inbox_poll_job,
            interval=datetime.timedelta(seconds=60),
            first=datetime.timedelta(seconds=60),
            name="inbox_poll")
    else:
        logging.getLogger(__name__).warning(
            "job_queue 不可用（未安装 python-telegram-bot[job-queue]），"
            "监控、每日报告、SSL 检查、账单预警与 GFW 检查定时任务未注册。")

    return application


def check_startup_oci_proxy():
    """Bot 启动时对当前生效的 OCI 代理跑一次 SSRF 校验（L4 遗留，v2.29.2）。

    与 Web 的 _lifespan 启动校验同款（oci/client.py 的
    validate_effective_oci_proxy）：非法代理由该函数记 error 日志
    并记进 _REJECTED_PROXIES（之后 get_oci_proxy 不再返回它），
    本函数只返回 (ok, proxy, reason) 供调用方与测试判断；校验
    不通过也不阻塞启动。校验本身抛错时记 warning 并当成“无代理”
    继续启动（fail-open 只针对校验调用本身，代理本身仍由
    get_oci_proxy 的使用时复核挡住）。
    """
    try:
        from oci.client import validate_effective_oci_proxy
        return validate_effective_oci_proxy()
    except Exception as exc:  # noqa: BLE001 - 校验失败不阻塞启动
        logging.getLogger(__name__).warning(
            "启动代理校验失败（%s），按无代理继续启动", exc)
        return True, None, ""


def main():
    """启动机器人（polling）。"""
    _setup_logging()
    logger = logging.getLogger(__name__)
    # Unified JSON config: (re)load it at startup so a config change
    # made while the bot was down is picked up, and regenerate the OCI
    # INI from JSON. Idempotent; already bootstrapped once at import.
    # 统一 JSON 配置：启动时再加载一次（停机期间改的配置能生效），
    # 并从 JSON 重生成 OCI INI。幂等；import 时已引导过一次。
    mbot_config.bootstrap()
    # 守护密钥：首次启动若不存在则本机独立生成（已存在绝不覆盖）。
    try:
        from tgbot.guard_key import ensure_guard_ssh_key
        ensure_guard_ssh_key()
    except Exception as exc:  # noqa: BLE001 - 生成失败不拦启动
        logger.warning("守护密钥自检失败（看门狗将显示未配置）：%s", exc)
    # L4 遗留（v2.29.2）：Bot 启动时同样校验一次生效的 OCI 代理；
    # 非法代理记 error 并拒绝使用，不阻塞启动。
    check_startup_oci_proxy()
    application = build_application()
    # Startup hygiene (audit fixes): remove stale temp files in DATA_DIR
    # and self-check the instance credential file mode (warn + tighten
    # when not 0600). Neither failure blocks startup.
    # 启动卫生（审计修复）：清 DATA_DIR 下过期临时文件，自检凭据库
    # 文件权限（不是 0600 时告警并收紧）；失败都不阻塞启动。
    try:
        bot_config.cleanup_stale_temp_files()
    except Exception as exc:  # noqa: BLE001 - 清理失败不阻塞启动
        logger.warning("启动清理过期临时文件失败：%s", exc)
    try:
        from tgbot.instance_credentials import audit_credentials_file

        audit_credentials_file()
    except Exception as exc:  # noqa: BLE001 - 自检失败不阻塞启动
        logger.warning("凭据库权限自检失败：%s", exc)
    # Startup recovery: grab tasks from this source that are still running resume from their grab_spec; other unfinished tasks are marked interrupted (web-side tasks are untouched). 启动恢复：本来源还在跑的抢机任务按 grab_spec 恢复重跑，其余未结束任务标为已中断（网页端的任务不动）。
    handlers_extra.resume_interrupted_grabs()
    try:
        from oci.tftp_server import get_manager
        manager = get_manager(cli_factory=handlers_extra._get_panel_cli)
        manager._ensure_watchdog_locked()
    except Exception as exc:  # noqa: BLE001 - TFTP 恢复失败不拦启动
        logger.warning("TFTP watchdog 启动失败：%s", exc)
    logger.info("机器人启动，白名单用户：%s",
                sorted(bot_config.ALLOWED_USER_IDS))
    application.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
