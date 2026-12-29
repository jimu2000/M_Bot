#!/usr/bin/env python3
"""Email Delivery 路由（一键搭建发件人 + SMTP 凭据）。

  - GET /api/email/senders：已批准发件人列表。
  - POST /api/email/senders：创建发件人（body {email_address}，
    创建后需点击验证邮件里的链接才能使用）。
  - GET /api/email/users：IAM 用户列表（给 SMTP 凭据选所属用户）。
  - POST /api/email/smtp-credentials：给指定用户生成 SMTP 凭据
    （body {user_id, description?}，密码只返回一次）。
  - GET /api/email/bound-domains：已绑定域名（Cloudflare Zones ∪ 收信邮箱域名 ∪ OCI 发件域名），供下拉选择不用手填。
  - GET /api/email/domains：已批准发件人域名列表。
  - POST /api/email/domains：创建发件人域名（body {name, description?}）。
  - GET /api/email/domains/{domain_id}：单个域名详情。
  - DELETE /api/email/domains/{domain_id}：删除发件人域名。
  - GET /api/email/domains/{domain_id}/dkim：某域名的 DKIM 状态。
  - POST /api/email/domains/{domain_id}/dkim/repair：修复/重新生成 DKIM
    （删旧建新，返回新 DKIM 与需重配的 DNS 记录）。
  - GET /api/email/domains/{domain_id}/dns-records：某域名需配的 DNS 记录
    （DKIM CNAME + SPF TXT + 可选 DMARC）。
  - POST /api/email/test-send：发一封测试邮件验证发信链路
    （body {sender, recipient, smtp_username, smtp_password, subject?, body?}，
    密码只进当次请求内存，不保存、不记日志）。
  - POST /api/email/setup/start：搭建向导开始（body {domain}，创建域名）。
  - GET /api/email/setup/{task_id}：向导任务状态。
  - POST /api/email/setup/{task_id}/continue：向导推进到下一步
    （body 按当前步骤传参，见 _SETUP_STEPS）。

搭建向导步骤（_SETUP_STEPS）：
  1. create_domain（start 时已做）：创建发件人域名。
  2. dkim_records：确保 DKIM 存在，返回需配的 DNS 记录。
  3. dns：mode=auto 时经 Cloudflare 一键建记录（未配 CF 凭据时
     返回记录清单改手工配，不报错）；mode=manual 直接返回记录清单。
  4. verify：重查域名与 DKIM 状态，通过后进下一步，未通过可重试
     （DNS 生效需要时间）。
  5. test_send：用 SMTP 凭据发测试邮件，成功即完成。

安全说明（重要）：
  - SMTP 凭据的密码只在创建时返回一次：本路由直接把 OCI 的返回
    透传给前端，前端显示后立即提示用户保存；后端不存、不记日志。
  - 测试发送的密码同样只进当次请求内存，向导任务里绝不保存。
  - 全部接口需登录（Depends(get_current_user)）。
"""

import logging
import smtplib
import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from oci.client import OCIError
from oci.email import (
    create_email_domain,
    create_sender,
    create_smtp_credential,
    delete_email_domain,
    dkim_dns_records,
    ensure_dkim,
    get_dkim_status,
    get_email_domain,
    is_valid_domain,
    list_email_domains,
    list_iam_users,
    list_senders,
    repair_dkim,
    send_test_email,
    smtp_host_for_region,
)
from oci.iam import get_profile_user_id
from oci.iam_authz import (
    ACTION_CREATE_SMTP_CREDENTIAL,
    authorize_iam_action,
)
from oci.iam_roles import ROLE_SUPER_ADMIN, resolve_actor_role
from oci.protected_admins import (
    filter_protected_users,
    is_protected_admin,
    short_ocid,
)
from web import config
from web.deps import (
    effective_region,
    error_response,
    get_current_user,
    oci_error_response,
    resolve_profile,
)

logger = logging.getLogger(__name__)

router = APIRouter()


class CreateSenderBody(BaseModel):
    """创建发件人请求体。"""

    email_address: str


