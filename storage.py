"""网关凭证与绑定持久化（P1，基于 HA Store）。"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

CREDENTIALS_STORAGE_KEY = f"{DOMAIN}_credentials"
CREDENTIALS_STORAGE_VERSION = 1


def _store(hass: HomeAssistant) -> Store:
    return Store(hass, CREDENTIALS_STORAGE_VERSION, CREDENTIALS_STORAGE_KEY)


async def async_load_credentials(hass: HomeAssistant) -> dict[str, Any] | None:
    """读取持久化的网关凭证；无记录返回 None。"""
    data = await _store(hass).async_load()
    if isinstance(data, dict) and data.get("gateway_id"):
        return data
    return None


async def async_save_credentials(hass: HomeAssistant, credentials: dict[str, Any]) -> None:
    """保存网关凭证（含 MQTT 凭据，access_token 不落明文时由后端托管）。"""
    await _store(hass).async_save(dict(credentials))


async def async_delete_credentials(hass: HomeAssistant) -> None:
    """删除持久化凭证（解绑/移除集成时调用）。"""
    await _store(hass).async_remove()
