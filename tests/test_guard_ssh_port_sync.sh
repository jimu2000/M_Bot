#!/bin/bash
# vps_security_guard.sh -- SSH 端口持续同步测试（stub 隔离，不碰真机）。
#
# 测的是真实脚本文件 scripts/vps_security_guard.sh（不改、不复制），
# 用导出的 bash 函数 stub 掉 ss / ufw / fail2ban-client / sshd
# （export -f 的函数能穿过脚本顶层的 PATH 重设；fail2ban-client
# 这种带连字符的名字 bash 也接受为函数名），再用环境变量把
# STATE_DIR / BASELINE_DIR / jail.local 指到临时目录。
#
# 场景：
#   1. 端口变化 16789 -> 2222：应调 ufw allow 2222/tcp、删 16789 规则、
#      jail.local 改为 2222、fail2ban-client reload、状态文件更新为 2222。
#   2. 端口没变：ufw/fail2ban 零调用（只读 ufw status 不算调用）。
#   3. ufw/fail2ban 未装、jail.local 不存在：静默跳过，退出码 0。
#   4. 完整常规检查入口：无参数跑法里同步同样生效（cron 每 10 分钟
#      的真实触发链）。
#
# 跑法：bash tests/test_guard_ssh_port_sync.sh
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GUARD="$ROOT/scripts/vps_security_guard.sh"
T="$(mktemp -d /tmp/guard-ssh-sync-test.XXXXXX)"
export STUB_DIR="$T"
trap 'rm -rf "$T"' EXIT

FAILURES=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILURES=$((FAILURES + 1)); }
assert_contains() { # file pattern desc
    if grep -q -- "$2" "$1" 2>/dev/null; then pass "$3"; else fail "$3（在 $1 里找不到：$2）"; fi
}
assert_not_contains() { # file pattern desc
    if grep -q -- "$2" "$1" 2>/dev/null; then fail "$3（在 $1 里意外出现：$2）"; else pass "$3"; fi
}
assert_file_eq() { # file expected desc
    local got=""
    got="$(cat "$1" 2>/dev/null || echo "<missing>")"
    if [ "$got" = "$2" ]; then pass "$3"; else fail "$3（期望：$2，实际：$got）"; fi
}

# ---------- stub 定义（可反复重建；export -f 让子 bash 继承） ----------
define_stubs() {
    ss() {
        # 只印一行 sshd 监听行，端口取 $STUB_DIR/ss_port（每次调用现读）。
        local port=""
        port="$(cat "$STUB_DIR/ss_port" 2>/dev/null || echo 22)"
        printf 'LISTEN 0 128 0.0.0.0:%s 0.0.0.0:* users:(("sshd",pid=123,fd=3))\n' "$port"
    }
    ufw() {
        echo "ufw $*" >> "$STUB_DIR/calls.log"
        local args=("$@")
        while [ "${args[0]:-}" = "--force" ]; do args=("${args[@]:1}"); done
        case "${args[0]:-}" in
            status)
                while IFS= read -r rule; do
                    [ -n "$rule" ] && printf '%s                  ALLOW       Anywhere\n' "$rule"
                done < "$STUB_DIR/ufw_rules" 2>/dev/null
                ;;
            allow)
                local rule="${args[1]:-}"
                grep -qxF "$rule" "$STUB_DIR/ufw_rules" 2>/dev/null \
                    || printf '%s\n' "$rule" >> "$STUB_DIR/ufw_rules"
                echo "Rule added"
                ;;
            delete)
                # delete allow <port>/tcp
                local rule="${args[2]:-}"
                grep -vxF "$rule" "$STUB_DIR/ufw_rules" 2>/dev/null > "$STUB_DIR/ufw_rules.tmp" \
                    && mv "$STUB_DIR/ufw_rules.tmp" "$STUB_DIR/ufw_rules"
                echo "Rule deleted"
                ;;
        esac
        return 0
    }
    fail2ban-client() {
        echo "fail2ban-client $*" >> "$STUB_DIR/calls.log"
        return 0
    }
    sshd() {
        # 只供 detect_ssh_port 的 sshd -T 回落分支用。
        if [ "${1:-}" = "-T" ]; then
            printf 'port %s\n' "$(cat "$STUB_DIR/ss_port" 2>/dev/null || echo 22)"
        fi
        return 0
    }
    export -f ss ufw fail2ban-client sshd
}

write_jail() { # port
    cat > "$T/jail.local" <<EOF
[DEFAULT]
ignoreip = 127.0.0.1/8
bantime = 60000

[sshd]
enabled = true
port = $1
bantime = 864000
EOF
}

reset_calls() { : > "$T/calls.log"; }

guard_env() {
    SECURITY_GUARD_STATE_DIR="$T/state" \
    SECURITY_GUARD_BASELINE_DIR="$T/baseline" \
    SECURITY_GUARD_JAIL_LOCAL="$T/jail.local" \
    SECURITY_GUARD_BARK_KEY_FILE="$T/no-such-bark-key" \
    bash "$GUARD" "$@"
}

