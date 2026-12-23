"""Heiman HA Bridge 集成入口（P0/P1/P2 双向桥接 + 健壮性增强）。

职责：
- 加载配置条目、恢复/持久化网关凭证；
- 连接 MQTT 双向通道，订阅 property/set 与 action/execute；
- 下行指令经 property_mapping 转 HA service 并回 property/report；
- 上行 HA 状态与可用性变化节流批量经 MQTT 上报；
- 子设备上下线（sub/login、sub/logout）、设备指纹去重、topo/get 分页对账、
  bind/delete 响应确认与失败重发、重连后 pending 重发；
- 卸载时断开 MQTT 并清理监听。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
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
    CONF_MQTT_TLS,
    CONF_MQTT_USERNAME,
    DEFAULT_MQTT_BROKER,
    DEFAULT_MQTT_PORT,
    DEFAULT_MQTT_TLS,
    DOMAIN,
    PENDING_REQUEST_MAX_RETRY,
    PENDING_REQUEST_TIMEOUT,
    REPORT_DEBOUNCE_SECONDS,
    TOPO_GET_PAGE_SIZE,
    TOPO_SYNC_SESSION_TIMEOUT,
)
from .entity_filter import build_device_profiles, discover_sync_entities
from .mqtt_client import HeimanMqttClient
from .property_mapping import properties_to_service_calls, state_to_properties
from .rule_mapping import RuleMatcher
from .services import async_execute_service_calls
from .storage import async_delete_credentials, async_load_credentials, async_save_credentials

_LOGGER = logging.getLogger(__name__)


class _TopoSyncSession:
    """topo/get 分页会话，防止重入与超时丢弃。"""

    def __init__(self, msg_id: str, start_id: int = 0, page_size: int = TOPO_GET_PAGE_SIZE) -> None:
        self.pending_msg_id = msg_id
        self.start_id = start_id
        self.page_size = page_size
        self.last_updated = time.monotonic()


class HeimanBridgeCoordinator:
    """管理 MQTT 连接、状态监听、拓扑对账与双向消息路由。"""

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
            broker=entry.data.get(CONF_MQTT_BROKER, DEFAULT_MQTT_BROKER),
            port=int(entry.data.get(CONF_MQTT_PORT, DEFAULT_MQTT_PORT)),
            username=entry.data.get(CONF_MQTT_USERNAME, ""),
            password=entry.data.get(CONF_MQTT_PASSWORD, ""),
            use_tls=bool(entry.data.get(CONF_MQTT_TLS, DEFAULT_MQTT_TLS)),
            on_connect=self._on_mqtt_connect,
            on_disconnect=self._on_mqtt_disconnect,
            on_message=self._on_mqtt_message,
        )
        self.entity_ids: list[str] = []
        self._entity_domain: dict[str, str] = {}
        self._device_fingerprint: str = ""
        self._topo_session: _TopoSyncSession | None = None
        self._unsub_state = None
        self._pending: set[str] = set()
        self._pending_availability: set[str] = set()
        self._timer: asyncio.TimerHandle | None = None
        self._pending_reaper: asyncio.TimerHandle | None = None
        self.rules = RuleMatcher()
        self._rule_version: int = 0

    # ----- 生命周期 -----
    async def async_setup(self) -> None:
        entities = discover_sync_entities(self.hass)
        self.entity_ids = [e["entityId"] for e in entities]
        self._entity_domain = {e["entityId"]: e["domain"] for e in entities}
        self._device_fingerprint = self._compute_fingerprint(entities)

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

        # 无变化则跳过全量重推；有变化才发布候选设备
        self._publish_eligible_devices(entities)
        self._request_topo_sync()
        # 规则刷新与低置信度画像上报
        await self._async_refresh_rules_and_report()

        # 监听 HA 状态变化
        self._unsub_state = async_track_state_change_event(
            self.hass, self.entity_ids, self._handle_state_change
        )
        # 定时检查 pending 请求超时重发
        self._schedule_pending_reaper()
        await async_save_credentials(self.hass, dict(self.entry.data))

    async def async_unload(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        for timer in (self._timer, self._pending_reaper):
            if timer:
                timer.cancel()
        self._timer = None
        self._pending_reaper = None
        await self.hass.async_add_executor_job(self.mqtt.disconnect)

    # ----- 规则刷新与低置信度上报 -----
    async def _async_refresh_rules_and_report(self) -> None:
        try:
            version = await self.client.get_rules_version()
            if version > self._rule_version:
                bundle = await self.client.get_rules_bundle()
                specs = bundle.get("pidSpecs") or []
                if isinstance(specs, list) and specs:
                    self.rules.refresh_rules(specs)
                self._rule_version = version
        except HeimanApiError as err:
            _LOGGER.debug("[Heiman HA Bridge] 规则刷新跳过: %s", err)
        try:
            profiles = build_device_profiles(self.hass)
            low = [p for p in profiles if self.rules.low_confidence(p)]
            if low:
                await self.client.report_low_confidence(self.gateway_id, low)
        except Exception as err:  # pragma: no cover
            _LOGGER.debug("[Heiman HA Bridge] 低置信度上报跳过: %s", err)

    # ----- 设备指纹去重 -----
    @staticmethod
    def _compute_fingerprint(entities: list[dict[str, Any]]) -> str:
        """按 entityId/name/deviceType 计算指纹，内容不变时跳过全量重推。"""
        signature = sorted(
            f"{e['entityId']}|{e.get('name', '')}|{e.get('deviceType', '')}" for e in entities
        )
        return hashlib.sha256("\n".join(signature).encode()).hexdigest()

    def _publish_eligible_devices(self, entities: list[dict[str, Any]]) -> None:
        fp = self._compute_fingerprint(entities)
        if fp == self._device_fingerprint and self.mqtt.connected:
            # 首次连接仍上报一次；重连且指纹未变则跳过
            _LOGGER.debug("[Heiman HA Bridge] 设备指纹未变化，跳过候选设备重推")
            return
        self._device_fingerprint = fp
        self.mqtt.publish_ha_devices(
            [{"entityId": e["entityId"], "name": e["name"], "deviceType": e["deviceType"]} for e in entities]
        )

    # ----- 拓扑分页 -----
    def _request_topo_sync(self, start_id: int = 0) -> None:
        if self._topo_session and (time.monotonic() - self._topo_session.last_updated) < TOPO_SYNC_SESSION_TIMEOUT:
            _LOGGER.debug("[Heiman HA Bridge] topo/get 分页进行中，跳过重复请求")
            return
        msg_id = self.mqtt.publish_topo_get(start_id=start_id, page_size=TOPO_GET_PAGE_SIZE)
        self._topo_session = _TopoSyncSession(msg_id, start_id=start_id)

    # ----- pending 请求超时重发 -----
    def _schedule_pending_reaper(self) -> None:
        self._pending_reaper = self.hass.loop.call_later(PENDING_REQUEST_TIMEOUT, self._reap_pending)

    def _reap_pending(self) -> None:
        if self.mqtt.has_pending_requests():
            retried = self.mqtt.retry_all_pending(PENDING_REQUEST_MAX_RETRY)
            if retried:
                _LOGGER.debug("[Heiman HA Bridge] 重发 %d 条未确认请求", retried)
        self._schedule_pending_reaper()

    # ----- MQTT 回调（paho 线程 → 事件循环）-----
    def _on_mqtt_connect(self) -> None:
        self.hass.loop.call_soon_threadsafe(self._after_connect)

    def _after_connect(self) -> None:
        _LOGGER.debug("[Heiman HA Bridge] MQTT 已连接，上报全部状态与上下线")
        retried = self.mqtt.retry_all_pending(PENDING_REQUEST_MAX_RETRY)
        if retried:
            _LOGGER.debug("[Heiman HA Bridge] 重连后重发 %d 条 pending 请求", retried)
        self._report_all_states()
        self._report_availability()

    def _on_mqtt_disconnect(self, code: int, text: str | None) -> None:
        _LOGGER.debug("[Heiman HA Bridge] MQTT 断开 code=%s text=%s", code, text)

    def _on_mqtt_message(self, topic: str, payload: bytes) -> None:
        self.hass.loop.call_soon_threadsafe(
            lambda: self.hass.async_create_task(self._async_handle_message(topic, payload))
        )

    # ----- 上行：状态与可用性上报 -----
    def _handle_state_change(self, event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id:
            self._pending.add(entity_id)
            self._pending_availability.add(entity_id)
        if self._timer:
            self._timer.cancel()
        self._timer = self.hass.loop.call_later(REPORT_DEBOUNCE_SECONDS, self._flush)

    def _flush(self) -> None:
        if not self._pending and not self._pending_availability:
            return
        entity_ids = list(self._pending)
        availability_ids = list(self._pending_availability)
        self._pending.clear()
        self._pending_availability.clear()
        items = []
        for entity_id in entity_ids:
            state = self.hass.states.get(entity_id)
            domain = self._entity_domain.get(entity_id, entity_id.split(".", 1)[0])
            items.append({"entityId": entity_id, "data": state_to_properties(domain, state)})
        if items:
            self.mqtt.publish_batch_report(items)
        # 仅对可用性真正变化的实体发上下线 topic
        self._report_availability(availability_ids)

    def _report_all_states(self) -> None:
        items = []
        for entity_id in self.entity_ids:
            state = self.hass.states.get(entity_id)
            domain = self._entity_domain.get(entity_id, entity_id.split(".", 1)[0])
            items.append({"entityId": entity_id, "data": state_to_properties(domain, state)})
        if items:
            self.mqtt.publish_batch_report(items)

    def _report_availability(self, candidates: list[str] | None = None) -> None:
        ids = candidates if candidates is not None else self.entity_ids
        online, offline = [], []
        for entity_id in ids:
            state = self.hass.states.get(entity_id)
            if state is not None and state.state not in ("unavailable", "unknown", "none"):
                online.append(entity_id)
            else:
                offline.append(entity_id)
        if online:
            self.mqtt.publish_subdevice_login(online)
        if offline:
            self.mqtt.publish_subdevice_logout(offline)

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
            entity_id = parts[3]
            await self._async_handle_command(message, msg_id, override_entity=entity_id)
        elif suffix == "device/topo/get_response":
            await self._async_handle_topo(message)
        elif suffix == "device/topo/add/notify":
            self.mqtt.publish_topo_add_notify_response(msg_id, 0)
        elif suffix == "device/sub/bind_response":
            self.mqtt.pop_pending_request(msg_id)
        elif suffix == "device/sub/delete_response":
            self.mqtt.pop_pending_request(msg_id)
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
        state = self.hass.states.get(entity_id)
        self.mqtt.publish_property_report(entity_id, state_to_properties(domain, state), msg_id)

    async def _async_handle_topo(self, message: dict[str, Any]) -> None:
        """云端拓扑为准：对账已绑定子设备，支持分页继续拉取。"""
        if self._topo_session and message.get("msgId") != self._topo_session.pending_msg_id:
            _LOGGER.debug("[Heiman HA Bridge] 忽略过期 topo/get_response")
            return
        children = message.get("children") or message.get("devices") or []
        if isinstance(children, list):
            for child in children:
                entity_id = child.get("entityId") if isinstance(child, dict) else None
                if isinstance(entity_id, str) and entity_id:
                    self.mqtt.subscribe_child_device_messages(entity_id)
        # 分页：若云端返回 hasMore / nextStartId，则继续拉取
        has_more = bool(message.get("hasMore"))
        next_start = message.get("nextStartId")
        if has_more and isinstance(next_start, int):
            self._topo_session = None
            self._request_topo_sync(start_id=next_start)
        else:
            self._topo_session = None
        count = len(children) if isinstance(children, list) else 0
        _LOGGER.debug("[Heiman HA Bridge] 拓扑同步完成，子设备数=%d, hasMore=%s", count, has_more)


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
