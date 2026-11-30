#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
LOG="/var/log/nginx-auto-update.log"
# 版本号归一化（M3）：apt-cache policy 给的候选版本可能带 epoch 前缀
# （如 1:1.29.1-1）与修订后缀（-1 / ~trixie），nginx -v 只给裸版本
# （如 1.29.1）；直接比会把同一个版本误判为“有新版”。先去 epoch
# 再去后缀，两边用同一规则比。
strip_version() {
    printf '%s' "$1" | sed 's/^[^:]*://; s/[-~].*//'
}
CUR_VER="$(strip_version "$(nginx -v 2>&1 | sed -n 's/.*nginx\/\([^[:space:]]*\).*/\1/p')")"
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
if ! apt-get -o DPkg::Lock::Timeout=120 update -qq >> "$LOG" 2>&1; then
  echo "[$(date '+%F %T')] ERROR: apt-get update 失败，中止升级（未动 nginx）" >> "$LOG"
  exit 1
fi
CANDIDATE_VER="$(strip_version "$(apt-cache policy nginx 2>/dev/null | awk '/Candidate:/ {print $2; exit}')")"
echo "[$(date '+%F %T')] current=${CUR_VER:-none} candidate=${CANDIDATE_VER:-unknown}" >> "$LOG"
# 备份保留份数（M3）：/etc/nginx.bak.* 只留最近 N 份，旧份自动清理。
BACKUP_KEEP=5
BACKUP_DIR=""
# 回滚（M3）：升级任一步失败时恢复备份的 /etc/nginx 并重启旧版
# （配置层面回滚；新版二进制本身不降级——apt 升上去的二进制要降级
# 需另跑 apt install nginx=<旧版>，本脚本只保证配置与服务先恢复）。
rollback_nginx() {
    # $1 = 失败环节（如 "安装新版" / "nginx -t" / "重启" / "健康检查"）。
    echo "[$(date '+%F %T')] ERROR: nginx 升级在 $1 失败，恢复备份 $BACKUP_DIR 并重启旧版" >> "$LOG"
    if [ -n "$BACKUP_DIR" ] && [ -d "$BACKUP_DIR" ]; then
        rm -rf /etc/nginx
        cp -a "$BACKUP_DIR" /etc/nginx \
            || { echo "[$(date '+%F %T')] ERROR: 备份恢复失败（$BACKUP_DIR），请人工处理" >> "$LOG"; return 1; }
    else
        echo "[$(date '+%F %T')] ERROR: 无可用备份（$BACKUP_DIR），无法回滚，请人工处理" >> "$LOG"
        return 1
    fi
    if systemctl restart nginx >> "$LOG" 2>&1; then
        echo "[$(date '+%F %T')] 已回滚到旧版配置并重启 nginx" >> "$LOG"
        return 0
    else
        echo "[$(date '+%F %T')] ERROR: 回滚后 nginx 重启仍失败，请人工处理（journalctl -u nginx）" >> "$LOG"
        return 1
    fi
}
# 重启后健康检查（M3）：80 / 443 / 8443 任一端口有 HTTP 响应即为
# 健康（只看有没有响应码，不看具体是 200 还是 301/404：面板不一定
# 在 80 上 serve 内容；000 表示连不上）。
nginx_healthy() {
    local url code
    for url in http://127.0.0.1/ https://127.0.0.1/ https://127.0.0.1:8443/; do
        code="$(curl -sk -m 10 -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo 000)"
        case "$code" in
            [0-9][0-9][0-9])
                [ "$code" != "000" ] && return 0
                ;;
        esac
    done
    return 1
}
# 备份清理（M3）：只留最近 BACKUP_KEEP 份 /etc/nginx.bak.*，删旧份。
prune_backups() {
    find /etc -maxdepth 1 -type d -name 'nginx.bak.*' -printf '%T@ %p\n' 2>/dev/null \
        | sort -rn \
        | tail -n +"$((BACKUP_KEEP + 1))" \
        | cut -d' ' -f2- \
        | tr '\n' '\0' \
        | xargs -0 -r rm -rf
}
if [ -n "$CANDIDATE_VER" ] && [ "$CANDIDATE_VER" != "(none)" ] && [ "$CUR_VER" != "$CANDIDATE_VER" ]; then
  BACKUP_DIR="/etc/nginx.bak.$(date +%F_%H%M%S)"
  cp -a /etc/nginx "$BACKUP_DIR"
  # Coraza 模块是否已装（M-4，v2.29.2）：dpkg 已装，或配置里已
  # load_module coraza。CORAZA_CONFIG_DIR 仅供测试注入（默认 /etc/nginx）。
  coraza_installed() {
    if dpkg-query -W libnginx-mod-http-coraza >/dev/null 2>&1; then
      return 0
    fi
    grep -rq 'load_module.*coraza' "${CORAZA_CONFIG_DIR:-/etc/nginx}" 2>/dev/null
  }
  # 2026-01-05 Coraza：模块依赖 nginx-abi，单升 nginx 会把模块弄断，必须一起升。
  # 但 Coraza 包只在 myguard 源有 Debian trixie 版（Ubuntu noble 源
  # 里没有；见回报缺口）：先查候选版本，有才一起升，没有就只升 nginx、
  # 记一条警告——否则 apt-get 因找不到包整体失败，nginx 也升不上去。
  CORAZA_PKGS=""
  # Gemini 批 5（低）：成功行里明确写清 Coraza 状态，不只靠中途一条
  # WARNING（成功行是运维最后看的一行）。只改日志，不改升级逻辑。
  CORAZA_NOTE="未升级（本发行版无 Coraza 包）"
  # 升级前先记下模块是否已装（批 5，v2.29.2）：后面的“跳过升级 /
  # 允许只升 nginx”分流与升级后的加载核查都用它，不再重复查。
  CORAZA_WAS_INSTALLED=0
  if coraza_installed; then CORAZA_WAS_INSTALLED=1; fi
  # 批 5（v2.29.2）：两个 Coraza 包的候选都要查——以前只查
  # libnginx-mod-http-coraza，没单独查 libcoraza1；只升模块包不升
  # 依赖库同样可能 ABI 不兼容。缺任一包时明确区分两种处理：
  #   - 模块已装 → 跳过升级（ERROR + 退出 1，不动 nginx）；
  #   - 模块未装 → 允许 nginx 单独升级（WARNING，记下缺了哪个包，
  #     无 ABI 断裂风险，因为本机根本没加载该模块）。
  CORAZA_CAND="$(apt-cache policy libnginx-mod-http-coraza 2>/dev/null | awk '/Candidate:/ {print $2; exit}')"
  LIBCORAZA_CAND="$(apt-cache policy libcoraza1 2>/dev/null | awk '/Candidate:/ {print $2; exit}')"
  CORAZA_MISSING=""
  { [ -n "$CORAZA_CAND" ] && [ "$CORAZA_CAND" != "(none)" ]; } \
      || CORAZA_MISSING="$CORAZA_MISSING libnginx-mod-http-coraza"
  { [ -n "$LIBCORAZA_CAND" ] && [ "$LIBCORAZA_CAND" != "(none)" ]; } \
      || CORAZA_MISSING="$CORAZA_MISSING libcoraza1"
  if [ -z "$CORAZA_MISSING" ]; then
    CORAZA_PKGS="libnginx-mod-http-coraza libcoraza1"
    CORAZA_NOTE="已同步升级"
  elif [ "$CORAZA_WAS_INSTALLED" = "1" ]; then
    # M-4（v2.29.2）：模块已装而源里无候选包时，绝不能“只升 nginx”——
    # 新 nginx 二进制 + 旧模块 .so 会 ABI 不兼容，nginx -t 失败，回滚
    # 恢复旧配置后重启仍是新二进制 + 旧模块，同样失败，nginx 直接停
    # 摆，只能人工处理。此时中止升级、不动 nginx。
    echo "[$(date '+%F %T')] ERROR: Coraza 模块已装但源里没有候选包：${CORAZA_MISSING# }，拒绝单独升级 nginx（会弄断模块），请先恢复 myguard 源再升级" >> "$LOG"
    prune_backups
    exit 1
  else
    CORAZA_NOTE="未升级（缺候选包：${CORAZA_MISSING# }）"
    echo "[$(date '+%F %T')] WARNING: Coraza 模块未装，允许只升级 nginx；源里没有候选包：${CORAZA_MISSING# }（本发行版无 Coraza 包或源未配好），Coraza 模块保持未装" >> "$LOG"
  fi
  # shellcheck disable=SC2086 -- CORAZA_PKGS 为空时不传参，有值时按词拆包名
  # M3：原来这里三条命令裸跑，set -e 下任一条失败都直接退出、无回
  # 滚；现在每步失败都恢复备份重启旧版、写日志、退出 1。
  if ! DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y --only-upgrade -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" nginx $CORAZA_PKGS >> "$LOG" 2>&1; then
    rollback_nginx "安装新版" || true
    echo "[$(date '+%F %T')] ERROR: nginx 升级失败，已回滚到旧版" >> "$LOG"
    prune_backups
    exit 1
  fi
  if ! nginx -t >> "$LOG" 2>&1; then
    rollback_nginx "配置校验 nginx -t" || true
    echo "[$(date '+%F %T')] ERROR: nginx -t 校验失败，已回滚到旧版" >> "$LOG"
    prune_backups
    exit 1
  fi
  if ! systemctl restart nginx >> "$LOG" 2>&1; then
    rollback_nginx "重启" || true
    echo "[$(date '+%F %T')] ERROR: nginx 重启失败，已回滚到旧版" >> "$LOG"
    prune_backups
    exit 1
  fi
  if ! nginx_healthy; then
    echo "[$(date '+%F %T')] ERROR: nginx 重启后健康检查失败（80/443/8443 均无响应），回滚到旧版" >> "$LOG"
    rollback_nginx "重启后健康检查" || true
    prune_backups
    exit 1
  fi
  # 批 5（v2.29.2）：升级后核查 Coraza 模块实际加载——只在升级前已
  # 装模块、或本次同步升级了 Coraza 包时才查：nginx -T 必须还能看到
  # load_module coraza（nginx -t 只验配置语法，这里验的是重启后生
  # 效的配置里模块仍在；模块丢了等于 WAF 静默失效，必须回滚）。
  if [ "$CORAZA_WAS_INSTALLED" = "1" ] || [ -n "$CORAZA_PKGS" ]; then
    if ! nginx -T 2>/dev/null | grep -q 'load_module.*coraza'; then
      echo "[$(date '+%F %T')] ERROR: nginx 升级后 Coraza 模块未实际加载（nginx -T 里没有 load_module coraza），回滚到旧版" >> "$LOG"
      rollback_nginx "Coraza 模块加载核查" || true
      prune_backups
      exit 1
    fi
  fi
  echo "[$(date '+%F %T')] upgraded to ${CANDIDATE_VER} (Coraza: ${CORAZA_NOTE})" >> "$LOG"
  prune_backups
else
  echo "[$(date '+%F %T')] already up to date" >> "$LOG"
fi
