#!/bin/bash
# mbot-dd.sh：经 SSH 触发的 DD 脚本（见 oci/dd_init.py build_dd_script）。
# 进度行写进 stdout（触发侧 nohup 重定向到 /root/mbot-dd.log）。
_dd_log() { echo "[$(date -u '+%Y-%m-%dT%H:%M:%SZ')] $1"; }
# 上次失败残留的标记先清掉（watcher 只认本次运行写的标记）。
rm -f /root/mbot-dd-failed
# v2.43.2 ① netboot 官方 SHA256SUMS 比对：sums 源与 InstallNET
# 下载同源（圣何塞 Berkeley、其他区域 deb.debian.org），一律
# 走 https；架构在目标机上按 uname -m 判定（测试可用
# DD_NETBOOT_ARCH 覆盖），sums 文件可用 DD_NETBOOT_SUMS_FILE
# 注入（测试用，不碰网络）。initrd 比 pristine 件
# /tmp/initrd.img.gz，不是 /boot/initrd.img——后者已被 InstallNET
# 在 L4504 打包过，拿它比 sums 永远对不上（见 P1 校验块注释）。
DD_NETBOOT_SUMS_BASE="https://mirrors.ocf.berkeley.edu/debian"
DD_DEBIAN_CODENAME="trixie"
_dd_log "DD start: downloading InstallNET.sh"
# v2.42.1 P0 前提修正：Ubuntu 上 InstallNET 走 Debian isGrub1
# 分支，只把安装器菜单项插到 grub.cfg 第 0 项，不改 GRUB_DEFAULT、
# 不调 grub-set-default、不调 grub-reboot；安装器能启动只因菜单项
# 是第 0 项且烘焙默认本来就是 0。先记下原默认启动项，InstallNET
# 跑完后恢复；在该状态下恢复是无操作（GRUB_DEFAULT 0→0），只在
# RedHat 式路径（InstallNET 真改了默认项）下才起作用，保留作
# 无害的安全网，运行时行为不动。
DD_ORIG_DEFAULT="$(grep -E '^GRUB_DEFAULT=' /etc/default/grub 2>/dev/null | head -n 1 | cut -d= -f2- | tr -d '"' | tr -d "'")"
[ -z "$DD_ORIG_DEFAULT" ] && DD_ORIG_DEFAULT="0"
DD_ORIG_SAVED=""
for _dd_env in grub2-editenv grub-editenv; do
  if command -v "$_dd_env" >/dev/null 2>&1; then
    DD_ORIG_SAVED="$("$_dd_env" list 2>/dev/null | sed -n 's/^saved_entry=//p')"
    [ -n "$DD_ORIG_SAVED" ] && break
  fi
done
_dd_log "saved original GRUB default: $DD_ORIG_DEFAULT"
if curl -fsSL --proto '=https' --tlsv1.2 -o InstallNET.sh 'https://raw.githubusercontent.com/leitbogioro/Tools/master/Linux_reinstall/InstallNET.sh'; then
  _dd_log "curl InstallNET.sh ok"
else
  _dd_log "curl InstallNET.sh FAILED"
