"""Heiman HA Bridge 云端 API 客户端。

职责：封装与 Heiman 云端的 HTTPS 交互，供 config_flow 与设备同步使用。
说明：access_token 由 config_flow 写入 entry data，API Key 明文不持久化。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from .const import (
    API_CONFIRM_GATEWAY,
    API_CREATE_GATEWAY,
    API_DELETE_INTEGRATION,
    API_GATEWAY_STATUS,
    API_REPORT_LOW_CONFIDENCE,
    API_RULES_BUNDLE,
    API_RULES_VERSION,
    API_SYNC_DEVICES,
    API_VERIFY_KEY,
    DEFAULT_BASE_URL,
)

_LOGGER = logging.getLogger(__name__)


class HeimanApiError(Exception):
    """云端接口返回业务错误。"""


class HeimanApiClient:
    """Heiman 云端 API 客户端。"""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str | None = None,
        access_token: str | None = None,
    ) -> None:
        self._session = session
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._access_token = access_token or ""

    def _headers(self) -> dict[str, str]:
        return {"X-HA-Access-Token": self._access_token} if self._access_token else {}

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        try:
            async with self._session.post(
                url, json=payload, headers=self._headers(),
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HeimanApiError(f"请求云端失败: {err}") from err

        if not isinstance(data, dict) or data.get("status", data.get("code")) not in (0, 200):
            msg = data.get("message") or data.get("msg") or "未知错误"
            raise HeimanApiError(f"云端返回错误: {msg}")
        return data.get("result") or {}

    async def _request(self, method: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        try:
            async with self._session.request(
                method, url, params=params, headers=self._headers(),
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HeimanApiError(f"请求云端失败: {err}") from err

        if not isinstance(data, dict) or data.get("status", data.get("code")) not in (0, 200):
            msg = data.get("message") or data.get("msg") or "未知错误"
            raise HeimanApiError(f"云端返回错误: {msg}")
        return data.get("result") or {}

    async def verify_api_key(self, api_key: str) -> dict[str, Any]:
        """校验 API Key，返回 integrationId 与 region。"""
        return await self._post(API_VERIFY_KEY, {"apiKey": api_key})

    async def create_gateway(self, api_key: str) -> dict[str, Any]:
        """创建虚拟网关，返回 gatewayId、qrContent、region、mqtt 凭据。"""
        return await self._post(API_CREATE_GATEWAY, {"apiKey": api_key})

    async def get_gateway_status(self, gateway_id: str) -> str:
        """查询网关状态。"""
        result = await self._request("GET", API_GATEWAY_STATUS, {"gatewayId": gateway_id})
        return str(result.get("status") or "")

    async def confirm_gateway(self, gateway_id: str, token: str) -> bool:
        """HA 侧提交确认，激活虚拟网关。"""
        await self._post(API_CONFIRM_GATEWAY, {"gatewayId": gateway_id, "token": token})
        return True

    async def sync_devices(self, gateway_id: str, devices: list[dict[str, Any]]) -> bool:
        """同步 HA 设备列表到云端。"""
        await self._post(API_SYNC_DEVICES, {"gatewayId": gateway_id, "devices": devices})
        return True

    async def delete_integration(self) -> bool:
        """删除集成及关联网关、设备映射。"""
        await self._request("DELETE", API_DELETE_INTEGRATION)
        return True

    async def get_rules_version(self) -> int:
        """查询云端规则版本。"""
        result = await self._request("GET", API_RULES_VERSION)
        return int(result.get("ruleVersion") or 0)

    async def get_rules_bundle(self) -> dict[str, Any]:
        """拉取云端规则包。"""
        return await self._request("GET", API_RULES_BUNDLE)

    async def report_low_confidence(self, gateway_id: str, profiles: list[dict[str, Any]]) -> bool:
        """上报低置信度设备画像。"""
        await self._post(API_REPORT_LOW_CONFIDENCE, {"gatewayId": gateway_id, "profiles": profiles})
        return True
