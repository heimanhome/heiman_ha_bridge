"""Heiman HA Bridge 集成入口（P0/P1/P2 双向桥接）。

职责：
- 加载配置条目、恢复/持久化网关凭证；
- 连接 MQTT 双向通道，订阅 property/set 与 action/execute；
- 下行指令经 property_mapping 转 HA service 并回 property/report；
- 上行 HA 状态变化节流批量经 MQTT property/report 上报；
- 处理子设备拓扑 topic（topo/get、add/notify、delete、unbind notice）；
- 卸载时断开 MQTT 并清理监听。
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event

from .api_client import HeimanApiClient, HeimanApiError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_GATEWAY_ID,
    CONF_MQTT_BROKER,
    CONF_MQTT_PASSWORD,
    CONF_MQTT_PORT,
    CONF_MQTT_USERNAME,
    DOMAIN,
    REPORT_DEBOUNCE_SECONDS,
)
from .entity_filter import discover_sync_entities
from .mqtt_client import HeimanMqttClient
from .property_mapping import properties_to_service_calls, state_to_properties
from .services import async_execute_service_calls
from .storage import async_delete_credentials, async_load_credentials, async_save_credentials

_LOGGER = logging.getLogger(__name__)


class HeimanBridgeCoordinator:
    """管理 MQTT 连接、状态监听与双向消息路由。"""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.gateway_id: str = entry.data[CONF_GATEWAY_ID]
        self.client = HeimanApiClient(
            async_get_clientsession(hass),
            access_token=entry.data.get(CONF_ACCESS_TOKEN, ""),
        )
        self.mqtt = HeimanMqttClient(
            gateway_id=self.gateway_id,
            broker=entry.data.get(CONF_MQTT_BROKER, "mqtt.heimanhome.com"),
            port=int(entry.data.get(CONF_MQTT_PORT, 8883)),
            username=entry.data.get(CONF_MQTT_USERNAME, ""),
            password=entry.data.get(CONF_MQTT_PASSWORD, ""),
            on_connect=self._on_mqtt_connect,
            on_disconnect=self._on_mqtt_disconnect,
            on_message=self._on_mqtt_message,
        )
        self.entity_ids: list[str] = []
        self._unsub_state = None
        self._pending: set[str] = set()
        self._timer: asyncio.TimerHandle | None = None
        self._entity_domain: dict[str, str] = {}

    # ----- 生命周期 -----
    async def async_setup(self) -> None:
        entities = discover_sync_entities(self.hass)
        self.entity_ids = [e["entityId"] for e in entities]
        self._entity_domain = {e["entityId"]: e["domain"] for e in entities}

        # 首次全量同步（HTTP，用于云端发现设备清单）
        try:
            await self.client.sync_devices(self.gateway_id, entities)
        except HeimanApiError as err:
            _LOGGER.warning("[Heiman HA Bridge] 初次设备同步失败: %s", err)

        # 连接 MQTT（executor 线程，避免阻塞事件循环）
        try:
            await self.hass.async_add_executor_job(self.mqtt.connect)
        except Exception as err:
            _LOGGER.warning("[Heiman HA Bridge] MQTT 连接失败，降级为仅 HTTP 同步: %s", err)
            return

        # 上报可发现设备 + 请求云端拓扑
        self.mqtt.publish_ha_devices(
            [{"entityId": e["entityId"], "name": e["name"], "deviceType": e["deviceType"]} for e in entities]
        )
        self.mqtt.publish_topo_get()

        # 监听 HA 状态变化
        self._unsub_state = async_track_state_change_event(
            self.hass, self.entity_ids, self._handle_state_change
        )
        await async_save_credentials(self.hass, dict(self.entry.data))

    async def async_unload(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        if self._timer:
            self._timer.cancel()
            self._timer = None
        await self.hass.async_add_executor_job(self.mqtt.disconnect)

    # ----- MQTT 回调（paho 线程 → 事件循环）-----
    def _on_mqtt_connect(self) -> None:
        self.hass.loop.call_soon_threadsafe(self._after_connect)

    def _after_connect(self) -> None:
        _LOGGER.debug("[Heiman HA Bridge] MQTT 已连接，上报全部已同步设备状态")
        self._report_all_states()

    def _on_mqtt_disconnect(self, code: int, text: str | None) -> None:
        _LOGGER.debug("[Heiman HA Bridge] MQTT 断开 code=%s text=%s", code, text)

    def _on_mqtt_message(self, topic: str, payload: bytes) -> None:
        self.hass.loop.call_soon_threadsafe(
            lambda: self.hass.async_create_task(self._async_handle_message(topic, payload))
        )

    # ----- 上行：状态上报 -----
    def _handle_state_change(self, event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id:
            self._pending.add(entity_id)
        if self._timer:
            self._timer.cancel()
        self._timer = self.hass.loop.call_later(REPORT_DEBOUNCE_SECONDS, self._flush)

    def _flush(self) -> None:
        if not self._pending:
            return
        entity_ids = list(self._pending)
        self._pending.clear()
        items = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            domain = self._entity_domain.get(entity_id, entity_id.split(".", 1)[0])
            items.append({"entityId": entity_id, "data": state_to_properties(domain, state)})
        if items:
            self.mqtt.publish_batch_report(items)

    def _report_all_states(self) -> None:
        items = []
        for entity_id in self.entity_ids:
            state = self.hass.states.get(entity_id)
            domain = self._entity_domain.get(entity_id, entity_id.split(".", 1)[0])
            items.append({"entityId": entity_id, "data": state_to_properties(domain, state)})
        if items:
            self.mqtt.publish_batch_report(items)

    # ----- 下行：指令与拓扑 -----
    async def _async_handle_message(self, topic: str, payload: bytes) -> None:
        try:
            message = json.loads(payload)
        except json.JSONDecodeError:
            _LOGGER.warning("[Heiman HA Bridge] 无法解析 MQTT 消息: %s", topic)
            return

        parts = topic.split("/")
        if len(parts) < 4 or parts[0] != "ha" or parts[1] != self.gateway_id:
            return
        suffix = "/".join(parts[2:])
        msg_id = str(message.get("msgId") or "")

        if suffix in ("thing/property/set", "thing/action/execute"):
            await self._async_handle_command(message, msg_id)
        elif suffix.startswith("sub/") and suffix.endswith("/thing/property/set"):
            # 子设备精细控制 topic: ha/{gw}/sub/{entityId}/thing/property/set
            entity_id = parts[3]
            await self._async_handle_command(message, msg_id, override_entity=entity_id)
        elif suffix == "device/topo/get_response":
            await self._async_handle_topo(message)
        elif suffix == "device/topo/add/notify":
            self.mqtt.publish_topo_add_notify_response(msg_id, 0)
        elif suffix == "device/sub/delete":
            _LOGGER.debug("[Heiman HA Bridge] 收到子设备删除通知: %s", message)
        elif suffix == "device/unbind/notice":
            _LOGGER.info("[Heiman HA Bridge] 收到云端解绑通知，清理本地凭证")
            await async_delete_credentials(self.hass)

    async def _async_handle_command(
        self, message: dict[str, Any], msg_id: str, override_entity: str | None = None
    ) -> None:
        data = message.get("data")
        if not isinstance(data, dict):
            return
        entity_id = override_entity or str(message.get("entityId") or "")
        if not entity_id:
            return
        domain = self._entity_domain.get(entity_id, entity_id.split(".", 1)[0])
        calls = properties_to_service_calls(domain, entity_id, data)
        if calls:
            await async_execute_service_calls(self.hass, calls)
        # 立即回执，无论是否产生状态变化
        state = self.hass.states.get(entity_id)
        self.mqtt.publish_property_report(entity_id, state_to_properties(domain, state), msg_id)

    async def _async_handle_topo(self, message: dict[str, Any]) -> None:
        """云端拓扑为准：对已绑定的子设备补订阅其控制 topic。"""
        children = message.get("children") or message.get("devices") or []
        if isinstance(children, list):
            for child in children:
                entity_id = child.get("entityId") if isinstance(child, dict) else None
                if isinstance(entity_id, str) and entity_id:
                    self.mqtt.subscribe_child_device_messages(entity_id)
        _LOGGER.debug("[Heiman HA Bridge] 拓扑同步完成，子设备数=%d", len(children) if isinstance(children, list) else 0)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """从配置条目加载集成；entry 缺失凭证时从 HA Store 恢复。"""
    hass.data.setdefault(DOMAIN, {})
    if not entry.data.get(CONF_GATEWAY_ID):
        stored = await async_load_credentials(hass)
        if stored:
            hass.config_entries.async_update_entry(entry, data=stored)
        else:
            return True
    coordinator = HeimanBridgeCoordinator(hass, entry)
    await coordinator.async_setup()
    hass.data[DOMAIN][entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if coordinator:
        await coordinator.async_unload()
    return True


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await async_unload_entry(hass, entry)
    await async_setup_entry(hass, entry)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await async_delete_credentials(hass)