fi
if ! echo '423779ae6bbc3410fe5c3b32ae1aeaf079531e9bd00572b391095d442899c1ce  InstallNET.sh' | sha256sum -c -; then echo 'InstallNET.sh SHA256 校验失败，拒绝执行'; echo 'DD_FAILED: InstallNET.sh SHA256 mismatch' > /root/mbot-dd-failed; _dd_log "InstallNET.sh SHA256 FAILED, rebooting back to original system"; sleep 5; reboot; exit 1; fi
_dd_log "InstallNET.sh SHA256 ok"
chmod a+x InstallNET.sh
# v2.43.2 SHA256SUMS 误报修复：InstallNET 跑之前先清掉上轮残留
# 的 /tmp/initrd.img.gz、/tmp/initrd.img、/tmp/vmlinuz，确保 P1
# 比对的 pristine 件是本轮新鲜下载的（陈旧件会把坏下载误放行）。
# 文件不存在也不报错（rm -f），不改安装流程、不改 DD 触发逻辑。
rm -f /tmp/initrd.img.gz /tmp/initrd.img /tmp/vmlinuz
bash InstallNET.sh -debian 13 -port "2200" -pwd aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee -swap "1024" -mirror "http://mirrors.ocf.berkeley.edu/debian"
DD_INSTALLNET_RC=$?
_dd_log "InstallNET exit code: $DD_INSTALLNET_RC"
# ---- P0：恢复 GRUB 持久默认启动项（任一步失败都不阻断 reboot）----
_dd_restore_grub_default() {
  if [ -n "$DD_ORIG_SAVED" ]; then
    for _dd_cmd in grub2-set-default grub-set-default; do
      if command -v "$_dd_cmd" >/dev/null 2>&1; then
        "$_dd_cmd" "$DD_ORIG_SAVED" >/dev/null 2>&1 && break
      fi
    done
  fi
  if [ -f /etc/default/grub ]; then
    case "$DD_ORIG_DEFAULT" in
      saved) _dd_line="GRUB_DEFAULT=saved" ;;
      *[!0-9]*) _dd_line="GRUB_DEFAULT=\"$DD_ORIG_DEFAULT\"" ;;
      *) _dd_line="GRUB_DEFAULT=$DD_ORIG_DEFAULT" ;;
    esac
    _dd_tmp="$(mktemp)"
    if grep -v '^GRUB_DEFAULT=' /etc/default/grub > "$_dd_tmp" 2>/dev/null; then
      printf '%s\n' "$_dd_line" >> "$_dd_tmp"
      cat "$_dd_tmp" > /etc/default/grub 2>/dev/null || true
    fi
    rm -f "$_dd_tmp"
  fi
  for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do
    [ -f "$_dd_cfg" ] || continue
    if [ "$DD_ORIG_DEFAULT" = "saved" ]; then
      sed -i 's|^[[:space:]]*set default="[0-9][0-9]*"|   set default="${saved_entry}"|' "$_dd_cfg" 2>/dev/null || true
    else
      case "$DD_ORIG_DEFAULT" in
        *[!0-9]*|"") : ;;
        *) sed -i "s|^[[:space:]]*set default=\"[0-9][0-9]*\"|   set default=\"$DD_ORIG_DEFAULT\"|" "$_dd_cfg" 2>/dev/null || true ;;
      esac
    fi
  done
}
_dd_restore_grub_default
_dd_log "GRUB default restored to: $DD_ORIG_DEFAULT"
_dd_rollback_to_original() {
  for _dd_cmd in grub2-editenv grub-editenv; do
    if command -v "$_dd_cmd" >/dev/null 2>&1; then
      "$_dd_cmd" unset next_entry >/dev/null 2>&1 && break
    fi
  done
  case "$DD_ORIG_DEFAULT" in
    *[!0-9]*|'') return 0 ;;
  esac
  for _dd_cfg in ${DD_GRUB_CFGS:-/boot/grub/grub.cfg /boot/grub2/grub.cfg}; do
    [ -f "$_dd_cfg" ] || continue
    _dd_target=$(awk -v want="$DD_ORIG_DEFAULT" '
      /^[[:space:]]*menuentry[[:space:]]/ {
        idx++
        if ($0 ~ /menuentry '\''Install /) next
        if (seen++ == want) { print idx - 1; exit }
      }' "$_dd_cfg" 2>/dev/null)
    [ -n "$_dd_target" ] || _dd_target=$DD_ORIG_DEFAULT
    sed -i "s|^[[:space:]]*set default=\"[0-9][0-9]*\"|   set default=\"$_dd_target\"|" "$_dd_cfg" 2>/dev/null || true
    _dd_log "GRUB rollback: default set to original entry $_dd_target in $_dd_cfg"
  done
}
# ---- P1：安装器文件与菜单项校验（不合格不进安装器）----
# v2.42.1 真实校验：只看存在/非空不够——下载本身坏了（错误页、
# 截断、错内容）时 /boot 与 /tmp 两边一起坏，同源 cmp 照样通过
# （2026-12-07 web-g36 黑屏最可信的解释）。所以另加文件头
# magic 与大小下限校验：vmlinuz 须是 Linux kernel ARM64
# （Image 头偏移 56 处 magic "ARMd"，原始或 gzip 包裹均认）、
# initrd.img 须是 gzip（头两字节 1f 8b）且 gzip -t 完整；两者
# 均须大于下限（实测内核 30–37MB、initrd 42–43MB）。原有的
# 存在/非空/cmp 仍保留作附加检查。跨发行版：只用 od/gzip/stat/
# cmp 等通用工具，不硬编码只适用于 Debian 的路径。不合格时
# _dd_files_reason 记下具体原因，供失败分支写进标记与日志。
_dd_installer_files_ok() {
  _dd_files_reason=""
  [ -s /boot/vmlinuz ] || { _dd_files_reason="vmlinuz missing or empty"; return 1; }
  [ -s /boot/initrd.img ] || { _dd_files_reason="initrd.img missing or empty"; return 1; }
  _dd_size="$(stat -c%s /boot/vmlinuz 2>/dev/null || echo 0)"
  [ "$_dd_size" -ge 10485760 ] || { _dd_files_reason="vmlinuz too small"; return 1; }
  _dd_size="$(stat -c%s /boot/initrd.img 2>/dev/null || echo 0)"
  [ "$_dd_size" -ge 10485760 ] || { _dd_files_reason="initrd.img too small"; return 1; }
# v2.43.2 ①：架构按 uname -m 判定（测试可用 DD_NETBOOT_ARCH
# 覆盖）。arm64 内核 magic 是 ARMd（偏移 56），amd64 是 bzImage
# 的 HdrS（偏移 514）；之前只认 ARMd，amd64 到这步必失败。
  _dd_uname_arch="${DD_NETBOOT_ARCH:-$(uname -m 2>/dev/null)}"
  case "$_dd_uname_arch" in
    aarch64|arm64) _dd_deb_arch="arm64" ;;
    x86_64|amd64) _dd_deb_arch="amd64" ;;
    *) _dd_files_reason="unsupported architecture for installer check: $_dd_uname_arch"; return 1 ;;
  esac
  if [ "$_dd_deb_arch" = "arm64" ]; then
    _dd_magic="$(od -An -tx1 -j 56 -N 4 /boot/vmlinuz 2>/dev/null | tr -d ' \n')"
    if [ "$_dd_magic" != "41524d64" ]; then
      if [ "$(od -An -tx1 -N 2 /boot/vmlinuz 2>/dev/null | tr -d ' \n')" = "1f8b" ]; then
        _dd_magic="$(gzip -dc /boot/vmlinuz 2>/dev/null | od -An -tx1 -j 56 -N 4 | tr -d ' \n')"
      fi
      [ "$_dd_magic" = "41524d64" ] || { _dd_files_reason="vmlinuz is not a Linux kernel ARM64 Image (bad magic)"; return 1; }
    fi
  else
    _dd_magic="$(od -An -tx1 -j 514 -N 4 /boot/vmlinuz 2>/dev/null | tr -d ' \n')"
    if [ "$_dd_magic" != "48647253" ]; then
      if [ "$(od -An -tx1 -N 2 /boot/vmlinuz 2>/dev/null | tr -d ' \n')" = "1f8b" ]; then
        _dd_magic="$(gzip -dc /boot/vmlinuz 2>/dev/null | od -An -tx1 -j 514 -N 4 | tr -d ' \n')"
      fi
      [ "$_dd_magic" = "48647253" ] || { _dd_files_reason="vmlinuz is not a Linux kernel amd64 bzImage (bad magic)"; return 1; }
    fi
  fi
  [ "$(od -An -tx1 -N 2 /boot/initrd.img 2>/dev/null | tr -d ' \n')" = "1f8b" ] || { _dd_files_reason="initrd.img is not gzip (bad magic)"; return 1; }
  gzip -t /boot/initrd.img 2>/dev/null || { _dd_files_reason="initrd.img gzip integrity check failed"; return 1; }
  if [ -s /tmp/vmlinuz ] && [ -s /tmp/initrd.img ]; then
    cmp -s /boot/vmlinuz /tmp/vmlinuz || { _dd_files_reason="vmlinuz differs from downloaded copy"; return 1; }
    cmp -s /boot/initrd.img /tmp/initrd.img || { _dd_files_reason="initrd.img differs from downloaded copy"; return 1; }
  fi
