"""Heiman HA Bridge MQTT 客户端（P0 双向通道）。

职责：基于 paho-mqtt 在独立线程维持与云端 broker 的长连接，
负责订阅下行控制 topic、发布上行状态与拓扑 topic，并在断线重连后自动重订阅。

设计要点：
- connect/disconnect 在 executor 线程执行，不阻塞 HA 事件循环；
- 回调通过 on_connect/on_disconnect/on_message 交给 __init__.py 调度到事件循环；
-  credentials 由后端 gateway/create 下发（broker、port、username、password、clientId），
  插件不自行推导签名，避免与后端鉴权算法耦合。
"""

from __future__ import annotations

import json
import logging
import ssl
import threading
from typing import Any, Callable

from .const import (
    GATEWAY_SUBSCRIBE_TOPICS,
    TOPIC_ACTION_EXECUTE,
    TOPIC_BATCH_REPORT,
    TOPIC_DEVICE_UNBIND_NOTICE,
    TOPIC_HA_DEVICES,
    TOPIC_PROPERTY_REPORT,
    TOPIC_PROPERTY_REPORT_RESPONSE,
    TOPIC_SUBDEVICE_BIND,
    TOPIC_SUBDEVICE_BIND_RESPONSE,
    TOPIC_SUBDEVICE_DELETE,
    TOPIC_SUBDEVICE_LOGIN,
    TOPIC_SUBDEVICE_LOGOUT,
    TOPIC_SUBDEVICE_TO_BIND,
    TOPIC_SUBDEVICE_TO_BIND_RESPONSE,
    TOPIC_TOPO_CHANGE,
    TOPIC_TOPO_GET,
    TOPIC_TOPO_GET_RESPONSE,
)

_LOGGER = logging.getLogger(__name__)


def _default_ssl_context() -> ssl.SSLContext:
    """创建校验服务端证书的 TLS 上下文。"""
    context = ssl.create_default_context()
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def _reason_code_details(reason_code: Any) -> tuple[int, str, bool]:
    """归一化 paho-mqtt v2 的 reasonCode 为 (code, text, is_failure)。"""
    try:
        value = int(getattr(reason_code, "value", reason_code))
    except (TypeError, ValueError):
        value = 0
    text = str(getattr(reason_code, "getName", lambda: "")()) or ""
    return value, text, value != 0


