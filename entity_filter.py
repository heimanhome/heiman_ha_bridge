"""实体过滤、主域优先级与设备画像聚合（P1/P2）。

- discover_sync_entities : 实体粒度列表（兼容既有同步流程）
- build_device_profiles  : 按 HA Device Registry 把多实体聚合成一台设备，
                           主域由 DOMAIN_PRIORITY_ORDER 决定，输出设备画像供规则匹配。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import DOMAIN_PRIORITY_ORDER, DOMAIN_TO_DEVICE_TYPE, SUPPORTED_DOMAINS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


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


def _excluded_entity(entity: Any) -> bool:
    """过滤禁用/隐藏/诊断/配置类实体。"""
    if getattr(entity, "disabled", False) or getattr(entity, "hidden", False):
        return True
    if getattr(entity, "entity_category", None) in ("diagnostic", "config"):
        return True
    return False


def discover_sync_entities(hass: HomeAssistant) -> list[dict[str, Any]]:
    """扫描实体注册表，返回可同步的 HA 实体列表（含状态与属性）。"""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    devices: list[dict[str, Any]] = []
    for entity in registry.entities.values():
        domain = entity.entity_id.split(".", 1)[0]
        if domain not in SUPPORTED_DOMAINS or _excluded_entity(entity):
            continue
        state = hass.states.get(entity.entity_id)
        devices.append(
            {
                "entityId": entity.entity_id,
                "productId": "HA_" + DOMAIN_TO_DEVICE_TYPE.get(domain, "device").upper(),
                "name": entity.name or entity.original_name or entity.entity_id,
                "deviceType": DOMAIN_TO_DEVICE_TYPE.get(domain, domain),
                "domain": domain,
                "deviceId": getattr(entity, "device_id", None),
                "state": state.state if state else "unknown",
                "attributes": dict(state.attributes) if state else {},
            }
        )
    return devices


def build_device_profiles(hass: HomeAssistant) -> list[dict[str, Any]]:
    """按 HA Device Registry 聚合多实体为一台设备画像。

    用于规则化 DP 映射：一个实体设备（如空调）通常包含 climate + switch + sensor
    等多个实体，聚合后以主域代表设备品类，并保留全部实体作为候选控制载体。
    """
    from homeassistant.helpers import device_registry as dr

    entities = discover_sync_entities(hass)
    by_device: dict[str, list[dict[str, Any]]] = {}
    for e in entities:
        key = e.get("deviceId") or e["entityId"]
        by_device.setdefault(key, []).append(e)

    device_reg = dr.async_get(hass)
    profiles: list[dict[str, Any]] = []
    for key, group in by_device.items():
        entity_ids = [e["entityId"] for e in group]
        primary = pick_primary_domain(entity_ids) or group[0]["domain"]
        device_entry = device_reg.async_get(key) if hasattr(device_reg, "async_get") else None
        profiles.append(
            {
                "deviceId": key,
                "name": (device_entry.name if device_entry and device_entry.name else None)
                or group[0]["name"],
                "primaryDomain": primary,
                "deviceType": DOMAIN_TO_DEVICE_TYPE.get(primary, primary),
                "domains": sorted({e["domain"] for e in group}),
                "entities": [
                    {
                        "entityId": e["entityId"],
                        "domain": e["domain"],
                        "state": e["state"],
                        "attributes": e["attributes"],
                    }
                    for e in group
                ],
            }
        )
    return profiles
