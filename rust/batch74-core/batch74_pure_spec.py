"""Batch74 pure spec: web/routes/create (VERSION 3.42). Synthetic only.

Side effects (resolve/CLI/keygen/file/task start) are inputs/markers.
Password is presence-only, never a value.
"""
VERSION = "3.42"
KEY_LIMIT = 16384
KEY_PREFIXES = ["ssh-rsa", "ssh-ed25519", "ecdsa-sha2-nistp256",
                "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
                "sk-ssh-ed25519@openssh.com",
                "sk-ecdsa-sha2-nistp256@openssh.com", "ssh-dss"]
IMAGE_SUFFIXES = [["-aarch64", "aarch64"], ["-x86", "x86_64"]]
SHAPE_ARCH = {"A1": "aarch64", "E2": "x86_64"}
ARCH_SHAPE = {"aarch64": "VM.Standard.A1.Flex",
              "x86_64": "VM.Standard.E2.1.Micro"}
IP_MODES = ["ephemeral", "reserved_existing", "reserved_new"]
AD_PLACEHOLDER = "xxxx:AP-SINGAPORE-1-AD-1"
SUBNET_PLACEHOLDER = "ocid1.subnet.oc1..xxxxxxxx"
KEYS_PLACEHOLDER = "/path/to/keys.pub"
DD_DISABLED = "DD 已暂停维护，请勿使用"
PASSWORD_NOTICE = ("root 密码只显示一次，请立即记下；之后任何接口都不会再返回它，"
                   "开机成功通知里会带密码和 SSH 端口。")


def _err(status, msg):
    return {"status": status, "body": {"ok": False, "error": msg}}


def _ok(body, status=200):
    return {"status": status, "body": {"ok": True, **body}}


def _s(v):
    return v if isinstance(v, str) else ""


def _strip(v):
    return v.strip() if isinstance(v, str) else ""


def _num(v, default=0):
    if isinstance(v, bool):
        return int(v)
    return v if isinstance(v, (int, float)) else default


def _join(base, name):
    base = _s(base)
    if not base:
        return name
    return base.rstrip("/") + "/" + name if base != "/" else "/" + name


def _stage_err(inp, stages):
    stage = inp.get("error_stage")
    if stage in stages:
        text = inp.get("error_text") or ""
        if stage == "oci" or stage.endswith("_oci"):
            return _err(502, "<oci_error:%s>" % text)
        return _err(400, text)
    return None


def ssh_keys_target(inp):
    configured = _strip(inp.get("configured"))
    if configured and configured != KEYS_PLACEHOLDER \
            and configured.startswith("/"):
        target = configured
    else:
        target = _join(inp.get("home"), "admin_ssh_keys.pub")
    return {"target": target, "call": ["strip", "isabs"]}


def _basic_key_ok(line):
    parts = line.split()
    return len(parts) >= 2 and parts[0] in KEY_PREFIXES and bool(parts[1])


def parse_ssh_keys(inp):
    if inp.get("decode_error"):
        return {"keys": [], "error": "上传的不是文本文件", "call": ["decode"]}
    text = _s(inp.get("text"))
    if "PRIVATE KEY-----" in text:
        return {"keys": [], "error": "上传的是私钥，不是公钥（.pub 文件）",
                "call": ["decode"]}
    candidates = []
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            candidates.append(line)
    validated = inp.get("validated")
    keys = []
    for i, line in enumerate(candidates):
        ok = _basic_key_ok(line)
        if isinstance(validated, list) and i < len(validated):
            v = validated[i]
            ok = v.get("ok", True) if isinstance(v, dict) else bool(v)
        elif isinstance(validated, dict) and line in validated:
            v = validated[line]
            ok = v.get("ok", True) if isinstance(v, dict) else bool(v)
        if not ok:
            return {"keys": [],
                    "error": "有一行不是合法的 SSH 公钥：%s……" % line[:40],
                    "call": ["decode", "validate"]}
        keys.append(line)
    if not keys:
        return {"keys": [], "error": "文件里没有合法的 SSH 公钥",
                "call": ["decode", "validate"]}
    deduped = inp.get("deduped")
    if isinstance(deduped, list):
        keys = deduped
    else:
        seen, out = set(), []
        for k in keys:
            if k not in seen:
                seen.add(k)
                out.append(k)
        keys = out
    return {"keys": keys, "error": None, "call": ["decode", "validate", "dedupe"]}


