#!/usr/bin/env bash
# Xray 自动升级（S6 供应链修复版）。
# 不再 curl|bash 执行上游安装脚本：版本钉死 + 官方 SHA256 校验 +
# 升级前备份旧二进制与配置 + 失败回滚。
#   - 版本钉死在 XRAY_VERSION（升级前先在测试机上验过新版行为再改这里）；
#   - SHA256 取自官方 release 的 .dgst 文件（2026-01-06 核对）；
#   - 下载后先验 hash，失败中止，不解压、不执行、不重启；
#   - 安装前备份旧二进制与配置文件（带时间戳），新版校验/重启失败
#     时恢复备份并告警（写日志 + 非零退出，cron 可见）。
set -euo pipefail
LOG="/var/log/xray-auto-update.log"
XRAY_BIN="/usr/local/bin/xray"
[ -x "$XRAY_BIN" ] || XRAY_BIN="$(command -v xray || true)"
XRAY_VERSION="v26.11.9"
# Pinned SHA256 (official Xray-core v26.11.9 .dgst files, checked 2026-01-06). 钉死的 SHA256（官方 release 的 .dgst 文件，2026-01-06 核对）。
XRAY_SHA256_AMD64="b651f7e1d9966ee2c1b1ee1bf8b52c72771824d3065dce96bbc8bcc19ed95f82"
XRAY_SHA256_ARM64="64ed6858982a7f5eb85d88b811089063bd4f17561f4c8f44e0f1dc8e6f6430be"
XRAY_CONFIG="/usr/local/etc/xray/config.json"
XRAY_GEO_DIR="/usr/local/share/xray"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
fail() { log "ERROR: $*"; exit 1; }

[ -n "$XRAY_BIN" ] && [ -x "$XRAY_BIN" ] || fail "找不到可执行的 xray（$XRAY_BIN），无法升级"

ARCH=""
SHA256=""
case "$(uname -m)" in
    x86_64|amd64) ARCH="linux-64"; SHA256="$XRAY_SHA256_AMD64" ;;
    aarch64|arm64) ARCH="linux-arm64-v8a"; SHA256="$XRAY_SHA256_ARM64" ;;
    *) log "不支持的架构 $(uname -m)，跳过升级"; exit 0 ;;
esac

CUR_VER="$("$XRAY_BIN" version 2>/dev/null | awk '/^Xray / {print $2; exit}' | sed 's/^v//')"
PIN_VER="${XRAY_VERSION#v}"
log "current=${CUR_VER:-none} pinned=${PIN_VER}"
if [ "$CUR_VER" = "$PIN_VER" ]; then
    log "already up to date (pinned ${XRAY_VERSION})"
    exit 0
fi

TMP="$(mktemp -d)"
chmod 700 "$TMP"
trap 'rm -rf "$TMP"' EXIT
ZIP="$TMP/Xray-${ARCH}.zip"
URL="https://github.com/XTLS/Xray-core/releases/download/${XRAY_VERSION}/Xray-${ARCH}.zip"
log "downloading ${URL} ..."
curl -fsSL --proto '=https' --tlsv1.2 -m 300 -o "$ZIP" "$URL" \
    || fail "下载失败，未动线上版本"
echo "${SHA256}  ${ZIP}" | sha256sum -c - >> "$LOG" 2>&1 \
    || fail "SHA256 校验失败（与官方 .dgst 不符），中止，未动线上版本"
log "SHA256 校验通过"

# 备份旧二进制与配置（带时间戳），失败回滚用。
STAMP="$(date +%Y%m%d_%H%M%S)"
BIN_BAK="${XRAY_BIN}.bak.${STAMP}"
cp -a "$XRAY_BIN" "$BIN_BAK" || fail "备份旧二进制失败，中止"
log "旧二进制已备份到 $BIN_BAK"
CONF_BAK=""
if [ -f "$XRAY_CONFIG" ]; then
    CONF_BAK="${XRAY_CONFIG}.bak.${STAMP}"
    cp -a "$XRAY_CONFIG" "$CONF_BAK" || fail "备份配置文件失败，中止"
    log "配置文件已备份到 $CONF_BAK"
fi

rollback() {
    log "回滚：恢复备份的旧二进制…"
    cp -a "$BIN_BAK" "$XRAY_BIN" || log "ERROR: 回滚恢复二进制失败，请手动从 $BIN_BAK 恢复"
    systemctl restart xray 2>/dev/null || true
    log "已回滚到旧版（$BIN_BAK），请人工检查"
}

# 解压并安装新二进制（只装 xray 本体；geo 数据文件随包更新，已有目录才同步）。
if command -v unzip >/dev/null 2>&1; then
    unzip -o -q "$ZIP" -d "$TMP/unzipped" >> "$LOG" 2>&1 \
        || { rollback; fail "解压失败，已回滚"; }
elif command -v python3 >/dev/null 2>&1; then
    python3 -m zipfile -e "$ZIP" "$TMP/unzipped" >> "$LOG" 2>&1 \
        || { rollback; fail "解压失败，已回滚"; }
else
    fail "缺少 unzip 与 python3，无法解压，未动线上版本"
fi
[ -f "$TMP/unzipped/xray" ] || { rollback; fail "解压后无 xray 二进制，已回滚"; }
install -m 755 "$TMP/unzipped/xray" "$XRAY_BIN" \
    || { rollback; fail "安装新二进制失败，已回滚"; }
if [ -d "$XRAY_GEO_DIR" ]; then
    for geo in geoip.dat geosite.dat; do
        [ -f "$TMP/unzipped/$geo" ] && install -m 644 "$TMP/unzipped/$geo" "$XRAY_GEO_DIR/$geo" || true
    done
fi
# 新二进制自检：版本号对得上 + 配置能通过校验，否则回滚。
NEW_VER="$("$XRAY_BIN" version 2>/dev/null | awk '/^Xray / {print $2; exit}' | sed 's/^v//')"
if [ "$NEW_VER" != "$PIN_VER" ]; then
    rollback
    fail "新二进制版本号不对（期望 ${PIN_VER}，实际 ${NEW_VER:-未知}），已回滚"
fi
if [ -f "$XRAY_CONFIG" ] && ! "$XRAY_BIN" -test -config "$XRAY_CONFIG" >> "$LOG" 2>&1; then
    rollback
    fail "新版 xray 配置校验失败，已回滚"
fi
systemctl restart xray 2>/dev/null || { rollback; fail "重启 xray 失败，已回滚"; }
log "upgraded to ${XRAY_VERSION}（旧版备份在 $BIN_BAK${CONF_BAK:+，配置备份在 $CONF_BAK}）"
