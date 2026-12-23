"""DP ↔ HA 属性双向映射引擎（P2 精简版）。

职责：
- state_to_properties(domain, state)         : HA 实体状态 → 物模型标准属性（上行上报）
- properties_to_service_calls(domain, entity_id, data): 物模型标准属性 → HA service 调用（下行控制）

设计取舍：
- 采用「按 domain 定义标准属性」的声明式映射，
  覆盖常见灯/开关/窗帘/空调/风扇/加湿器/扫地机/热水器/媒体播放器/摄像头/传感器。
- 每个 domain 内的属性名与后端 App 侧的属性约定保持一致；新增品类只需扩展两张表。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import State

# 允许下行的服务域白名单（P1 能力门控）
ALLOWED_SERVICE_DOMAINS: frozenset[str] = frozenset(
    (
        "light", "switch", "fan", "climate", "cover", "humidifier",
        "vacuum", "water_heater", "media_player", "camera",
        "input_boolean", "input_number", "input_select", "scene", "script",
    )
)

# ---------------------------------------------------------------------------
# 上行：HA state → 标准属性
# ---------------------------------------------------------------------------
def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _brightness_pct(attrs: dict[str, Any]) -> int | None:
    if "brightness" in attrs and attrs["brightness"] is not None:
        return max(0, min(100, round(_num(attrs["brightness"]) / 255 * 100)))
    return None


def state_to_properties(domain: str, state: State | None) -> dict[str, Any]:
    """把 HA 实体状态转成物模型属性字典；None / unavailable 返回在线状态关闭。"""
    if state is None or state.state in ("unavailable", "unknown", "none"):
        return {"online": False}
    attrs = dict(state.attributes or {})
    props: dict[str, Any] = {"online": True}
    s = state.state

    if domain in ("light", "switch", "fan", "humidifier", "water_heater", "media_player"):
        props["on"] = s == "on"
        if domain == "light":
            if "brightness_pct" in attrs:
                props["brightness"] = max(0, min(100, int(_num(attrs["brightness_pct"]))))
            elif (b := _brightness_pct(attrs)) is not None:
                props["brightness"] = b
            if "color_temp_kelvin" in attrs:
                props["color_temp"] = int(_num(attrs["color_temp_kelvin"]))
            if "rgb_color" in attrs:
                props["color"] = ",".join(str(int(_num(c))) for c in attrs["rgb_color"][:3])
        elif domain == "fan":
            if "percentage" in attrs:
                props["speed"] = max(0, min(100, int(_num(attrs["percentage"]))))
            props["oscillate"] = bool(attrs.get("oscillating", False))
        elif domain == "humidifier":
            if "humidity" in attrs:
                props["target_humidity"] = int(_num(attrs["humidity"]))
            if "current_humidity" in attrs:
                props["current_humidity"] = _num(attrs["current_humidity"])
            if "mode" in attrs:
                props["mode"] = str(attrs["mode"])
        elif domain == "water_heater":
            for key in ("temperature", "current_temperature"):
                if key in attrs:
                    props["target_temperature" if key == "temperature" else "current_temperature"] = _num(attrs[key])
            if "operation_mode" in attrs:
                props["mode"] = str(attrs["operation_mode"])
        elif domain == "media_player":
            props["media_state"] = s
            if "volume_level" in attrs:
                props["volume"] = round(_num(attrs["volume_level"]) * 100)
            if "source" in attrs:
                props["source"] = str(attrs["source"])

    elif domain == "cover":
        pos = attrs.get("current_position")
        props["open_percent"] = max(0, min(100, int(_num(pos)))) if pos is not None else (100 if s == "open" else 0)
        props["state"] = s

    elif domain == "climate":
        props["on"] = s != "off"
        props["hvac_mode"] = s
        if "temperature" in attrs:
            props["target_temperature"] = _num(attrs["temperature"])
        if "current_temperature" in attrs:
            props["current_temperature"] = _num(attrs["current_temperature"])
        if "hvac_action" in attrs:
            props["hvac_action"] = str(attrs["hvac_action"])
        if "fan_mode" in attrs:
            props["fan_mode"] = str(attrs["fan_mode"])

    elif domain == "vacuum":
        props["status"] = s
        if "battery_level" in attrs:
            props["battery"] = int(_num(attrs["battery_level"]))
        if "fan_speed" in attrs:
            props["fan_speed"] = str(attrs["fan_speed"])

    elif domain == "camera":
        props["on"] = s != "off"
        props["motion_detected"] = bool(attrs.get("motion_detected", False))

    elif domain in ("sensor", "binary_sensor"):
        props["value"] = s
        if "unit_of_measurement" in attrs:
            props["unit"] = str(attrs["unit_of_measurement"])
        if "device_class" in attrs:
            props["device_class"] = str(attrs["device_class"])

    else:
        props["value"] = s
    return props


# ---------------------------------------------------------------------------
# 下行：物模型属性 → HA service 调用
# ---------------------------------------------------------------------------
def _service(domain: str, service: str, entity_id: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "domain": domain,
        "service": service,
        "service_data": {"entity_id": entity_id, **(data or {})},
    }


def properties_to_service_calls(
    domain: str, entity_id: str, data: dict[str, Any]
) -> list[dict[str, Any]]:
    """把物模型控制属性转成 HA service 调用列表。"""
    if not isinstance(data, dict) or domain not in ALLOWED_SERVICE_DOMAINS:
        return []
    calls: list[dict[str, Any]] = []

    if domain in ("light", "switch", "fan", "humidifier", "water_heater", "media_player"):
        if "on" in data:
            calls.append(_service(domain, "turn_on" if data["on"] else "turn_off", entity_id))
        if domain == "light":
            if "brightness" in data:
                pct = max(0, min(100, int(_num(data["brightness"]))))
                calls.append(_service("light", "turn_on", entity_id, {"brightness_pct": pct}))
            if "color_temp" in data:
                calls.append(_service("light", "turn_on", entity_id, {"color_temp_kelvin": int(_num(data["color_temp"]))}))
            if "color" in data and isinstance(data["color"], str):
                try:
                    rgb = [int(x) for x in data["color"].split(",")[:3]]
                    if len(rgb) == 3:
                        calls.append(_service("light", "turn_on", entity_id, {"rgb_color": rgb}))
                except ValueError:
                    pass
        elif domain == "fan":
            if "speed" in data:
                calls.append(_service("fan", "set_percentage", entity_id, {"percentage": max(0, min(100, int(_num(data["speed"]))))}))
            if "oscillate" in data:
                calls.append(_service("fan", "oscillate", entity_id, {"oscillating": bool(data["oscillate"])}))
        elif domain == "humidifier":
            if "target_humidity" in data:
                calls.append(_service("humidifier", "set_humidity", entity_id, {"humidity": int(_num(data["target_humidity"]))}))
            if "mode" in data:
                calls.append(_service("humidifier", "set_mode", entity_id, {"mode": str(data["mode"])}))
        elif domain == "water_heater":
            if "target_temperature" in data:
                calls.append(_service("water_heater", "set_temperature", entity_id, {"temperature": _num(data["target_temperature"])}))
            if "mode" in data:
                calls.append(_service("water_heater", "set_operation_mode", entity_id, {"operation_mode": str(data["mode"])}))
        elif domain == "media_player":
            if "volume" in data:
                calls.append(_service("media_player", "volume_set", entity_id, {"volume_level": max(0, min(100, _num(data["volume"]))) / 100}))
            if "source" in data:
                calls.append(_service("media_player", "select_source", entity_id, {"source": str(data["source"])}))

    elif domain == "cover":
        control = str(data.get("control", "")).lower()
        if control == "open":
            calls.append(_service("cover", "open_cover", entity_id))
        elif control == "close":
            calls.append(_service("cover", "close_cover", entity_id))
        elif control == "stop":
            calls.append(_service("cover", "stop_cover", entity_id))
        elif "open_percent" in data:
            calls.append(_service("cover", "set_cover_position", entity_id, {"position": max(0, min(100, int(_num(data["open_percent"]))))}))

    elif domain == "climate":
        mode = str(data.get("hvac_mode", data.get("mode", ""))).lower()
        if mode == "off":
            calls.append(_service("climate", "turn_off", entity_id))
        elif mode:
            calls.append(_service("climate", "set_hvac_mode", entity_id, {"hvac_mode": mode}))
        if "target_temperature" in data:
            calls.append(_service("climate", "set_temperature", entity_id, {"temperature": _num(data["target_temperature"])}))
        if "fan_mode" in data:
            calls.append(_service("climate", "set_fan_mode", entity_id, {"fan_mode": str(data["fan_mode"])}))

    elif domain == "vacuum":
        cmd = str(data.get("command", "")).lower()
        mapping = {
            "start": "start", "pause": "pause", "stop": "stop",
            "return": "return_to_base", "clean": "start",
        }
        if cmd in mapping:
            calls.append(_service("vacuum", mapping[cmd], entity_id))
        if "fan_speed" in data:
            calls.append(_service("vacuum", "set_fan_speed", entity_id, {"fan_speed": str(data["fan_speed"])}))

    return calls