class HeimanMqttClient:
    """Heiman HA Bridge MQTT 客户端。"""

    def __init__(
        self,
        gateway_id: str,
        broker: str,
        *,
        port: int = 8883,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        client_id: str = "",
        on_connect: Callable[[], None] | None = None,
        on_disconnect: Callable[[int, str | None], None] | None = None,
        on_message: Callable[[str, bytes], None] | None = None,
    ) -> None:
        self.gateway_id = gateway_id
        self._broker = broker
        self._port = port
        self._username = username
        self._password = password
        self._use_tls = use_tls
        self._client_id = client_id or f"ha-gw-{gateway_id}"
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._on_message = on_message
        self._client: Any = None
        self._connected = False
        self._connect_event = threading.Event()
        self._connect_reason_code = 0
        self._connect_error_message: str | None = None
        self._subscribed_child_ids: set[str] = set()
        self._pending_requests: dict[str, Any] = {}

    @property
    def connected(self) -> bool:
        return self._connected

    def set_callbacks(
        self,
        *,
        on_connect: Callable[[], None] | None = None,
        on_disconnect: Callable[[int, str | None], None] | None = None,
        on_message: Callable[[str, bytes], None] | None = None,
    ) -> None:
        if on_connect is not None:
            self._on_connect = on_connect
        if on_disconnect is not None:
            self._on_disconnect = on_disconnect
        if on_message is not None:
            self._on_message = on_message

    def connect(self, timeout: float = 10.0) -> None:
        """连接 broker 并等待 CONNACK（在 executor 线程调用）。"""
        from paho.mqtt import client as mqtt

        self._connect_event.clear()
        self._connect_reason_code = 0
        self._connect_error_message = None

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self._client_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
        )
        client.reconnect_delay_set(min_delay=1, max_delay=120)
        if self._username:
            client.username_pw_set(self._username, self._password or None)
        if self._use_tls:
            client.tls_set_context(_default_ssl_context())
        client.on_connect = self._handle_connect
        client.on_disconnect = self._handle_disconnect
        client.on_message = self._handle_message
        self._client = client

        client.connect(self._broker, self._port, keepalive=60)
        client.loop_start()

        if not self._connect_event.wait(timeout):
            self.disconnect()
            raise TimeoutError("等待 MQTT 连接超时")
        if self._connect_reason_code != 0:
            self.disconnect()
            raise ConnectionError(
                f"MQTT 连接被拒绝: {self._connect_error_message or self._connect_reason_code}"
            )

    def _handle_connect(self, _client: Any, _userdata: Any, _flags: Any, reason_code: Any, _properties: Any = None) -> None:
        code, text, failure = _reason_code_details(reason_code)
        self._connect_reason_code = code
        self._connect_error_message = text
        if not failure:
            self._connected = True
            _LOGGER.debug("[Heiman HA Bridge] MQTT 已连接 gateway=%s", self.gateway_id)
            for suffix in GATEWAY_SUBSCRIBE_TOPICS:
                topic = f"ha/{self.gateway_id}/{suffix}"
                self._client.subscribe(topic, qos=1)
            for child_id in self._subscribed_child_ids:
                self._subscribe_child_topics(child_id)
            if self._on_connect:
                self._on_connect()
        else:
            _LOGGER.warning("[Heiman HA Bridge] MQTT 连接失败 code=%s text=%s", code, text)
        self._connect_event.set()

    def _handle_disconnect(self, _client: Any, _userdata: Any, reason_code: Any, _properties: Any = None) -> None:
        code, text, _ = _reason_code_details(reason_code)
        self._connected = False
        _LOGGER.debug("[Heiman HA Bridge] MQTT 断开 code=%s text=%s", code, text)
        if self._on_disconnect:
            self._on_disconnect(code, text or None)

    def _handle_message(self, _client: Any, _userdata: Any, message: Any) -> None:
        if self._on_message:
            self._on_message(message.topic, message.payload)

    def _subscribe_child_topics(self, child_device_id: str) -> None:
        """订阅子设备控制与响应 topic（用于按 sub_device_id 精细控制）。"""
        if not self._client:
            return
        base = f"ha/{self.gateway_id}/sub/{child_device_id}"
        self._client.subscribe(f"{base}/thing/property/set", qos=1)
        self._client.subscribe(f"{base}/thing/action/execute", qos=1)

    def subscribe_child_device_messages(self, child_device_id: str) -> None:
        self._subscribed_child_ids.add(child_device_id)
        if self._connected:
            self._subscribe_child_topics(child_device_id)

    def unsubscribe_child_device_messages(self, child_device_id: str) -> None:
        self._subscribed_child_ids.discard(child_device_id)
        if self._client and self._connected:
            base = f"ha/{self.gateway_id}/sub/{child_device_id}"
            self._client.unsubscribe(f"{base}/thing/property/set")
            self._client.unsubscribe(f"{base}/thing/action/execute")

    def _publish(self, topic: str, payload: dict[str, Any]) -> bool:
        if not self._client or not self._connected:
            _LOGGER.debug("[Heiman HA Bridge] 未连接，跳过发布 %s", topic)
            return False
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        self._client.publish(topic, body, qos=1)
        return True

    # ----- 上行：网关 → 云端 -----
    def publish_property_report(self, entity_id: str, properties: dict[str, Any], msg_id: str = "") -> bool:
        topic = TOPIC_PROPERTY_REPORT.format(gateway_id=self.gateway_id)
        return self._publish(topic, {
            "msgId": msg_id,
            "entityId": entity_id,
            "data": properties,
        })

    def publish_batch_report(self, items: list[dict[str, Any]], msg_id: str = "") -> bool:
        topic = TOPIC_BATCH_REPORT.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"msgId": msg_id, "items": items})

    def publish_property_report_response(self, msg_id: str, code: int = 0) -> bool:
        topic = TOPIC_PROPERTY_REPORT_RESPONSE.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"msgId": msg_id, "code": code})

    def publish_ha_devices(self, devices: list[dict[str, Any]], msg_id: str = "") -> bool:
        topic = TOPIC_HA_DEVICES.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"msgId": msg_id, "devices": devices})

    def publish_subdevice_bind(self, children: list[dict[str, Any]], msg_id: str = "") -> str:
        """发布子设备绑定请求，返回 msgId 供响应对账与失败重发。"""
        msg_id = msg_id or self._new_msg_id()
        topic = TOPIC_SUBDEVICE_BIND.format(gateway_id=self.gateway_id)
        self._publish(topic, {"msgId": msg_id, "children": children})
        self._pending_requests[msg_id] = {"kind": "bind", "payload": {"msgId": msg_id, "children": children}, "topic": topic, "retry": 0}
        return msg_id

    def publish_subdevice_delete(self, child_device_ids: list[str], msg_id: str = "") -> str:
        """发布子设备删除请求，返回 msgId。"""
        msg_id = msg_id or self._new_msg_id()
        topic = TOPIC_SUBDEVICE_DELETE.format(gateway_id=self.gateway_id)
        payload = {"msgId": msg_id, "childDeviceIds": child_device_ids}
        self._publish(topic, payload)
        self._pending_requests[msg_id] = {"kind": "delete", "payload": payload, "topic": topic, "retry": 0}
        return msg_id

    def publish_subdevice_login(self, child_device_ids: list[str]) -> bool:
        """上报子设备上线。"""
        if not child_device_ids:
            return False
        topic = TOPIC_SUBDEVICE_LOGIN.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"childDeviceIds": child_device_ids})

    def publish_subdevice_logout(self, child_device_ids: list[str]) -> bool:
        """上报子设备离线。"""
        if not child_device_ids:
            return False
        topic = TOPIC_SUBDEVICE_LOGOUT.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"childDeviceIds": child_device_ids})

    def publish_topo_get(self, msg_id: str = "", start_id: int = 0, page_size: int = 100) -> str:
        """分页请求云端拓扑，返回 msgId。"""
        msg_id = msg_id or self._new_msg_id()
        topic = TOPIC_TOPO_GET.format(gateway_id=self.gateway_id)
        self._publish(topic, {"msgId": msg_id, "startId": start_id, "pageSize": page_size})
        return msg_id

    def publish_topo_add_notify_response(self, msg_id: str, code: int = 0) -> bool:
        topic = TOPIC_SUBDEVICE_TO_BIND_RESPONSE.format(gateway_id=self.gateway_id)
        return self._publish(topic, {"msgId": msg_id, "code": code})

    def pop_pending_request(self, msg_id: str) -> dict[str, Any] | None:
        """响应到达后消费 pending 请求。"""
        return self._pending_requests.pop(msg_id, None)

    def republish_pending(self, msg_id: str, max_retry: int = 3) -> bool:
        """对未收到响应的请求重发一次，超过上限则丢弃。"""
        req = self._pending_requests.get(msg_id)
        if not req or req["retry"] >= max_retry:
            self._pending_requests.pop(msg_id, None)
            return False
        req["retry"] += 1
        return self._publish(req["topic"], req["payload"])

    def has_pending_requests(self) -> bool:
        return bool(self._pending_requests)

    def retry_all_pending(self, max_retry: int = 3) -> int:
        """重连后重发所有未确认的绑定/删除请求。"""
        count = 0
        for msg_id in list(self._pending_requests.keys()):
            if self.republish_pending(msg_id, max_retry):
                count += 1
        return count

    @staticmethod
    def _new_msg_id() -> str:
        import uuid
        return uuid.uuid4().hex

    def disconnect(self) -> None:
        if self._client:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception as err:  # pragma: no cover
                _LOGGER.debug("[Heiman HA Bridge] 断开 MQTT 时出现异常: %s", err)
            self._client = None
        self._connected = False
        self._subscribed_child_ids.clear()
