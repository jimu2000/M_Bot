#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG="/var/log/nginx-auto-update.log"
CUR_VER="$(nginx -v 2>&1 | sed -n 's/.*nginx\/\([^[:space:]]*\).*/\1/p')"
CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME:-}")"
REPO_URL="http://nginx.org/packages/mainline/debian"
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
  # 2026-01-05 Coraza：模块依赖 nginx-abi，单升 nginx 会把模块弄断，必须一起升
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y --only-upgrade -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" nginx libnginx-mod-http-coraza libcoraza1 >> "$LOG" 2>&1
  nginx -t >> "$LOG" 2>&1
  systemctl restart nginx >> "$LOG" 2>&1
  echo "[$(date '+%F %T')] upgraded to ${CANDIDATE_VER}" >> "$LOG"
else
  echo "[$(date '+%F %T')] already up to date" >> "$LOG"
fi
