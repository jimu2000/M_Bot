#!/usr/bin/env python3
"""Web 面板认证：密码哈希、登录失败锁定、会话管理。

  - 密码哈希用标准库 hashlib.pbkdf2_hmac（sha256，600000 次，盐 16 字节），
    格式 "pbkdf2_sha256$iterations$salt_hex$hash_hex"，只存哈希不存明文。
    迭代数 600000 是 OWASP 对 PBKDF2-HMAC-SHA256 的推荐值（2026-01-06
    审计跟进：原 100000 次偏低）；verify_password 从哈希串里读迭代数，
    所以旧哈希（100000 次）仍可验证，新密码用新强度生成。Argon2id 未
    采用：需新增 argon2-cffi 依赖（部署环境无该包）且要做双格式迁移，
    PBKDF2-SHA256@600k 已满足 OWASP 建议，暂不引入。
  - 登录失败锁定：连续失败达阈值后锁定，锁定时长翻倍增长
    （1 → 2 → 4 → 8 → 16 → 30 分钟封顶）。
  - 会话用 secrets.token_urlsafe 生成 token，存 SQLite（见
    web/auth_store.py），多 worker 共享同一文件；过期自动失效。

命令行用法（生成管理员密码哈希）：
    python3 -m web.auth
按提示输入两次密码后打印哈希，把它设为环境变量 MBOT_WEB_PASSWORD_HASH。
"""

import getpass
import hashlib
import hmac
import secrets
import sys
import time

from web import config
from web.auth_store import AuthDB, default_db_path

# ================= 配置区（改这里） =================
# Password hash algorithm and parameters (pbkdf2_hmac, stdlib implementation, no third-party dependency). 密码哈希算法与参数（pbkdf2_hmac，标准库实现，不依赖第三方包）。
HASH_ALGORITHM = "sha256"
# PBKDF2 work factor (OWASP recommendation for PBKDF2-HMAC-SHA256 is
# 600000; was 100000 before the 2026-01-06 audit follow-up). Old hashes
# keep working: verify_password reads the iteration count from the stored
# hash string. PBKDF2 工作因子（OWASP 推荐 60 万次；审计跟进前是 10 万次）。
# 旧哈希仍可用：校验时从哈希串里读迭代数。
HASH_ITERATIONS = 600000
SALT_BYTES = 16
# Hash string format: pbkdf2_sha256$iterations$salt_hex$hash_hex. 哈希字符串格式：pbkdf2_sha256$iterations$salt_hex$hash_hex。
HASH_PREFIX = "pbkdf2_sha256"
# =====================================================


# ---------------- 密码哈希 ----------------

def hash_password(password, iterations=HASH_ITERATIONS):
    """对明文密码做 pbkdf2 哈希，返回可存入配置的哈希字符串。"""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(HASH_ALGORITHM, password.encode("utf-8"),
                                 salt, iterations)
    return (f"{HASH_PREFIX}${iterations}"
            f"${salt.hex()}${digest.hex()}")


def hash_iterations(stored_hash):
    """从哈希串里读出迭代数；格式不对返回 None。

    L5（2026-01-07 第五份审计）：登录成功时凭它判断旧哈希
    （100000 次）是否需要透明升级到 600000 次。
    """
    if not stored_hash:
        return None
    try:
        prefix, iterations, _salt_hex, _hash_hex = stored_hash.split("$")
        if prefix != HASH_PREFIX:
            return None
        return int(iterations)
    except (ValueError, TypeError):
        return None


def needs_rehash(stored_hash):
    """该哈希是否低于当前强度（迭代数 < HASH_ITERATIONS）。

    格式不对/读不出迭代数时返回 False（verify 本来就会拒绝它，
    不在这里升级）。
    """
    iterations = hash_iterations(stored_hash)
    if iterations is None:
        return False
    return iterations < HASH_ITERATIONS


def verify_password(password, stored_hash):
    """验证明文密码是否与存储的哈希匹配。

    stored_hash 格式不对（或为空）时返回 False，不抛异常。
    用 hmac.compare_digest 做恒定时间比较，防时序攻击。
    """
    if not password or not stored_hash:
        return False
    try:
        prefix, iterations, salt_hex, hash_hex = stored_hash.split("$")
        if prefix != HASH_PREFIX:
            return False
        iterations = int(iterations)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, TypeError):
        return False
    digest = hashlib.pbkdf2_hmac(HASH_ALGORITHM, password.encode("utf-8"),
                                 salt, iterations)
    return hmac.compare_digest(digest, expected)