class CreateSmtpCredentialBody(BaseModel):
    """生成 SMTP 凭据请求体。"""

    user_id: str
    description: str = "mbot"


@router.get("/api/email/senders")
def list_all_senders(profile: str = Query(default=None),
                     region: str = Query(default=None),
                     username: str = Depends(get_current_user)):
    """已批准发件人列表。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        senders = list_senders(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True,
            "profile": profile or config.DEFAULT_PROFILE,
            "senders": senders}


@router.post("/api/email/senders", status_code=201)
def create_new_sender(body: CreateSenderBody,
                      profile: str = Query(default=None),
                      region: str = Query(default=None),
                      username: str = Depends(get_current_user)):
    """创建发件人（之后需点击验证邮件里的链接才能使用）。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        sender = create_sender(cli, compartment_id, body.email_address)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "sender": sender}


@router.get("/api/email/users")
def list_all_users(profile: str = Query(default=None),
                   region: str = Query(default=None),
                   username: str = Depends(get_current_user)):
    """IAM 用户列表（给 SMTP 凭据选所属用户；非高级管理员看不到受保护账号）。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        users = list_iam_users(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    caller = get_profile_user_id(profile or config.DEFAULT_PROFILE)
    visible, hidden = filter_protected_users(users, caller_ocid=caller)
    # L12（与 /api/iam/users 一致）：非超级管理员看到的隐藏数
    # 一律为 0，不泄露受保护账号的存在与数量。
    hidden_out = hidden \
        if resolve_actor_role(caller) == ROLE_SUPER_ADMIN else 0
    return {"ok": True,
            "profile": profile or config.DEFAULT_PROFILE,
            "users": visible,
            "hidden_protected_count": hidden_out}


@router.post("/api/email/smtp-credentials", status_code=201)
def create_new_smtp_credential(body: CreateSmtpCredentialBody,
                               profile: str = Query(default=None),
                               region: str = Query(default=None),
                               username: str = Depends(get_current_user)):
    """给指定 IAM 用户生成 SMTP 凭据。

    注意：密码只在本次响应里返回一次，关闭后无法再次查看。
    后端不保存、不记日志，前端必须明确提示用户立即保存。
    保护（P0）：目标是受保护账号时拒绝——SMTP 凭据也是目标账号
    的凭据，不能给高级管理员建。
    角色层（2026-01-06 审计，IAM 组）：除受保护目标检查外，还调
    oci/iam_authz.authorize_iam_action(ACTION_CREATE_SMTP_CREDENTIAL)
    按调用方角色授权（只读 / Bot API 账号无权建凭据）；拒绝时
    返回中文理由，不透 OCI 原始错误。
    """
    if is_protected_admin(body.user_id):
        return error_response(
            "受保护的高级管理员账号不能在 M_Bot 里增删凭据；"
            "请在 OCI 控制台操作。", status_code=400)
    try:
        authorize_iam_action(
            get_profile_user_id(profile or config.DEFAULT_PROFILE),
            ACTION_CREATE_SMTP_CREDENTIAL,
            body.user_id,
            profile=profile or config.DEFAULT_PROFILE)
    except Exception as exc:  # noqa: BLE001 - 拒绝即 400 中文理由
        return error_response(str(exc), status_code=400)
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        credential = create_smtp_credential(cli, body.user_id,
                                            description=body.description)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "credential": credential}



def _mailbox_domains():
    """收信邮箱已绑定域名（配置 domains ∪ Worker /open_api/settings）。

    未配置/拉取失败降级为空列表，不让下拉整体失效。懒导入防循环。
    """
    try:
        from tgbot.inbox import fetch_domains, inbox_configured, public_config
    except Exception:  # noqa: BLE001
        return []
    domains = list(public_config().get("domains") or [])
    if inbox_configured():
        try:
            for d in fetch_domains() or []:
                if d not in domains:
                    domains.append(d)
        except Exception:  # noqa: BLE001 - Worker 拉不到降级用配置域名
            pass
    return domains


def _cf_zone_domains():
    """Cloudflare 已绑定 Zone 域名；未配置/失败降级为空列表。"""
    try:
        zones = _get_cf_client().list_zones() or []
    except Exception:  # noqa: BLE001
        return []
    return [z.get("name") for z in zones if isinstance(z, dict)]


def merge_bound_domains(cf_domains, mailbox_domains, oci_domains=()):
    """合并三来源域名：去重（小写）、标注来源、排序。纯函数可测。"""
    merged = {}
    for source, names in (("cloudflare", cf_domains),
                          ("mailbox", mailbox_domains),
                          ("oci", oci_domains)):
        for raw in names or []:
            name = str(raw or "").strip().lower().rstrip(".")
            if not name or not is_valid_domain(name):
                continue
            entry = merged.setdefault(name, {"name": name, "sources": []})
            if source not in entry["sources"]:
                entry["sources"].append(source)
    return [merged[k] for k in sorted(merged)]


@router.get("/api/email/bound-domains")
def list_bound_domains(profile: str = Query(default=None),
                       region: str = Query(default=None),
                       username: str = Depends(get_current_user)):
    """已绑定域名下拉：CF Zones ∪ 收信域 ∪ OCI 已建发件域。

    任一来源未配置/失败只降级该来源，不整体报错；前端据此自动
    出现下拉框，不用手填域名。
    """
    oci_names = []
    try:
        cli, compartment_id = resolve_profile(profile, region)
        oci_names = [d.get("name") for d in
                     list_email_domains(cli, compartment_id) or []]
    except Exception:  # noqa: BLE001 - OCI 读不到不挡 CF/收信域下拉
        oci_names = []
    domains = merge_bound_domains(_cf_zone_domains(), _mailbox_domains(),
                                  oci_names)
    return {"ok": True, "domains": domains,
            "results": [d["name"] for d in domains]}

# ================= 发件人域名 / DKIM =================

class CreateDomainBody(BaseModel):
    """创建发件人域名请求体。"""

    name: str
    description: str = ""


@router.get("/api/email/domains")
def list_all_domains(profile: str = Query(default=None),
                     region: str = Query(default=None),
                     username: str = Depends(get_current_user)):
    """已批准发件人域名列表。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        domains = list_email_domains(cli, compartment_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True,
            "profile": profile or config.DEFAULT_PROFILE,
            "domains": domains}


