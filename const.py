"""Home Assistant 插件常量定义。"""

from __future__ import annotations

import logging

DOMAIN = "heiman_ha_bridge"
LOGGER = logging.getLogger(__package__)

# 配置条目键
CONF_API_KEY = "api_key"
CONF_ACCESS_TOKEN = "access_token"
CONF_GATEWAY_ID = "gateway_id"
CONF_PRODUCT_ID = "product_id"
CONF_DEVICE_SECRET = "device_secret"
CONF_MQTT_BROKER = "mqtt_broker"
CONF_MQTT_PORT = "mqtt_port"
CONF_MQTT_USERNAME = "mqtt_username"
CONF_MQTT_PASSWORD = "mqtt_password"
CONF_MQTT_TLS = "mqtt_tls"
CONF_REGION = "region"
CONF_QR_CONTENT = "qr_content"
CONF_DEVICE_NAME = "device_name"
CONF_SUB_DEVICE_LIMIT = "sub_device_limit"

# 配置步骤
STEP_USER = "user"
STEP_SCAN = "scan"
STEP_MANAGE = "manage_gateway"
STEP_GATEWAY_DETAILS = "gateway_details"

# 后端接口相对路径（宿主 App 的 api-app 前缀由 BASE_URL 配置决定）
API_VERIFY_KEY = "/api-app/ha/api-key/verify"
API_CREATE_GATEWAY = "/api-app/ha/gateway/create"
API_GATEWAY_STATUS = "/api-app/ha/gateway/status"
API_CONFIRM_GATEWAY = "/api-app/ha/gateway/confirm"
API_SYNC_DEVICES = "/api-app/ha/devices/sync"
API_DELETE_INTEGRATION = "/api-app/ha/integration"
API_RULES_VERSION = "/api-app/ha/rules/version"
API_RULES_BUNDLE = "/api-app/ha/rules/bundle"
API_REPORT_LOW_CONFIDENCE = "/api-app/ha/rules/report-low-confidence"

# 默认云端地址（本地联调指向测试服务器，正式部署时按区域切换）
DEFAULT_BASE_URL = "http://192.168.1.14:9900"

# 默认 MQTT broker（本地联调明文 1883，正式部署为 TLS 8883）
DEFAULT_MQTT_BROKER = "192.168.1.14"
DEFAULT_MQTT_PORT = 1883
DEFAULT_MQTT_TLS = False

# 轮询间隔（秒）
POLL_INTERVAL = 2
POLL_TIMEOUT = 300

# 状态上报节流窗口（秒）
REPORT_DEBOUNCE_SECONDS = 2

# 支持同步的 HA 域（P2 扩展到 11+ 个）
SUPPORTED_DOMAINS = (
    "light",
    "switch",
    "sensor",
    "binary_sensor",
    "climate",
    "cover",
    "fan",
    "humidifier",
    "vacuum",
    "water_heater",
    "media_player",
    "camera",
)

# 主域优先级：一个设备暴露多个域时，靠后的优先级更高
DOMAIN_PRIORITY_ORDER: tuple[str, ...] = (
    "switch",
    "light",
    "climate",
    "cover",
    "humidifier",
    "dehumidifier",
    "vacuum",
    "media_player",
    "water_heater",
    "camera",
    "fan",
)

# 设备类型映射：HA domain -> 我们的 deviceType
DOMAIN_TO_DEVICE_TYPE = {
    "light": "light",
    "switch": "switch",
    "sensor": "sensor",
    "binary_sensor": "sensor",
    "climate": "climate",
    "cover": "curtain",
    "fan": "fan",
    "humidifier": "humidifier",
    "vacuum": "vacuum",
    "water_heater": "water_heater",
    "media_player": "media_player",
    "camera": "camera",
}

# ---------------------------------------------------------------------------
# MQTT topic 协议（与后端 ha 包 com.heiman.module.app.ha.mqtt.HaMqttTopics 对齐）
# ---------------------------------------------------------------------------
MQTT_TOPIC_PREFIX = "ha"

TOPIC_PROPERTY_SET = "ha/{gateway_id}/thing/property/set"
TOPIC_ACTION_EXECUTE = "ha/{gateway_id}/thing/action/execute"
TOPIC_PROPERTY_REPORT = "ha/{gateway_id}/thing/property/report"
TOPIC_BATCH_REPORT = "ha/{gateway_id}/thing/data/batch_report"
TOPIC_PROPERTY_REPORT_RESPONSE = "ha/{gateway_id}/thing/property/report_response"

TOPIC_SUBDEVICE_BIND = "ha/{gateway_id}/device/sub/bind"
TOPIC_SUBDEVICE_BIND_RESPONSE = "ha/{gateway_id}/device/sub/bind_response"
TOPIC_SUBDEVICE_DELETE = "ha/{gateway_id}/device/sub/delete"
TOPIC_SUBDEVICE_DELETE_RESPONSE = "ha/{gateway_id}/device/sub/delete_response"
TOPIC_TOPO_CHANGE = "ha/{gateway_id}/device/topo/change"
TOPIC_TOPO_GET = "ha/{gateway_id}/device/topo/get"
TOPIC_TOPO_GET_RESPONSE = "ha/{gateway_id}/device/topo/get_response"
TOPIC_HA_DEVICES = "ha/{gateway_id}/device/list/found"
TOPIC_SUBDEVICE_TO_BIND = "ha/{gateway_id}/device/topo/add/notify"
TOPIC_SUBDEVICE_TO_BIND_RESPONSE = "ha/{gateway_id}/device/topo/add/notify_response"
TOPIC_DEVICE_UNBIND_NOTICE = "ha/{gateway_id}/device/unbind/notice"
TOPIC_SUBDEVICE_LOGIN = "ha/{gateway_id}/device/sub/login"
TOPIC_SUBDEVICE_LOGOUT = "ha/{gateway_id}/device/sub/logout"

GATEWAY_SUBSCRIBE_TOPICS = (
    "thing/property/set",
    "thing/action/execute",
    "thing/property/report_response",
    "device/sub/bind_response",
    "device/sub/delete",
    "device/topo/change",
    "device/topo/get_response",
    "device/topo/add/notify",
    "device/unbind/notice",
)

DEFAULT_SUB_DEVICE_LIMIT = 30

# 拓扑分页与会话管理（P1 健壮性）
TOPO_GET_PAGE_SIZE = 100
TOPO_SYNC_SESSION_TIMEOUT = 120  # 秒
PENDING_REQUEST_TIMEOUT = 30     # 秒，bind/delete 响应等待超时
PENDING_REQUEST_MAX_RETRY = 3    # 最大重发次数
