#!/usr/bin/env python3
"""IAM 用户与 API 密钥管理（oci iam user ...）。

配置区在文件顶端。调用方（Telegram 机器人）应在用户确认后才调
写操作；删除用户、删除 API 密钥均不可逆。

注意：
  - 用户名（name）不可改：OCI 的 UpdateUser API 只接受 description /
    email / tags 等字段，`oci iam user update` 没有 --name 选项
    （CLI 3.96.3 --help 实测）；改名只能删用户重建。
  - update / delete / api-key delete 都带 --force：不带时 OCI CLI
    会交互确认，subprocess 无 stdin 应答会挂到超时（2026-11-23
    真实验证：不加 --force 超时 120 秒）。
  - 本模块不读取已有的 OCI API 私钥；新 API 私钥只在权限 0700 的
    临时目录生成，权限 0600，读取后交给调用方一次性交付，绝不写日志。
  - get_profile_user_id / get_profile_api_fingerprint 只读配置文件中的
    user / fingerprint 字段，不读取 key_file 指向的私钥文件。
"""

import configparser
import datetime
import logging
import os
import json
import re
import subprocess
import tempfile

from oci.client import resolve_oci_config_path
from oci.iam_auth import resolve_actor_ocid
from oci.iam_authz import (
    ACTION_ADD_TO_GROUP,
    ACTION_CREATE_ADMIN,
    ACTION_CREATE_API_KEY,
    ACTION_CREATE_BOT_USER,
    ACTION_CREATE_LOW_PRIV_USER,
    ACTION_CREATE_USER,
    ACTION_DELETE_API_KEY,
    ACTION_DELETE_GROUP,
    ACTION_DELETE_MFA,
    ACTION_DELETE_POLICY,
    ACTION_DELETE_USER,
    ACTION_LIST_API_KEYS,
    ACTION_MANAGE_POLICY,
    ACTION_REMOVE_FROM_GROUP,
    ACTION_RESET_PASSWORD,
    ACTION_UPDATE_USER,
    ACTION_UPLOAD_API_KEY,
    authorize_iam_action,
)
from oci.iam_roles import ROLE_BOT_API, ROLE_IAM_ADMIN, ROLE_READONLY, set_role
from oci.protected_admins import (
    ProtectedAdminError,
    load_protected_admin_ocids,
    require_not_protected_admin,
    short_ocid,
)

logger = logging.getLogger(__name__)

# ================= 配置区（改这里） =================
# OCI CLI config file path: use oci/client.py's unified resolution (MBOT_OCI_CONFIG_FILE > OCI_CLI_CONFIG_FILE > ~/oci_config > ~/.oci/config). OCI CLI 配置文件路径：用 oci/client.py 的统一解析（MBOT_OCI_CONFIG_FILE > OCI_CLI_CONFIG_FILE > ~/oci_config > ~/.oci/config）。
# Max user description length (OCI caps at 255 chars). 用户描述最大长度（OCI 限制 255 字符）。
MAX_DESCRIPTION_LEN = 255
# Tenancy admin group name (OCI default; created with every tenancy). 租户管理员组名（OCI 默认组，每个租户创建时自带）。
ADMIN_GROUP_NAME = "Administrators"
# =====================================================


def _today_date():
    """当天日期（YYYY-MM-DD），用于策略更新时补 version-date。"""
    return datetime.date.today().isoformat()


def _extract_data(result):
    """从 cli.run() 的返回值里取出 data 字段（兼容直接返回的情况）。"""
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def _extract_list(result):
    """取出列表型接口的 data 列表。

    空列表时 OCI CLI 只返回 {"opc-total-items": "0"}，没有 data
    字段——此时必须返回 []，不能把 dict 本身当列表迭代（迭代 dict
    取到的是 key 字符串，下游 .get() 会报 AttributeError，实测
    2026-01-01 触发过 /api/email/senders 500）。
    """
    if isinstance(result, dict):
        data = result.get("data")
        return data if isinstance(data, list) else []
    if isinstance(result, list):
        return result
    return []


def _authorize_core(caller_ocid, action, target_user_id=None, profile=None,
                    group_name=None, is_admin_group=False,
                    protected_ocids=None, allow_empty_bootstrap=False, roles=None):
    """核心函数第二道校验：统一走 authorize_iam_action。

    入口层（Web / Bot / MCP）必须传调用方身份（caller_ocid 或
    profile）；直接调核心函数且不传身份时，authorize 按“未知调用方”
    处理：受保护名单为空（引导期）时放行，非空时按只读拒绝
    （fail-closed）。不要为了兼容旧调用而跳过这道校验——跳过就
    等于给直接调函数的路留了后门。
    """
    return authorize_iam_action(
        caller_ocid, action, target_user_id, profile=profile,
        group_name=group_name, is_admin_group=is_admin_group,
        protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)