# v2.43.2 ①：netboot 官方 SHA256SUMS 比对——只比对、不改下载
# 流程。linux 比 /boot/vmlinuz（内核从不被改，InstallNET 只复制，
# L4866）；initrd 比 pristine 件 /tmp/initrd.img.gz——/boot/initrd.img
# 在 P1 时已被 InstallNET 在 L4504 打包过（preseed 已打进），拿它比
# pristine sums 永远对不上（v2.43.2 每轮 DD 假失败的根因，2026-12-08
# 第 16 轮实测）。pristine initrd.gz 在 /tmp/initrd.img.gz：InstallNET
# 解包前把下载件 rename 到那里（gzip -d 从 stdin 读，不删源文件），
# 且两个分支里从不删除。sums 拉不到、条目缺失、pristine 件找不到、
# 哈希对不上都明确报错、不静默跳过；DD_NETBOOT_SUMS_FILE 只供测试
# 注入（不碰网络）。
  if [ -n "${DD_NETBOOT_SUMS_FILE:-}" ]; then
    _dd_sums_file="$DD_NETBOOT_SUMS_FILE"
    [ -s "$_dd_sums_file" ] || { _dd_files_reason="netboot SHA256SUMS file missing or empty: $_dd_sums_file"; return 1; }
  else
    _dd_sums_url="${DD_NETBOOT_SUMS_BASE}/dists/${DD_DEBIAN_CODENAME}/main/installer-${_dd_deb_arch}/current/images/SHA256SUMS"
    _dd_sums_file="$(mktemp)" || { _dd_files_reason="mktemp failed for SHA256SUMS"; return 1; }
    if ! curl -fsSL --proto '=https' --tlsv1.2 --max-time 60 -o "$_dd_sums_file" "$_dd_sums_url" 2>/dev/null; then
      _dd_files_reason="netboot SHA256SUMS download failed: $_dd_sums_url"
      rm -f "$_dd_sums_file"
      return 1
    fi
    [ -s "$_dd_sums_file" ] || { _dd_files_reason="netboot SHA256SUMS empty: $_dd_sums_url"; rm -f "$_dd_sums_file"; return 1; }
  fi
  _dd_expected_linux="$(awk -v p="./netboot/debian-installer/${_dd_deb_arch}/linux" '{f=$2; sub(/^\*/, "", f); if (f == p) {print $1; exit}}' "$_dd_sums_file")"
  _dd_expected_initrd="$(awk -v p="./netboot/debian-installer/${_dd_deb_arch}/initrd.gz" '{f=$2; sub(/^\*/, "", f); if (f == p) {print $1; exit}}' "$_dd_sums_file")"
  if [ -z "${DD_NETBOOT_SUMS_FILE:-}" ]; then rm -f "$_dd_sums_file"; fi
  case "$_dd_expected_linux" in
    ""|*[!0-9a-f]*) _dd_files_reason="SHA256SUMS has no valid entry for netboot/debian-installer/${_dd_deb_arch}/linux"; return 1 ;;
  esac
  [ "${#_dd_expected_linux}" = "64" ] || { _dd_files_reason="SHA256SUMS has no valid entry for netboot/debian-installer/${_dd_deb_arch}/linux"; return 1; }
  case "$_dd_expected_initrd" in
    ""|*[!0-9a-f]*) _dd_files_reason="SHA256SUMS has no valid entry for netboot/debian-installer/${_dd_deb_arch}/initrd.gz"; return 1 ;;
  esac
  [ "${#_dd_expected_initrd}" = "64" ] || { _dd_files_reason="SHA256SUMS has no valid entry for netboot/debian-installer/${_dd_deb_arch}/initrd.gz"; return 1; }
  _dd_actual_linux="$(sha256sum /boot/vmlinuz 2>/dev/null | awk '{print $1}')"
