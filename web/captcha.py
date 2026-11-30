#!/usr/bin/env python3
"""图形验证码（阶段 5 工作包 E，登录验证码，可选开启）。

  - 开关：web/config.py 的 CAPTCHA_ENABLED（环境变量
    MBOT_CAPTCHA_ENABLED=1 才开启），默认关闭，登录流程不变。
  - 生成：5 位数字/字母（去掉易混淆的 0/O/1/I/l），Pillow 画 PNG；
    Pillow 未安装时用 SVG 字符画兜底（纯标准库）。
  - 存储：SQLite（web/auth_store.py 的 AuthDB，captchas 表，多 worker
    共享；2026-01-06 审计：内存字典多 worker 下验证码跨 worker 校验
    失败，且重启即丢），5 分钟过期，校验成功后立即删除（一次性），
    校验失败同样删除（防暴力猜测）。
  - 安全：验证码答案绝不写日志；比较用 hmac.compare_digest。
  - 限流：CaptchaRateLimiter 按客户端 IP 限流（SQLite captcha_rate
    表），默认每分钟最多 20 次取码，超了返回 429 + 剩余秒数。

接口：
  - generate_captcha() -> (captcha_id, answer, image_bytes, mime)
    image_bytes 是 PNG 或 SVG 字节，mime 是对应类型。
  - verify_captcha(captcha_id, answer) -> bool（一次性，过期返回 False）。
"""

import base64
import hmac
import io
import random
import secrets
import string
import time

from web.auth_store import AuthDB, default_db_path

# ================= 配置区（改这里） =================
# Captcha charset: confusing 0/O/1/I/l are removed. 验证码字符集：去掉易混淆的 0/O/1/I/l。
CAPTCHA_CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz"
# Captcha length (characters). 验证码长度（字符数）。
CAPTCHA_LENGTH = 5
# Captcha lifetime (seconds): 5 minutes. 验证码有效期（秒）：5 分钟。
CAPTCHA_EXPIRE_SECONDS = 5 * 60
# Captcha fetch rate limit: max fetches per IP per window. 取码限流：
# 每个 IP 每窗口最多取这么多次（防刷图床/暴力猜测）。
CAPTCHA_RATE_LIMIT = 20
CAPTCHA_RATE_WINDOW_SECONDS = 60
# Max stored captchas (global cap, v2.29.2 batch 5 P2): create() 先清
# 过期、仍满则拒绝，避免未校验的过期记录无限堆积把 SQLite 撑大。
# 正常流量下 5 分钟有效期 × 人工取码根本到不了这个数；1000 是
# 防滥用的硬顶，不是配额。
CAPTCHA_MAX_STORED = 1000
# Image size (pixels). 图片尺寸（像素）。
CAPTCHA_WIDTH = 160
CAPTCHA_HEIGHT = 60
# =====================================================


class CaptchaStoreFullError(RuntimeError):
    """验证码存储已满（清掉过期后仍达上限）：调用方按 503 处理。"""

try:
    from PIL import Image, ImageDraw, ImageFont
    _PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - Pillow 未安装时的降级分支
    _PIL_AVAILABLE = False


def _random_answer(length=CAPTCHA_LENGTH):
    """生成随机验证码答案（secrets 随机，不用 random）。"""
    return "".join(secrets.choice(CAPTCHA_CHARS) for _ in range(length))


def _render_png(answer):
    """用 Pillow 画 PNG 验证码：白底 + 随机颜色字符 + 干扰线/噪点。"""
    image = Image.new("RGB", (CAPTCHA_WIDTH, CAPTCHA_HEIGHT), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    rng = random.Random()
    for _ in range(4):
        draw.line(
            [(rng.randint(0, CAPTCHA_WIDTH), rng.randint(0, CAPTCHA_HEIGHT)),
             (rng.randint(0, CAPTCHA_WIDTH), rng.randint(0, CAPTCHA_HEIGHT))],
            fill=(rng.randint(150, 220), rng.randint(150, 220),
                  rng.randint(150, 220)),
            width=1)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 34)
    except (OSError, IOError):
        font = ImageFont.load_default()
    x = 12
    for ch in answer:
        draw.text((x, rng.randint(6, 16)), ch,
                  fill=(rng.randint(0, 120), rng.randint(0, 120),
                        rng.randint(0, 120)),
                  font=font)
        x += (CAPTCHA_WIDTH - 24) // max(1, len(answer))
    for _ in range(60):
        draw.point((rng.randint(0, CAPTCHA_WIDTH - 1),
                    rng.randint(0, CAPTCHA_HEIGHT - 1)),
                   fill=(rng.randint(180, 230), rng.randint(180, 230),
                         rng.randint(180, 230)))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue(), "image/png"