def _required_arch(shape):
    shape = _s(shape)
    for token, arch in SHAPE_ARCH.items():
        if token in shape:
            return arch
    return None


def check_image_shape(inp):
    shape, arch = inp.get("shape"), inp.get("arch")
    required = _required_arch(shape)
    if not arch or required is None or arch == required:
        return {"ok": True, "error": None, "required_arch": required,
                "suggested_shape": ARCH_SHAPE.get(arch)}
    label = "ARM" if arch == "aarch64" else "x86"
    suggest = ARCH_SHAPE.get(arch, arch)
    msg = ("镜像架构与形状不匹配：镜像是 %s（%s），形状 %s 需要 %s 镜像。"
           "请换成 %s 镜像，或把形状改成 %s。"
           % (arch, label, shape, required, required, suggest))
    return {"ok": False, "error": msg, "required_arch": required,
            "suggested_shape": suggest}


def resolve_image_id(inp):
    image = _s(inp.get("image"))
    arch = None
    for suffix, a in IMAGE_SUFFIXES:
        if image.endswith(suffix):
            arch = a
            break
    call = ["get_source"]
    if arch is None:
        if "xxxxxxxx" in image:
            return {"ok": False, "image_id": None, "arch": None,
                    "error": "镜像 OCID 是占位符：请在 web/config.py 的 "
                             "IMAGE_IDS 里填入真实镜像 OCID 后再创建。",
                    "call": call}
        return {"ok": True, "image_id": image or None, "arch": None,
                "error": None, "call": call}
    table = inp.get("table")
    table_id = table.get(arch) if isinstance(table, dict) else table
    region = inp.get("region")
    wanted = region.lower() if isinstance(region, str) and region else None
    table_region = inp.get("table_region")
    if wanted and table_region == wanted:
        return {"ok": True, "image_id": table_id, "arch": arch,
                "error": None, "call": call}
    if table_region is not None and wanted and table_region != wanted:
        resolved = inp.get("resolved") if inp.get("usable_cli") else None
        return {"ok": True, "image_id": resolved or table_id, "arch": arch,
                "error": None, "call": call + ["resolve_image"]}
    if not table_id or (isinstance(table_id, str)
                        and "xxxxxxxx" in table_id):
        if inp.get("usable_cli"):
            if inp.get("error_text"):
                return {"ok": False, "image_id": None, "arch": arch,
                        "error": "%s请在 web/config.py 的 IMAGE_IDS 里填入"
                                 "真实值后再创建。" % inp["error_text"],
                        "call": call + ["resolve_image"]}
            return {"ok": True, "image_id": inp.get("resolved"),
                    "arch": arch, "error": None,
                    "call": call + ["resolve_image"]}
        return {"ok": False, "image_id": None, "arch": arch,
                "error": "未配置 %s 架构的真实镜像 OCID：请在 web/config.py "
                         "的 IMAGE_IDS 里填入真实值后再创建。" % arch,
                "call": call}
    return {"ok": True, "image_id": table_id, "arch": arch, "error": None,
            "call": call}


def notify_chat_id(inp):
    bark = inp.get("bark_chat")
    if bark:
        chat = bark
    else:
        allowed = inp.get("allowed")
        chat = allowed[0] if isinstance(allowed, list) and allowed else bark
    return {"chat_id": chat}


def _ad_region(ad):
    if not ad or not isinstance(ad, str):
        return None
    tail = ad.split(":")[-1]
    idx = tail.rfind("-AD-")
    if idx <= 0:
        return None
    return tail[:idx].lower()


def ad_region(inp):
    return {"region": _ad_region(inp.get("ad"))}


def normalize_ad(inp):
    ad = _strip(inp.get("ad"))
    if not ad or ":" in ad:
        return {"ad": ad, "error": None, "call": ["strip"]}
    if _ad_region(ad) is None:
        return {"ad": ad, "error": None, "call": ["strip"]}
    deploy = {} if inp.get("error") else inp.get("deploy")
    planned = _strip(deploy.get("ad")) if isinstance(deploy, dict) else ""
    if planned and planned.upper().endswith(ad.upper()):
        return {"ad": planned, "error": None,
                "call": ["strip", "deploy_defaults"]}
    example = planned or "amiO:US-SANJOSE-1-AD-1"
    msg = ("可用域 %s 缺少租户前缀，OCI 不接受：请填完整可用域（如 %s），"
           "面板创建页的默认值里有；或先在 region_plans.json 里配好该区域。"
           % (ad, example))
    return {"ad": ad, "error": msg, "call": ["strip", "deploy_defaults"]}