# v2.43.2 SHA256SUMS 误报修复：initrd 的哈希目标是 pristine 件
# /tmp/initrd.img.gz（InstallNET 解包前 rename 到那里、从不删除），
# 不是 /boot/initrd.img（L4504 已打包过）。缺失或为空即 fail-closed，
# 不静默跳过、不回落到 /boot/initrd.img。
  [ -s /tmp/initrd.img.gz ] || { _dd_files_reason="pristine initrd not found: /tmp/initrd.img.gz missing or empty"; return 1; }
  _dd_actual_initrd="$(sha256sum /tmp/initrd.img.gz 2>/dev/null | awk '{print $1}')"
  [ "$_dd_actual_linux" = "$_dd_expected_linux" ] || { _dd_files_reason="vmlinuz SHA256 mismatch with official SHA256SUMS (netboot linux)"; return 1; }
  [ "$_dd_actual_initrd" = "$_dd_expected_initrd" ] || { _dd_files_reason="pristine initrd.gz (/tmp/initrd.img.gz) SHA256 mismatch with official SHA256SUMS (netboot initrd.gz)"; return 1; }
  return 0
}
_dd_menuentry_missing=0
_dd_cfg_found=0
for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do
  [ -f "$_dd_cfg" ] || continue
  _dd_cfg_found=1
  grep -q "menuentry 'Install " "$_dd_cfg" 2>/dev/null || _dd_menuentry_missing=1
