#!/bin/bash
# GateGuard Demo3 一键验证脚本
# 用法：sudo ./verify.sh
# 功能：加载 LSM → 测试白名单写(应成功) → 测试非白名单写(应 EPERM) → 抓 trace 证据
# 注意：本脚本会把自身所在 shell 的 cgroup 设为拦截范围，建议在独立终端运行；
#       若 SSH 会话被拦，用新连接 pkill -9 -f './lsm' 恢复。

set -u

ALLOWED="/tmp/gg_allowed.txt"
DENIED="/tmp/gg_denied.txt"
LSM_BIN="./lsm"

echo "========================================"
echo "GateGuard Demo3 验证开始"
echo "========================================"

echo "old" > "$ALLOWED"
echo "old" > "$DENIED"
echo "[1/4] 测试文件已准备: $ALLOWED, $DENIED"

"$LSM_BIN" "$ALLOWED" &
LSM_PID=$!
sleep 2
echo "[2/4] LSM 已后台加载 (PID=$LSM_PID)，白名单: $ALLOWED"

echo "hello" > "$ALLOWED" 2>/tmp/gg_out1
RC1=$?
echo "[3/4] 写白名单 $ALLOWED -> 退出码 $RC1 (期望 0=成功)"
if [ $RC1 -eq 0 ]; then echo "      ✅ 白名单写成功（符合预期）"; else echo "      ❌ 白名单写失败（异常）"; fi

echo "hello" > "$DENIED" 2>/tmp/gg_out2
RC2=$?
echo "[4/4] 写非白名单 $DENIED -> 退出码 $RC2 (期望 1=EPERM)"
if [ $RC2 -eq 1 ]; then echo "      ✅ 非白名单写被拒（符合预期）"; else echo "      ❌ 非白名单写未被拒（异常）"; fi

echo "----------------------------------------"
echo "内核 trace 证据（最近 5 条 GateGuard 日志）:"
timeout 2 cat /sys/kernel/debug/tracing/trace_pipe 2>/dev/null | grep GateGuard | tail -5
echo "----------------------------------------"

kill $LSM_PID 2>/dev/null
echo "验证结束，LSM 已停止。"