def create_defaults_route(inp):
    profile = inp.get("profile") or inp.get("default")
    err = _stage_err(inp, ("effective_value", "value"))
    if err:
        return err
    if inp.get("error_text") and inp.get("error_stage") is None \
            and inp.get("eff_region") is None:
        return _err(400, inp["error_text"])
    deploy = inp.get("deploy") if isinstance(inp.get("deploy"), dict) else {}
    ad = _s(deploy.get("ad"))
    subnet = _s(deploy.get("subnet"))
    if ad == AD_PLACEHOLDER:
        ad = ""
    if subnet == SUBNET_PLACEHOLDER:
        subnet = ""
    eff = inp.get("eff_region") or inp.get("region")
    adr = _ad_region(ad)
    if adr is not None and eff and adr != eff:
        ad, subnet = "", ""
    return _ok({"profile": profile, "region": eff,
                "availability_domain": ad, "subnet_id": subnet,
                "ssh_keys": "", "ssh_keys_exists": False,
                "call": ["effective_region", "deploy_defaults",
                         "ssh_keys_target"]})


def reserved_ips_route(inp):
    err = _stage_err(inp, ("resolve_value", "resolve_oci", "value", "oci"))
    if err:
        return err
    ips = inp.get("ips")
    return _ok({"profile": inp.get("profile"), "region": inp.get("region"),
                "ips": ips if isinstance(ips, list) else [],
                "call": ["resolve_profile", "list_reserved_ips"]})


def _body(inp):
    b = inp.get("body")
    return b if isinstance(b, dict) else {}


def create_instance_route(inp):
    body = _body(inp)
    call = []
    dd = bool(body.get("dd"))
    if dd and inp.get("dd_enabled") is False:
        return _err(400, DD_DISABLED)
    min_delay = _num(body.get("min_delay_seconds"), 0)
    max_delay = _num(body.get("max_delay_seconds"), 0)
    if max_delay < min_delay:
        return _err(400, "最大延迟（%s 秒）不能小于最小延迟（%s 秒）"
                    % (_fmt_num(max_delay), _fmt_num(min_delay)))
    mode = body.get("public_ip_mode") or "ephemeral"
    if mode not in IP_MODES:
        return _err(400, "公网 IP 选项无效：%s（应为 ephemeral / "
                         "reserved_existing / reserved_new）" % mode)
    reserved = _strip(body.get("reserved_ip_id"))
    if mode == "reserved_existing" and not reserved:
        return _err(400, "已选“使用已有保留 IP”，但没有指定保留 IP")
    shape = body.get("shape")
    if inp.get("cap_error") and _required_arch(shape) == "aarch64":
        return _err(400, inp["cap_error"])
    priv = inp.get("priv_error")
    if priv:
        if isinstance(priv, dict):
            return _err(int(_num(priv.get("status"), 403)),
                        priv.get("detail") or "")
        return _err(403, priv)
    err = _stage_err(inp, ("resolve_value", "resolve_oci",
                           "effective_value", "normalize_value"))
    if err:
        return err
    call += ["resolve_profile", "effective_region", "normalize_ad"]
    region = inp.get("region") or body.get("region")
    ad = inp.get("normalized_ad")
    if ad is None:
        ad = body.get("availability_domain")
    adr = _ad_region(ad)
    if adr is not None and region and adr != region:
        profile = body.get("profile") or inp.get("default")
        return _err(400, "可用域是 %s 区的，与所选区域 %s 不一致：%s/%s "
                         "还没有配置开机网络，请先在 region_plans.json 里"
                         "配好，或切到已配置的账号/区域再创建。"
                    % (adr, region, profile, region))
    if inp.get("can_ok") is False:
        return _err(400, "配额预检不通过：%s" % (inp.get("can_reason") or ""))
    call += ["can_launch", "resolve_image", "validate_image", "check_shape"]
    if inp.get("image_error"):
        return _err(400, inp["image_error"])
    image_id = inp.get("image_id") or body.get("image_id") or body.get("image")
    arch = inp.get("image_arch")
    if isinstance(image_id, str) and "xxxxxxxx" in image_id:
        for suffix, a in IMAGE_SUFFIXES:
            if image_id.endswith(suffix):
                arch = a
                break
    chk = check_image_shape({"shape": shape, "arch": arch})
    if not chk["ok"]:
        return _err(400, chk["error"])
    root_login = body.get("root_login", True)
    password_present = bool(root_login and (body.get("password_present")
                                            or inp.get("generated_password_present")))
    script = _strip(body.get("user_data")) or None
    if password_present or dd:
        call.append("build_user_data")
        user_data = inp.get("built_user_data")
    else:
        user_data = script
    key = _strip(body.get("ssh_public_key") or body.get("key"))
    if key:
        call.append("validate_key")
        v = inp.get("validated_key")
        if v is False or isinstance(v, str):
            return _err(400, "SSH 公钥内容无效：%s" % (v or ""))
    params = {
        "availability_domain": ad, "shape": shape,
        "ocpus": _num(body.get("ocpus"), 0),
        "memory_gb": _num(body.get("memory_gb", body.get("memory")), 0),
        "image_id": image_id, "subnet_id": body.get("subnet_id"),
        "display_name": body.get("display_name"),
        "ssh_keys_file": body.get("ssh_keys_file"),
        "ssh_public_key": key or None,
        "ssh_keys_target": inp.get("target"),
        "boot_volume_size_gb": body.get("boot_volume_size_gb",
                                        body.get("boot")),
        "assign_public_ip": bool(body.get("assign_public_ip", True))
        if mode == "ephemeral" else False,
        "reserved_ip_id": reserved if mode == "reserved_existing"
        and reserved else None,
        "create_reserved_ip": mode == "reserved_new",
        "enable_ipv6": bool(body.get("enable_ipv6")),
        "min_delay_seconds": min_delay, "max_delay_seconds": max_delay,
        "user_data": user_data, "dd": dd,
        "install_guard": bool(body.get("install_guard", True)),
        "disable_password_login": bool(body.get("disable_password_login",
                                                True)),
        "ssh_port": body.get("ssh_port"),
        "init_script": body.get("init_script"),
    }
    notify_in = inp.get("notify") if isinstance(inp.get("notify"), dict) else {}
    notify = {
        "token_present": bool(notify_in.get("token_present")),
        "chat_id": notify_chat_id(notify_in)["chat_id"],
        "profile": body.get("profile") or inp.get("default"),
        "profile_label": notify_in.get("profile_label"),
        "region": region, "region_label": notify_in.get("region_label"),
        "code": notify_in.get("code"), "home": notify_in.get("home"),
        "password_present": password_present, "lang": notify_in.get("lang"),
    }
    err = _stage_err(inp, ("start_value", "start_oci", "value", "oci"))
    if err:
        return err
    call.append("start_create_task")
    return _ok({"task_id": inp.get("task_id") or "<task_id>",
                "password_present": password_present,
                "one_time": password_present,
                "notice": PASSWORD_NOTICE if password_present else None,
                "params": params, "notify": notify, "call": call})


