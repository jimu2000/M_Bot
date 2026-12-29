#!/usr/bin/env python3
"""Email Delivery 模块：一键搭建发件人 + SMTP 凭据 + 发件人域名 / DKIM。

原创实现，参考 OCI CLI 公开命令与 OCI Python SDK（oci.email.EmailClient）
编写。所有函数都接受一个 oci.client.OCIClient 对象作为第一个参数。

命令对照（OCI CLI 3.96.3 --help 实测核对，注意第二条的命令组）：
  - 发件人：oci email sender list/create（create 后 OCI 会向该邮箱
    发验证邮件，需点击链接后发件人才可用；未验证前状态是待验证）。
  - SMTP 凭据：oci iam smtp-credential create --user-id <用户 OCID>
    --description <描述>（description 必填）。
    注意：任务初稿写的 `oci email smtp-credential create` 在 OCI CLI
    里不存在（实测报 No such command 'smtp-credential'），SMTP 凭据
    属于 IAM 命令组，这里用的是真实存在的命令。
  - 发件人域名 / DKIM：OCI CLI 里对应 oci email domain
    list/create/get/delete 与 oci email dkim list/get/create/delete；
    本模块的域名与 DKIM 读写走 OCI Python SDK 直调（OCIClient
    sdk_list_email_domains 等方法），与发件人列表的 SDK 直调一致，
    避免 CLI 子命令在不同版本里的差异。

安全说明（重要）：
  - 本模块不读取、不打印、不外传 API 私钥。认证全部由 OCI CLI 自己读
    配置文件（~/oci_config，旧部署回退 ~/.oci/config）与 key_file
    完成，私钥只在本地用于请求签名。
  - 配置区在文件顶端，真实 OCID 一律用占位符，绝不写进代码。
  - SMTP 凭据的密码只在创建时返回一次：调用方必须只显示一次，
    绝不写进日志、文件或测试快照，页面上也要明确提示用户立即保存。
  - 测试发送用的 SMTP 密码只进当次请求的内存：send_test_email
    不记日志、不写文件，调用方同样不得保存。
  - 写操作（create_sender / create_smtp_credential /
    create_email_domain / delete_email_domain / create_dkim /
    delete_dkim）只在用户明确要求时调用。

用法示例（占位符）：
    from oci.client import OCIClient
    from oci.email import create_sender, create_smtp_credential
    cli = OCIClient(profile="DEFAULT", region="ap-singapore-1")
    sender = create_sender(cli, "ocid1.tenancy.oc1..xxxxxxxx",
                           "noreply@example.com")
    cred = create_smtp_credential(cli, "ocid1.user.oc1..xxxxxxxx")
    # cred["username"] / cred["password"] 只显示一次，立即保存！
"""

import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage

from oci import _rust
from oci.client import OCIError
from oci.protected_admins import require_not_protected_admin

# ================= 配置区（改这里） =================
# Default compartment OCID (placeholder). The root compartment is the tenancy OCID. 默认 compartment OCID（占位符）。根 compartment 就是 tenancy OCID。
DEFAULT_COMPARTMENT_ID = "ocid1.tenancy.oc1..xxxxxxxx"
# Default region (e.g. ap-singapore-1 / us-sanjose-1 / us-chicago-1). 默认区域（如 ap-singapore-1 / us-sanjose-1 / us-chicago-1）。
DEFAULT_REGION = "ap-singapore-1"
# Default description for SMTP credentials (--description is required at creation). SMTP 凭据的默认描述（创建时 --description 必填）。
DEFAULT_SMTP_DESCRIPTION = "mbot"
# Email format check (lenient: anything shaped local@domain.suffix passes; real deliverability is confirmed by OCI's verification email). 邮箱格式校验（宽松版：只要形如 本地@域名.后缀 就放行，真正的可用性由 OCI 验证邮件确认）。
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Domain format check: one or more dot-separated DNS labels, each
# starting/ending with an alphanumeric char, hyphens allowed inside;
# at least one dot (a bare TLD is not an email domain). 域名格式校验：
# 点分 DNS 标签，每段首尾是字母数字、中间可含连字符，至少一个点。
_DOMAIN_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
DOMAIN_PATTERN = re.compile(
    r"^" + _DOMAIN_LABEL + r"(?:\." + _DOMAIN_LABEL + r")+$")