# ---------------- 登录失败锁定 ----------------

class LoginGuard:
    """登录失败锁定：SQLite 记失败次数与锁定到期时间（多 worker 共享）。

    双维限流（2026-01-06 审计）：用户名维 + IP 维同时计。
    同一用户名连续失败达阈值后锁定该用户名；同一 IP 上不同用户名
    累计失败达阈值后锁定该 IP（防换用户名撞库）。is_locked() 任一
    维锁定即返回 True；record_success() 只清用户名维（IP 维靠锁定
    到期自然解除，避免一次成功登录就洗掉攻击者的 IP 计数）。
    存储键：用户名维用用户名本身（与旧数据兼容），IP 维用
    "__ip__:<ip>" 前缀；ip 不传时只走用户名维（旧调用兼容）。
    规则：同一用户名连续失败达阈值（默认 5 次）后锁定；
    锁定时长从 1 分钟起，每锁定一次翻倍，30 分钟封顶。
    登录成功后失败次数与锁定级别全部清零。
    record_failure() 的“读-递增-判定锁定”在同一个 BEGIN IMMEDIATE
    事务里做，两个 worker 同时记失败时后到的那方读到最新值，
    不会把同一次失败算两次、也不会漏锁。
    """

    def __init__(self, threshold=None, base_minutes=None, max_minutes=None,
                 db_path=None):
        self.threshold = (config.LOCKOUT_THRESHOLD
                          if threshold is None else threshold)
        self.base_minutes = (config.LOCKOUT_BASE_MINUTES
                             if base_minutes is None else base_minutes)
        self.max_minutes = (config.LOCKOUT_MAX_MINUTES
                            if max_minutes is None else max_minutes)
        self._db = AuthDB(db_path)

    @staticmethod
    def _keys(username, ip=None):
        """本次失败要计数的键：用户名维 +（有 IP 时）IP 维。"""
        keys = [username or ""]
        if ip:
            keys.append(f"__ip__:{ip}")
        return keys

    def is_locked(self, username, ip=None):
        """该用户（或该 IP）当前是否处于锁定中。"""
        return self.remaining_lock_seconds(username, ip) > 0

    def remaining_lock_seconds(self, username, ip=None):
        """剩余锁定时长（秒）；未锁定返回 0（取两维中较长的）。"""
        keys = self._keys(username, ip)
        remaining = 0
        with self._db.transaction() as conn:
            for key in keys:
                row = conn.execute(
                    "SELECT locked_until FROM login_guard WHERE username=?",
                    (key,)).fetchone()
                if row:
                    remaining = max(remaining, int(row[0] - time.time()))
        return max(0, remaining)

    def record_failure(self, username, ip=None):
        """记一次登录失败；达阈值时锁定（时长按锁定级别翻倍，封顶）。

        用户名维与 IP 维各记一次（同一事务里）；已锁定的维不再
        重复记（避免锁定期间的尝试延长锁定时长）。
        """
        for key in self._keys(username, ip):
            with self._db.transaction(immediate=True) as conn:
                row = conn.execute(
                    "SELECT failures, locked_until, lock_level "
                    "FROM login_guard WHERE username=?",
                    (key,)).fetchone()
                if row is None:
                    failures, locked_until, lock_level = 0, 0.0, 0
                else:
                    failures, locked_until, lock_level = row
                if locked_until > time.time():
                    # While locked, do not count further attempts (so tries during the lockout do not extend it). 已锁定时不再重复记（避免锁定期间的尝试延长锁定时长）。
                    continue
                failures += 1
                if failures >= self.threshold:
                    minutes = min(self.base_minutes * (2 ** lock_level),
                                  self.max_minutes)
                    locked_until = time.time() + minutes * 60
                    lock_level += 1
                    failures = 0
                conn.execute(
                    "INSERT OR REPLACE INTO login_guard "
                    "(username, failures, locked_until, lock_level) "
                    "VALUES (?,?,?,?)",
                    (key, failures, locked_until, lock_level))

    def record_success(self, username, ip=None):
        """登录成功：清掉该用户的失败次数与锁定级别（IP 维不清）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM login_guard WHERE username=?",
                         (username,))

    def reset(self):
        """清空全部锁定记录（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM login_guard")


