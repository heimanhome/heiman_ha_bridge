"""实体过滤与主域优先级（P1）。"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN_PRIORITY_ORDER, DOMAIN_TO_DEVICE_TYPE, SUPPORTED_DOMAINS


def pick_primary_domain(entity_ids: list[str]) -> str | None:
    """按域优先级从多个实体中选出设备主域。"""
    domains = {eid.split(".", 1)[0] for eid in entity_ids if "." in eid}
    for domain in reversed(DOMAIN_PRIORITY_ORDER):
        if domain in domains:
            return domain
    for domain in domains:
        if domain in SUPPORTED_DOMAINS:
            return domain
    return None


def discover_sync_entities(hass: HomeAssistant) -> list[dict[str, Any]]:
    """扫描实体注册表，返回可同步的 HA 实体列表（含状态与属性）。"""
    registry = er.async_get(hass)
    devices: list[dict[str, Any]] = []
    for entity in registry.entities.values():
        domain = entity.entity_id.split(".", 1)[0]
        if domain not in SUPPORTED_DOMAINS:
            continue
        if entity.disabled or entity.hidden:
            continue
        state = hass.states.get(entity.entity_id)
        devices.append(
            {
                "entityId": entity.entity_id,
                "productId": "HA_" + DOMAIN_TO_DEVICE_TYPE.get(domain, "device").upper(),
                "name": entity.name or entity.original_name or entity.entity_id,
                "deviceType": DOMAIN_TO_DEVICE_TYPE.get(domain, domain),
                "domain": domain,
                "state": state.state if state else "unknown",
                "attributes": dict(state.attributes) if state else {},
            }
        )
    return devices
