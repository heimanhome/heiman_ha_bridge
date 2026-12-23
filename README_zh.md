# Heiman HA Bridge

> 中文文档 | [English](./README.md)

把 Home Assistant 中的设备同步到海曼智家 / Smart Life Hub App 的 HA 集成插件。

基于 MQTT 双向物模型通道，实现 App 控制 HA 设备、HA 状态实时同步到 App。

## 功能

### P0 · 双向控制
- **MQTT 长连接**（`mqtt_client.py`）：paho-mqtt 线程化连接、TLS 证书校验、后端下发凭据鉴权、断线自动重连并重订阅
- **下行控制**：订阅 `thing/property/set`、`thing/action/execute`，经 `property_mapping` 转成 HA service 调用，并立即回 `property/report`
- **上行状态**：HA 实体状态变化 2 秒节流批量经 `thing/data/batch_report` 上报
- **子设备拓扑**：`device/list/found`、`topo/get`、`topo/add/notify`、`sub/delete`、`unbind/notice`

### P1 · 体验与稳健性
- `QrCodeSelector` 渲染真二维码图片
- `region_mapping.py` 按 API Key 前缀路由区域端点
- `storage.py` 基于 HA Store 持久化网关凭证与恢复
- `services.py` 服务白名单 + 实体能力门控
- `entity_filter.py` 实体过滤与主域优先级
- OptionsFlow 重新绑定网关 / 解除绑定

### P2 · 物模型映射
- `property_mapping.py` 声明式 DP↔HA 双向映射，覆盖 11+ 实体域：
  `light`、`switch`、`sensor`、`binary_sensor`、`climate`、`cover`、`fan`、`humidifier`、`vacuum`、`water_heater`、`media_player`、`camera`

## MQTT topic 协议

所有 topic 以 `ha/{gatewayId}/` 为前缀，与后端 `HaMqttTopics` 对齐：

| 方向 | topic | 用途 |
|---|---|---|
| 下行 | `thing/property/set` | App 控制属性 |
| 下行 | `thing/action/execute` | App 动作指令 |
| 上行 | `thing/property/report` | 单设备状态上报 / 指令回执 |
| 上行 | `thing/data/batch_report` | 批量状态上报 |
| 上行 | `device/list/found` | 上报可发现 HA 设备 |
| 双向 | `device/topo/get` / `_response` | 云端拓扑为准 |
| 双向 | `device/topo/add/notify` / `_response` | 确认添加子设备 |
| 上行 | `device/sub/bind` / `sub/delete` | 子设备绑定与删除 |
| 下行 | `device/unbind/notice` | 云端解绑通知 |

## 安装

### 方式一：HACS（推荐）
1. HACS → 集成 → 右上角菜单 → 自定义仓库
2. 仓库地址填写本插件地址，类别：Integration
3. 搜索 `Heiman HA Bridge` 并安装，重启 Home Assistant

### 方式二：手动安装
```bash
bash scripts/install_to_ha.sh /config
```
或把整个 `heiman_ha_bridge` 目录复制到 `config/custom_components/heiman_ha_bridge`，然后重启 HA。

## 配置
1. 在海曼开发者平台生成 `sk-` 开头的 API Key
2. HA → 设置 → 设备与服务 → 添加集成 → 搜索 Heiman HA Bridge
3. 粘贴 API Key 提交，等待云端创建虚拟网关并生成二维码
4. 用 App 扫描页面显示的二维码（App → 第三方服务 → 将 HA 设备接入 App → 扫码添加）
5. **扫码后回到 HA 页面点击提交**，否则网关不会激活
6. 在 App 网关详情页添加子设备，之后即可双向控制

## 目录结构
```
heiman_ha_bridge/
├── __init__.py            # 集成入口、MQTT 双向协调器
├── mqtt_client.py         # P0 MQTT 客户端（线程化/TLS/重连重订阅）
├── property_mapping.py    # P2 DP↔HA 双向属性映射
├── services.py            # P1 服务白名单与能力门控
├── entity_filter.py       # P1 实体过滤与主域优先级
├── region_mapping.py      # P1 区域端点映射
├── storage.py             # P1 HA Store 凭证持久化
├── api_client.py          # 云端 HTTPS API 封装
├── config_flow.py         # 配置向导（真二维码 + 两阶段确认 + OptionsFlow）
├── const.py               # 常量与 topic 协议
├── device.py              # 设备映射兼容模块
├── manifest.json          # cloud_push + paho-mqtt==2.1.0
├── strings.json           # 英文文案
├── translations/          # 多语言
├── hacs.json
└── scripts/install_to_ha.sh
```

## 依赖
- Home Assistant 2024.1+
- `paho-mqtt==2.1.0`（manifest 自动安装）、`aiohttp`、`voluptuous`（HA 自带）
- 云端需部署 `/api-app/ha/*` 与 MQTT 双向通道（见 ha-backend-delivery.md）

## 注意
- API Key 明文不写入 HA 配置，只在创建网关时用于云端校验
- 二维码 5 分钟过期，且一次性
- MQTT 使用后端下发的临时凭据，卸载集成时自动断开并清理凭证
- 状态上报失败只记日志，不影响 HA 本地运行
