"""Heiman HA Bridge 配置向导（P1 增强）。

流程：API Key → 创建虚拟网关 → 展示真二维码 → 等待 App 扫码 → 提交确认。
对应截图中的「扫码完不要关页面，必须回到 HA 页面点击提交」。
P1 新增：QrCodeSelector 渲染二维码、API Key 区域校验、保存 MQTT 凭证、OptionsFlow 重新绑定/管理网关。
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    QrCodeSelector,
    QrCodeSelectorConfig,
    QrErrorCorrectionLevel,
)

from .api_client import HeimanApiClient, HeimanApiError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_API_KEY,
    CONF_DEVICE_NAME,
    CONF_GATEWAY_ID,
    CONF_MQTT_BROKER,
    CONF_MQTT_PASSWORD,
    CONF_MQTT_PORT,
    CONF_MQTT_TLS,
    CONF_MQTT_USERNAME,
    CONF_QR_CONTENT,
    DEFAULT_MQTT_BROKER,
    DEFAULT_MQTT_PORT,
    DEFAULT_MQTT_TLS,
    CONF_REGION,
    CONF_SUB_DEVICE_LIMIT,
    DEFAULT_SUB_DEVICE_LIMIT,
    DOMAIN,
    STEP_GATEWAY_DETAILS,
    STEP_MANAGE,
    STEP_SCAN,
    STEP_USER,
)
from .region_mapping import get_region_key_for_api_key

_HELP_URL = "https://support.heimanhome.com/faq/?type=detail&id=1"


def _qr_schema(qr_content: str) -> vol.Schema:
    """用 HA 原生 QrCodeSelector 渲染可扫的二维码图片。"""
    return vol.Schema({}).extend(
        {
            vol.Optional("qr_code"): QrCodeSelector(
                config=QrCodeSelectorConfig(
                    data=qr_content or "heiman-ha://bind",
                    scale=6,
                    error_correction_level=QrErrorCorrectionLevel.QUARTILE,
                )
            )
        }
    )


def _extract_gateway_data(gateway: dict[str, Any], region: str) -> dict[str, Any]:
    """归一化创建网关接口返回，组装 entry data。"""
    mqtt = gateway.get("mqtt") or {}
    return {
        CONF_GATEWAY_ID: str(gateway.get("gatewayId") or ""),
        CONF_REGION: region,
        CONF_ACCESS_TOKEN: str(gateway.get("accessToken") or ""),
        CONF_QR_CONTENT: str(gateway.get("qrContent") or ""),
        CONF_DEVICE_NAME: str(gateway.get("name") or "Heiman HA Bridge"),
        CONF_SUB_DEVICE_LIMIT: int(gateway.get("maxSubdevices") or DEFAULT_SUB_DEVICE_LIMIT),
        CONF_MQTT_BROKER: DEFAULT_MQTT_BROKER,
        CONF_MQTT_PORT: DEFAULT_MQTT_PORT,
        CONF_MQTT_TLS: DEFAULT_MQTT_TLS,
        CONF_MQTT_USERNAME: str(mqtt.get("username") or ""),
        CONF_MQTT_PASSWORD: str(mqtt.get("password") or ""),
    }


class HeimanHaBridgeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Heiman HA Bridge 配置流。"""

    VERSION = 1

    def __init__(self) -> None:
        self._api_key: str = ""
        self._gateway_id: str = ""
        self._qr_token: str = ""
        self._gateway_data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """第一步：输入 API Key，校验并创建虚拟网关。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = str(user_input[CONF_API_KEY]).strip()
            if not api_key.startswith("sk-"):
                errors[CONF_API_KEY] = "invalid_api_key_format"
            else:
                session = async_get_clientsession(self.hass)
                client = HeimanApiClient(session)
                try:
                    info = await client.verify_api_key(api_key)
                    region = str(info.get("region") or get_region_key_for_api_key(api_key))
                    gateway = await client.create_gateway(api_key)
                    self._api_key = api_key
                    self._gateway_id = str(gateway.get("gatewayId") or "")
                    self._qr_token = str(gateway.get("qrToken") or "")
                    self._gateway_data = _extract_gateway_data(gateway, region)
                    # qrToken 用于 confirm，不入 entry 持久化
                    return await self.async_step_scan()
                except (HeimanApiError, KeyError) as err:
                    errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id=STEP_USER,
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): str}),
            errors=errors,
            description_placeholders={"help_url": _HELP_URL},
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None):
        """第二步：展示二维码，等待 App 扫码后提交确认。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            client = HeimanApiClient(session, access_token=self._gateway_data.get(CONF_ACCESS_TOKEN))
            try:
                status = await client.get_gateway_status(self._gateway_id)
                if status not in ("SCANNED", "CONFIRMED", "ACTIVE"):
                    errors["base"] = "waiting_for_app_scan"
                else:
                    await client.confirm_gateway(self._gateway_id, self._qr_token)
                    await self.async_set_unique_id(self._gateway_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=self._gateway_data.get(CONF_DEVICE_NAME, "Heiman HA Bridge"),
                        data=self._gateway_data,
                    )
            except HeimanApiError:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id=STEP_SCAN,
            data_schema=_qr_schema(self._gateway_data.get(CONF_QR_CONTENT, "")),
            errors=errors,
            description_placeholders={
                "gateway_id": self._gateway_id,
                "qr_content": self._gateway_data.get(CONF_QR_CONTENT, ""),
                "region": self._gateway_data.get(CONF_REGION, ""),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HeimanHaBridgeOptionsFlow(config_entry)


class HeimanHaBridgeOptionsFlow(config_entries.OptionsFlow):
    """选项流：查看网关信息、重新绑定、删除集成。"""

    def __init__(self, config_entry: config_entries.ConfigEntry | None = None) -> None:
        # config_entry 由新版 HA 的 OptionsFlow 基类以只读 property 注入，不在此赋值
        self._new_gateway: dict[str, Any] = {}
        self._qr_token: str = ""
        self._api_key: str = ""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """管理菜单：重新绑定网关 / 解除绑定。"""
        if user_input is not None:
            action = user_input.get("action")
            if action == "rebind":
                return await self.async_step_gateway_details()
            if action == "unbind":
                session = async_get_clientsession(self.hass)
                client = HeimanApiClient(
                    session, access_token=self.config_entry.data.get(CONF_ACCESS_TOKEN)
                )
                try:
                    await client.delete_integration()
                except HeimanApiError:
                    pass
                return self.async_create_entry(title="", data={})
            return self.async_create_entry(title="", data={})

        options = ["rebind", "unbind"]
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required("action", default="rebind"): vol.In(options)}),
            description_placeholders={
                "gateway_id": self.config_entry.data.get(CONF_GATEWAY_ID, ""),
                "region": self.config_entry.data.get(CONF_REGION, ""),
            },
        )

    async def async_step_gateway_details(self, user_input: dict[str, Any] | None = None):
        """重新绑定：输入 API Key 创建新网关。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = str(user_input[CONF_API_KEY]).strip()
            if not api_key.startswith("sk-"):
                errors[CONF_API_KEY] = "invalid_api_key_format"
            else:
                session = async_get_clientsession(self.hass)
                client = HeimanApiClient(session)
                try:
                    info = await client.verify_api_key(api_key)
                    region = str(info.get("region") or get_region_key_for_api_key(api_key))
                    gateway = await client.create_gateway(api_key)
                    self._api_key = api_key
                    self._qr_token = str(gateway.get("qrToken") or "")
                    self._new_gateway = _extract_gateway_data(gateway, region)
                    return await self.async_step_scan()
                except (HeimanApiError, KeyError):
                    errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id=STEP_GATEWAY_DETAILS,
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): str}),
            errors=errors,
        )

    async def async_step_scan(self, user_input: dict[str, Any] | None = None):
        """重新绑定第二步：展示新二维码并确认。"""
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            client = HeimanApiClient(session, access_token=self._new_gateway.get(CONF_ACCESS_TOKEN))
            try:
                status = await client.get_gateway_status(self._new_gateway.get(CONF_GATEWAY_ID, ""))
                if status not in ("SCANNED", "CONFIRMED", "ACTIVE"):
                    errors["base"] = "waiting_for_app_scan"
                else:
                    await client.confirm_gateway(self._new_gateway.get(CONF_GATEWAY_ID, ""), self._qr_token)
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, data=self._new_gateway
                    )
                    return self.async_create_entry(title="", data={})
            except HeimanApiError:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id=STEP_SCAN,
            data_schema=_qr_schema(self._new_gateway.get(CONF_QR_CONTENT, "")),
            errors=errors,
            description_placeholders={
                "gateway_id": self._new_gateway.get(CONF_GATEWAY_ID, ""),
                "qr_content": self._new_gateway.get(CONF_QR_CONTENT, ""),
                "region": self._new_gateway.get(CONF_REGION, ""),
            },
        )