# ---------------- 二次认证失败锁定（M10） ----------------
# reauth / change-password 的旧密码校验与登录口共用同一张
# login_guard 表，但键加 "__reauth__" 前缀、与登录口的计数
# 完全分开：登录锁定不影响二次认证，二次认证锁定也不锁登录。
# 阈值与锁定时长与登录口一致（默认 5 次失败后锁定 1 分钟起、
# 翻倍、30 分钟封顶），见 config.LOCKOUT_*。

class ScopedLoginGuard(LoginGuard):
    """带键前缀的 LoginGuard：同一张表，不同命名空间互不干扰。"""

    def __init__(self, prefix, threshold=None, base_minutes=None,
                 max_minutes=None, db_path=None):
        super().__init__(threshold=threshold, base_minutes=base_minutes,
                         max_minutes=max_minutes, db_path=db_path)
        self.prefix = prefix

    def _keys(self, username, ip=None):
        """本次失败要计数的键：前缀 + 用户名维 +（有 IP 时）IP 维。"""
        keys = [f"{self.prefix}:{username or ''}"]
        if ip:
            keys.append(f"{self.prefix}:ip:{ip}")
        return keys

    def record_success(self, username, ip=None):
        """二次认证成功：清掉该用户与该 IP 的失败计数与锁定级别。"""
        with self._db.transaction(immediate=True) as conn:
            for key in self._keys(username, ip):
                conn.execute("DELETE FROM login_guard WHERE username=?",
                             (key,))


# ---------------- 会话 ----------------