def _fmt_num(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def list_create_tasks_route(inp):
    tasks = inp.get("tasks")
    return _ok({"tasks": tasks if isinstance(tasks, list) else []})


def get_create_task_route(inp):
    if inp.get("task") is None:
        return _err(404, "任务不存在：%s" % inp.get("id"))
    return _ok({"task": inp["task"]})


def cancel_create_task_route(inp):
    if inp.get("task") is None:
        return _err(404, "任务不存在：%s" % inp.get("id"))
    if not inp.get("cancelled"):
        return _err(400, "任务已结束，无法取消")
    return _ok({"id": inp.get("id"), "call": ["cancel_task"]})


def delete_create_task_route(inp):
    if inp.get("task") is None:
        return _err(404, "任务不存在：%s" % inp.get("id"))
    if not inp.get("deleted"):
        return _err(400, "任务还在运行中，请先取消")
    return _ok({"id": inp.get("id"), "call": ["delete_task"]})


def generate_keypair_route(inp):
    call = ["mkdtemp", "ssh-keygen -t ed25519", "validate_key", "rmtree"]
    if not inp.get("which"):
        return _err(500, "服务器上没有 ssh-keygen，无法生成密钥对")
    if inp.get("error_stage") == "timeout":
        return _err(500, "生成密钥对超时")
    if _num(inp.get("returncode"), 0) != 0:
        return _err(500, "生成密钥对失败：ssh-keygen 未成功")
    public = _strip(inp.get("public"))
    if inp.get("validated") is False or not _basic_key_ok(public):
        return _err(500, "生成的公钥校验失败")
    if not inp.get("private_present"):
        return _err(500, "生成的私钥格式异常")
    return _ok({"public_key": public, "private_key_present": True,
                "call": call})


def upload_keys_route(inp):
    if _num(inp.get("raw_len"), 0) > KEY_LIMIT:
        return _err(400, "公钥文件超过 16KB")
    if inp.get("error"):
        e = inp["error"]
        return _err(400, e if isinstance(e, str) else str(e))
    keys = inp.get("keys") if isinstance(inp.get("keys"), list) else []
    existing_in = inp.get("existing")
    existing = []
    if isinstance(existing_in, str):
        for raw in existing_in.splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and _basic_key_ok(line):
                existing.append(line)
    elif isinstance(existing_in, list):
        existing = list(existing_in)
    seen, ex_dedup = set(), []
    for k in existing:
        if k not in seen:
            seen.add(k)
            ex_dedup.append(k)
    if isinstance(inp.get("merged"), list):
        merged = inp["merged"]
    else:
        merged = list(ex_dedup)
        for k in keys:
            if k not in seen:
                seen.add(k)
                merged.append(k)
    if inp.get("error_text") or inp.get("error_stage") == "os":
        return _err(500, "写入公钥文件失败：%s" % (inp.get("error_text") or ""))
    return _ok({"target": inp.get("target"),
                "added": len(merged) - len(ex_dedup),
                "total": len(merged), "keys": merged,
                "call": ["read:16385", "parse_ssh_keys", "makedirs",
                         "write", "chmod:600"]})


def create_body_defaults(inp):
    return {"body": {
        "profile": None, "region": None, "target": None,
        "shape": {"required": True}, "image_id": {"required": True},
        "subnet_id": {"required": True},
        "availability_domain": {"required": True},
        "display_name": {"required": True},
        "ocpus": 0, "memory_gb": 0, "ssh_keys_file": "", "ssh_public_key": "",
        "boot_volume_size_gb": {"default": None, "min": 50, "max": 200},
        "assign_public_ip": True, "enable_ipv6": False,
        "public_ip_mode": "ephemeral", "reserved_ip_id": None,
        "min_delay_seconds": {"default": 0, "min": 0},
        "max_delay_seconds": {"default": 0, "min": 0},
        "user_data": "", "root_login": True, "password_present": False,
        "dd": False, "install_guard": True, "disable_password_login": True,
        "ssh_port": {"default": None, "min": 1, "max": 65535}}}


def create_constants(inp):
    return {"version": VERSION, "key_limit": KEY_LIMIT,
            "key_prefixes": KEY_PREFIXES, "image_suffixes": IMAGE_SUFFIXES,
            "shape_arch": SHAPE_ARCH, "arch_shape": ARCH_SHAPE,
            "ip_modes": IP_MODES, "dd_disabled": DD_DISABLED,
            "password_notice": PASSWORD_NOTICE,
            "ad_placeholder": AD_PLACEHOLDER,
            "subnet_placeholder": SUBNET_PLACEHOLDER,
            "keys_placeholder": KEYS_PLACEHOLDER,
            "routes": [
                {"method": "GET", "path": "/api/create/defaults"},
                {"method": "GET", "path": "/api/create/reserved-ips"},
                {"method": "POST", "path": "/api/create/instance"},
                {"method": "GET", "path": "/api/create/tasks"},
                {"method": "GET", "path": "/api/create/tasks/{id}"},
                {"method": "POST", "path": "/api/create/tasks/{id}/cancel"},
                {"method": "DELETE", "path": "/api/create/tasks/{id}"},
                {"method": "POST", "path": "/api/create/generate-keypair"},
                {"method": "POST", "path": "/api/create/upload-keys"}]}


OPS = {
    "ssh_keys_target": ssh_keys_target,
    "parse_ssh_keys": parse_ssh_keys,
    "check_image_shape": check_image_shape,
    "resolve_image_id": resolve_image_id,
    "notify_chat_id": notify_chat_id,
    "ad_region": ad_region,
    "normalize_ad": normalize_ad,
    "create_defaults_route": create_defaults_route,
    "reserved_ips_route": reserved_ips_route,
    "create_instance_route": create_instance_route,
    "list_create_tasks_route": list_create_tasks_route,
    "get_create_task_route": get_create_task_route,
    "cancel_create_task_route": cancel_create_task_route,
    "delete_create_task_route": delete_create_task_route,
    "generate_keypair_route": generate_keypair_route,
    "upload_keys_route": upload_keys_route,
    "create_body_defaults": create_body_defaults,
    "create_constants": create_constants,
}