@router.post("/api/email/domains", status_code=201)
def create_new_domain(body: CreateDomainBody,
                      profile: str = Query(default=None),
                      region: str = Query(default=None),
                      username: str = Depends(get_current_user)):
    """创建发件人域名（之后还需配 DKIM / SPF 的 DNS 记录并等 OCI
    验证通过才能发信，见搭建向导或 dns-records 接口）。"""
    try:
        cli, compartment_id = resolve_profile(profile, region)
        domain = create_email_domain(cli, compartment_id,
                                     body.name.strip(),
                                     description=body.description or None)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "domain": domain}


@router.get("/api/email/domains/{domain_id}")
def get_one_domain(domain_id: str,
                   profile: str = Query(default=None),
                   region: str = Query(default=None),
                   username: str = Depends(get_current_user)):
    """单个发件人域名详情。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        domain = get_email_domain(cli, domain_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "domain": domain}


@router.delete("/api/email/domains/{domain_id}")
def delete_one_domain(domain_id: str,
                      profile: str = Query(default=None),
                      region: str = Query(default=None),
                      username: str = Depends(get_current_user)):
    """删除发件人域名。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        delete_email_domain(cli, domain_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "domain_id": domain_id, "deleted": True}


@router.get("/api/email/domains/{domain_id}/dkim")
def get_domain_dkim(domain_id: str,
                    profile: str = Query(default=None),
                    region: str = Query(default=None),
                    username: str = Depends(get_current_user)):
    """某域名的 DKIM 状态（含域名详情、DKIM 列表、当前生效的 DKIM）。"""
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        status = get_dkim_status(cli, domain_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, **status}