done
# v2.42.1：grub.cfg 语法校验——菜单项存在不等于 grub.cfg 可引导，
# 只 grep 字符串会放行写坏的 grub.cfg（括号失配、插入错位）。
# 系统有 grub-script-check 就跑它做语法校验，不通过即判失败；
# 没有该命令的系统跳过（不阻断），只靠菜单项 grep。
_dd_grub_check_ok=1
for _dd_cfg in /boot/grub/grub.cfg /boot/grub2/grub.cfg; do
  [ -f "$_dd_cfg" ] || continue
  if command -v grub-script-check >/dev/null 2>&1; then
    grub-script-check "$_dd_cfg" 2>/dev/null || _dd_grub_check_ok=0
  fi
done
# ---- v2.43.1：preseed 改写后重新打包 initrd ----
# InstallNET 在 L4504 把 /tmp/boot 整个打进 initrd（find . |
# cpio -o -H newc | gzip -1 >/tmp/initrd.img），loaderMode==0
# 时再拷到 /boot/initrd.img（L4865）；安装器从 initrd 里读
# preseed.cfg，磁盘上的 /tmp/boot/preseed.cfg 只是残留文件。
# 只改它不打包，安装器看到的仍是旧 static（v2.43.0 5 轮 0/5）。
# 打包后拷回安装器用的位置，再解包校验 preseed 才进安装器。
_dd_repack_initrd() {
  _dd_repack_reason=""
  command -v cpio >/dev/null 2>&1 || { _dd_repack_reason="cpio not found"; return 1; }
  command -v gzip >/dev/null 2>&1 || { _dd_repack_reason="gzip not found"; return 1; }
  [ -d /tmp/boot ] || { _dd_repack_reason="/tmp/boot missing"; return 1; }
  [ -f /tmp/boot/preseed.cfg ] || { _dd_repack_reason="/tmp/boot/preseed.cfg missing"; return 1; }
  (cd /tmp/boot && find . | cpio -o -H newc | gzip -1 > /tmp/initrd.img) 2>/dev/null || { _dd_repack_reason="repack initrd failed"; return 1; }
  [ -s /tmp/initrd.img ] || { _dd_repack_reason="repacked /tmp/initrd.img empty"; return 1; }
  gzip -t /tmp/initrd.img 2>/dev/null || { _dd_repack_reason="repacked initrd gzip check failed"; return 1; }
  if [ -f /boot/initrd.img ]; then
    cp /tmp/initrd.img /boot/initrd.img 2>/dev/null || { _dd_repack_reason="copy to /boot/initrd.img failed"; return 1; }
  elif [ -f "$HOME/loader/initrd.img" ]; then
    cp /tmp/initrd.img "$HOME/loader/initrd.img" 2>/dev/null || { _dd_repack_reason="copy to \$HOME/loader/initrd.img failed"; return 1; }
  else
    _dd_repack_reason="no installer initrd target found (/boot/initrd.img or \$HOME/loader/initrd.img)"
    return 1
  fi
  _dd_verify_dir="$(mktemp -d)" || { _dd_repack_reason="mktemp failed"; return 1; }
  (cd "$_dd_verify_dir" && gzip -dc /tmp/initrd.img | cpio -id 2>/dev/null) || { _dd_repack_reason="unpack repacked initrd failed"; rm -rf "$_dd_verify_dir"; return 1; }
  if [ ! -f "$_dd_verify_dir/preseed.cfg" ]; then
    _dd_repack_reason="preseed.cfg missing from repacked initrd"
    rm -rf "$_dd_verify_dir"
    return 1
  fi
  if grep -q "inet6 static" "$_dd_verify_dir/preseed.cfg"; then
    _dd_repack_reason="repacked initrd preseed still has inet6 static"
    rm -rf "$_dd_verify_dir"
    return 1
  fi
  _dd_auto_count="$(grep -o "inet6 auto" "$_dd_verify_dir/preseed.cfg" | wc -l | tr -d ' ')"
  if [ "$_dd_auto_count" != "1" ]; then
    _dd_repack_reason="repacked initrd preseed does not have exactly one inet6 auto"
    rm -rf "$_dd_verify_dir"
    return 1
  fi
  rm -rf "$_dd_verify_dir"
  return 0
}
if _dd_installer_files_ok && [ "$_dd_cfg_found" = "0" -o "$_dd_menuentry_missing" = "0" ] && [ "$_dd_grub_check_ok" = "1" ]; then
  _dd_log "installer files ok, rewriting preseed IPv6 static -> auto"
  if python3 - /tmp/boot/preseed.cfg <<'PYEOF'