class SessionStore:
    """登录会话：token -> {username, expires, password_version}，存 SQLite
    （多 worker 共享）。

    token 用 secrets.token_urlsafe 生成；get() 时过期会话自动失效并删除。
    注意：重启后会话仍在（SQLite 持久化），与以前“内存、重启即失效”
    不同——多 worker 下各 worker 启动时清会话会互相误删，所以不
    在启动时清；会话仍按 TTL（默认 12 小时，“记住我” 30 天）过期，
    登出立即失效。见 CHANGELOG v2.11。

    password_version（2026-01-06 审计）：改密时版本号 +1，旧版本
    的会话 get() 直接失效（全部旧会话一次失效，含其他设备）；
    版本存在 meta 表（key=password_version），默认 0。
    """

    def __init__(self, expire_hours=None, db_path=None):
        hours = (config.SESSION_EXPIRE_HOURS
                 if expire_hours is None else expire_hours)
        self.expire_seconds = hours * 3600
        self._db = AuthDB(db_path)

    def get_password_version(self):
        """当前密码版本号（meta 表，默认 0）。"""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='password_version'"
            ).fetchone()
        try:
            return int(row[0]) if row else 0
        except (TypeError, ValueError):
            return 0

    def bump_password_version(self):
        """改密时调用：版本号 +1，返回新版本号（旧会话随之失效）。"""
        new_version = self.get_password_version() + 1
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)",
                ("password_version", str(new_version)))
        return new_version

    def create(self, username, expire_seconds=None):
        """为用户创建一个会话，返回 token。

        expire_seconds 不传时用默认有效期；“记住我”登录时调用方
        传更长的值（cookie 的 max-age 由调用方同步延长）。
        会话记当前 password_version，改密后旧版本会话失效。"""
        token = secrets.token_urlsafe(32)
        ttl = (self.expire_seconds if expire_seconds is None
               else expire_seconds)
        expires = time.time() + ttl
        version = self.get_password_version()
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT INTO sessions (token, username, expires, "
                "password_version) VALUES (?,?,?,?)",
                (token, username, expires, version))
        return token

    def get(self, token):
        """查 token 对应的用户名；不存在、已过期或密码版本已失效返回 None。

        先读（不拿写锁）；过期/版本失效时再另起一个写事务删掉该条——
        常见路径（有效会话）不拿写锁，不阻塞其他 worker。
        """
        if not token:
            return None
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT username, expires, password_version FROM sessions "
                "WHERE token=?",
                (token,)).fetchone()
        if row is None:
            return None
        username, expires, version = row
        if expires <= time.time() or version != self.get_password_version():
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM sessions WHERE token=?",
                             (token,))
            return None
        return username

    def revoke(self, token):
        """注销会话（token 不存在时静默跳过）。"""
        if token:
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM sessions WHERE token=?",
                             (token,))

    def revoke_user(self, username):
        """吊销某用户的全部会话（“登出全部设备” / 改密后调用）。"""
        if username:
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM sessions WHERE username=?",
                             (username,))

    def reset(self):
        """清空全部会话（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM sessions")


# ---------------- Telegram 登录验证码 ----------------
# Telegram code login: a 6-digit code, 5 minutes to expire, single-use; codes are sent with a 60-second per-client-IP cooldown (anti-abuse). Codes are never written to logs. Telegram 验证码登录：6 位数字码，5 分钟过期，一次性；发码按客户端 IP 60 秒冷却（防刷）。验证码绝不写日志。

TELEGRAM_CODE_EXPIRE_SECONDS = 5 * 60
TELEGRAM_CODE_COOLDOWN_SECONDS = 60
# Telegram 验证码错几次才烧码（M14，2026-01-07 第五份审计）：
# 旧行为是错一次即删码，未登录者可反复发码+试错把别人的登录码
# 烧掉（登录 DoS + 消息轰炸）；现改为连续错 5 次才作废，5 次
# 以内错码不影响正确码登录。
TELEGRAM_CODE_MAX_FAILURES = 5
# 发码频控上限（M14）：在 60 秒/IP 冷却之外，同一客户端每小时
# 最多成功发码 10 次、每天最多 30 次；超限返回 429 且不发任何
# Telegram/Bark 消息。10/30 的量级：正常人一天登录几次，攻击者
# 拿同一 IP 轰炸则被掐住；多 IP 攻击仍靠 60 秒冷却 + 验证码
# 本身 5 次烧码兜底。
TELEGRAM_SEND_HOURLY_LIMIT = 10
TELEGRAM_SEND_DAILY_LIMIT = 30
# One-click login link lifetime (seconds): same as the code, 5 minutes. 一键登录链接有效期（秒）：与验证码一致，5 分钟。
MAGIC_LOGIN_EXPIRE_SECONDS = 5 * 60
# C-23（2026-01-07 ChatGPT 审计）：验证码 / Magic Token 全局上限，
# 仿照 web/captcha.py 的 CAPTCHA_MAX_STORED=1000；create() 时先清
# 过期、超限时删最旧的，存储条数恒受控。
TELEGRAM_CODE_MAX_STORED = 1000
MAGIC_TOKEN_MAX_STORED = 1000


class TelegramCodeStore:
    """Telegram 登录验证码存储（SQLite，多 worker 共享）。

    code_id -> {code, expires}：验证码 5 分钟过期，verify() 成功
    或过期时删除该条（一次性，防重放与暴力猜测）；错码只计失败
    次数，连续错 TELEGRAM_CODE_MAX_FAILURES 次才作废（M14，
    2026-01-07 第五份审计：错一次即删会被未登录者用来烧掉别人
    的登录码）。
    client_key -> 上次发码时间：同一客户端 60 秒内只能发一次码。
    verify() 的“查-删”在同一个 BEGIN IMMEDIATE 事务里做，两个
    worker 同时验同一条码时后到的那方查不到记录，不会都成功。
    """

    def __init__(self, expire_seconds=TELEGRAM_CODE_EXPIRE_SECONDS,
                 cooldown_seconds=TELEGRAM_CODE_COOLDOWN_SECONDS,
                 db_path=None, max_stored=TELEGRAM_CODE_MAX_STORED):
        self.expire_seconds = expire_seconds
        self.cooldown_seconds = cooldown_seconds
        self.max_stored = max_stored
        self._db = AuthDB(db_path)

    def cleanup_expired(self):
        """批量删过期验证码，返回删掉的条数（C-23：与 captcha 的
        purge_expired() 同一模式；create() 里顺带调用）。"""
        with self._db.transaction(immediate=True) as conn:
            cur = conn.execute(
                "DELETE FROM telegram_codes WHERE expires <= ?",
                (time.time(),))
            return cur.rowcount

    def _purge_and_enforce_cap(self, conn):
        """清过期验证码；清完仍达上限时删最旧的（按 expires 升序），
        保证 INSERT 后条数不超过 max_stored。调用方须在同一个
        BEGIN IMMEDIATE 事务里调本方法。"""
        conn.execute("DELETE FROM telegram_codes WHERE expires <= ?",
                     (time.time(),))
        count = conn.execute(
            "SELECT COUNT(*) FROM telegram_codes").fetchone()[0]
        if count >= self.max_stored:
            excess = count - self.max_stored + 1
            conn.execute(
                "DELETE FROM telegram_codes WHERE code_id IN ("
                "SELECT code_id FROM telegram_codes "
                "ORDER BY expires ASC LIMIT ?)",
                (excess,))

    def can_send(self, client_key):
        """该客户端现在能不能发码；返回 (能/不能, 剩余冷却秒数)。"""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT last_sent FROM telegram_cooldowns "
                "WHERE client_key=?",
                (client_key or "",)).fetchone()
        if row is None:
            return True, 0
        remaining = int(self.cooldown_seconds - (time.time() - row[0]))
        if remaining <= 0:
            return True, 0
        return False, remaining

    def create(self, code=None):
        """生成一条验证码，返回 (code_id, code)。

        code 不传时随机生成 6 位数字；传了则用指定值（测试用）。
        注意：本方法不记发码时间——发送成功后调用方调 mark_sent()
        记冷却（发送失败时不进冷却，用户可立即重试）。
        C-23：创建时顺手清过期条目并执行全局上限（超限删最旧的）。
        """
        if code is None:
            code = f"{secrets.randbelow(900000) + 100000:06d}"
        code_id = secrets.token_urlsafe(16)
        expires = time.time() + self.expire_seconds
        with self._db.transaction(immediate=True) as conn:
            self._purge_and_enforce_cap(conn)
            conn.execute(
                "INSERT INTO telegram_codes (code_id, code, expires) "
                "VALUES (?,?,?)",
                (code_id, code, expires))
        return code_id, code

    def mark_sent(self, client_key):
        """记下该客户端的发码时间（发送成功后调用，进 60 秒冷却）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO telegram_cooldowns "
                "(client_key, last_sent) VALUES (?,?)",
                (client_key or "", time.time()))

    def verify(self, code_id, code):
        """校验验证码：成功返回 True，否则 False。

        M14（2026-01-07 第五份审计）：错码不再一次烧掉整条码——
        按 codeId 计失败次数，连续错 TELEGRAM_CODE_MAX_FAILURES
        次（默认 5 次）才作废；5 次以内错了码还在，正确码仍能登录。
        成功与过期仍立即删码（一次性，防重放）。验证码绝不写日志。
        “查-改/删”在同一事务里，原子化，防跨 worker 重放。
        """
        if not code_id or not code:
            return False
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT code, expires, failures FROM telegram_codes "
                "WHERE code_id=?",
                (code_id,)).fetchone()
            if row is None:
                return False
            stored_code, expires, failures = row
            if expires <= time.time():
                conn.execute("DELETE FROM telegram_codes WHERE code_id=?",
                             (code_id,))
                return False
            if hmac.compare_digest(stored_code, str(code).strip()):
                conn.execute("DELETE FROM telegram_codes WHERE code_id=?",
                             (code_id,))
                return True
            failures = int(failures or 0) + 1
            if failures >= TELEGRAM_CODE_MAX_FAILURES:
                conn.execute("DELETE FROM telegram_codes WHERE code_id=?",
                             (code_id,))
            else:
                conn.execute(
                    "UPDATE telegram_codes SET failures=? WHERE code_id=?",
                    (failures, code_id))
            return False

    def check_send_limit(self, client_key):
        """该客户端的发码频控：返回 (能/不能, 剩余秒数, 维度)。

        每小时 / 每天上限见 TELEGRAM_SEND_*_LIMIT；窗口按自然
        小时/自然日（UTC epoch 整除）切分，过窗计数自动归零。
        只读，不计数——计数由 record_send() 在发送成功后做。
        """
        now = time.time()
        hour_window = int(now // 3600)
        day_window = int(now // 86400)
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT hour_window, hour_count, day_window, day_count "
                "FROM telegram_send_limits WHERE client_key=?",
                (client_key or "",)).fetchone()
        hour_count = day_count = 0
        if row is not None:
            if row[0] == hour_window:
                hour_count = int(row[1] or 0)
            if row[2] == day_window:
                day_count = int(row[3] or 0)
        if hour_count >= TELEGRAM_SEND_HOURLY_LIMIT:
            retry = int((hour_window + 1) * 3600 - now) + 1
            return False, max(retry, 1), "hourly"
        if day_count >= TELEGRAM_SEND_DAILY_LIMIT:
            retry = int((day_window + 1) * 86400 - now) + 1
            return False, max(retry, 1), "daily"
        return True, 0, ""

    def record_send(self, client_key):
        """记一次成功发码（小时/日计数各 +1，过窗归零后重计）。

        只在 Telegram 真正发出后调用（发送失败不计数，用户可立即
        重试；见 web/routes/auth.py telegram_send_code）。
        """
        now = time.time()
        hour_window = int(now // 3600)
        day_window = int(now // 86400)
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT hour_window, hour_count, day_window, day_count "
                "FROM telegram_send_limits WHERE client_key=?",
                (client_key or "",)).fetchone()
            hour_count = day_count = 0
            if row is not None:
                if row[0] == hour_window:
                    hour_count = int(row[1] or 0)
                if row[2] == day_window:
                    day_count = int(row[3] or 0)
            conn.execute(
                "INSERT OR REPLACE INTO telegram_send_limits "
                "(client_key, hour_window, hour_count, "
                " day_window, day_count) VALUES (?,?,?,?,?)",
                (client_key or "", hour_window, hour_count + 1,
                 day_window, day_count + 1))

    def reserve_send(self, client_key):
        """原子化发码预留（C-21，2026-01-07 ChatGPT 审计）。

        在同一个 BEGIN IMMEDIATE 事务里完成“查冷却 + 查小时/日
        限流 + 预留（写冷却时间、小时/日计数各 +1）”。旧流程是
        查（can_send/check_send_limit，只读）与记（mark_sent/
        record_send，发送成功后）分开、中间隔一次 Telegram API
        调用，多 worker 并发时 N 个请求可同时读到旧状态、全部
        通过、全部发送；改成先预留再发送后，并发请求里只有一个
        能拿到预留，其余在同一事务里读到已更新的状态而被拒绝。
        返回 (能/不能, 剩余秒数, 维度)，维度为 ""/"cooldown"/
        "hourly"/"daily"。预留成功后调用方必须发送；发送失败时
        调 release_send() 释放预留（冷却与计数都回滚），发送成功
        则什么都不用再做（冷却与计数已在预留时记好）。
        旧的 can_send()/check_send_limit()/mark_sent()/record_send()
        保留不动（兼容已有调用与测试），路由改走本方法。
        """
        key = client_key or ""
        now = time.time()
        hour_window = int(now // 3600)
        day_window = int(now // 86400)
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT last_sent FROM telegram_cooldowns "
                "WHERE client_key=?",
                (key,)).fetchone()
            if row is not None:
                remaining = int(self.cooldown_seconds - (now - row[0]))
                if remaining > 0:
                    return False, remaining, "cooldown"
            row = conn.execute(
                "SELECT hour_window, hour_count, day_window, day_count "
                "FROM telegram_send_limits WHERE client_key=?",
                (key,)).fetchone()
            hour_count = day_count = 0
            if row is not None:
                if row[0] == hour_window:
                    hour_count = int(row[1] or 0)
                if row[2] == day_window:
                    day_count = int(row[3] or 0)
            if hour_count >= TELEGRAM_SEND_HOURLY_LIMIT:
                retry = int((hour_window + 1) * 3600 - now) + 1
                return False, max(retry, 1), "hourly"
            if day_count >= TELEGRAM_SEND_DAILY_LIMIT:
                retry = int((day_window + 1) * 86400 - now) + 1
                return False, max(retry, 1), "daily"
            conn.execute(
                "INSERT OR REPLACE INTO telegram_cooldowns "
                "(client_key, last_sent) VALUES (?,?)",
                (key, now))
            conn.execute(
                "INSERT OR REPLACE INTO telegram_send_limits "
                "(client_key, hour_window, hour_count, "
                " day_window, day_count) VALUES (?,?,?,?,?)",
                (key, hour_window, hour_count + 1,
                 day_window, day_count + 1))
            return True, 0, ""

    def release_send(self, client_key):
        """释放一次发码预留（C-21）：发送失败时调用。

        删掉预留时写的冷却行、把本窗口的小时/日计数各 -1（不
        低于 0），让用户能立即重试、且失败不占发码额度。预留时
        要么无冷却行、要么冷却行已过期，所以直接删整行是安全的；
        计数只减属于当前窗口的那一份，过窗的旧计数不碰。
        """
        key = client_key or ""
        now = time.time()
        hour_window = int(now // 3600)
        day_window = int(now // 86400)
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM telegram_cooldowns WHERE client_key=?",
                         (key,))
            row = conn.execute(
                "SELECT hour_window, hour_count, day_window, day_count "
                "FROM telegram_send_limits WHERE client_key=?",
                (key,)).fetchone()
            if row is None:
                return
            hour_count = (max(int(row[1] or 0) - 1, 0)
                          if row[0] == hour_window else 0)
            day_count = (max(int(row[3] or 0) - 1, 0)
                         if row[2] == day_window else 0)
            conn.execute(
                "INSERT OR REPLACE INTO telegram_send_limits "
                "(client_key, hour_window, hour_count, "
                " day_window, day_count) VALUES (?,?,?,?,?)",
                (key, hour_window, hour_count,
                 day_window, day_count))

    def revoke(self, code_id):
        """作废一条验证码（发送失败时调用，不进冷却）。"""
        if code_id:
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM telegram_codes WHERE code_id=?",
                             (code_id,))

    def reset(self):
        """清空全部验证码与冷却记录（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM telegram_codes")
            conn.execute("DELETE FROM telegram_cooldowns")
            conn.execute("DELETE FROM telegram_send_limits")


class MagicLoginStore:
    """Telegram 一键登录链接的 token 存储（SQLite，多 worker 共享）。

    token -> expires：发码时随验证码一起生成，链接形如
    /login#token=...（C-20c：token 放 URL fragment，不进查询串、
    不进 nginx access_log），点开即登录。token 32 字节随机（比 6 位
    数字码强得多），5 分钟过期，consume() 无论成功失败都删除
    该条（一次性，防重放）。token 值绝不写日志。
    consume() 的“查-删”在同一个 BEGIN IMMEDIATE 事务里做，防
    跨 worker 重放。
    """

    def __init__(self, expire_seconds=MAGIC_LOGIN_EXPIRE_SECONDS,
                 db_path=None, max_stored=MAGIC_TOKEN_MAX_STORED):
        self.expire_seconds = expire_seconds
        self.max_stored = max_stored
        self._db = AuthDB(db_path)

    def cleanup_expired(self):
        """批量删过期 token，返回删掉的条数（C-23：与 captcha 的
        purge_expired() 同一模式；create() 里顺带调用）。"""
        with self._db.transaction(immediate=True) as conn:
            cur = conn.execute(
                "DELETE FROM magic_tokens WHERE expires <= ?",
                (time.time(),))
            return cur.rowcount

    def create(self):
        """生成一个一键登录 token，返回 token 字符串。

        C-23：创建时顺手清过期 token；清完仍达全局上限时删最旧的，
        保证条数恒受控，有效 token 不受影响。
        """
        token = secrets.token_urlsafe(32)
        expires = time.time() + self.expire_seconds
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM magic_tokens WHERE expires <= ?",
                         (time.time(),))
            count = conn.execute(
                "SELECT COUNT(*) FROM magic_tokens").fetchone()[0]
            if count >= self.max_stored:
                excess = count - self.max_stored + 1
                conn.execute(
                    "DELETE FROM magic_tokens WHERE token IN ("
                    "SELECT token FROM magic_tokens "
                    "ORDER BY expires ASC LIMIT ?)",
                    (excess,))
            conn.execute(
                "INSERT INTO magic_tokens (token, expires) VALUES (?,?)",
                (token, expires))
        return token

    def consume(self, token):
        """消费一个 token：存在且未过期返回 True，否则 False。

        无论结果都删除该条（一次性）；空 token 直接返回 False。
        """
        if not token:
            return False
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT expires FROM magic_tokens WHERE token=?",
                (token,)).fetchone()
            conn.execute("DELETE FROM magic_tokens WHERE token=?",
                         (token,))
            if row is None:
                return False
            return row[0] > time.time()

    def revoke(self, token):
        """作废一个 token（发码失败时调用，与验证码一起作废）。"""
        if token:
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM magic_tokens WHERE token=?",
                             (token,))

    def reset(self):
        """清空全部 token（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM magic_tokens")


# ---------------- 重新认证（敏感操作二次确认） ----------------
# 敏感 IAM 操作要求重新认证（2026-01-06 审计）：用户在短时间内
# （默认 10 分钟）重新输入过登录密码后，会话才被视为“刚认证过”，
# 敏感操作入口（见 web/deps.py require_recent_auth，IAM 组在
# web/routes/iam.py 里接线）放行；超时后须再次输入密码。
# 存储：reauth 表按会话 token 的 SHA256 记最近一次重新认证时间；
# token 本身绝不入库（只存哈希），改密/登出即失效（会话吊销后
# token 查不到，哈希记录也随之无用；logout/change-password 时
# 主动清掉本条）。

REAUTH_MAX_AGE_SECONDS = 10 * 60


class ReauthStore:
    """重新认证时间戳存储（SQLite，多 worker 共享）。

    mark(token)：记一次重新认证（当前时间）。
    is_fresh(token, max_age_seconds)：最近一次重新认证是否在
    有效期内（默认 10 分钟）；无记录返回 False。
    clear(token)：清掉一条记录（登出/改密时调用）。
    """

    def __init__(self, max_age_seconds=REAUTH_MAX_AGE_SECONDS,
                 db_path=None):
        self.max_age_seconds = max_age_seconds
        self._db = AuthDB(db_path)

    @staticmethod
    def _hash(token):
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def mark(self, token):
        """记一次重新认证（当前时间）。空 token 时静默跳过。"""
        if not token:
            return
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO reauth (token_hash, reauth_at) "
                "VALUES (?,?)",
                (self._hash(token), time.time()))

    def is_fresh(self, token, max_age_seconds=None):
        """该会话最近一次重新认证是否在有效期内。"""
        if not token:
            return False
        limit = (self.max_age_seconds if max_age_seconds is None
                 else max_age_seconds)
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT reauth_at FROM reauth WHERE token_hash=?",
                (self._hash(token),)).fetchone()
        if row is None:
            return False
        return (time.time() - float(row[0])) < limit

    def clear(self, token):
        """清掉一条重新认证记录（登出/改密时调用）。"""
        if token:
            with self._db.transaction(immediate=True) as conn:
                conn.execute("DELETE FROM reauth WHERE token_hash=?",
                             (self._hash(token),))

    def reset(self):
        """清空全部重新认证记录（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM reauth")


# Global singleton (shared across workers via the SQLite file; the path is resolved lazily from DATA_DIR on every operation, so tests patching DATA_DIR get an isolated temp file). 全局单例（经 SQLite 文件跨 worker 共享；路径每次操作都从 DATA_DIR 现算，测试 patch DATA_DIR 后单例自动用临时目录里的库）。
LOGIN_GUARD = LoginGuard(db_path=default_db_path)
# 二次认证（reauth / change-password 旧密码）失败锁定：与登录口
# 分开计数（见上面 ScopedLoginGuard 的说明）。
REAUTH_GUARD = ScopedLoginGuard("__reauth__", db_path=default_db_path)
SESSIONS = SessionStore(db_path=default_db_path)
TELEGRAM_CODES = TelegramCodeStore(db_path=default_db_path)
MAGIC_LOGIN_TOKENS = MagicLoginStore(db_path=default_db_path)
REAUTH = ReauthStore(db_path=default_db_path)


# ---------------- 命令行：生成密码哈希 ----------------

def _main():
    """`python3 -m web.auth`：交互生成管理员密码哈希。"""
    print("生成 Web 面板管理员密码哈希（哈希只显示一次，请妥善保存）")
    password = getpass.getpass("输入新密码：")
    confirm = getpass.getpass("再输入一次：")
    if not password:
        print("密码不能为空。")
        sys.exit(1)
    if password != confirm:
        print("两次密码不一致，请重新运行。")
        sys.exit(1)
    print()
    print(hash_password(password))
    print()
    print("把上面这行设为环境变量 MBOT_WEB_PASSWORD_HASH 后再启动面板，"
          "例如：")
    print("  export MBOT_WEB_PASSWORD_HASH='<上面那行>'")


if __name__ == "__main__":
    _main()
