#!/bin/bash
# 文件说明：将 heiman_ha_bridge 插件安装到 Home Assistant 的 custom_components 目录。
# 用法：bash install_to_ha.sh [HA_CONFIG_DIR]
# 默认 HA 配置目录：/config（Home Assistant OS / Container）

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_SOURCE="$(dirname "$SCRIPT_DIR")"
HA_CONFIG_DIR="${1:-/config}"
TARGET_DIR="$HA_CONFIG_DIR/custom_components/heiman_ha_bridge"

if [ ! -d "$HA_CONFIG_DIR" ]; then
  echo "错误：HA 配置目录不存在：$HA_CONFIG_DIR" >&2
  exit 1
fi

mkdir -p "$HA_CONFIG_DIR/custom_components"
rm -rf "$TARGET_DIR"
cp -R "$PLUGIN_SOURCE" "$TARGET_DIR"
find "$TARGET_DIR" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

echo "已安装到：$TARGET_DIR"
echo "请重启 Home Assistant 后，在 设置 > 设备与服务 > 添加集成 中搜索 Heiman HA Bridge。"