import re, sys

def rewrite_preseed_ipv6_auto(preseed_text):
    """把 preseed.cfg 里 InstallNET 写的 IPv6 static 配置改成 inet6 auto。

    只处理 OCI 实测的 Case B：late_command 里 in-target sed 追加的
    `iface <iface> inet6 static` + address + netmask + gateway +
    dns-nameservers 五段（InstallNET.sh L2881-2882 的展开形式）——
    把五段改成一段 `iface <iface> inet6 auto` 追加。其余内容原样不动。
    本函数是纯文本变换（不读文件、不连网），DD 脚本里嵌的是同一份
    源码（build_dd_script 用 inspect.getsource 取），单元测试直接测它。
    返回 (new_text, status, detail)，status ∈ {"rewritten",
    "already-auto", "refused"}：
      - "rewritten"：已改好，new_text 为改后全文。
      - "already-auto"：late_command 里 IPv6 已是 auto 且无 static，
        无需改动，new_text 为原文。
      - "refused"：认不出 / 不敢改，new_text 为原文，detail 说明原因。
        包括：d-i netcfg 手动配了 IPv6（Case A，static 段由安装器自己
        写，改 late_command 够不着；删 netcfg 行会让 d-i 连 IPv4 段也
        重写，可能造出重复段，不猜）；没有 late_command 行；多个
        inet6 static 段；有 static 段但五段追加的格式认不出。调用方
        （DD 脚本）遇 refused 按失败处理：写 DD_FAILED 标记、重启回
        原系统，绝不带着没改好的 preseed 进安装器。
    """
    import re
    text = preseed_text or ""
    # 1. Case A：d-i netcfg 手动配 IPv6 → 拒绝。
    for m in re.finditer(r"d-i\s+netcfg/get_ipaddress\s+string\s+(\S+)",
                         text):
        if ":" in m.group(1):
            return text, "refused", (
                "preseed 里 d-i netcfg 手动配了 IPv6（Case A），static 段"
                "由安装器自己写，不敢改")
    # 2. 找 late_command 行（单行，InstallNET 生成时即为一行）。
    late = None
    for line in text.splitlines():
        if re.match(r"d-i\s+preseed/late_command\s+string\s+", line):
            late = line
            break
    if late is None:
        return text, "refused", (
            "preseed 里没有 late_command 行，找不到要改的 static 段")
    if late.count("inet6 static") > 1:
        return text, "refused", (
            "late_command 里有多个 inet6 static 段，不敢猜改哪段")
    if "inet6 static" not in late:
        if "inet6 auto" in late:
            return text, "already-auto", (
                "late_command 里 IPv6 已是 auto，无需改动")
        return text, "refused", (
            "late_command 里没有 inet6 static 段，无可改")
    # 3. 把 static 五段追加改成一段 auto 追加。$a 后面的制表符在文件里
    # 可能是 `\t`（反斜杠+t）、`\\t`（两个反斜杠+t）或真 TAB，写
    # 法都认；段与段之间以 `;` 分隔。
    block_re = re.compile(
        r"in-target\s+sed\s+-i\s+'\$aiface\s+(\S+)\s+inet6\s+static'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?address\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?netmask\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?gateway\s+\S+'\s+"
        r"/etc/network/interfaces;\s*"
        r"in-target\s+sed\s+-i\s+'\$a(?:\\+t|\t| )?dns-nameservers\s+"
        r"[^']+'\s+/etc/network/interfaces")
    m = block_re.search(late)
    if m is None:
        return text, "refused", (
            "late_command 里有 inet6 static 段，但五段追加的格式认不出，"
            "不敢改")
    iface = m.group(1)
    replacement = ("in-target sed -i '$aiface %s inet6 auto' "
                   "/etc/network/interfaces" % iface)
    new_late = late[:m.start()] + replacement + late[m.end():]
    # 4. 复核：该行含 auto 恰一次、不含 static；其余行原样。
    if new_late.count("inet6 auto") != 1 or "inet6 static" in new_late:
        return text, "refused", (
            "改写后复核失败（auto 不是恰一次或 static 还在）")
    return text.replace(late, new_late, 1), "rewritten", (
        f"已把 preseed 里 {iface} 的 inet6 static 改成 inet6 auto")

