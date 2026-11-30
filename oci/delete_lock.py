#!/usr/bin/env python3
"""IAM 删除临界区跨进程锁——Web 面板与 Telegram 机器人共用。

背景（v2.29.2 H1）：此前这把锁只活在 web/routes/iam.py 里，Web
的四路删除（删用户 / 移出组 / 删组 / 删 Policy）持锁，Bot 的三路
删除（tgbot/handlers_extra.py 的删用户 / 删组 / 删 Policy）直接调
oci/iam.py 核心函数、从不持锁。两个删除并发时都先过 is_last_admin
（各看到 2 名管理员），然后先后删——两个最后管理员可被同时删光；
核心层 delete_user() 内部虽重做检查但无锁，挡不住查完到删之间的
窗口。删组有 OCI 服务端兜底（组必须为空），删用户没有。

本模块把锁抽成双方共用的唯一实现：锁文件固定在双方共用的
DATA_DIR（web.config.DATA_DIR，Web 与 Bot 同机共用；0600，永久
保留不删除——删锁文件会破坏其他进程正持有的 flock；锁文件本身
不含任何数据）。模式与 tgbot/instance_credentials.py 的 _locked、
web/security.py 的 atomic_write_json 同款：先拿进程内线程锁
（避免同一进程内 flock 重入的语义坑），再拿 fcntl.flock；释放时
反向。锁文件打不开 / 加锁失败 / chmod 0600 失败时直接抛错
（fail-closed：拿不到锁就不删；chmod 失败抛 OSError，与
web/security.py atomic_write_json 看齐，见 L3）。

粒度：一把全局删锁，持有时间 = 重查 + 删除（秒级）。

用法（Web 已接线；Bot 侧由 Bot 修补组按下面接线点接线）::

    from oci.delete_lock import iam_delete_lock  # 或 DELETE_LOCK

    with iam_delete_lock():
        ...  # 删前重查（verify / is_last_admin / 受保护重查）+ 实际删除

Bot 三路删除的精确接线点（tgbot/handlers_extra.py，行号以
v2.29.1 head 65a64c3c 为准，Bot 组接线时以实际文件核对）：
  - 删用户：约 7882-7896 行，``await run_sync(delete_user, ...)``
    的整段执行分支——把该分支执行前的最后一次 _fresh_delete_precheck
    与 run_sync(delete_user, ...) 一起收进 ``with iam_delete_lock():``
    （run_sync 在线程池里跑，锁须在事件循环线程持有、覆盖 await；
    不要只锁住 run_sync 调用本身而不锁 precheck，否则重查与删除
    之间仍有窗口）。
  - 删组：约 7992 行附近，``await run_sync(delete_group, ...)`` ——
    把执行分支的鉴权后、run_sync(delete_group, ...) 前后收进同一把锁。
  - 删 Policy：约 8032 行附近，``await run_sync(delete_policy, ...)``
    ——同款，把 run_sync(delete_policy, ...) 收进同一把锁。
三路共用同一把全局锁，与 Web 四路互斥；Bot 侧接线时核心层
oci/iam.delete_user / delete_group / delete_policy 什么都不用改，
也不要在核心层再持一次锁（同一进程内线程锁不可重入，会死锁）。

注意：不要把本模块的锁与 web/routes/iam.py 旧的本地实现混用——
旧实现已删除，web/routes/iam.py 的 _DELETE_USER_LOCK 就是本模块
的 DELETE_LOCK 单例（同一把锁、同一锁文件）。
"""

import fcntl
import logging
import os
import threading

logger = logging.getLogger(__name__)

# 锁文件名（固定在双方共用的 DATA_DIR 下）。
IAM_DELETE_LOCK_FILENAME = "iam_delete.lock"
IAM_DELETE_LOCK_FILE_MODE = 0o600


def _project_root():
    """项目根目录（本文件在 oci/ 子目录下，往上取一级）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def delete_lock_path(filename=IAM_DELETE_LOCK_FILENAME):
    """锁文件路径：web.config.DATA_DIR 下的文件。

    DATA_DIR 可由 MBOT_WEB_DATA_DIR 覆盖（部署/测试副本用）；读不到
    web.config 时回退 <项目根>/web/data/ 下的文件。路径每次现算，
    测试 patch web.config.DATA_DIR 后生效。
    """
    try:
        from web import config as web_config
        data_dir = web_config.DATA_DIR
    except Exception:  # noqa: BLE001 - web.config 不可用时回退项目根
        data_dir = os.path.join(_project_root(), "web", "data")
    return os.path.join(data_dir, filename)


class CrossProcessDeleteLock:
    """删除临界区跨进程锁：进程内 threading.Lock + fcntl.flock。

    同一实例不可重入（threading.Lock 不可重入）：调用方不要在已持
    锁的临界区里再进同一把锁；核心层 oci/iam.delete_user 等不持锁，
    Web 四路 / Bot 三路只在入口执行分支持一次锁。
    """

    def __init__(self, filename=IAM_DELETE_LOCK_FILENAME):
        self._thread_lock = threading.Lock()
        self._filename = filename
        self._lock_file = None

    def _lock_path(self):
        """flock 锁文件路径（随 config.DATA_DIR 走，测试 patch 生效）。"""
        return delete_lock_path(self._filename)

    def __enter__(self):
        self._thread_lock.acquire()
        try:
            path = self._lock_path()
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            lock_file = open(path, "a+", encoding="utf-8")
            try:
                # L3：chmod 0600 失败直接抛 OSError（fail-closed），
                # 不只记 warning——与 web/security.py atomic_write_json
                # 看齐。锁文件本身不含数据，但收紧失败必须让调用方知道。
                os.chmod(path, IAM_DELETE_LOCK_FILE_MODE)
                fcntl.flock(lock_file, fcntl.LOCK_EX)
            except BaseException:
                lock_file.close()
                raise
            self._lock_file = lock_file
        except BaseException:
            self._thread_lock.release()
            raise
        return self

    def __exit__(self, *exc_info):
        try:
            if self._lock_file is not None:
                try:
                    fcntl.flock(self._lock_file, fcntl.LOCK_UN)
                finally:
                    self._lock_file.close()
                    self._lock_file = None
        finally:
            self._thread_lock.release()
        return False


# Web 与 Bot 共用的单例：双方持同一把锁才互斥，各自 new 一个实例
# 只共享 flock（进程内线程锁不共享），跨进程仍靠 flock 串行，但
# 同一进程内两线程各持一个实例会绕开线程锁、只剩 flock——flock
# 在同一进程内对同一打开文件描述符不互斥，不同 fd 才互斥，
# 各自 open 拿到的 fd 不同所以仍串行；即便如此，调用方一律用单例，
# 不要自己 new。
DELETE_LOCK = CrossProcessDeleteLock()


def iam_delete_lock():
    """返回共用的删除锁单例（上下文管理器）。

    用法：``with iam_delete_lock():`` ——重查 + 删除收进同一临界区。
    """
    return DELETE_LOCK


# 兼容别名：Bot 组接线时用 iam_delete_lock() 或 DELETE_LOCK 均可。
delete_lock = iam_delete_lock
