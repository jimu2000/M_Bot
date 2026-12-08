#!/usr/bin/env python3
"""危险操作二次确认的共用 helper（M1/M2，2026-11-30 审计修补）。

旧模式的问题：确认按钮只拼 `c:<action>:<idx>`，执行分支只按
idx 查 user_data——攻击者/误操作只要伪造一个回调就能删掉当前
列表下标指向的任意目标（列表在确认期间可能已变），且确认没有
有效期、可以无限重放。

新模式（全仓 c: 确认的通用模式）：
  - 确认键盘带目标尾码：`c:<action>:<idx>:<target[-8:]>`，目标是
    要删的 OCID / 指纹等稳定标识的末 8 位（callback_data 64 字节
    上限，放不下完整 OCID；末 8 位 + 服务端存的完整目标双重校验）。
  - 发起确认时把完整目标 + 存入时间记进 user_data["pending_confirms"]
   （`{action}:{idx}` 为键）；执行时校验三项：记录存在、未超 TTL
    （默认 10 分钟）、回调尾码与记录里的目标一致；校验通过后
    单次消费（删除记录），重放同一回调直接拒绝。
  - 未迁移的确认点（只带 idx、无目标尾码）执行时按旧行为放行，
    见文末 UNMIGRATED_CONFIRM_ACTIONS；新迁移的 action 见
    NONCE_REQUIRED_ACTIONS，缺记录/尾码不符/超 TTL 一律拒绝。
  - v2.29.2（M-1）：只验尾码不够——尾码只有末 8 位，且门 4 消费
    后记录即被 pop，执行分支若只按 idx 查列表，列表漂移仍可能
    删错目标。所以门 4 消费时用 validate_pending_confirm_with_target
    把完整 target_id 一并返回，执行分支解析出目标 OCID / 指纹后
    与它按完整值再对一次，不一致直接拒绝。
  - v2.29.2（M-2）：terminate / delvol / delpubip / delbucket /
    batchterminate / delbb / delbbsel / delibbsel 已迁入
    NONCE_REQUIRED_ACTIONS；其余仍在 UNMIGRATED_CONFIRM_ACTIONS。

M2 二次认证（step-up）：L15 三类删除（删组/删 Policy/移出组）
在确认后、执行前还要过面板管理员密码（复用 web.auth 的
verify_password，不自写校验）。通过后 10 分钟内同类删除不再
重复要求；失败记日志（不记密码原文），3 次失败或超 10 分钟
取消本次删除。
"""

import logging
import re
import time

logger = logging.getLogger(__name__)

# 确认有效期（秒）：发起确认后 10 分钟内必须点确认，超时作废。
CONFIRM_TTL_SECONDS = 600
# 二次认证通过后的有效期（秒）：10 分钟内同类删除不再重复要求密码。
REAUTH_TTL_SECONDS = 600
# 二次认证待输入的有效期（秒）与最大尝试次数。
REAUTH_PENDING_TTL_SECONDS = 600
REAUTH_MAX_ATTEMPTS = 3