def _main():
    path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/boot/preseed.cfg"
    try:
        with open(path) as f:
            text = f.read()
    except OSError as exc:
        print(f"preseed not readable: {exc}", file=sys.stderr)
        return 1
    new_text, status, detail = rewrite_preseed_ipv6_auto(text)
    print(detail)
    if status == "refused":
        print("preseed IPv6 rewrite refused", file=sys.stderr)
        return 1
    if status == "rewritten":
        try:
            with open(path, "w") as f:
                f.write(new_text)
        except OSError as exc:
            print(f"preseed not writable: {exc}", file=sys.stderr)
            return 1
        with open(path) as f:
            verify = f.read()
        if "inet6 static" in verify:
            print("verify failed: inet6 static still present", file=sys.stderr)
            return 1
        if "inet6 auto" not in verify:
            print("verify failed: inet6 auto missing", file=sys.stderr)
            return 1
    return 0

sys.exit(_main())
PYEOF
  then
    _dd_log "preseed IPv6 rewrite ok, repacking initrd"
    if _dd_repack_initrd; then
      _dd_log "initrd repacked and verified, rebooting into installer"
      sleep 5; reboot
    else
      _dd_log "initrd repack/verify FAILED ($_dd_repack_reason), aborting DD"
      echo 'DD_FAILED: initrd repack/verify failed: '"$_dd_repack_reason" > /root/mbot-dd-failed
      _dd_rollback_to_original
      sleep 5; reboot
    fi
  else
    _dd_log "preseed IPv6 rewrite FAILED, aborting DD"
    echo 'DD_FAILED: preseed IPv6 static->auto rewrite failed' > /root/mbot-dd-failed
    _dd_rollback_to_original
    sleep 5; reboot
  fi
else
  if [ -n "$_dd_files_reason" ]; then
    DD_FAIL_REASON="installer files invalid: $_dd_files_reason"
  elif [ "$_dd_menuentry_missing" = "1" ]; then
    DD_FAIL_REASON="installer menuentry missing from grub.cfg"
  elif [ "$_dd_grub_check_ok" = "0" ]; then
    DD_FAIL_REASON="grub.cfg failed grub-script-check"
  else
    DD_FAIL_REASON="installer files missing, empty or mismatched (/boot/vmlinuz /boot/initrd.img)"
  fi
  _dd_log "installer check FAILED ($DD_FAIL_REASON), aborting DD"
  echo 'DD_FAILED: '"$DD_FAIL_REASON" > /root/mbot-dd-failed
  _dd_rollback_to_original
  _dd_log "rebooting back to original system"
  sleep 5; reboot
fi
