#!/usr/bin/env python3
"""oci 层 Rust 纯判定双跑共享入口（batch C 接线）。

模式与既有 machine-ops/state-file 接线一致：IO/时钟/env/store 读取
在 dispatch 之前由 Python 完成；python_fn 是对已读 plain data 的纯
闭包，返回值与 Rust 裸 result 同形（[bool, 文案] 二元组用 list）；
全部副作用（抛错/写 OCI/删盘/日志）在 dispatch 之后由 Python 恰
执行一次（off/shadow/on 同）。Rust 语义与 Python 已知不同的输入
形态（Unicode 空白/数字/lower、非 plain 值、超大整数、NaN 等）
在调用点用本模块的守卫挡下、只走 Python，绝不让 shadow 记成
mismatch/invalid。桥不可用或未放行模块时 dispatch 本身回退
python_fn，行为与纯 Python 完全一致。
"""
import math


def dispatch(module, op, payload, python_fn):
    """裸 result 判定双跑：extract 取桥包装的 value。"""
    try:
        import rust_bridge
    except Exception:  # noqa: BLE001 - 桥缺失走纯 Python
        return python_fn()
    return rust_bridge.dispatch(module, op, payload, python_fn,
                                lambda r: r["value"])


def ascii_or_none(value):
    """None 或纯 ASCII 字符串（strip/lower/upper 语义与 Rust 一致）。"""
    return value is None or (isinstance(value, str) and value.isascii())


def ascii_str(value):
    return isinstance(value, str) and value.isascii()


def plain(value, depth=0):
    """JSON plain data 且无 calls/logs 标记、无 NaN/Inf、整数不超
    2^53（serde_json f64/i64 往返不丢精度）、深度有界。"""
    if depth > 8:
        return False
    if value is None or isinstance(value, (bool, str)):
        return True
    if isinstance(value, int):
        return abs(value) <= 2 ** 53
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(plain(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and k not in ("calls", "logs")
                   and plain(v, depth + 1)
                   for k, v in value.items())
    return False


def subset(item, fields):
    """只取判定需要的字段（item 非 dict 时按空 dict，与规格一致；
    调用方须先守卫 item 是 dict 才与真实 Python 语义等价）。"""
    if not isinstance(item, dict):
        item = {}
    return {f: item.get(f) for f in fields}


def items_subset(items, fields):
    return [subset(it, fields) for it in items]


def dict_items(items):
    return isinstance(items, list) and all(
        isinstance(it, dict) for it in items)