# 必须带 nonce 才能执行的确认 action（已迁移；缺记录/尾码不符/
# 超 TTL 一律拒绝，不再按旧行为放行）。
# v2.29.2（Bot 组）：按风险排序又迁了 terminate（删实例）、delvol
# （删启动盘）、delpubip（删保留 IP）、delbucket（删 Bucket）、
# batchterminate（批量删实例）、delbb / delbbsel / delibbsel
# （删启动卷备份，单选与多选）。
# v2.43.2（P0-11）：resetadminpw（/raninfo 重置面板管理员密码）
# 也迁入——无二次确认误触一次即全员掉线，且新密码不再进 Telegram。
NONCE_REQUIRED_ACTIONS = frozenset({
    "delgroup", "delpolicy", "rmgroup", "deluser", "delapikey",
    "terminate", "delvol", "delpubip", "delbucket", "batchterminate",
    "delbb", "delbbsel", "delibbsel",
    "resetadminpw",
})
# 二次认证（面板管理员密码）适用的 action：L15 三类删除。
REAUTH_REQUIRED_ACTIONS = frozenset({
    "delgroup", "delpolicy", "rmgroup",
})
# 尚未迁移 nonce 的确认点（仍只带 idx；执行时按旧行为放行，
# 风险见各执行分支的 idx 重查；后续迁移时把 action 名加进
# NONCE_REQUIRED_ACTIONS 并在发起处调 register_pending_confirm）。
# 实例启停/终止（handlers.py confirm_callback）、换 IP、改规格、
# 删启动盘/备份/保留 IP/IPv6/Bucket/对象、批量操作、删 MFA、
# 建用户/密钥、改用户描述/邮箱、重装/恢复/换盘、删抢机计划、
# 服务重启与升级等均在此列。
UNMIGRATED_CONFIRM_ACTIONS = frozenset({
    "start", "stop", "restart",
    "changeip", "resize", "reinstall", "restorebb", "bootswap",
    "bootshrink",
    "deloldestbb",
    "delipv6", "delobj", "delplan",
    "delmfa", "addadmin", "addiamuser", "addlowpriv", "createbotuser",
    "createapikey", "resetpwd", "userdesc", "useremail",
    "batchstart", "batchstop", "batchrestart",
    "createsender", "openport", "restartsvc", "restartbot", "upgrade",
    "rename",
})


def confirm_target_tail(target_id):
    """目标标识的尾码：去掉非字母数字后取末 8 位（进 callback_data）。

    目标为空时返回空串（调用方不应给无目标的确认发尾码）。
    """
    if not target_id:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(target_id))
    return cleaned[-8:] if cleaned else ""


def build_confirm_callback(action, idx, target_id=None):
    """拼确认按钮的 callback_data：有目标时带尾码，无目标时保持旧格式。"""
    tail = confirm_target_tail(target_id)
    if tail:
        return f"c:{action}:{idx}:{tail}"
    return f"c:{action}:{idx}"


def _pending_key(action, idx):
    return f"{action}:{idx}"


def register_pending_confirm(context, action, idx, target_id,
                             target_name=None):
    """发起确认时登记：完整目标 + 存入时间进 user_data（供执行时校验）。

    返回登记的记录 dict；同一个 action:idx 再次发起时覆盖旧记录
    （旧确认随即作废，只能用最新一次的尾码）。
    """
    pending = context.user_data.setdefault("pending_confirms", {})
    record = {
        "target_id": target_id,
        "target_name": target_name,
        "created_at": time.time(),
    }
    pending[_pending_key(action, idx)] = record
    return record


def validate_pending_confirm_with_target(context, action, idx, tail,
                                         consume=True):
    """校验一次确认：返回 (ok, error_text, target_id)。

    与 validate_pending_confirm 同一套校验（记录存在、未超 TTL、
    尾码与记录里的完整目标末 8 位一致），区别是校验通过时把记录
    里的完整 target_id 一并返回，供执行分支把解析出的目标 OCID /
    指纹与“当初确认的那个目标”再对一次（M-1，v2.29.2）：只靠尾码
    + idx 时，确认发出后列表漂移仍可能删错目标；执行分支拿到完整
    target_id 后按完整值比对，不一致直接拒绝。
    校验失败时 target_id 为 None；consume=True 时通过后删除记录
    （单次消费）。
    """
    pending = context.user_data.get("pending_confirms") or {}
    key = _pending_key(action, idx)
    record = pending.get(key)
    if record is None:
        return False, ("确认已过期或不存在，请重新打开列表再点一次删除"
                       "（确认只在发起后 10 分钟内有效，且只能用一次）。"), None
    created_at = record.get("created_at") or 0
    if time.time() - created_at > CONFIRM_TTL_SECONDS:
        pending.pop(key, None)
        return False, "确认已超时（超过 10 分钟），请重新打开列表再点一次删除。", None
    target_id = record.get("target_id") or ""
    if not target_id:
        return False, "确认记录缺少目标，请重新打开列表再点一次删除。", None
    expected = confirm_target_tail(target_id)
    if not tail or tail != expected:
        return False, ("确认目标与发起时不一致（列表可能已变化），"
                       "已拒绝执行；请重新打开列表再点一次删除。"), None
    if consume:
        pending.pop(key, None)
    return True, None, target_id