def _render_svg(answer):
    """Pillow 未安装时的兜底：SVG 字符画（纯标准库生成）。"""
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{CAPTCHA_WIDTH}" height="{CAPTCHA_HEIGHT}" '
        f'viewBox="0 0 {CAPTCHA_WIDTH} {CAPTCHA_HEIGHT}">',
        f'<rect width="{CAPTCHA_WIDTH}" height="{CAPTCHA_HEIGHT}" '
        f'fill="#ffffff"/>',
    ]
    rng = random.Random()
    for _ in range(3):
        parts.append(
            f'<line x1="{rng.randint(0, CAPTCHA_WIDTH)}" '
            f'y1="{rng.randint(0, CAPTCHA_HEIGHT)}" '
            f'x2="{rng.randint(0, CAPTCHA_WIDTH)}" '
            f'y2="{rng.randint(0, CAPTCHA_HEIGHT)}" '
            f'stroke="#cccccc" stroke-width="1"/>')
    x = 14
    for ch in answer:
        color = "#%02x%02x%02x" % (rng.randint(0, 120), rng.randint(0, 120),
                                   rng.randint(0, 120))
        parts.append(
            f'<text x="{x}" y="{rng.randint(32, 48)}" '
            f'font-family="monospace" font-size="32" font-weight="bold" '
            f'fill="{color}">{ch}</text>')
        x += (CAPTCHA_WIDTH - 28) // max(1, len(answer))
    parts.append("</svg>")
    return "".join(parts).encode("utf-8"), "image/svg+xml"


def render_captcha_image(answer):
    """渲染验证码图片，返回 (图片字节, MIME 类型)。

    Pillow 可用时画 PNG，否则用 SVG 字符画兜底。
    """
    if _PIL_AVAILABLE:
        return _render_png(answer)
    return _render_svg(answer)