# OCI Email Delivery SPF include（OCI 文档公开值）：发件域名根上
# 的 TXT 记录，没有它收件方可能把邮件判为仿冒。
SPF_RECORD_VALUE = "v=spf1 include:rp.oracleemaildelivery.com -all"
# DMARC 建议值（仅作向导里的可选记录，不强制）：先只监控不断信。
DMARC_RECORD_VALUE = ("v=DMARC1; p=none; "
                      "rua=mailto:postmaster@{domain}")
# OCI Email Delivery SMTP 入口：smtp.email.<区域>.oci.oraclecloud.com:587
# （STARTTLS）。区域由调用方按账号主区传入。
SMTP_PORT = 587
SMTP_HOST_TEMPLATE = "smtp.email.{region}.oci.oraclecloud.com"
# =====================================================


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


def is_valid_email(email_address):
    """邮箱格式是否形如 本地@域名.后缀（宽松校验）。"""
    def _py():
        return bool(isinstance(email_address, str)
                    and EMAIL_PATTERN.match(email_address.strip()))

    # 纯判定双跑 batch30/is_valid_email；非 ASCII（正则 \s 与
    # strip 的 Unicode 语义不同）只走 Python。
    if _rust.ascii_or_none(email_address):
        return _rust.dispatch(
            "batch30", "is_valid_email", {"email": email_address}, _py)
    return _py()


def list_senders(cli, compartment_id):
    """列出指定 compartment 下的已批准发件人（SDK 直调）。

    返回精简列表，每项含 id、email-address、lifecycle-state、
    time-created。
    """
    items = cli.sdk_list_senders(compartment_id) or []
    return [{
        "id": item.get("id"),
        "email-address": item.get("email-address"),
        "lifecycle-state": item.get("lifecycle-state"),
        "time-created": item.get("time-created"),
    } for item in items]


def create_sender(cli, compartment_id, email_address):
    """创建一个发件人（Email Delivery 一键搭建第一步）。

    对应命令：oci email sender create --compartment-id <OCID>
              --email-address <邮箱>

    注意：
      - 邮箱格式不对时直接抛 ValueError，不调 OCI。
      - 创建后 OCI 会向该邮箱发验证邮件，必须点击链接验证后
        发件人才可用（lifecycle-state 变为 ACTIVE）。

    返回创建后的发件人详情字典。
    """
    if not is_valid_email(email_address):
        raise ValueError(f"邮箱格式不正确：{email_address!r}")
    result = cli.run(["email", "sender", "create",
                      "--compartment-id", compartment_id,
                      "--email-address", email_address.strip()])
    return _extract_data(result)


def delete_sender(cli, sender_id):
    """删除一个发件人。

    对应命令：oci email sender delete --sender-id <OCID> --force

    注意：--force 必须带，否则 CLI 交互确认会挂到超时。
    """
    cli.run(["email", "sender", "delete",
             "--sender-id", sender_id, "--force"])


def list_iam_users(cli, compartment_id):
    """列出租户下的 IAM 用户（给 SMTP 凭据选所属用户用，SDK 直调）。

    返回精简列表，每项含 id、name、email、lifecycle-state。
    """
    items = cli.sdk_list_users(compartment_id) or []
    return [{
        "id": item.get("id"),
        "name": item.get("name"),
        "email": item.get("email"),
        "lifecycle-state": item.get("lifecycle-state"),
    } for item in items]