def validate_pending_confirm(context, action, idx, tail, consume=True):
    """校验一次确认：返回 (ok, error_text)。

    consume=True 时校验通过后删除记录（单次消费，重放同一回调
    会因“记录不存在”被拒）；consume=False 时只检查不删除（供
    二次认证前置检查用：先确认绑定有效再问密码，真正执行时再
    消费——否则用户输完密码回来记录已被消费掉）。
    失败时记录保留（调用方提示后用户可重新发起确认；超 TTL 的
    记录在失败时一并清理）。
    校验项：记录存在、未超 CONFIRM_TTL_SECONDS、尾码与记录里的
    完整目标末 8 位一致（记录无目标视为登记错误，直接拒绝）。
    需要执行分支再比对完整目标时，用
    validate_pending_confirm_with_target（M-1）。
    """
    ok, error, _target = validate_pending_confirm_with_target(
        context, action, idx, tail, consume=consume)
    return ok, error


def is_reauth_valid(context, now=None):
    """二次认证是否在有效期内（通过后 REAUTH_TTL_SECONDS 内有效）。"""
    until = context.user_data.get("bot_reauth_until") or 0
    return (now or time.time()) < until


def mark_reauth_valid(context, now=None):
    """标记二次认证通过：REAUTH_TTL_SECONDS 内同类删除不再要求密码。"""
    context.user_data["bot_reauth_until"] = (
        (now or time.time()) + REAUTH_TTL_SECONDS)


def admin_password_hash_configured():
    """面板管理员密码哈希是否已配置（二次认证可用性的前置检查）。"""
    return bool(_admin_password_hash())


def verify_admin_password(password):
    """用面板管理员密码哈希校验明文密码（复用 web.auth.verify_password）。

    哈希来源：进程环境变量 MBOT_WEB_PASSWORD_HASH，读不到时再读
    env 文件（web.config.ENV_FILE）里的同一项——机器人进程的
    systemd EnvironmentFile 与面板是同一份 env 文件。
    未配置哈希时返回 False（调用方按“未配置，无法二次认证”拒绝，
    不静默放行）。
    """
    if not password:
        return False
    try:
        from web.auth import verify_password
    except Exception as exc:  # noqa: BLE001 - web.auth 不可用时 fail-closed
        logger.warning("二次认证不可用（web.auth 导入失败：%s）", exc)
        return False
    stored_hash = _admin_password_hash()
    if not stored_hash:
        logger.warning("二次认证失败：面板管理员密码哈希未配置")
        return False
    return verify_password(password, stored_hash)


def _admin_password_hash():
    """取面板管理员密码哈希：环境变量优先，其次 env 文件。"""
    import os

    value = os.environ.get("MBOT_WEB_PASSWORD_HASH", "").strip()
    if value:
        return value
    try:
        from web import config as web_config
        admin_hash = getattr(web_config, "ADMIN_PASSWORD_HASH", "") or ""
        if admin_hash:
            return admin_hash
        env_file = web_config.ENV_FILE
    except Exception:  # noqa: BLE001 - web.config 不可用时回退默认路径
        import os as _os
        env_file = _os.path.join(
            _os.path.dirname(_os.path.dirname(
                _os.path.abspath(__file__))), ".rbot-clone.env")
    try:
        with open(env_file, encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if line.startswith("MBOT_WEB_PASSWORD_HASH="):
                    return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        return ""
    return ""