class CaptchaStore:
    """验证码存储（SQLite，多 worker 共享；见 web/auth_store.py 模式）。

    captchas 表：captcha_id -> {answer, expires}，5 分钟过期；
    verify() 无论成功失败都删除该条（一次性，防重放与暴力猜测）。
    过期条目在 verify 时顺带清理。答案绝不写日志。
    """

    def __init__(self, expire_seconds=CAPTCHA_EXPIRE_SECONDS,
                 db_path=None, max_stored=CAPTCHA_MAX_STORED):
        self.expire_seconds = expire_seconds
        self.max_stored = max_stored
        self._db = AuthDB(db_path)

    def cleanup_expired(self):
        """批量删过期记录，返回删掉的条数（create 时顺带调用）。"""
        with self._db.transaction(immediate=True) as conn:
            cur = conn.execute(
                "DELETE FROM captchas WHERE expires <= ?",
                (time.time(),))
            return cur.rowcount

    def create(self, answer=None):
        """生成一条验证码，返回 (captcha_id, answer)。

        answer 不传时随机生成；传了则用指定答案（测试用）。
        先批量清过期记录；清完仍达全局上限则抛 CaptchaStoreFullError
        拒绝生成（不让未校验的过期记录无限堆积）。
        """
        captcha_id = secrets.token_urlsafe(16)
        answer = answer if answer is not None else _random_answer()
        expires = time.time() + self.expire_seconds
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM captchas WHERE expires <= ?",
                         (time.time(),))
            count = conn.execute(
                "SELECT COUNT(*) FROM captchas").fetchone()[0]
            if count >= self.max_stored:
                raise CaptchaStoreFullError(
                    f"验证码存储已满（{count} 条），请稍后再试")
            conn.execute(
                "INSERT INTO captchas (captcha_id, answer, expires) "
                "VALUES (?,?,?)",
                (captcha_id, answer, expires))
        return captcha_id, answer

    def verify(self, captcha_id, answer):
        """校验验证码（一次性）：成功返回 True，否则 False。

        captcha_id 不存在、已过期、答案不符都返回 False；
        校验后无论结果都删除该条。答案比较大小写不敏感，
        用 hmac.compare_digest 做恒定时间比较。
        答案绝不写日志。“查-删”在同一事务里，原子化，防跨 worker 重放。
        """
        if not captcha_id or not answer:
            return False
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT answer, expires FROM captchas WHERE captcha_id=?",
                (captcha_id,)).fetchone()
            conn.execute("DELETE FROM captchas WHERE captcha_id=?",
                         (captcha_id,))
            if row is None:
                return False
            expected, expires = row
            if expires <= time.time():
                return False
            if not isinstance(expected, str):
                return False
            return hmac.compare_digest(expected.lower(), str(answer).lower())

    def reset(self):
        """清空全部验证码（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM captchas")


class CaptchaRateLimiter:
    """取码限流：按客户端 IP 计（SQLite captcha_rate 表，多 worker 共享）。

    每窗口（默认 60 秒）每个 IP 最多取 CAPTCHA_RATE_LIMIT 次；
    窗口外第一次取码时计数归零重算。check() 返回 (允许, 剩余秒数)。
    """

    def __init__(self, limit=CAPTCHA_RATE_LIMIT,
                 window_seconds=CAPTCHA_RATE_WINDOW_SECONDS,
                 db_path=None):
        self.limit = limit
        self.window_seconds = window_seconds
        self._db = AuthDB(db_path)

    def check(self, client_key):
        """该 IP 现在能不能取码；返回 (能/不能, 剩余冷却秒数)。

        每次 check 顺带批量删已过窗口的限流记录（captcha_rate
        无过期清理会无限堆积：每个新 IP 留一条，窗口外不再复用）。
        """
        key = client_key or ""
        now = time.time()
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "DELETE FROM captcha_rate WHERE window_start <= ?",
                (now - self.window_seconds,))
            row = conn.execute(
                "SELECT window_start, count FROM captcha_rate "
                "WHERE client_key=?",
                (key,)).fetchone()
            if row is None or now - row[0] >= self.window_seconds:
                conn.execute(
                    "INSERT OR REPLACE INTO captcha_rate "
                    "(client_key, window_start, count) VALUES (?,?,1)",
                    (key, now))
                return True, 0
            window_start, count = row
            if count >= self.limit:
                return False, int(self.window_seconds - (now - window_start))
            conn.execute(
                "UPDATE captcha_rate SET count=? WHERE client_key=?",
                (count + 1, key))
            return True, 0

    def cleanup_expired(self):
        """批量删已过窗口的限流记录，返回删掉的条数。"""
        with self._db.transaction(immediate=True) as conn:
            cur = conn.execute(
                "DELETE FROM captcha_rate WHERE window_start <= ?",
                (time.time() - self.window_seconds,))
            return cur.rowcount

    def reset(self):
        """清空全部限流记录（测试用）。"""
        with self._db.transaction(immediate=True) as conn:
            conn.execute("DELETE FROM captcha_rate")


# Global singleton (shared across workers via the SQLite file; the path is resolved lazily from DATA_DIR on every operation, so tests patching DATA_DIR get an isolated temp file). 全局单例（经 SQLite 文件跨 worker 共享；路径每次操作都从 DATA_DIR 现算，测试 patch DATA_DIR 后单例自动用临时目录里的库）。
CAPTCHAS = CaptchaStore(db_path=default_db_path)
CAPTCHA_RATE_LIMITER = CaptchaRateLimiter(db_path=default_db_path)


def generate_captcha():
    """生成验证码，返回 (captcha_id, data_url)。

    data_url 是 "data:<mime>;base64,..." 形式，前端直接当 <img> src 用。
    答案存在 CAPTCHAS 里（5 分钟过期，一次性），不返回给调用方之外的
    任何地方（本函数只返回 id 与图片，答案不出内存字典）。
    """
    captcha_id, answer = CAPTCHAS.create()
    image_bytes, mime = render_captcha_image(answer)
    data_url = ("data:" + mime + ";base64,"
                + base64.b64encode(image_bytes).decode("ascii"))
    return captcha_id, data_url