def create_user(cli, compartment_id, name, email, description=None,
                caller_ocid=None, profile=None, protected_ocids=None, allow_empty_bootstrap=False,
                roles=None):
    """创建 IAM 用户。

    对应命令：oci iam user create --compartment-id <租户 OCID>
              --name <用户名> --email <邮箱> [--description <描述>]

    compartment_id 传 tenancy OCID（IAM 用户属于租户，不属于子
    compartment）。创建后用户没有控制台密码，需另行设置临时密码
    （`oci iam user create-or-reset-ui-password` 或控制台）。
    返回新建用户的字典（id / name / email / lifecycle-state 等）。

    第二道校验（P0）：先走 authorize_iam_action（动作 create_user），
    只读与 Bot API 角色不能建用户；入口层必须传 caller_ocid
    （当前 profile 的 API 用户 OCID）。注意：本函数只建用户，
    不加任何组——建高级管理员走 create_user_in_admin_group()。
    """
    _authorize_core(caller_ocid, ACTION_CREATE_USER, None, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    args = ["iam", "user", "create",
            "--compartment-id", compartment_id,
            "--name", name]
    if email:
        args += ["--email", email]
    # OCI 要求 description 非空。Web 表单允许备注留空，Bot 端也可能
    # 不提供备注；此时生成稳定默认值，避免 InvalidParameter。
    # （--description 是 CLI 必填参数，但服务端拒绝空字符串；
    # CLI 帮助里“可以为空”是错的，实测服务端报 description must
    # not be blank。）
    safe_description = (str(description).strip()
                        if description is not None else "")
    if not safe_description:
        safe_description = f"Managed by M_Bot: {name}"[:400]
    if len(safe_description) > 400:
        raise ValueError("用户描述不能超过 400 个字符")
    args += ["--description", safe_description,
             "--wait-for-state", "ACTIVE",
             "--wait-interval-seconds", "2",
             "--max-wait-seconds", "60"]
    return _extract_data(cli.run(args, timeout=90)) or {}


def get_group_id_by_name(cli, compartment_id, group_name):
    """按名字找 IAM 组，返回组 OCID（找不到返回 None，SDK 直调）。"""
    for group in cli.sdk_list_groups(compartment_id) or []:
        if group.get("name") == group_name:
            return group.get("id")
    return None


def is_last_admin(cli, tenancy_id, user_id):
    """目标用户是不是租户里最后一个管理员。

    管理员 = Administrators 组成员。OCI 本身不拦删最后一个管理员
    （删完整个租户就没人能管了，只能找 Oracle 支持恢复），所以
    M_Bot 在这里拦：目标用户不在 Administrators 组里、或组里还有
    其他成员时返回 False；组里只剩目标用户一人时返回 True，调用方
    应拒绝删除。

    fail-closed（P0）：以下情况一律抛 RuntimeError，绝不返回 False
    放行——查不到管理员状态，就不能证明“删了还有人管”：
      - Administrators 组查不到（组不存在、组列表查询失败/超时）；
      - 组成员查询失败/超时、返回的不是列表；
      - 任一成员记录缺 user-id（组信息不全，无法数清人数）。
    调用方（Web / Bot 删除入口）必须把 RuntimeError 当成“拒绝删除”
    处理，向用户说明“无法确认是否为最后一名管理员，已拒绝删除”，
    而不是当成“不是最后管理员”继续删。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    try:
        group_id = get_group_id_by_name(cli, tenancy_id, ADMIN_GROUP_NAME)
    except Exception as exc:  # noqa: BLE001 - 查询失败即拒绝删除
        raise RuntimeError(
            "无法确认目标用户是否为最后一名管理员：查询 "
            "Administrators 组失败（%s），已拒绝删除；请稍后重试，或在 "
            "OCI 控制台操作。" % type(exc).__name__) from exc
    if not group_id:
        raise RuntimeError(
            "无法确认目标用户是否为最后一名管理员：租户下找不到 "
            "Administrators 组，已拒绝删除；请在 OCI 控制台核查组是否"
            "存在后再操作。")
    try:
        # ChatGPT 审计第 1 批（v2.29.2）：去掉 `or []`——SDK 返回 None
        # 时绝不能转成空列表，否则下面的 isinstance 检查成死代码、
        # 本函数会返回 False（不是最后管理员）放行删除。None / 非列表
        # 一律由下面的 isinstance 分支抛 RuntimeError 拒绝；只有 OCI
        # 明确返回空列表才认定无成员。
        members = cli.sdk_list_group_users(tenancy_id, group_id)
    except Exception as exc:  # noqa: BLE001 - 查询失败即拒绝删除
        raise RuntimeError(
            "无法确认目标用户是否为最后一名管理员：查询 "
            "Administrators 组成员失败（%s），已拒绝删除；请稍后重试，"
            "或在 OCI 控制台操作。" % type(exc).__name__) from exc
    if not isinstance(members, list):
        raise RuntimeError(
            "无法确认目标用户是否为最后一名管理员：Administrators 组"
            "成员返回格式异常，已拒绝删除。")
    # sdk_list_group_users 返回的是成员关系（UserGroupMembership），
    # 用户 OCID 在 user-id 键里（id 是成员关系本身的 OCID）。
    member_ids = []
    for member in members:
        if not isinstance(member, dict) or not member.get("user-id"):
            raise RuntimeError(
                "无法确认目标用户是否为最后一名管理员：Administrators "
                "组成员信息不全（有成员缺 user-id），已拒绝删除。")
        member_ids.append(member.get("user-id"))
    return user_id in member_ids and len(member_ids) == 1


def verify_user_exists_for_delete(cli, tenancy_id, user_id):
    """删前重新从 OCI 查目标用户（fail-closed）。

    返回目标用户的最新字典。目标不存在、用户列表查询失败/超时、
    返回格式异常时抛 RuntimeError——调用方必须拒绝删除，而不是
    凭 Telegram / 面板缓存的旧列表继续删（缓存可能过期、被篡改，
    或目标已被加进受保护名单）。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    try:
        users = cli.sdk_list_users(tenancy_id) or []
    except Exception as exc:  # noqa: BLE001 - 查询失败即拒绝删除
        raise RuntimeError(
            "无法从 OCI 重新确认目标用户（查询用户列表失败：%s），"
            "已拒绝删除；请稍后重试，或在 OCI 控制台操作。"
            % type(exc).__name__) from exc
    if not isinstance(users, list):
        raise RuntimeError(
            "无法从 OCI 重新确认目标用户（用户列表返回格式异常），"
            "已拒绝删除。")
    target = next((u for u in users
                   if isinstance(u, dict) and u.get("id") == user_id),
                  None)
    if target is None:
        raise RuntimeError(
            "目标用户在 OCI 里已不存在（可能已被删除），已取消删除；"
            "请重新打开用户列表。")
    return target


def _guard_target_not_protected(user_id, protected_ocids=None, allow_empty_bootstrap=False):
    """删/改/建凭据前统一校验目标：受保护的高级管理员一律拒绝。

    只按目标用户 OCID 判断（不看名字，防重命名/同名绕过），不看
    调用方是谁（见 oci/protected_admins.py 的说明）。调用方应在
    报错里只看到 OCID 末 4 位。
    """
    try:
        require_not_protected_admin(user_id, protected_ocids)
    except ProtectedAdminError:
        logger.warning("拒绝操作受保护账号 …%s",
                       short_ocid(user_id)[1:])
        raise


def _guard_admin_group_destination(group_name, caller_ocid=None,
                                   protected_ocids=None, allow_empty_bootstrap=False, roles=None):
    """目标组是 Administrators 时，只有超级管理员可以加人。

    统一走 oci/iam_authz.py 的 authorize_iam_action（动作
    add_to_group + is_admin_group=True）：名单为空（引导期）时放行
    并记警告；名单非空且调用方不是超级管理员时拒绝——这是防自我
    提权的关键一环：低权用户不能把自己或别人加进管理员组间接
    拿到高级权限。
    """
    if not isinstance(group_name, str):
        return
    if group_name.strip() != ADMIN_GROUP_NAME:
        return
    authorize_iam_action(caller_ocid, ACTION_ADD_TO_GROUP, None,
                         group_name=group_name, is_admin_group=True,
                         protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)


def add_user_to_group(cli, user_id, group_id, group_name=None,
                      tenancy_id=None, caller_ocid=None,
                      protected_ocids=None, allow_empty_bootstrap=False, roles=None, profile=None):
    """把 IAM 用户加进组。

    对应命令：oci iam group add-user --user-id <用户 OCID>
              --group-id <组 OCID>。

    保护（P0）：
      - 目标用户是受保护账号时拒绝（任何组都不行）；
      - 先按组 OCID 向 OCI 解析真实组名再授权（F1，v2.29.1；M1，
        v2.29.2）：传入的 group_name 只作比对，与 OCI 真实组名不
        一致时直接拒绝；授权与管理员组守卫一律用解析出的真实组名，
        不用传入名（否则谎报 group_name 就能把 Administrators 组
        伪装成普通组绕过 super_admin 限制）。tenancy_id 与 profile
        都解析不出租户时组名确认不了，一律拒绝（不再退回传入名、
        不再因保护名单为空就放行，与移出组同款 fail-closed）。
      - 统一授权 authorize_iam_action（动作 add_to_group）：
        只读与 Bot API 角色不能加组（任何组都不行）；目标组是
        Administrators 时只有超级管理员可以加人（防自我提权）。
    """
    # 组名必须先确认再授权：tenancy_id 可用时一律向 OCI 查真实组名，
    # 传入名只作比对（不一致时 _resolve_group_name 直接拒绝）；
    # tenancy_id 没给时按 profile 试着解析租户再查；仍查不到时
    # 直接拒绝（M1，v2.29.2：不再退回传入名，调用方没给 tenancy
    # 就没法核对，fail-closed）。
    resolved_name = _resolve_group_name(cli, tenancy_id, group_id,
                                        group_name)
    resolved_tenancy = tenancy_id
    if resolved_name is None and tenancy_id is None and profile:
        resolved_tenancy = get_profile_tenancy_id(profile)
        if resolved_tenancy:
            resolved_name = _resolve_group_name(cli, resolved_tenancy,
                                                group_id, group_name)
    if resolved_name is None and resolved_tenancy:
        # tenancy 能解析但组名确认不了（组不存在或组列表查询失败）：
        # 不按普通组放行——不知道目标组是不是 Administrators 就没法
        # 在授权里卡 super_admin 限制（与移出组同款 fail-closed）。
        raise ValueError(
            "无法确认目标组（租户下找不到该组，或组列表查询失败），"
            "已拒绝加组。")
    if resolved_name is None:
        # M1（v2.29.2）：tenancy 与 profile 都解析不到、组名确认
        # 不了时一律拒绝——删掉旧的“保护名单为空（bootstrap 态）时
        # 直接放行调 OCI 加组”分支，与 remove_user_from_group 的
        # 严格分支对齐。不知道目标组是不是 Administrators，就没法
        # 在授权里卡 super_admin 限制。
        raise ValueError(
            "无法确认目标组（请传入 tenancy_id，或传入能解析出租户"
            "的 profile），已拒绝加组。")
    _authorize_core(caller_ocid, ACTION_ADD_TO_GROUP, user_id, profile,
                    group_name=resolved_name,
                    is_admin_group=(resolved_name == ADMIN_GROUP_NAME),
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    ocids = (protected_ocids if protected_ocids is not None
             else load_protected_admin_ocids())
    if ocids:
        if resolved_name is None:
            raise ProtectedAdminError(
                "无法确认目标组是否为 Administrators 组（名单非空时不"
                "敢放行），已拒绝加组；请传入 group_name 或 tenancy_id。")
        _guard_admin_group_destination(resolved_name, caller_ocid, ocids,
                                       roles=roles)
    return cli.run(["iam", "group", "add-user",
                    "--user-id", user_id, "--group-id", group_id])


def _resolve_group_name(cli, tenancy_id, group_id, group_name=None):
    """按组 OCID 向 OCI 查真实组名（F1，v2.29.1）。

    tenancy_id 可用时一律以 OCI 返回的组名为准：调用方传入的
    group_name 只作比对——与 OCI 真实组名不一致时直接拒绝
    （ValueError），绝不静默覆盖、也不拿传入名去做授权判定
    （否则传 group_id=Administrators OCID + group_name="Developers"
    就能把管理员组伪装成普通组，绕过 super_admin 限制）。
    tenancy_id 不可用时无法向 OCI 核对，返回 None、由调用方
    fail-closed（M1，v2.29.2：不再退回旧行为用传入名；传入的
    group_name 绝不能作为授权判定的依据——谎报
    group_name="Developers" + group_id=Administrators 的 OCID
    就能把管理员组伪装成普通组，绕过 super_admin 限制）。
    组查不到 / 查询失败时返回 None。
    """
    claimed = (group_name.strip()
               if isinstance(group_name, str) and group_name.strip()
               else None)
    if not tenancy_id:
        return None
    try:
        groups = cli.sdk_list_groups(tenancy_id) or []
    except Exception:  # noqa: BLE001 - 查不到组名时返回 None，调用方 fail-closed
        return None
    match = next((g for g in groups if g.get("id") == group_id), None)
    real_name = match.get("name") if match else None
    if real_name is None:
        return None
    if claimed is not None and claimed != real_name:
        raise ValueError(
            "传入的组名（%s）与 OCI 上该组的真实组名（%s）不一致，"
            "已拒绝操作；组名以 OCI 为准，请不要手动传 group_name。"
            % (claimed, real_name))
    return real_name


def list_groups(cli, tenancy_id, caller_ocid=None, protected_ocids=None, allow_empty_bootstrap=False,
                roles=None, profile=None):
    """列出租户下的 IAM 组（SDK 直调，供删组/移出组界面选目标）。

    只做列表，不做授权分流：调用方（Web 路由 / Bot 回调）先按
    动作授权（删组入口只对 super_admin 渲染与放行），本函数不
    再重复鉴权——组名本身不含敏感信息。
    """
    if not tenancy_id or not isinstance(tenancy_id, str):
        raise ValueError("tenancy_id 不能为空")
    return cli.sdk_list_groups(tenancy_id) or []


def list_policies(cli, tenancy_id, caller_ocid=None, protected_ocids=None, allow_empty_bootstrap=False,
                  roles=None, profile=None):
    """列出租户下的 IAM Policy（CLI list，供删 Policy 界面选目标）。

    与 list_groups 同款：只做列表，授权由调用方入口按动作做
    （删 Policy 只对 super_admin 开放）。
    """
    if not tenancy_id or not isinstance(tenancy_id, str):
        raise ValueError("tenancy_id 不能为空")
    return _extract_list(cli.run([
        "iam", "policy", "list", "--compartment-id", tenancy_id, "--all"]))


def list_user_groups(cli, user_id, caller_ocid=None, protected_ocids=None, allow_empty_bootstrap=False,
                     roles=None, profile=None):
    """列出某用户所在的 IAM 组（供移出组界面选目标）。

    对应命令：oci iam user list-groups --user-id <用户 OCID>。
    目标是受保护账号时拒绝（任何人都不能在 M_Bot 里翻受保护账号
    的组成员关系，与列表过滤同款保护）。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _guard_target_not_protected(user_id, protected_ocids)
    return _extract_list(cli.run([
        "iam", "user", "list-groups", "--user-id", user_id]))


def remove_user_from_group(cli, user_id, group_id, group_name=None,
                           tenancy_id=None, caller_ocid=None,
                           protected_ocids=None, allow_empty_bootstrap=False, roles=None, profile=None):
    """把 IAM 用户移出组（L15，v2.29.0 新增）。

    对应命令：oci iam user remove-from-group --user-id <用户 OCID>
              --group-id <组 OCID>。

    保护（与 add_user_to_group 对称，缺一不可）：
      - 目标用户是受保护账号时拒绝（任何组都不行）；
      - 统一授权 remove_from_group：只读与 Bot API 角色不能移出；
        目标组是 Administrators 时只有超级管理员可以移出
        （见 oci/iam_authz.py 的管理员组目标分支）；
      - 目标组是 Administrators 时还要过最后管理员检查：目标是
        租户最后一个管理员时拒绝（与 delete_user 同款 fail-closed：
        组查不到 / 成员查不到 / 信息不全时抛错拒绝，不按“不是
        最后管理员”放行；tenancy_id 解析不到时也拒绝）；
      - 调用方不能把自己移出 Administrators 组（自毁管理入口，
        请去 OCI 控制台操作）。
    group_name 没传且给了 tenancy_id 时按组 OCID 查名字；两者都
    没给且名单非空时无法确认目标组，为安全拒绝（与加组同款）。
    F1（v2.29.1）：tenancy_id 可用时传入的 group_name 只作比对，
    与 OCI 真实组名不一致时 _resolve_group_name 直接拒绝，绝不
    拿传入名做授权判定。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if not group_id or not isinstance(group_id, str):
        raise ValueError("group_id 不能为空")
    # 组名必须先确认再授权：没传 group_name 时按组 OCID 查（需要
    # tenancy_id 或能解析出 tenancy 的 profile）；查不到、或两者
    # 都没给时直接拒绝——不知道目标组是不是 Administrators，就没法
    # 在授权里卡“只有 super_admin 能动管理员组”这一项（先授权后
    # 解析会让低权调用方只传 group_id 就绕过管理员组限制）。
    resolved_name = _resolve_group_name(cli, tenancy_id, group_id,
                                        group_name)
    if resolved_name is None:
        resolved_tenancy = tenancy_id
        if not resolved_tenancy and profile:
            resolved_tenancy = get_profile_tenancy_id(profile)
        if resolved_tenancy:
            resolved_name = _resolve_group_name(cli, resolved_tenancy,
                                                group_id, group_name)
    if resolved_name is None:
        raise ValueError(
            "无法确认目标组（请传入 group_name 或 tenancy_id），"
            "已拒绝移出组。")
    _authorize_core(caller_ocid, ACTION_REMOVE_FROM_GROUP, user_id, profile,
                    group_name=resolved_name,
                    is_admin_group=(resolved_name == ADMIN_GROUP_NAME),
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    if resolved_name == ADMIN_GROUP_NAME:
        # ChatGPT 审计第 1 批（v2.29.2）：自己移出 Administrators
        # 的保护不能依赖 caller_ocid 显式传入——旧代码
        # `if caller_ocid and user_id == caller_ocid` 在
        # caller_ocid=None 时直接跳过自查。核心层在这里统一解析
        # 真实调用者 OCID（显式传入优先，否则按 profile 读 OCI
        # 配置文件）；解析不到时直接拒绝移出（fail-closed），
        # Web / Bot / 直接调用走同一保护。
        effective_caller = (
            caller_ocid.strip()
            if isinstance(caller_ocid, str) and caller_ocid.strip()
            else None)
        if not effective_caller and profile:
            effective_caller = get_profile_user_id(profile)
        if not effective_caller:
            raise ValueError(
                "无法确认调用方身份，已拒绝把用户移出 Administrators "
                "组：请传入 caller_ocid，或传入能解析出调用方身份的 "
                "profile，否则无法确认是不是在移出自己。")
        if user_id == effective_caller:
            raise ValueError(
                "不能把自己移出 Administrators 组（移出后当前账号立刻"
                "失去管理员权限）；请去 OCI 控制台操作，或换一个管理员"
                "账号来移出。")
        resolved_tenancy = tenancy_id
        if not resolved_tenancy and profile:
            resolved_tenancy = get_profile_tenancy_id(profile)
        if not resolved_tenancy:
            raise RuntimeError(
                "无法确认租户，移出组已被拒绝：从 Administrators 组移出"
                "用户需要 tenancy_id（或能解析出 tenancy 的 profile），"
                "没有租户就没法做最后管理员检查。")
        if is_last_admin(cli, resolved_tenancy, user_id):
            raise RuntimeError(
                "不能把该用户移出 Administrators 组：它是租户里最后一"
                "个管理员（组里只剩它一人），移出后整个租户就没人能管了。"
                "请先把另一个用户加进 Administrators 组，再移出它。")
    return cli.run(["iam", "user", "remove-from-group",
                    "--user-id", user_id, "--group-id", group_id])


def delete_policy(cli, tenancy_id, policy_id, caller_ocid=None,
                  protected_ocids=None, allow_empty_bootstrap=False, roles=None, profile=None):
    """删除 IAM Policy（L15，v2.29.0 新增）。

    对应命令：oci iam policy delete --policy-id <OCID> --force。

    删 Policy 能直接改租户权限面，所以只允许 super_admin（角色
    矩阵里 ACTION_DELETE_POLICY 不在 iam_admin 允许集里，见
    oci/iam_authz.py）。删前先查租户下确有该 Policy（查不到拒绝，
    不把 OCI 的 NotFound 原样透给调用方当成功）；删除不可逆。
    """
    if not policy_id or not isinstance(policy_id, str):
        raise ValueError("policy_id 不能为空")
    if not tenancy_id or not isinstance(tenancy_id, str):
        raise ValueError("tenancy_id 不能为空")
    _authorize_core(caller_ocid, ACTION_DELETE_POLICY, None, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    policies = _extract_list(cli.run([
        "iam", "policy", "list", "--compartment-id", tenancy_id, "--all"]))
    policy = next((item for item in policies
                   if item.get("id") == policy_id), None)
    if policy is None:
        raise ValueError("租户下找不到该 Policy（可能已被删除）。")
    logger.warning("删除 IAM Policy：%s（…%s）",
                   policy.get("name") or "?",
                   short_ocid(policy_id)[1:])
    return cli.run(["iam", "policy", "delete",
                    "--policy-id", policy_id, "--force"])


def delete_group(cli, tenancy_id, group_id, caller_ocid=None,
                 protected_ocids=None, allow_empty_bootstrap=False, roles=None, profile=None):
    """删除 IAM 组（L15，v2.29.0 新增）。

    对应命令：oci iam group delete --group-id <OCID> --force。

    只允许 super_admin（ACTION_DELETE_GROUP 不在 iam_admin 允许集里）。
    fail-closed：
      - Administrators 组永远不许在 M_Bot 里删（它是租户的内置
        管理员组，删了等于拆掉整个管理面；请去 OCI 控制台操作）；
      - 组里还有成员时拒绝（先把成员逐个移出再删组）；
      - 组成员查不到 / 组查不到时拒绝，不按“空组”放行。
    并发说明（v2.29.1 F4）：本函数“查成员为空 -> 删除”是查后删，
    与 OCI 服务端之间仍有窗口；但 OCI 服务端本身拒绝删除非空组
    （已核实：OCI CLI 文档 `oci iam group delete` 写明 "The group
    must be empty."，OCI 控制台《Managing Groups》同样写明 "You
    can delete a group, but only if the group is empty."），所以窗口
    最坏的结果只是 OCI 拒绝本次删除，绝不会把检查通过后新加了成员
    的组删掉；本函数的成员检查是纵深防御（提前给中文提示、避免把
    OCI 报错原样透给前端）。Web 路由层另用 _DELETE_USER_LOCK
    （跨进程锁）把“删组 / 删 Policy”与“删用户 / 移出组”串行化，
    避免同一面板的并发请求互相干扰。
    """
    if not group_id or not isinstance(group_id, str):
        raise ValueError("group_id 不能为空")
    if not tenancy_id or not isinstance(tenancy_id, str):
        raise ValueError("tenancy_id 不能为空")
    _authorize_core(caller_ocid, ACTION_DELETE_GROUP, None, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    groups = cli.sdk_list_groups(tenancy_id) or []
    group = next((g for g in groups if g.get("id") == group_id), None)
    if group is None:
        raise ValueError("租户下找不到该组（可能已被删除）。")
    if group.get("name") == ADMIN_GROUP_NAME:
        raise ValueError(
            "Administrators 组不能在 M_Bot 里删除（它是租户的内置管理"
            "员组）；请去 OCI 控制台操作。")
    try:
        # ChatGPT 审计第 1 批（v2.29.2）：同 is_last_admin，去掉
        # `or []`——SDK 返回 None 时绝不能转成空列表，否则下面的
        # isinstance 检查成死代码、本函数会认为组为空继续删。
        # None / 非列表一律由下面的 isinstance 分支抛 RuntimeError
        # 拒绝；只有 OCI 明确返回空列表才认定组为空。
        members = cli.sdk_list_group_users(tenancy_id, group_id)
    except Exception as exc:  # noqa: BLE001 - 查不到成员时拒绝删除
        raise RuntimeError(
            "无法确认该组是否还有成员（查询组成员失败），已拒绝删除；"
            "请稍后重试，或在 OCI 控制台操作。") from exc
    if not isinstance(members, list):
        raise RuntimeError(
            "无法确认该组是否还有成员（成员返回格式异常），已拒绝删除。")
    if members:
        raise ValueError(
            "该组里还有 %d 名成员，请先把成员逐个移出再删除组。"
            % len(members))
    logger.warning("删除 IAM 组：%s（…%s）",
                   group.get("name") or "?",
                   short_ocid(group_id)[1:])
    return cli.run(["iam", "group", "delete",
                    "--group-id", group_id, "--force"])


def create_user_in_admin_group(cli, tenancy_id, name, email,
                               description=None, caller_ocid=None,
                               protected_ocids=None, allow_empty_bootstrap=False):
    """创建用户并加进 Administrators 组（最高管理权限）。

    保护（P0）：新建高级管理员走统一授权 authorize_iam_action
    （动作 create_admin）：只有超级管理员可以新建管理员；名单为
    空（引导期）时放行并记警告。低权调用方请走
    create_low_privilege_user() 建低权用户，不要调这个函数。

    返回 {"user": 用户字典, "group_id": 组 OCID|None,
          "group_error": str|None}。组不存在或加组失败时用户已创建，
    group_id 为 None 且 group_error 说明原因；调用方应如实汇报
    （用户在列表可见，可手动加组或删除），不要静默吞掉、也不要
    回滚删用户。
    """
    authorize_iam_action(caller_ocid, ACTION_CREATE_ADMIN, None,
                         protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    user = create_user(cli, tenancy_id, name, email, description,
                       caller_ocid=caller_ocid,
                       protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    user_id = (user or {}).get("id") or ""
    group_id = None
    group_error = None
    try:
        group_id = get_group_id_by_name(cli, tenancy_id, ADMIN_GROUP_NAME)
        if not group_id:
            group_error = "租户下找不到 Administrators 组"
        else:
            add_user_to_group(cli, user_id, group_id,
                              group_name=ADMIN_GROUP_NAME,
                              tenancy_id=tenancy_id,
                              caller_ocid=caller_ocid,
                              protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    except Exception as exc:  # noqa: BLE001 - 加组失败不回滚用户
        group_id = None
        group_error = str(exc)
    return {"user": user, "group_id": group_id,
            "group_error": group_error}


def update_user(cli, user_id, description=None, email=None,
                protected_ocids=None, allow_empty_bootstrap=False, caller_ocid=None, profile=None,
                roles=None):
    """更新 IAM 用户的描述 / 邮箱。

    对应命令：oci iam user update --user-id <OCID>
              [--description <描述>] [--email <邮箱>] --force

    注意：
      - description 与 email 至少传一个，否则直接抛 ValueError。
      - description 超过 255 字符时抛 ValueError，不调 OCI。
      - 邮箱格式由调用方校验（tgbot 用 oci.email.is_valid_email）。
      - 保护（P0）：目标是受保护账号时拒绝。OCI 没有改用户名
        的接口（UpdateUser 不接受 name），所谓“重命名”只能删了
        重建；删被本模块拦住，重建拿到的是新 OCID、不在名单里，
        所以改名绕不过 OCID 名单。
      - 第二道校验（P0）：先走 authorize_iam_action（动作
        update_user），只读与 Bot API 角色不能改用户；入口层
        必须传 caller_ocid。

    返回更新后的用户详情字典。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _authorize_core(caller_ocid, ACTION_UPDATE_USER, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    if description is None and email is None:
        raise ValueError("description 与 email 至少要传一个")
    if description is not None and len(description) > MAX_DESCRIPTION_LEN:
        raise ValueError(f"描述不能超过 {MAX_DESCRIPTION_LEN} 字符")
    args = ["iam", "user", "update", "--user-id", user_id]
    if description is not None:
        args += ["--description", description]
    if email is not None:
        args += ["--email", email]
    args += ["--force"]
    return _extract_data(cli.run(args))


def delete_user(cli, user_id, protected_ocids=None, allow_empty_bootstrap=False, caller_ocid=None,
                profile=None, roles=None, tenancy_id=None):
    """删除 IAM 用户（oci iam user delete --user-id <OCID> --force）。

    不可逆：删除用户会同时删除它的全部 API 密钥与 MFA 设备。
    调用方必须先二次确认，并禁止删除机器人当前正在用的 API 用户。

    删前核实（M1，2026-11-30 审计跟进）：本函数自己做，不再只
    靠调用方——
      - tenancy_id 没传时按 profile 解析（get_profile_tenancy_id）；
        两者都没有、解析不到时直接拒绝删除（fail-closed：没有租户
        就没法核实目标与管理员状态）；
      - verify_user_exists_for_delete()：删前重新从 OCI 查目标用户，
        查不到 / 目标不存在时拒绝；
      - is_last_admin()：目标是租户最后一个管理员时拒绝；查询失败
        时抛错，调用方必须拒绝删除（见 is_last_admin 的 fail-closed
        说明）。
    调用方（Web / Bot）保留各自的删前检查作为纵深防御，本函数
    是最后一道、不可绕过的检查：任何直接/新增调用方都过同一关。
    保护（P0）：目标是受保护账号时直接拒绝（只按 OCID 判断，
    同名的新用户不受影响）。
    第二道校验（P0）：先走 authorize_iam_action（动作 delete_user），
    只读与 Bot API 角色不能删用户；入口层必须传 caller_ocid。
    成功时 OCI CLI 无输出，本函数返回 None。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _authorize_core(caller_ocid, ACTION_DELETE_USER, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    resolved_tenancy = tenancy_id
    if not resolved_tenancy and profile:
        resolved_tenancy = get_profile_tenancy_id(profile)
    if not resolved_tenancy:
        raise RuntimeError(
            "无法确认租户，删除已被拒绝：delete_user 需要 tenancy_id"
            "（或能解析出 tenancy 的 profile），没有租户就没法做删前"
            "核实与最后管理员检查。")
    verify_user_exists_for_delete(cli, resolved_tenancy, user_id)
    if is_last_admin(cli, resolved_tenancy, user_id):
        raise RuntimeError(
            "不能删除该用户：它是租户里最后一个管理员"
            "（Administrators 组只剩它一人），删了整个租户就没人能管了。"
            "请先把另一个用户加进 Administrators 组，再删除它。")
    return cli.run(["iam", "user", "delete",
                    "--user-id", user_id, "--force"])


def list_api_keys(cli, user_id, caller_ocid=None, protected_ocids=None, allow_empty_bootstrap=False,
                  profile=None, roles=None):
    """列出某用户的 API 密钥（SDK 直调）。

    返回精简列表，每项含 fingerprint、lifecycle-state、time-created。
    公钥内容（key-value）不返回——展示不需要，少传敏感数据。
    保护（P0）：目标是受保护账号且调用方（caller_ocid，当前
    profile 的 API 用户）不是受保护账号时拒绝；调用方自己是受
    保护账号时可以看。
    第二道校验（P0）：一律先走 authorize_iam_action
    （动作 list_api_keys），Bot API 角色连列表都不许看。
    M2（2026-11-30 审计跟进）：caller_ocid=None 时直接拒绝
    （PermissionError，记告警），不再跳过全部校验读任意用户的
    Key——其他核心函数对未知调用方 fail-closed，这里是唯一例外，
    现与它们一致。调用方必须传身份（Web / Bot 入口都传）。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if caller_ocid is None:
        logger.warning("拒绝列出用户 …%s 的 API Key：未提供调用方身份",
                       short_ocid(user_id)[1:])
        raise PermissionError(
            "列出 API Key 必须提供调用方身份（caller_ocid），"
            "未知调用方一律拒绝。")
    _authorize_core(caller_ocid, ACTION_LIST_API_KEYS, user_id,
                    profile, protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap,
                    roles=roles)
    ocids = (protected_ocids if protected_ocids is not None
             else load_protected_admin_ocids())
    if (user_id.strip() in ocids
            and caller_ocid.strip() not in ocids):
        logger.warning("拒绝列出受保护账号 …%s 的 API Key",
                       short_ocid(user_id)[1:])
        raise ProtectedAdminError(
            "受保护的高级管理员账号的 API Key 只有高级管理员可见。")
    items = cli.sdk_list_api_keys(user_id) or []
    return [{
        "fingerprint": item.get("fingerprint"),
        "lifecycle-state": item.get("lifecycle-state"),
        "time-created": item.get("time-created"),
    } for item in items]


def delete_api_key(cli, user_id, fingerprint, protected_ocids=None, allow_empty_bootstrap=False,
                   caller_ocid=None, profile=None, roles=None):
    """删除某用户的 API 密钥。

    对应命令：oci iam user api-key delete --user-id <OCID>
              --fingerprint <指纹> --force

    不可逆：删除后用该密钥的 API 调用立即失效。
    保护（P0）：目标是受保护账号时拒绝。
    第二道校验（P0）：先走 authorize_iam_action（动作
    delete_api_key），只读与 Bot API 角色不能删 Key；入口层
    必须传 caller_ocid。
    成功时 OCI CLI 无输出，本函数返回 None。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if not fingerprint or not isinstance(fingerprint, str):
        raise ValueError("fingerprint 不能为空")
    _authorize_core(caller_ocid, ACTION_DELETE_API_KEY, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    return cli.run(["iam", "user", "api-key", "delete",
                    "--user-id", user_id,
                    "--fingerprint", fingerprint, "--force"])


def get_profile_user_id(profile="DEFAULT", config_path=None):
    """读 OCI 配置文件里某 profile 的 user OCID（即该 profile 的
    API 用户）。

    用途：删除用户前的安全检查——禁止删除机器人当前 profile
    正在用的 API 用户（删了机器人立即失联且无法自愈）。

    配置文件缺失 / profile 不存在 / 没有 user 字段时返回 None。
    只读 user 字段，不读 key_file、不碰私钥。

    注意 configparser 的坑：OCI 配置文件有 [DEFAULT] 段，
    configparser 默认把 DEFAULT 当特殊段处理，必须用
    default_section="__oci_no_defaults__" 才能正常读。

    实现：config_path 不传时委托给 oci/iam_auth.resolve_actor_ocid
    （唯一实现，避免两处各写一份）；传了 config_path（测试用）
    时走本地同款逻辑读指定文件。
    """
    if config_path is None:
        return resolve_actor_ocid(profile)
    path = config_path
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        read = parser.read(path)
    except (OSError, configparser.Error) as exc:
        logger.warning("OCI 配置文件读取失败：%s", exc)
        return None
    if not read:
        return None
    try:
        user_id = parser.get(profile, "user")
    except (configparser.NoSectionError, configparser.NoOptionError):
        return None
    return user_id.strip() or None

def create_or_reset_ui_password(cli, user_id, protected_ocids=None, allow_empty_bootstrap=False,
                                caller_ocid=None, profile=None,
                                roles=None):
    """为 IAM 用户生成/重置 OCI 控制台临时密码。只返回密码，不记录日志。

    保护（P0）：目标是受保护账号时拒绝——低权用户不能通过重置
    高级管理员的控制台密码接管账号。
    第二道校验（P0）：先走 authorize_iam_action（动作
    reset_password），只读与 Bot API 角色不能重置密码；入口层
    必须传 caller_ocid。

    OCI 的 NotAuthorizedOrNotFound 是刻意模糊化的响应，常见原因包括：
      - 当前 API 签名用户没有 tenancy 级管理用户凭据的权限；
      - 目标用户不存在、已停用，或不属于经典 IAM 控制台密码流程；
      - 租户使用 Identity Domains，密码重置应由身份域邮件流程完成。
    不把原始 ServiceError JSON、请求签名细节或请求 ID暴露给面板/机器人。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _authorize_core(caller_ocid, ACTION_RESET_PASSWORD, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    # OCI CLI 的真实命令路径为 iam user ui-password create-or-reset。
    try:
        result = cli.run(["iam", "user", "ui-password", "create-or-reset",
                          "--user-id", user_id])
    except Exception as exc:  # noqa: BLE001 - 翻译已知 OCI 错误再抛出
        text = str(exc)
        if "NotAuthorizedOrNotFound" in text:
            raise RuntimeError(
                "Oracle 拒绝了密码重置请求（NotAuthorizedOrNotFound）。"
                "请确认当前 API 用户属于 Administrators 组，或其所在组在根租户"
                "策略中具有 `Allow group <组名> to manage users in tenancy` 权限；"
                "仅有 compartment 权限不够。目标用户必须是 ACTIVE 且支持经典 "
                "IAM 控制台密码。若租户启用了 Identity Domains，请改用身份域"
                "中的“重置密码”，系统会向用户邮箱发送重置链接。"
                "此错误不能通过面板绕过 OCI 权限校验。") from exc
        if "IdcsConversionError" in text or "用户已停用" in text:
            raise RuntimeError(
                "Oracle 无法为该用户创建控制台临时密码。请检查用户是否为 "
                "ACTIVE，以及该用户是否由 Identity Domains 管理；身份域用户"
                "应通过身份域邮件重置流程处理。") from exc
        if "PATCH request failed" in text or "request failed" in text.lower():
            raise RuntimeError(
                "Oracle 身份服务未能完成密码重置请求。请检查账号主区域、"
                "API 签名密钥和网络代理；若其他 IAM 操作正常，请在 OCI 控制台"
                "检查该用户的登录类型/身份域，并稍后重试。") from exc
        raise RuntimeError(
            "OCI 控制台密码重置失败。请检查该用户状态、当前 API 用户的 "
            "tenancy 级 IAM 权限和账号主区域；服务器日志中保留了诊断信息。"
        ) from exc
    data = _extract_data(result) or {}
    if isinstance(data, dict):
        password = (data.get("password") or data.get("temporary-password")
                    or data.get("temporary_password"))
    else:
        password = None
    # 使用 Identity Domains 的租户可能通过邮件发送重置链接，而不是返回密码。
    return str(password) if password else None


def build_oci_config(profile_name, user_id, fingerprint, tenancy_id,
                     region):
    """拼一段可直接用的 OCI config 文本。

    新建用户/新增 API Key 后随私钥一起返回，前端展示为可下载的
    oci_config.txt，用户可直接粘贴到云账户页“添加租户”。key_file
    用 /root/oci_api_key.pem，与该页占位示例一致（机器人端用的是
    ~/.oci/oci_api_key.pem，那是另一条路）。
    """
    if not profile_name or not user_id or not fingerprint or not tenancy_id:
        raise ValueError("生成 OCI 配置缺少必要字段")
    lines = [
        f"[{profile_name}]",
        f"user={user_id}",
        f"fingerprint={fingerprint}",
        "key_file=/root/oci_api_key.pem",
        f"tenancy={tenancy_id}",
        f"region={region or 'ap-singapore-1'}",
    ]
    return "\n".join(lines) + "\n"


def create_api_key(cli, user_id, bits=2048, protected_ocids=None, allow_empty_bootstrap=False,
                   caller_ocid=None, profile=None, roles=None):
    """本机临时生成 RSA 私钥，上传公钥并返回 fingerprint + 私钥字节。

    私钥仅存在于权限 0700 的临时目录，读取后随 TemporaryDirectory 自动删除；
    不打印、不写入项目配置、不进入日志。调用方负责通过受控方式交付私钥。
    保护（P0）：目标是受保护账号时拒绝（先校验再生成密钥，避免
    白白生成一把随后要删的密钥）。
    第二道校验（P0）：先走 authorize_iam_action（动作
    create_api_key），只读与 Bot API 角色不能建 Key；入口层
    必须传 caller_ocid。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _authorize_core(caller_ocid, ACTION_CREATE_API_KEY, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    existing_keys = cli.sdk_list_api_keys(user_id) or []
    if len(existing_keys) >= 3:
        raise ValueError("该 OCI 用户已达到最多 3 个 API signing key 的上限，请先删除旧 Key。")
    if bits not in (2048, 3072, 4096):
        raise ValueError("RSA bits 只允许 2048、3072 或 4096")
    with tempfile.TemporaryDirectory(prefix="mbot-oci-key-") as tmp:
        os.chmod(tmp, 0o700)
        private_path = os.path.join(tmp, "oci_api_key.pem")
        public_path = os.path.join(tmp, "oci_api_key_public.pem")
        gen = subprocess.run(
            ["openssl", "genrsa", "-out", private_path, str(bits)],
            capture_output=True, text=True, timeout=30)
        if gen.returncode != 0:
            raise RuntimeError("生成 API 私钥失败：请确认服务器已安装 openssl。")
        os.chmod(private_path, 0o600)
        pub = subprocess.run(
            ["openssl", "rsa", "-pubout", "-in", private_path,
             "-out", public_path], capture_output=True, text=True, timeout=30)
        if pub.returncode != 0:
            raise RuntimeError("从私钥导出公钥失败。")
        os.chmod(public_path, 0o600)
        result = cli.run(["iam", "user", "api-key", "upload",
                          "--user-id", user_id,
                          "--key-file", public_path])
        data = _extract_data(result) or {}
        fingerprint = data.get("fingerprint") if isinstance(data, dict) else None
        if not fingerprint:
            raise RuntimeError("OCI 未返回 API Key fingerprint，密钥上传状态需检查。")
        with open(private_path, "rb") as f:
            private_key_pem = f.read()
    lifecycle_state = (data.get("lifecycle-state") or "CREATING"
                       if isinstance(data, dict) else "CREATING")
    return {"fingerprint": fingerprint, "private_key_pem": private_key_pem,
            "lifecycle_state": lifecycle_state}


def upload_api_key(cli, user_id, public_key_pem, protected_ocids=None, allow_empty_bootstrap=False,
                   caller_ocid=None, profile=None, roles=None):
    """上传已有的 RSA 公钥作为 API Key（对应控制台“粘贴公共密钥 /
    选择公共密钥文件”）。

    不生成新密钥对：校验传入的公钥是有效 RSA 公钥后，直接上传。
    返回 {"fingerprint": 指纹, "lifecycle_state": 状态}。
    保护（P0）：目标是受保护账号时拒绝。
    第二道校验（P0）：先走 authorize_iam_action（动作
    upload_api_key），只读与 Bot API 角色不能上传 Key；入口层
    必须传 caller_ocid。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    _authorize_core(caller_ocid, ACTION_UPLOAD_API_KEY, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    _guard_target_not_protected(user_id, protected_ocids)
    pem = (public_key_pem or "").strip()
    if not pem.startswith("-----BEGIN PUBLIC KEY-----"):
        raise ValueError("公钥必须是 PEM 格式的 RSA 公钥，"
                         "以 -----BEGIN PUBLIC KEY----- 开头")
    if "-----END PUBLIC KEY-----" not in pem:
        raise ValueError("公钥不完整，缺少 -----END PUBLIC KEY----- 结束行")
    existing_keys = cli.sdk_list_api_keys(user_id) or []
    if len(existing_keys) >= 3:
        raise ValueError("该 OCI 用户已达到最多 3 个 API signing key 的上限，请先删除旧 Key。")
    with tempfile.TemporaryDirectory(prefix="mbot-oci-key-") as tmp:
        os.chmod(tmp, 0o700)
        public_path = os.path.join(tmp, "oci_api_key_public.pem")
        with open(public_path, "w", encoding="utf-8") as handle:
            handle.write(pem + "\n")
        os.chmod(public_path, 0o600)
        # 先校验是有效 RSA 公钥，避免把无效内容传给 OCI。
        check = subprocess.run(
            ["openssl", "pkey", "-pubin", "-in", public_path,
             "-noout"], capture_output=True, text=True, timeout=30)
        if check.returncode != 0:
            raise ValueError("公钥无效：不是有效的 RSA 公钥，"
                             "请检查粘贴/选择的内容。")
        result = cli.run(["iam", "user", "api-key", "upload",
                          "--user-id", user_id,
                          "--key-file", public_path])
        data = _extract_data(result) or {}
        fingerprint = data.get("fingerprint") if isinstance(data, dict) else None
        if not fingerprint:
            raise RuntimeError("OCI 未返回 API Key fingerprint，密钥上传状态需检查。")
    lifecycle_state = (data.get("lifecycle-state") or "CREATING"
                       if isinstance(data, dict) else "CREATING")
    return {"fingerprint": fingerprint,
            "lifecycle_state": lifecycle_state}


def _register_role_best_effort(user_id, role):
    """登记 M_Bot 角色：失败重试 1 次，仍失败返回警告文本（M6）。

    成功返回 None。失败时记 warning 审计日志并返回警告文本，
    调用方必须把警告带回 API 响应 / 机器人回复，让用户知道
    新用户有 OCI 组权限但 M_Bot 角色缺失（缺失期间按只读处理，
    是 fail-closed 的可用性问题，不是提权）。用户创建本身不
    回滚——OCI 侧资源已建好，回滚删用户反而丢数据。
    """
    last_exc = None
    for _attempt in range(2):
        try:
            set_role(user_id, role)
            return None
        except Exception as exc:  # noqa: BLE001 - 重试一次再认失败
            last_exc = exc
    logger.warning("用户 …%s 的角色登记失败（已重试 1 次：%s），"
                   "新用户有 OCI 组权限但 M_Bot 角色缺失，缺失期间按只读处理",
                   short_ocid(user_id)[1:], type(last_exc).__name__)
    return ("角色登记失败：用户已创建并有 OCI 组权限，但 M_Bot 角色未登记"
            "（%s），在角色表修好前按只读处理；请检查角色表文件权限/"
            "磁盘后重新登记。" % type(last_exc).__name__)


def create_bot_permission_user(cli, tenancy_id, group_name, user_name,
                               user_email, policy_name, caller_ocid=None,
                               protected_ocids=None, allow_empty_bootstrap=False):
    """幂等创建专用 Bot IAM 用户、组和策略，并将用户加入该组。

    策略只授予实例族、卷族、虚拟网络族管理权限（另显式写出安全列表
    与网络安全组管理，2026-12-06 用户定），与用户提供的脚本一致。
    已存在的策略只补齐缺失语句，不覆盖原有语句。
    保护（P0）：group_name 绝不能是 Administrators——Bot 用户是
    低权用户，绝不能通过这个入口进管理员组（防自我提权）；入口
    先走统一授权 authorize_iam_action（动作 create_bot_user），
    只有超级管理员能建 Bot API 用户。建好后顺手在角色表里把新
    用户记为 bot_api（失败重试 1 次，仍失败把警告带回返回值，见
    _register_role_best_effort，不影响创建）。
    """
    authorize_iam_action(caller_ocid, ACTION_CREATE_BOT_USER, None,
                         protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    for value, label in ((tenancy_id, "tenancy_id"),
                         (group_name, "group_name"),
                         (user_name, "user_name"),
                         (user_email, "user_email"),
                         (policy_name, "policy_name")):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} 不能为空")
    if group_name.strip().lower() == ADMIN_GROUP_NAME.lower():
        raise ValueError("Bot 权限用户不能放进 Administrators 组；"
                         "请用 create_user_in_admin_group() 走管理员入口")

    group_id = get_group_id_by_name(cli, tenancy_id, group_name)
    group_created = False
    if not group_id:
        result = cli.run(["iam", "group", "create",
                          "--compartment-id", tenancy_id,
                          "--name", group_name,
                          "--description", "Group for API usage",
                          "--wait-for-state", "ACTIVE",
                          "--wait-interval-seconds", "2",
                          "--max-wait-seconds", "60"], timeout=90)
        data = _extract_data(result) or {}
        group_id = data.get("id") if isinstance(data, dict) else None
        if not group_id:
            raise RuntimeError("IAM 组创建成功响应中缺少组 OCID。")
        group_created = True

    users = cli.sdk_list_users(tenancy_id) or []
    user = next((item for item in users
                 if item.get("name") == user_name), None)
    user_created = False
    if user is None:
        user = create_user(cli, tenancy_id, user_name, user_email,
                           "API user for automation",
                           caller_ocid=caller_ocid,
                           protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
        user_created = True
    elif user.get("email") and user.get("email").lower() != user_email.lower():
        raise ValueError(
            f"同名 IAM 用户 {user_name} 已存在，但邮箱与指定邮箱不同；"
            "为避免误改现有用户，已停止创建。")
    user_id = user.get("id") if isinstance(user, dict) else None
    if not user_id:
        raise RuntimeError("IAM 用户创建/查询结果缺少用户 OCID。")

    statements = [
        f"Allow group {group_name} to manage instance-family in tenancy",
        f"Allow group {group_name} to manage volume-family in tenancy",
        f"Allow group {group_name} to manage virtual-network-family in tenancy",
        # 2026-12-06 用户定：显式加上安全列表与网络安全组管理权限。
        # 技术上 manage virtual-network-family 已含安全列表/NSG，
        # 但用户要求明着写出来、有保障。仍不给 manage users /
        # manage all-resources / manage groups / manage policies
        # 等任何提权语句（见 FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS）。
        f"Allow group {group_name} to manage security-lists in tenancy",
        f"Allow group {group_name} to manage network-security-groups in tenancy",
        # 注意（2026-11-27 用户决定）：这里故意不加
        # `Allow group <组名> to manage users in tenancy`。
        # manage users 会让 Bot 用户能改别人密码（CreateOrResetUIPassword）、
        # 删用户、管 API Key，属于租户级高权限；Bot 用户只做实例/卷/网络
        # 管理，IAM 用户管理只走管理员 profile（面板 DEFAULT）。
    ]
    policies = _extract_list(cli.run([
        "iam", "policy", "list", "--compartment-id", tenancy_id, "--all"]))
    policy = next((item for item in policies
                   if item.get("name") == policy_name), None)
    policy_created = False
    if policy is None:
        result = cli.run(["iam", "policy", "create",
                          "--compartment-id", tenancy_id,
                          "--name", policy_name,
                          "--description", "Policy for API Group",
                          "--statements", json.dumps(statements),
                          "--wait-for-state", "ACTIVE",
                          "--wait-interval-seconds", "2",
                          "--max-wait-seconds", "60"], timeout=90)
        policy_created = True
    else:
        old_statements = policy.get("statements") or []
        if not isinstance(old_statements, list):
            raise RuntimeError("同名 IAM Policy 已存在，但 statements 返回"
                               "格式异常，无法核查旧语句，已拒绝复用。")
        # M3：合并前先校验已存在策略的旧语句，命中禁令片段时拒绝，
        # 不把投毒策略复用继承进来；无害旧语句原样保留合并。
        _check_policy_statements_forbidden(old_statements,
                                           "Bot 权限 Policy")
        merged = list(old_statements)
        for statement in statements:
            if statement not in merged:
                merged.append(statement)
        if merged != old_statements:
            policy_id = policy.get("id")
            if not policy_id:
                raise RuntimeError("同名 IAM Policy 已存在，但缺少 Policy OCID，无法补齐权限。")
            # OCI 要求：改 statements 时必须同时传 --version-date，
            # 只传其一会报 "both parameters must be specified"。
            # 沿用策略现有的 version-date；没有时用当天日期。
            version_date = policy.get("version-date") or _today_date()
            cli.run(["iam", "policy", "update", "--policy-id", policy_id,
                     "--statements", json.dumps(merged),
                     "--version-date", version_date, "--force"])

    # 先查询用户当前组，避免重复 add-user 触发 409。
    memberships = _extract_list(cli.run([
        "iam", "user", "list-groups", "--user-id", user_id, "--all"]))
    already_member = any(item.get("id") == group_id for item in memberships)
    membership_added = False
    if not already_member:
        # group_name 已在函数入口处拒绝过 Administrators，这里透传
        # 组名，让 add_user_to_group 的管理员组守卫能直接判定。
        add_user_to_group(cli, user_id, group_id, group_name=group_name,
                          tenancy_id=tenancy_id,
                          caller_ocid=caller_ocid,
                          protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
        membership_added = True

    # 顺手登记角色：Bot API 用户只做实例/卷/网络，不许管 IAM。
    # 登记失败重试 1 次，仍失败把警告带回返回值（M6），不影响
    # 用户创建本身；调用方须把警告展示给用户。
    role_warning = _register_role_best_effort(user_id, ROLE_BOT_API)

    return {
        "user": user, "user_id": user_id, "group_id": group_id,
        "group_created": group_created, "user_created": user_created,
        "policy_created": policy_created,
        "membership_added": membership_added,
        "policy_name": policy_name, "group_name": group_name,
        "role_warning": role_warning,
    }


def get_profile_tenancy_id(profile="DEFAULT", config_path=None):
    """只读 OCI profile 的 tenancy OCID，不读取 key_file 或私钥。"""
    path = config_path or resolve_oci_config_path()
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        if not parser.read(path):
            return None
        value = parser.get(profile, "tenancy")
    except (OSError, configparser.Error):
        return None
    return value.strip() or None

def get_profile_api_fingerprint(profile="DEFAULT", config_path=None):
    """只读 OCI profile 的 API key fingerprint，用于防止删掉机器人正在用的 Key。"""
    path = config_path or resolve_oci_config_path()
    parser = configparser.ConfigParser(
        default_section="__oci_no_defaults__", interpolation=None)
    try:
        if not parser.read(path):
            return None
        value = parser.get(profile, "fingerprint")
    except (OSError, configparser.Error):
        return None
    return value.strip().lower() or None



# ================= 低权 OCI 用户（P0） =================
# 账单读取与 IAM 用户管理分开授权，绝不合在一个“万能组”里。
# 两组 Policy 的 OCI 侧边界（已核查，见模块 docstring 与报告）：
#   - OCI Policy 语言没有“按目标 OCID 排除”的写法：`manage users
#     in tenancy` 一给就是整个租户，写不出“除了高级管理员 OCID
#     之外都能管”。所以“低权用户不能碰高级管理员”只能靠 M_Bot
#     后端（oci/protected_admins.py 的 OCID 名单 + 本模块各写入口
#     的 require_not_protected_admin）强制执行，Policy 只能做粗
#     粒度授权。不要以为只配 Policy 就够了。
#   - 读账单组只给 `read usage-report`：能看费用/用量，看不到也
#     改不了任何用户；不要为图方便顺手加 manage users。
#   - 管用户组只给 `manage users`：能创建/修改/删除普通用户、重置
#     控制台密码、增删 API Key，但 M_Bot 后端会拦住受保护账号；
#     绝不给 `manage groups` / `manage policies` /
#     `manage all-resources`——给了，低权用户就能把自己加进
#     Administrators 组或改 Policy 自我提权。组员关系（加组/移出
#     组）因此不能由低权用户自己在控制台做，要改组请走 M_Bot 的
#     管理员 profile（面板/Bot 的管理员入口）。

# 低权组名默认值（与 Bot 专用组 Group_for_Api_used 不同，是另外两组）。
LOW_PRIV_BILLING_GROUP_NAME = "MBOT_Billing_Readers"
LOW_PRIV_USER_MANAGER_GROUP_NAME = "MBOT_User_Managers"
LOW_PRIV_BILLING_POLICY_NAME = "MBOT_Billing_Read_Policy"
LOW_PRIV_USER_MANAGER_POLICY_NAME = "MBOT_User_Manager_Policy"
# 低权 Policy 里绝不允许出现的语句片段（提权向量），建组/建策略时校验。
# C-02（2026-11-30 审计跟进）：补 manage identity-providers（可加 IdP
# 并映射到 Administrators，等于接管租户）与 manage api-keys /
# auth-tokens / customer-secret-keys（凭据创建原语，拿 API Key 就能
# 直接调 OCI API 冒充他人）及其中划线/空格两种写法。
# 注意 "manage users" 不在这里：它是用户管理策略的预期授予（见
# user_manager_policy_statements），只在账单策略上下文里才禁
# （BILLING_POLICY_EXTRA_FORBIDDEN_FRAGMENTS）。
FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS = (
    "manage all-resources",
    "manage policies",
    "manage groups",
    "manage dynamic-groups",
    "manage compartments",
    "manage identity-providers",
    "manage identity providers",
    "manage api-keys",
    "manage api keys",
    "manage auth-tokens",
    "manage auth tokens",
    "manage customer-secret-keys",
    "manage customer secret keys",
    "Administrators",
)

# 账单策略（MBOT_Billing_Read_Policy）里额外禁用的片段：该策略本意
# 只有 read usage-report，若旧语句里被人预先写入 manage users，
# 合并后低权账单用户会获得用户管理权。只在账单策略上下文生效，
# 用户管理策略自身的预期语句不受影响。
BILLING_POLICY_EXTRA_FORBIDDEN_FRAGMENTS = (
    "manage users",
)

# 低权 Policy 白名单制合并（C-02，2026-11-30 审计跟进）：旧语句只保留
# 预期语句与 read/inspect 类动词；其余一律丢弃并告警（不静默继承）。
# 例外：manage usage-budgets 是本模块 docstring 明确记载的账单策略
# 合法手工扩展（预算告警，账单范畴、无提权），同样保留。
_LOW_PRIV_READ_INSPECT_RE = re.compile(
    r"^allow\s+group\s+\S+\s+to\s+(read|inspect)\b")
_LOW_PRIV_USAGE_BUDGETS_RE = re.compile(
    r"^allow\s+group\s+\S+\s+to\s+manage\s+usage-budgets\b")


def _normalize_policy_statement(statement):
    """Policy 语句归一化：小写 + 连续空白（含多空格/制表符）压成一格。

    不归一化时 "manage   groups"、"manage\\tgroups" 会绕过子串匹配。
    """
    return re.sub(r"\s+", " ", statement.lower())


def billing_read_policy_statements(group_name):
    """账单只读组的 Policy 语句（只读用量/费用/发票，不管用户）。

    OCI 侧实测：费用走 read usage-report，OSP Gateway 发票列表另需
    inspect invoices（生产低权 api_user 缺这条时 ListInvoices 返回
    NotAuthorizedOrNotFound，补上后三账号均调通）；如需 Budgets（预算告警）
    再另加 `Allow group <组名> to manage usage-budgets in tenancy`
    （须在控制台核实后加，本函数不默认给）。
    """
    if not isinstance(group_name, str) or not group_name.strip():
        raise ValueError("group_name 不能为空")
    if group_name.strip().lower() == ADMIN_GROUP_NAME.lower():
        raise ValueError("账单只读组不能是 Administrators 组")
    group = group_name.strip()
    return [f"Allow group {group} to read usage-report in tenancy",
            f"Allow group {group} to inspect invoices in tenancy"]


def user_manager_policy_statements(group_name):
    """普通用户管理组的 Policy 语句（管普通用户，不管组/策略）。

    注意：`manage users in tenancy` 是 OCI 能给的最小用户管理权限，
    无法在 Policy 里排除高级管理员 OCID；排除靠 M_Bot 后端。
    """
    if not isinstance(group_name, str) or not group_name.strip():
        raise ValueError("group_name 不能为空")
    if group_name.strip().lower() == ADMIN_GROUP_NAME.lower():
        raise ValueError("用户管理组不能是 Administrators 组")
    return [f"Allow group {group_name.strip()} "
            "to manage users in tenancy"]


def _ensure_low_priv_group(cli, tenancy_id, group_name):
    """组不存在就创建，存在就复用；返回 (group_id, created)。"""
    group_id = get_group_id_by_name(cli, tenancy_id, group_name)
    if group_id:
        return group_id, False
    result = cli.run(["iam", "group", "create",
                      "--compartment-id", tenancy_id,
                      "--name", group_name,
                      "--description",
                      "Low-privilege group managed by M_Bot",
                      "--wait-for-state", "ACTIVE",
                      "--wait-interval-seconds", "2",
                      "--max-wait-seconds", "60"], timeout=90)
    data = _extract_data(result) or {}
    group_id = data.get("id") if isinstance(data, dict) else None
    if not group_id:
        raise RuntimeError("IAM 组创建成功响应中缺少组 OCID。")
    return group_id, True


def _check_policy_statements_forbidden(statements, context="Policy",
                                       extra_fragments=()):
    """校验一批 Policy 语句不含提权片段（M3，2026-11-30 审计跟进）。

    新语句与已存在策略的旧语句都要过同一关：命中禁令片段时
    拒绝并记告警（ValueError），不静默删、不悄悄继承。无害的旧
    语句（如用户在控制台合法加的读账单语句）不在禁令里，不受
    影响，原样保留合并。
    C-02：检查前先做空白归一化，"manage   groups"、"manage\\tgroups"
    不再绕过；extra_fragments 是上下文相关的附加禁令（如账单策略
    里的 "manage users"，用户管理策略自身的预期授予不受影响）。
    """
    forbidden = tuple(FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS) + tuple(
        extra_fragments or ())
    for statement in statements or []:
        if not isinstance(statement, str):
            continue
        normalized = _normalize_policy_statement(statement)
        for fragment in forbidden:
            if fragment.lower() in normalized:
                logger.warning(
                    "拒绝复用/写入含提权语句的 Policy（%s）：命中禁令片段 %s",
                    context, fragment)
                raise ValueError(
                    "%s 不允许包含提权语句：%s" % (context, fragment))


def _filter_low_priv_old_statements(old_statements, expected_statements):
    """白名单制过滤低权 Policy 的旧语句（C-02，2026-11-30 审计跟进）。

    只保留预期语句与 read/inspect 类动词（另加 docstring 记载的
    合法手工扩展 manage usage-budgets），其余旧语句一律丢弃并记
    告警——黑名单漏掉的权限不再原样继承。返回保留下来的旧语句。
    """
    expected = set(expected_statements or [])
    kept, dropped = [], []
    for statement in old_statements or []:
        if not isinstance(statement, str):
            dropped.append(statement)
            continue
        normalized = _normalize_policy_statement(statement.strip())
        if (statement in expected
                or _LOW_PRIV_READ_INSPECT_RE.match(normalized)
                or _LOW_PRIV_USAGE_BUDGETS_RE.match(normalized)):
            kept.append(statement)
        else:
            dropped.append(statement)
    if dropped:
        logger.warning(
            "低权 Policy 合并：丢弃 %d 条不在白名单内的旧语句：%s",
            len(dropped), dropped)
    return kept


def _ensure_low_priv_policy(cli, tenancy_id, policy_name, statements,
                            forbid_manage_users=False):
    """策略不存在就创建，存在就只补齐缺失语句；返回 (created, merged)。

    M3：已存在策略的旧语句合并前同样校验禁令片段，命中时拒绝
    并告警（不把投毒策略复用继承进来）；无害旧语句原样保留。
    C-02：账单策略（默认名 MBOT_Billing_Read_Policy，或调用方显式
    forbid_manage_users=True）里 manage users 同样拒绝；其余旧语句
    走白名单制过滤，只保留预期语句与 read/inspect 类动词。
    """
    forbid_users = (forbid_manage_users
                    or policy_name == LOW_PRIV_BILLING_POLICY_NAME)
    extra = BILLING_POLICY_EXTRA_FORBIDDEN_FRAGMENTS if forbid_users else ()
    _check_policy_statements_forbidden(statements, "低权 Policy",
                                       extra_fragments=extra)
    policies = _extract_list(cli.run([
        "iam", "policy", "list", "--compartment-id", tenancy_id, "--all"]))
    policy = next((item for item in policies
                   if item.get("name") == policy_name), None)
    if policy is None:
        cli.run(["iam", "policy", "create",
                 "--compartment-id", tenancy_id,
                 "--name", policy_name,
                 "--description", "Low-privilege policy managed by M_Bot",
                 "--statements", json.dumps(statements),
                 "--wait-for-state", "ACTIVE",
                 "--wait-interval-seconds", "2",
                 "--max-wait-seconds", "60"], timeout=90)
        return True, list(statements)
    old_statements = policy.get("statements") or []
    if not isinstance(old_statements, list):
        raise RuntimeError("同名 IAM Policy 已存在，但 statements 返回格式"
                           "异常，无法核查旧语句，已拒绝复用。")
    # M3：合并前先校验已存在策略的旧语句，命中禁令片段时拒绝，
    # 不把投毒策略复用继承进来；C-02：其余旧语句走白名单制过滤，
    # 不在白名单内的（如 manage instances）丢弃并告警，不继承。
    _check_policy_statements_forbidden(old_statements, "低权 Policy",
                                       extra_fragments=extra)
    merged = _filter_low_priv_old_statements(old_statements, statements)
    for statement in statements:
        if statement not in merged:
            merged.append(statement)
    if merged != old_statements:
        policy_id = policy.get("id")
        if not policy_id:
            raise RuntimeError("同名 IAM Policy 已存在，但缺少 Policy OCID，"
                               "无法补齐权限。")
        version_date = policy.get("version-date") or _today_date()
        cli.run(["iam", "policy", "update", "--policy-id", policy_id,
                 "--statements", json.dumps(merged),
                 "--version-date", version_date, "--force"])
    return False, merged


def create_low_privilege_user(cli, tenancy_id, name, email,
                              description=None, allow_billing_read=True,
                              allow_manage_users=False,
                              billing_group_name=LOW_PRIV_BILLING_GROUP_NAME,
                              user_manager_group_name=LOW_PRIV_USER_MANAGER_GROUP_NAME,
                              billing_policy_name=LOW_PRIV_BILLING_POLICY_NAME,
                              user_manager_policy_name=LOW_PRIV_USER_MANAGER_POLICY_NAME,
                              protected_ocids=None, allow_empty_bootstrap=False, caller_ocid=None):
    """创建低权 OCI 用户：能读账单 / 按授权管普通用户，绝不能碰高级管理员。

    参数：
      - allow_billing_read：进账单只读组（read usage-report）。
      - allow_manage_users：进普通用户管理组（manage users）。
      - 两者至少开一个，否则建出来的用户没有任何权限，直接拒绝。
    入口先走统一授权 authorize_iam_action（动作
    create_low_priv_user）：只有超级管理员能建低权用户。建好后顺手
    在角色表里登记新用户（管用户时记 iam_admin，只读账单时记
    readonly；登记失败重试 1 次，仍失败把警告带回返回值，见
    _register_role_best_effort，不影响创建）。
    保证：
      - 新用户绝不进 Administrators 组（也不接受把这两个组名写成
        Administrators）；组名/策略名等于 Administrators 时拒绝。
      - Policy 里绝不出现 manage all-resources / manage groups /
        manage policies 等提权语句（见 FORBIDDEN_LOW_PRIV_STATEMENT_FRAGMENTS）。
      - 对高级管理员的保护不在 Policy 里（OCI 写不出来），而在
        M_Bot 后端：本模块的 update/delete/api-key/reset-password/
        add-to-group 各入口都会按目标 OCID 查受保护名单并拒绝。
    幂等：组/策略已存在时复用，只补齐缺失语句；用户同名已存在时
    直接复用该用户（邮箱不一致时拒绝，避免误改现有用户）。
    返回 {"user", "user_id", "groups": [...], "policies": [...],
          "billing_read": bool, "manage_users": bool}。
    """
    if not allow_billing_read and not allow_manage_users:
        raise ValueError("低权用户至少要开一种授权：读账单或管理普通用户")
    authorize_iam_action(caller_ocid, ACTION_CREATE_LOW_PRIV_USER, None,
                         protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    for group_name in (billing_group_name, user_manager_group_name):
        if (isinstance(group_name, str)
                and group_name.strip().lower() == ADMIN_GROUP_NAME.lower()):
            raise ValueError("低权组不能是 Administrators 组")
    users = cli.sdk_list_users(tenancy_id) or []
    existing = next((item for item in users
                     if item.get("name") == name), None)
    if existing is not None:
        if (existing.get("email") and email
                and existing.get("email").lower() != email.lower()):
            raise ValueError(
                f"同名 IAM 用户 {name} 已存在，但邮箱与指定邮箱不同；"
                "为避免误改现有用户，已停止创建。")
        user = existing
    else:
        user = create_user(cli, tenancy_id, name, email, description,
                           caller_ocid=caller_ocid,
                           protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    user_id = (user or {}).get("id") or ""
    if not user_id:
        raise RuntimeError("IAM 用户创建结果缺少用户 OCID。")
    groups = []
    policies = []
    if allow_billing_read:
        statements = billing_read_policy_statements(billing_group_name)
        group_id, _ = _ensure_low_priv_group(cli, tenancy_id,
                                             billing_group_name)
        created, _ = _ensure_low_priv_policy(cli, tenancy_id,
                                             billing_policy_name,
                                             statements,
                                             forbid_manage_users=True)
        groups.append({"name": billing_group_name, "id": group_id})
        policies.append({"name": billing_policy_name,
                         "created": created, "statements": statements})
        add_user_to_group(cli, user_id, group_id,
                          group_name=billing_group_name,
                          tenancy_id=tenancy_id,
                          caller_ocid=caller_ocid,
                          protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    if allow_manage_users:
        statements = user_manager_policy_statements(user_manager_group_name)
        group_id, _ = _ensure_low_priv_group(cli, tenancy_id,
                                             user_manager_group_name)
        created, _ = _ensure_low_priv_policy(cli, tenancy_id,
                                             user_manager_policy_name,
                                             statements)
        groups.append({"name": user_manager_group_name, "id": group_id})
        policies.append({"name": user_manager_policy_name,
                         "created": created, "statements": statements})
        add_user_to_group(cli, user_id, group_id,
                          group_name=user_manager_group_name,
                          tenancy_id=tenancy_id,
                          caller_ocid=caller_ocid,
                          protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap)
    # 顺手登记角色：管用户 -> iam_admin；只读账单 -> readonly。
    # 登记失败重试 1 次，仍失败把警告带回返回值（M6），不影响
    # 用户创建本身；调用方须把警告展示给用户。
    role_warning = _register_role_best_effort(
        user_id, ROLE_IAM_ADMIN if allow_manage_users else ROLE_READONLY)
    return {"user": user, "user_id": user_id, "groups": groups,
            "policies": policies, "billing_read": bool(allow_billing_read),
            "manage_users": bool(allow_manage_users),
            "role_warning": role_warning}


# ================= Policy 管理与 MFA 设备（P0：统一授权入口） =================

def update_policy_statements(cli, tenancy_id, policy_id, statements,
                             caller_ocid=None, profile=None,
                             protected_ocids=None, allow_empty_bootstrap=False, roles=None):
    """改 IAM Policy 的语句（整组替换）。

    对应命令：oci iam policy update --policy-id <OCID>
              --statements <JSON> --version-date <日期> --force。

    改 Policy 是最高危操作之一：一条 `Allow group X to manage
    all-resources in tenancy` 就能让低权组拿到整个租户，等于
    自我提权。所以入口只有超级管理员（authorize manage_policy），
    且必须走 M_Bot 后端——OCI Policy 本身拦不住“管理员改 Policy”，
    只能靠角色 + 管理员 profile 双重校验。

    statements 必须是非空字符串列表；version-date 沿用策略现有值，
    没有时用当天日期（OCI 要求改 statements 时必须同时传
    version-date，只传其一会报错）。
    返回更新后的语句列表。
    """
    _authorize_core(caller_ocid, ACTION_MANAGE_POLICY, None, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    if not policy_id or not isinstance(policy_id, str):
        raise ValueError("policy_id 不能为空")
    if (not isinstance(statements, list) or not statements
            or not all(isinstance(s, str) and s.strip()
                       for s in statements)):
        raise ValueError("statements 必须是非空字符串列表")
    policies = _extract_list(cli.run([
        "iam", "policy", "list", "--compartment-id", tenancy_id, "--all"]))
    policy = next((item for item in policies
                   if item.get("id") == policy_id), None)
    if policy is None:
        raise ValueError("租户下找不到该 Policy（可能已被删除）。")
    version_date = policy.get("version-date") or _today_date()
    cli.run(["iam", "policy", "update", "--policy-id", policy_id,
             "--statements", json.dumps(list(statements)),
             "--version-date", version_date, "--force"])
    return {"policy_id": policy_id, "statements": list(statements),
            "version_date": version_date}


def delete_mfa_device(cli, user_id, device_id, protected_ocids=None, allow_empty_bootstrap=False,
                      caller_ocid=None, profile=None, roles=None):
    """删除一个 MFA TOTP 设备（--force 跳过交互确认）。

    写操作：调用方应在用户双重确认后才调用。
    保护（P0）：目标是受保护账号时拒绝——删 MFA 等于拆掉高级
    管理员的第二道锁，不能通过 M_Bot 做。
    第二道校验（P0）：先走 authorize_iam_action（动作 delete_mfa），
    只读与 Bot API 角色不能删 MFA；入口层必须传 caller_ocid。

    注意：本函数原先在 tgbot/handlers_extra.py 里，Web 端删 MFA
    也要调同一实现，所以移到 oci/iam.py；handlers_extra 保留同名
    re-export，旧 import 不变。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if not device_id or not isinstance(device_id, str):
        raise ValueError("device_id 不能为空")
    _authorize_core(caller_ocid, ACTION_DELETE_MFA, user_id, profile,
                    protected_ocids=protected_ocids, allow_empty_bootstrap=allow_empty_bootstrap, roles=roles)
    require_not_protected_admin(user_id, protected_ocids)
    return cli.run(["iam", "mfa-totp-device", "delete",
                    "--user-id", user_id,
                    "--mfa-totp-device-id", device_id, "--force"])
