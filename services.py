"""HA 服务调用门控与执行（P1 安全能力）。"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .property_mapping import ALLOWED_SERVICE_DOMAINS

_LOGGER = logging.getLogger(__name__)


def _entity_supports_service(hass: HomeAssistant, domain: str, service: str, entity_id: str | None) -> bool:
    """能力门控：实体声明不支持的服务直接跳过，避免 HA 报错。"""
    if not entity_id:
        return True
    state = hass.states.get(entity_id)
    if state is None:
        return True
    # 常见只读/不支持能力快速判断，其余交给 HA 决定
    supported = state.attributes.get("supported_features", 0)
    if domain == "cover" and service == "set_cover_position" and isinstance(supported, int):
        # cover.CoverEntityFeature.SET_POSITION = 4
        return bool(supported & 4)
    if domain == "vacuum" and service == "pause" and isinstance(supported, int):
        # vacuum.VacuumEntityFeature.PAUSE = 2
        return bool(supported & 2)
    return True


async def async_execute_service_calls(hass: HomeAssistant, service_calls: list[dict[str, Any]]) -> None:
    """执行经白名单与能力门控过滤后的 HA 服务调用。"""
    for call in service_calls:
        domain = call.get("domain")
        service = call.get("service")
        data = call.get("service_data") or {}
        if not isinstance(domain, str) or not isinstance(service, str) or not service:
            continue
        if domain not in ALLOWED_SERVICE_DOMAINS:
            _LOGGER.warning("[Heiman HA Bridge] 拦截未授权服务 %s.%s", domain, service)
            continue
        entity_id = data.get("entity_id")
        if isinstance(entity_id, list):
            entity_id = entity_id[0] if entity_id else None
        if not _entity_supports_service(hass, domain, service, entity_id):
            _LOGGER.debug("[Heiman HA Bridge] 跳过不支持的服务 %s.%s (%s)", domain, service, entity_id)
            continue
        try:
            await hass.services.async_call(domain, service, data, blocking=True)
        except HomeAssistantError as err:
            _LOGGER.warning("[Heiman HA Bridge] 服务调用失败 %s.%s: %s", domain, service, err)
        except Exception:  # pragma: no cover
            _LOGGER.exception("[Heiman HA Bridge] 服务调用异常 %s.%s", domain, service)