@router.post("/api/email/domains/{domain_id}/dkim/repair")
def repair_domain_dkim(domain_id: str,
                       profile: str = Query(default=None),
                       region: str = Query(default=None),
                       username: str = Depends(get_current_user)):
    """修复 / 重新生成某域名的 DKIM：删掉旧 DKIM 再新建一个。

    注意：旧 DKIM 的 DNS 记录随之失效，必须按返回的 dns_records
    重新配 CNAME，并等 DNS 生效后新 DKIM 才会变 ACTIVE。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        result = repair_dkim(cli, domain_id)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, **result}


@router.get("/api/email/domains/{domain_id}/dns-records")
def get_domain_dns_records(domain_id: str,
                           profile: str = Query(default=None),
                           region: str = Query(default=None),
                           username: str = Depends(get_current_user)):
    """某域名需配的 DNS 记录（DKIM CNAME + SPF TXT + 可选 DMARC）。

    没有 DKIM 时先新建一个再返回记录。
    """
    try:
        cli, _compartment_id = resolve_profile(profile, region)
        domain = get_email_domain(cli, domain_id)
        dkim, created = ensure_dkim(cli, domain_id)
        records = dkim_dns_records(domain.get("name"), dkim)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    return {"ok": True, "domain": domain, "dkim": dkim,
            "dkim_created": created, "dns_records": records}


# ================= 测试发送 =================

class TestSendBody(BaseModel):
    """测试发送请求体：SMTP 密码只进当次请求内存，不保存、不记日志。"""

    sender: str
    recipient: str
    smtp_username: str
    smtp_password: str
    subject: str = ""
    body: str = ""


@router.post("/api/email/test-send")
def test_send(body: TestSendBody,
              profile: str = Query(default=None),
              region: str = Query(default=None),
              username: str = Depends(get_current_user)):
    """发一封测试邮件，验证发信链路是否通。

    发件人须是已批准且已验证的发件人；SMTP 用户名/密码用
    /api/email/smtp-credentials 生成的那组。密码只进当次请求
    内存，不保存、不记日志。
    """
    try:
        host = smtp_host_for_region(effective_region(profile, region))
        result = send_test_email(
            host, body.smtp_username, body.smtp_password,
            body.sender, body.recipient,
            subject=body.subject or None, body=body.body or None)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("测试邮件发送失败：%s", type(exc).__name__)
        return error_response("测试邮件发送失败，请检查发件人是否已验证、"
                              "SMTP 凭据是否正确", status_code=502)
    return {"ok": True, **result}


# ================= 搭建向导 =================

# 向导步骤（按顺序推进；done 为终态）。
_SETUP_STEPS = ("dkim_records", "dns", "verify", "test_send", "done")

# 内存里的向导任务：task_id -> 任务 dict。面板重启即丢——向导是
# 一次性流程，丢了重开即可；任务里绝不存 SMTP 密码。
_SETUP_TASKS = {}


class SetupStartBody(BaseModel):
    """向导开始请求体。"""

    domain: str


class SetupContinueBody(BaseModel):
    """向导推进请求体：按当前步骤传参。

    - dns 步骤：mode=auto（一键经 Cloudflare 建记录）或
      manual（只返回记录清单，手工配）。
    - test_send 步骤：sender / recipient / smtp_username /
      smtp_password（密码只进当次请求内存，不保存）。
    其余步骤不需要额外参数。
    """

    mode: str = "manual"
    sender: str = ""
    recipient: str = ""
    smtp_username: str = ""
    smtp_password: str = ""
    subject: str = ""
    body: str = ""


def _get_cf_client():
    """取 Cloudflare 客户端（复用 web/routes/dns.py 的解析逻辑：
    配置文件优先，环境变量兜底；未配置时抛 CloudflareError）。

    懒导入，避免与 dns 路由的循环引用；测试时 patch 本函数。
    """
    from web.routes import dns as dns_routes
    return dns_routes._get_client()


def _cf_configured():
    """Cloudflare 是否已配置（只判断能不能拿到客户端，不泄露原因）。"""
    try:
        _get_cf_client()
    except Exception:  # noqa: BLE001 - 未配置/认证失败都算未配置
        return False
    return True


def _find_cf_zone_id(cf_client, domain):
    """在 Cloudflare Zone 列表里找管辖该域名的 Zone（域名本身或其
    父域）。返回 zone_id，找不到返回 None。"""
    zones = cf_client.list_zones() or []
    domain = (domain or "").strip().lower()
    best = None
    for zone in zones:
        name = (zone.get("name") or "").strip().lower()
        if not name:
            continue
        if domain == name or domain.endswith("." + name):
            if best is None or len(name) > len(best[0]):
                best = (name, zone.get("id"))
    return best[1] if best else None


def _apply_dns_records_cf(domain, records):
    """经 Cloudflare 一键创建 DNS 记录（只建 required 的记录，
    DMARC 可选记录留给用户手工决定）。

    返回 {"applied": [...], "failed": [...], "zone_id": ...}；
    Zone 找不到时抛 ValueError；单条失败不中断其余记录。
    """
    cf_client = _get_cf_client()
    zone_id = _find_cf_zone_id(cf_client, domain)
    if not zone_id:
        raise ValueError(f"Cloudflare 里没有管辖 {domain} 的 Zone")
    applied, failed = [], []
    for rec in records:
        if not rec.get("required"):
            continue
        try:
            created = cf_client.create_dns_record(
                zone_id, rec["type"], rec["name"], rec["content"],
                proxied=False, ttl=1)
            applied.append({"record": rec, "created": created})
        except Exception as exc:  # noqa: BLE001 - 单条失败记下来继续
            logger.warning("向导 DNS 一键建记录失败 %s %s：%s",
                           rec.get("type"), rec.get("name"),
                           type(exc).__name__)
            failed.append({"record": rec,
                           "error": "创建失败（可能已存在同名记录）"})
    return {"applied": applied, "failed": failed, "zone_id": zone_id}


def _public_task(task):
    """向导任务对外返回的副本（任务里本来就不存密码，这里再防一手）。"""
    return {k: v for k, v in task.items() if k != "smtp_password"}


@router.post("/api/email/setup/start", status_code=201)
def setup_start(body: SetupStartBody,
                profile: str = Query(default=None),
                region: str = Query(default=None),
                username: str = Depends(get_current_user)):
    """搭建向导开始：第 1 步创建发件人域名，任务停在 dkim_records 步。

    之后用 POST /api/email/setup/{task_id}/continue 按步骤推进。
    """
    domain = (body.domain or "").strip()
    if not is_valid_domain(domain):
        return error_response(f"域名格式不正确：{domain!r}",
                              status_code=400)
    try:
        cli, compartment_id = resolve_profile(profile, region)
        created = create_email_domain(cli, compartment_id, domain)
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    task_id = uuid.uuid4().hex
    task = {"task_id": task_id, "domain": domain,
            "domain_id": created.get("id"),
            "profile": profile or config.DEFAULT_PROFILE,
            "region": region,
            "step": "dkim_records", "domain_detail": created,
            "dkim": None, "dns_records": [],
            "cf_configured": _cf_configured(),
            "dns_applied": None, "verified": None,
            "test_send": None}
    _SETUP_TASKS[task_id] = task
    return {"ok": True, "task": _public_task(task)}


@router.get("/api/email/setup/{task_id}")
def setup_get(task_id: str,
              username: str = Depends(get_current_user)):
    """向导任务状态。"""
    task = _SETUP_TASKS.get(task_id)
    if task is None:
        return error_response("向导任务不存在（可能已重启面板）",
                              status_code=404)
    return {"ok": True, "task": _public_task(task)}


@router.post("/api/email/setup/{task_id}/continue")
def setup_continue(task_id: str,
                   body: SetupContinueBody,
                   username: str = Depends(get_current_user)):
    """向导推进到下一步：按任务当前步骤执行，成功后 step 前进一位。

    - dkim_records：确保 DKIM 存在，返回需配的 DNS 记录。
    - dns：mode=auto 时经 Cloudflare 一键建记录（未配 CF 凭据时
      返回记录清单改手工配，不报错）；mode=manual 只返回记录清单。
    - verify：重查域名与 DKIM 状态；通过则进 test_send，未通过
      停在 verify（DNS 生效需要时间，可重试）。
    - test_send：发测试邮件，成功即完成（done）。
    """
    task = _SETUP_TASKS.get(task_id)
    if task is None:
        return error_response("向导任务不存在（可能已重启面板）",
                              status_code=404)
    step = task.get("step")
    if step == "done":
        return {"ok": True, "task": _public_task(task),
                "message": "向导已完成"}
    try:
        cli, _compartment_id = resolve_profile(task.get("profile"),
                                               task.get("region"))
        domain_id = task["domain_id"]
        if step == "dkim_records":
            try:
                dkim, created = ensure_dkim(cli, domain_id)
            except ValueError as exc:
                if "还在创建中" in str(exc):
                    # 域名刚创建还在 CREATING：不停在 400，留在本步可重试。
                    return {"ok": True, "task": _public_task(task),
                            "message": str(exc)}
                raise
            records = dkim_dns_records(task["domain"], dkim)
            task["dkim"] = dkim
            task["dkim_created"] = created
            task["dns_records"] = records
            task["cf_configured"] = _cf_configured()
            task["step"] = "dns"
            return {"ok": True, "task": _public_task(task),
                    "dns_records": records,
                    "cf_configured": task["cf_configured"]}
        if step == "dns":
            records = task.get("dns_records") or []
            if (body.mode or "manual").strip().lower() == "auto":
                if not _cf_configured():
                    return {"ok": True, "task": _public_task(task),
                            "dns_records": records,
                            "cf_configured": False,
                            "message": "Cloudflare 未配置，"
                                       "请按记录清单手工配置 DNS"}
                try:
                    applied = _apply_dns_records_cf(task["domain"],
                                                    records)
                except ValueError as exc:
                    return error_response(str(exc), status_code=400)
                task["dns_applied"] = applied
                task["step"] = "verify"
                return {"ok": True, "task": _public_task(task),
                        "dns_applied": applied}
            task["step"] = "verify"
            return {"ok": True, "task": _public_task(task),
                    "dns_records": records,
                    "message": "请按记录清单手工配置 DNS，配好后继续验证"}
        if step == "verify":
            status = get_dkim_status(cli, domain_id)
            domain_state = (
                status["domain"].get("lifecycle-state") or "").upper()
            active = status.get("active_dkim") or {}
            dkim_state = (active.get("lifecycle-state") or "").upper()
            verified = domain_state == "ACTIVE" and dkim_state == "ACTIVE"
            task["verified"] = {"domain_state": domain_state,
                                "dkim_state": dkim_state,
                                "verified": verified,
                                "status": status}
            if verified:
                task["step"] = "test_send"
            return {"ok": True, "task": _public_task(task),
                    "verified": verified, "status": status}
        if step == "test_send":
            host = smtp_host_for_region(
                effective_region(task.get("profile"),
                                 task.get("region")))
            result = send_test_email(
                host, body.smtp_username, body.smtp_password,
                body.sender, body.recipient,
                subject=body.subject or None, body=body.body or None)
            task["test_send"] = result
            task["step"] = "done"
            return {"ok": True, "task": _public_task(task),
                    "test_send": result}
    except ValueError as exc:
        return error_response(str(exc), status_code=400)
    except OCIError as exc:
        return oci_error_response(exc)
    except (smtplib.SMTPException, OSError):
        logger.warning("向导测试邮件发送失败", exc_info=True)
        return error_response("测试邮件发送失败，请检查发件人是否已验证、"
                              "SMTP 凭据是否正确", status_code=502)
    return error_response(f"未知的向导步骤：{step}", status_code=400)
