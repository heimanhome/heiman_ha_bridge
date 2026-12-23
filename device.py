"""Heiman HA Bridge 设备实体注册。

职责：在 HA 中为每个已同步实体创建 Heiman 状态镜像，并接收云端控制指令。
说明：当前版本使用 HA 原生实体本身作为状态源，device.py 负责建立映射与
指令入口；后续如需双向控制可在此扩展 MQTT 订阅。
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .api_client import HeimanApiClient
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_devices(
    hass: HomeAssistant,
    client: HeimanApiClient,
    gateway_id: str,
    entities: list[dict[str, Any]],
) -> None:
    """建立 HA 实体与云端设备的映射。

    当前实现：记录映射关系供状态上报使用；控制指令由云端走 MQTT 下发，
    HA 侧订阅逻辑在 mqtt_client.py 中实现。
    """
    mapped = {e["entityId"]: e for e in entities}
    hass.data.setdefault(DOMAIN, {}).setdefault("entity_map", {})[gateway_id] = mapped
    _LOGGER.info(
        "[Heiman HA Bridge] 已映射 %d 个实体到网关 %s", len(mapped), gateway_id
    )