echo "== 准备：bash -n 语法检查 =="
if bash -n "$GUARD"; then pass "guard 脚本 bash -n 通过"; else fail "guard 脚本 bash -n 失败"; fi

# ================= 场景 1：端口变化 16789 -> 2222 =================
echo "== 场景 1：端口变化 16789 -> 2222 =="
define_stubs
mkdir -p "$T/state" "$T/baseline"
printf '2222\n' > "$T/ss_port"
printf '16789/tcp\n' > "$T/ufw_rules"
printf '16789\n' > "$T/state/ssh_port"
write_jail 16789
reset_calls
out="$(guard_env --sync-ssh-port 2>&1)"; rc=$?
[ "$rc" = "0" ] && pass "场景 1：退出码 0" || fail "场景 1：退出码 $rc（期望 0）"
assert_contains "$T/calls.log" "^ufw allow 2222/tcp$" "场景 1：调了 ufw allow 2222/tcp"
assert_contains "$T/calls.log" "^ufw --force delete allow 16789/tcp$" "场景 1：删了旧端口 16789 规则"
assert_contains "$T/calls.log" "^fail2ban-client reload$" "场景 1：调了 fail2ban-client reload"
assert_file_eq "$T/jail.local" "$(printf '[DEFAULT]\nignoreip = 127.0.0.1/8\nbantime = 60000\n\n[sshd]\nenabled = true\nport = 2222\nbantime = 864000')" "场景 1：jail.local [sshd] port 改为 2222"
assert_file_eq "$T/state/ssh_port" "2222" "场景 1：状态文件更新为 2222"
assert_not_contains "$T/ufw_rules" "^16789/tcp$" "场景 1：UFW 规则里 16789 已删"
assert_contains "$T/ufw_rules" "^2222/tcp$" "场景 1：UFW 规则里已有 2222"
printf '%s\n' "$out" | grep -q "SSH 端口同步" && pass "场景 1：日志里有 SSH 端口同步记录" || fail "场景 1：日志里没有 SSH 端口同步记录"

# ================= 场景 2：端口没变 =================
echo "== 场景 2：端口没变（2222） =="
reset_calls
out="$(guard_env --sync-ssh-port 2>&1)"; rc=$?
[ "$rc" = "0" ] && pass "场景 2：退出码 0" || fail "场景 2：退出码 $rc（期望 0）"
assert_not_contains "$T/calls.log" "^ufw allow " "场景 2：端口没变时没调 ufw allow"
assert_not_contains "$T/calls.log" "delete allow" "场景 2：端口没变时没调 ufw delete"
assert_not_contains "$T/calls.log" "^fail2ban-client" "场景 2：端口没变时没调 fail2ban-client"
assert_file_eq "$T/state/ssh_port" "2222" "场景 2：状态文件仍为 2222"

# ================= 场景 4：完整常规检查入口同样同步 =================
echo "== 场景 4：无参数常规检查，端口 2222 -> 3333 =="
printf '3333\n' > "$T/ss_port"
printf '2222/tcp\n' > "$T/ufw_rules"
printf '2222\n' > "$T/state/ssh_port"
write_jail 2222
reset_calls
out="$(guard_env 2>&1)"; rc=$?
[ "$rc" = "0" ] && pass "场景 4：退出码 0" || fail "场景 4：退出码 $rc（期望 0）"
assert_contains "$T/calls.log" "^ufw allow 3333/tcp$" "场景 4：常规检查里调了 ufw allow 3333/tcp"
assert_contains "$T/calls.log" "^ufw --force delete allow 2222/tcp$" "场景 4：常规检查里删了旧端口 2222 规则"
assert_contains "$T/calls.log" "^fail2ban-client reload$" "场景 4：常规检查里调了 fail2ban-client reload"
assert_file_eq "$T/state/ssh_port" "3333" "场景 4：状态文件更新为 3333"
grep -q "^port = 3333$" "$T/jail.local" && pass "场景 4：jail.local 改为 3333" || fail "场景 4：jail.local 未改为 3333"

# ================= 场景 3：工具缺失时静默跳过 =================
echo "== 场景 3：ufw/fail2ban 未装、jail.local 不存在 =="
unset -f ufw fail2ban-client
rm -f "$T/jail.local"
printf '2222\n' > "$T/ss_port"
out="$(guard_env --sync-ssh-port 2>&1)"; rc=$?
[ "$rc" = "0" ] && pass "场景 3：退出码 0" || fail "场景 3：退出码 $rc（期望 0）"
printf '%s\n' "$out" | grep -q "跳过 UFW 同步" && pass "场景 3：日志写明跳过 UFW 同步" || fail "场景 3：日志未写明跳过 UFW 同步"
printf '%s\n' "$out" | grep -q "跳过 fail2ban 同步" && pass "场景 3：日志写明跳过 fail2ban 同步" || fail "场景 3：日志未写明跳过 fail2ban 同步"

echo ""
if [ "$FAILURES" = "0" ]; then
    echo "全部通过（ALL PASS）"
    exit 0
else
    echo "失败 $FAILURES 项"
    exit 1
fi
