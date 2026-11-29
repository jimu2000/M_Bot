#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG="/var/log/nginx-auto-update.log"
CUR_VER="$(nginx -v 2>&1 | sed -n 's/.*nginx\/\([^[:space:]]*\).*/\1/p')"
# 发行版分支（跨发行版关键）：nginx.org 的 mainline 仓库按发行版分
# 目录，Debian 的 codename（trixie）在 ubuntu 仓库里不存在、反之亦
# 然——以前写死 .../packages/mainline/debian，Ubuntu 机器会把
# noble 写进 debian 仓库行，apt update 直接 404。ID 从
# /etc/os-release 取；既非 debian 也非 ubuntu（如 Oracle Linux、
# Fedora）时直接跳过，不写错误仓库（nginx 交由系统包管理）。
OS_ID="$(. /etc/os-release && echo "${ID:-}")"
case "$OS_ID" in
  debian) REPO_URL="https://nginx.org/packages/mainline/debian" ;;
  ubuntu) REPO_URL="https://nginx.org/packages/mainline/ubuntu" ;;
  *)
    echo "[$(date '+%F %T')] SKIP: 不支持的发行版 ID=${OS_ID:-未知}，nginx.org 没有对应的仓库，跳过升级（nginx 交由系统包管理）" >> "$LOG"
    exit 0
    ;;
esac
CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME:-}")"
[ -n "$CODENAME" ] || { echo "[$(date '+%F %T')] ERROR: /etc/os-release 里没有 VERSION_CODENAME，写不出仓库行，中止" >> "$LOG"; exit 1; }
# gpg 不在最小化镜像的必装包里：缺了就明确报错退出，不让 set -e
# 在半路以无日志的退出码死掉。
command -v gpg >/dev/null 2>&1 || { echo "[$(date '+%F %T')] ERROR: 缺少 gpg（验证 nginx 签名密钥要用），中止，未写 keyring" >> "$LOG"; exit 1; }
# nginx.org 官方签名密钥指纹（nginx.org/en/linux_packages.html；密钥文件里
# 含三把 key，任一把对上即为官方密钥。指纹不符直接中止，不写 keyring。
# S6 修复：以前 curl 下来的 key 不经核对直接 dearmor 进 keyring。）
NGINX_KEY_FPRS="573BFD6B3D8FBC641079A6ABABF5BD827BD9BF62 8540A6F18833A80E9C1653A42FD21310B49F6B46 9E9BE90EACBCDE69FE9B204CBCDCD8A38D88A2B3"
[ -f /etc/apt/sources.list.d/nginx.list ] || {
  KEY_TMP="$(mktemp)"
  chmod 600 "$KEY_TMP"
  trap 'rm -f "$KEY_TMP"' EXIT
  curl -fsSL --proto '=https' --tlsv1.2 -o "$KEY_TMP" https://nginx.org/keys/nginx_signing.key
  KEY_FPRS="$(gpg --batch --show-keys --with-colons --with-fingerprint "$KEY_TMP" 2>/dev/null | awk -F: '/^fpr:/ {print $10}')"
  MATCHED=0
  for have in $KEY_FPRS; do
    for want in $NGINX_KEY_FPRS; do
      [ "$have" = "$want" ] && MATCHED=1
    done
  done
  [ "$MATCHED" = "1" ] || { echo "[$(date '+%F %T')] ERROR: nginx 签名密钥指纹不符（$KEY_FPRS），中止，未写 keyring" >> "$LOG"; exit 1; }
  gpg --batch --yes --dearmor -o /usr/share/keyrings/nginx-archive-keyring.gpg "$KEY_TMP"
  echo "deb [signed-by=/usr/share/keyrings/nginx-archive-keyring.gpg] ${REPO_URL} ${CODENAME} nginx" > /etc/apt/sources.list.d/nginx.list
  printf "Package: *\nPin: origin nginx.org\nPin: release o=nginx\nPin-Priority: 900\n" > /etc/apt/preferences.d/99nginx
}
apt-get -o DPkg::Lock::Timeout=120 update -qq
CANDIDATE_VER="$(apt-cache policy nginx 2>/dev/null | awk '/Candidate:/ {print $2; exit}' | sed 's/[-~].*//')"
echo "[$(date '+%F %T')] current=${CUR_VER:-none} candidate=${CANDIDATE_VER:-unknown}" >> "$LOG"
if [ -n "$CANDIDATE_VER" ] && [ "$CANDIDATE_VER" != "(none)" ] && [ "$CUR_VER" != "$CANDIDATE_VER" ]; then
  cp -r /etc/nginx "/etc/nginx.bak.$(date +%F_%H%M%S)"
  # 2026-01-05 Coraza：模块依赖 nginx-abi，单升 nginx 会把模块弄断，必须一起升。
  # 但 Coraza 包只在 myguard 源有 Debian trixie 版（Ubuntu noble 源
  # 里没有；见回报缺口）：先查候选版本，有才一起升，没有就只升 nginx、
  # 记一条警告——否则 apt-get 因找不到包整体失败，nginx 也升不上去。
  CORAZA_PKGS=""
  CORAZA_CAND="$(apt-cache policy libnginx-mod-http-coraza 2>/dev/null | awk '/Candidate:/ {print $2; exit}')"
  if [ -n "$CORAZA_CAND" ] && [ "$CORAZA_CAND" != "(none)" ]; then
    CORAZA_PKGS="libnginx-mod-http-coraza libcoraza1"
  else
    echo "[$(date '+%F %T')] WARNING: 源里没有 libnginx-mod-http-coraza（本发行版无 Coraza 包），只升级 nginx，Coraza 模块保持旧版" >> "$LOG"
  fi
  # shellcheck disable=SC2086 -- CORAZA_PKGS 为空时不传参，有值时按词拆包名
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y --only-upgrade -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" nginx $CORAZA_PKGS >> "$LOG" 2>&1
  nginx -t >> "$LOG" 2>&1
  systemctl restart nginx >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] upgraded to ${CANDIDATE_VER}" >> "$LOG"
else
  echo "[$(date '+%F %T')] already up to date" >> "$LOG"
fi
