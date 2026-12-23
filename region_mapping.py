"""区域端点映射（P1）。

按 API Key 前缀（如 sk-EU...）路由到对应的云端 API 与 MQTT broker，
保证数据驻留与 GDPR 区域要求一致。可与后端 gateway/create 返回的 broker 字段互校。
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_REGION_KEY = "cn"


@dataclass(frozen=True, slots=True)
class RegionEndpoints:
    key: str
    api_base_url: str
    mqtt_broker: str
    mqtt_port: int


_REGION_ENDPOINTS: dict[str, RegionEndpoints] = {
    "cn": RegionEndpoints("cn", "https://api.heimanhome.com", "mqtt.heimanhome.com", 8883),
    "eu": RegionEndpoints("eu", "https://api-eu.heimanhome.com", "mqtt-eu.heimanhome.com", 8883),
    "us": RegionEndpoints("us", "https://api-us.heimanhome.com", "mqtt-us.heimanhome.com", 8883),
    "apac": RegionEndpoints("apac", "https://api-apac.heimanhome.com", "mqtt-apac.heimanhome.com", 8883),
}

# API Key 第 4-5 位（sk-XX...）标识区域
_API_KEY_REGION_PREFIXES: dict[str, str] = {
    "AY": "cn",
    "CN": "cn",
    "EU": "eu",
    "US": "us",
    "AP": "apac",
}


def get_region_key_for_api_key(api_key: str | None) -> str:
    if isinstance(api_key, str) and len(api_key.strip()) >= 5 and api_key.strip().lower().startswith("sk-"):
        prefix = api_key.strip()[3:5].upper()
        if prefix.isalpha():
            return _API_KEY_REGION_PREFIXES.get(prefix, DEFAULT_REGION_KEY)
    return DEFAULT_REGION_KEY


def get_region_endpoints(api_key: str | None, region: str | None = None) -> RegionEndpoints:
    key = (region or "").strip().lower()
    if key in _REGION_ENDPOINTS:
        return _REGION_ENDPOINTS[key]
    return _REGION_ENDPOINTS[get_region_key_for_api_key(api_key)]