def create_smtp_credential(cli, user_id, description=DEFAULT_SMTP_DESCRIPTION,
                           protected_ocids=None):
    """给指定 IAM 用户创建一个 SMTP 凭据（Email Delivery 一键搭建第二步）。

    对应命令：oci iam smtp-credential create --user-id <用户 OCID>
              --description <描述>

    保护（P0）：目标是受保护账号时拒绝——SMTP 凭据也是目标账号的
    凭据，不能给高级管理员建。

    注意：
      - --description 是必填参数（OCI CLI 3.96.3 --help 实测）。
      - 返回的字典含 username 与 password：密码只在创建时返回这一次，
        调用方必须只显示一次并提示用户立即保存，绝不写进日志或文件。

    返回 SMTP 凭据详情字典（含 id、username、password、description）。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if not description:
        raise ValueError("description 不能为空（OCI 要求必填）")
    require_not_protected_admin(user_id, protected_ocids)
    result = cli.run(["iam", "smtp-credential", "create",
                      "--user-id", user_id,
                      "--description", description])
    return _extract_data(result)


def delete_smtp_credential(cli, user_id, smtp_credential_id,
                           protected_ocids=None):
    """删除指定 IAM 用户的一枚 SMTP 凭据。

    对应命令：oci iam smtp-credential delete --user-id <用户 OCID>
              --smtp-credential-id <凭据 OCID> --force

    注意：CLI 删凭据必须同时传 --user-id 与 --smtp-credential-id，
    只传后者会报 Usage 错误；--smtp-credential-id 已在
    oci/client.py 的 CLI 参数白名单里（此前缺失导致 cli.run 直接
    拒绝，见 2026-12-11 真机测试）。
    保护（P0）：目标是受保护账号时拒绝，与创建时同一规则。
    """
    if not user_id or not isinstance(user_id, str):
        raise ValueError("user_id 不能为空")
    if not smtp_credential_id or not isinstance(smtp_credential_id, str):
        raise ValueError("smtp_credential_id 不能为空")
    require_not_protected_admin(user_id, protected_ocids)
    cli.run(["iam", "smtp-credential", "delete",
             "--user-id", user_id,
             "--smtp-credential-id", smtp_credential_id,
             "--force"])


# ================= 发件人域名（Email Domain） =================

def is_valid_domain(name):
    """域名格式是否形如 example.com / mail.example.co.uk（宽松校验：
    点分 DNS 标签，至少一个点；真正的可用性由 OCI 创建时确认）。"""
    def _py():
        if not isinstance(name, str):
            return False
        stripped = name.strip()
        return bool(stripped) and len(stripped) <= 253 \
            and bool(DOMAIN_PATTERN.match(stripped))

    # 纯判定双跑 batch30/is_valid_domain；非 ASCII 只走 Python。
    if _rust.ascii_or_none(name):
        return _rust.dispatch(
            "batch30", "is_valid_domain", {"name": name}, _py)
    return _py()


def _simplify_domain(item):
    """域名详情精简：只留页面要用的字段。"""
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "description": item.get("description"),
        "lifecycle-state": item.get("lifecycle-state"),
        "domain-verification-status":
            item.get("domain-verification-status"),
        "is-spf": item.get("is-spf"),
        "active-dkim-id": item.get("active-dkim-id"),
        "time-created": item.get("time-created"),
    }


def list_email_domains(cli, compartment_id):
    """列出指定 compartment 下的已批准发件人域名（SDK 直调）。"""
    items = cli.sdk_list_email_domains(compartment_id) or []
    return [_simplify_domain(item) for item in items]


def get_email_domain(cli, email_domain_id):
    """查单个发件人域名详情（SDK 直调）。"""
    return _simplify_domain(cli.sdk_get_email_domain(email_domain_id))


def create_email_domain(cli, compartment_id, name, description=None):
    """创建一个发件人域名（SDK 直调）。

    注意：域名格式不对时直接抛 ValueError，不调 OCI。创建后域名
    还需配 DKIM / SPF 的 DNS 记录并等 OCI 验证通过才能发信，
    见 dkim_dns_records() 与搭建向导。

    返回创建后的域名详情字典（精简版）。
    """
    if not is_valid_domain(name):
        raise ValueError(f"域名格式不正确：{name!r}")
    domain = cli.sdk_create_email_domain(
        compartment_id, name.strip(),
        description=description or None)
    return _simplify_domain(domain)


def delete_email_domain(cli, email_domain_id):
    """删除一个发件人域名（SDK 直调）。

    OCI 要求先删光该域名下的 DKIM 才能删域名（否则 409 Conflict），
    所以这里先删 DKIM 再删域名。DKIM 删除是异步的：刚删的 DKIM 还在
    DELETING 状态时删域名仍会 409，此时抛 ValueError 明说“DKIM 删除
    进行中，请稍后重试”，调用方重试一次即可（不要静默等几十秒，
    Web 请求会超时）。
    """
    if not email_domain_id or not isinstance(email_domain_id, str):
        raise ValueError("email_domain_id 不能为空")
    for dkim in list_dkims(cli, email_domain_id):
        state = (dkim.get("lifecycle-state") or "").upper()
        if state in ("DELETING", "DELETED"):
            continue
        cli.sdk_delete_dkim(dkim["id"])
    try:
        cli.sdk_delete_email_domain(email_domain_id)
    except OCIError as exc:
        raw = getattr(exc, "raw_output", "") or ""
        if "DKIM" in raw and "409" in raw:
            raise ValueError(
                "该域名的 DKIM 还在删除中（OCI 异步删除，通常几十秒），"
                "请稍后重试删除域名") from exc
        raise


# ================= DKIM =================

def _simplify_dkim(item):
    """DKIM 精简：只留页面要用的字段。cname-record-value /
    txt-record-value 是配 DNS 要用的目标值，由 OCI 生成。"""
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "email-domain-id": item.get("email-domain-id"),
        "lifecycle-state": item.get("lifecycle-state"),
        "lifecycle-details": item.get("lifecycle-details"),
        "dns-subdomain-name": item.get("dns-subdomain-name"),
        "cname-record-value": item.get("cname-record-value"),
        "txt-record-value": item.get("txt-record-value"),
        "key-length": item.get("key-length"),
        "is-imported": item.get("is-imported"),
        "time-created": item.get("time-created"),
    }


def list_dkims(cli, email_domain_id):
    """列出某发件人域名下的 DKIM（SDK 直调）。"""
    items = cli.sdk_list_dkims(email_domain_id) or []
    return [_simplify_dkim(item) for item in items]


def get_dkim_status(cli, email_domain_id):
    """某域名的 DKIM 状态（SDK 直调）。

    返回 {"domain": <域名精简详情>, "dkims": [<DKIM 精简列表>],
    "active_dkim": <当前生效的 DKIM 或 None>}。当前生效的 DKIM
    按域名详情的 active-dkim-id 匹配；没有时取第一个 ACTIVE 的。
    """
    domain = get_email_domain(cli, email_domain_id)
    dkims = list_dkims(cli, email_domain_id)
    active_id = domain.get("active-dkim-id")
    active = None
    for dkim in dkims:
        if active_id and dkim.get("id") == active_id:
            active = dkim
            break
    if active is None:
        for dkim in dkims:
            if (dkim.get("lifecycle-state") or "").upper() == "ACTIVE":
                active = dkim
                break
    return {"domain": domain, "dkims": dkims, "active_dkim": active}


def dkim_dns_records(domain_name, dkim):
    """某域名 + DKIM 需要配的 DNS 记录（纯函数，不调 OCI）。

    返回列表，每项含 type / name / content / purpose / required：
      - DKIM CNAME（必需）：<selector>._domainkey.<域名> 指向 OCI
        给的 cname-record-value；没有 cname 值时不返回这条。
      - DKIM TXT（仅当 OCI 给了 txt-record-value 时才有）。
      - SPF TXT（必需，域名根）：v=spf1
        include:rp.oracleemaildelivery.com -all。
      - DMARC TXT（可选，_dmarc.<域名>）：先只监控不断信。

    注意：name 都是完整域名形式，Cloudflare 一键建记录与手工
    配置都直接用这份值。
    """
    domain = (domain_name or "").strip().rstrip(".")
    records = []
    subdomain = (dkim or {}).get("dns-subdomain-name") or ""
    cname_value = (dkim or {}).get("cname-record-value") or ""
    if subdomain and cname_value:
        records.append({
            "type": "CNAME",
            "name": f"{subdomain}.{domain}",
            "content": cname_value,
            "purpose": "dkim",
            "required": True,
        })
    txt_value = (dkim or {}).get("txt-record-value") or ""
    if subdomain and txt_value:
        records.append({
            "type": "TXT",
            "name": f"{subdomain}.{domain}",
            "content": txt_value,
            "purpose": "dkim-txt",
            "required": True,
        })
    if domain:
        records.append({
            "type": "TXT",
            "name": domain,
            "content": SPF_RECORD_VALUE,
            "purpose": "spf",
            "required": True,
        })
        records.append({
            "type": "TXT",
            "name": f"_dmarc.{domain}",
            "content": DMARC_RECORD_VALUE.format(domain=domain),
            "purpose": "dmarc",
            "required": False,
        })
    return records


def ensure_dkim(cli, email_domain_id):
    """确保某域名下至少有一个 DKIM：已有就返回第一个（优先 ACTIVE），
    没有就新建一个（选择器名 mbot-<8 位随机十六进制）。

    域名刚创建时还在 CREATING，OCI 会 409 拒绝建 DKIM：先查域名状态，
    不是 ACTIVE 就抛 ValueError 明说“还在创建中，请稍后再试”，别把
    裸 409 丢给向导/机器人。

    返回 (dkim 精简字典, created: bool)。
    """
    domain = get_email_domain(cli, email_domain_id)
    state = (domain.get("lifecycle-state") or "").upper()
    if state != "ACTIVE":
        raise ValueError(
            f"域名还在创建中（状态：{state}），请稍后再试")
    dkims = list_dkims(cli, email_domain_id)
    for dkim in dkims:
        if (dkim.get("lifecycle-state") or "").upper() == "ACTIVE":
            return dkim, False
    if dkims:
        return dkims[0], False
    selector = f"mbot-{secrets.token_hex(4)}"
    created = cli.sdk_create_dkim(email_domain_id, selector)
    return _simplify_dkim(created), True


def repair_dkim(cli, email_domain_id):
    """修复 / 重新生成某域名的 DKIM（SDK 直调）。

    OCI 的 DKIM 没有“原地重新生成”接口：修复 = 删掉该域名下现有的
    全部 DKIM，再新建一个（新选择器、新密钥对）。删完建新后必须
    按返回的 DNS 记录重新配 CNAME（旧记录随之失效），并等 DNS
    生效后 OCI 才会把新 DKIM 置为 ACTIVE。

    返回 {"dkim": <新 DKIM 精简字典>, "dns_records": [...]}，
    dns_records 是新 DKIM 需要配的记录（含 SPF / DMARC 建议）。
    """
    domain = get_email_domain(cli, email_domain_id)
    for dkim in list_dkims(cli, email_domain_id):
        cli.sdk_delete_dkim(dkim.get("id"))
    selector = f"mbot-{secrets.token_hex(4)}"
    created = cli.sdk_create_dkim(email_domain_id, selector)
    dkim = _simplify_dkim(created)
    return {"dkim": dkim,
            "dns_records": dkim_dns_records(domain.get("name"), dkim)}


# ================= 测试发送 =================

def smtp_host_for_region(region):
    """OCI Email Delivery SMTP 入口主机名：smtp.email.<区域>.oci.oraclecloud.com。"""
    def _py():
        if not region or not isinstance(region, str):
            return [False, "region 不能为空"]
        return [True, SMTP_HOST_TEMPLATE.format(region=region.strip())]

    # 纯判定双跑 batch30/smtp_host；非 ASCII 只走 Python。
    if _rust.ascii_or_none(region):
        ok, value = _rust.dispatch(
            "batch30", "smtp_host", {"region": region}, _py)
    else:
        ok, value = _py()
    if not ok:
        raise ValueError(value)
    return value


def send_test_email(smtp_host, smtp_username, smtp_password,
                    sender, recipient, subject=None, body=None,
                    smtp_factory=None, timeout=30):
    """用给定的 SMTP 凭据发一封测试邮件，验证发信链路是否通。

    参数：
      - smtp_host：SMTP 主机（smtp_host_for_region(区域) 得到），
        端口固定 587 + STARTTLS。
      - smtp_username / smtp_password：SMTP 凭据（只进当次请求的
        内存；本函数不记日志、不写文件，调用方也不得保存）。
      - sender：发件人（须是已批准且已验证的发件人）。
      - recipient：收件人（测试邮件发到这个邮箱）。
      - smtp_factory：可注入的 SMTP 类（默认 smtplib.SMTP），
        供测试 mock 用；生产不要传。

    成功返回 {"sent": True, "smtp_host": ..., "from": ...,
    "to": ...}；SMTP 登录 / 发送失败时抛 smtplib.SMTPException
    （或 OSError），由调用方转成对外错误。
    """
    if not is_valid_email(sender):
        raise ValueError(f"发件人邮箱格式不正确：{sender!r}")
    if not is_valid_email(recipient):
        raise ValueError(f"收件人邮箱格式不正确：{recipient!r}")
    if not smtp_host or not smtp_username or not smtp_password:
        raise ValueError("SMTP 主机、用户名、密码都不能为空")
    msg = EmailMessage()
    msg["From"] = sender.strip()
    msg["To"] = recipient.strip()
    msg["Subject"] = subject or "M_Bot 测试邮件"
    msg.set_content(body or
                    "这是一封来自 M_Bot Email Delivery 的测试邮件，"
                    "收到它说明发信链路已通。")
    factory = smtp_factory or smtplib.SMTP
    smtp = factory(smtp_host, SMTP_PORT, timeout=timeout)
    try:
        # 必须传默认上下文：无 context 时 smtplib 不校验证书，
        # 中间人可冒充 SMTP 入口截获登录凭据。
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(smtp_username, smtp_password)
        smtp.send_message(msg)
    finally:
        try:
            smtp.quit()
        except Exception:  # noqa: BLE001 - 收尾失败不掩盖发送结果
            pass
    return {"sent": True, "smtp_host": smtp_host,
            "from": sender.strip(), "to": recipient.strip()}
