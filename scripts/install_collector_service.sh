#!/bin/bash
# 安装 GateGuard Collector 为 systemd 服务
# 用法：sudo ./scripts/install_collector_service.sh <cgroup_kernfs_id>
set -eu
[ $# -eq 1 ] || { echo "用法: $0 <cgroup_kernfs_id>"; exit 2; }

CGID="$1"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
BIN_DIR=/opt/gateguard/bin
UNIT=/etc/systemd/system/gateguard-collector.service

install -d "$BIN_DIR"
install -m 0755 "$SRC/src/gateguard/collector/collector_loader" "$BIN_DIR/collector_loader"

sed "s/<CGROUP_ID>/$CGID/" \
    "$SRC/src/gateguard/collector/gateguard-collector.service" > "$UNIT"
systemctl daemon-reload
systemctl enable --now gateguard-collector
echo "已安装并启动：systemctl status gateguard-collector"
