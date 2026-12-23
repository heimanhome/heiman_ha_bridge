"""精简规则化 DP 映射引擎（P2 深度功能）。

基于「规则表 + 评分匹配」的精简规则引擎：
- 每条规则声明品类（category）、主域（primary_domain）、必需属性（required_dps）
  与 DP→HA 服务映射（dp_routes）；
- 根据设备画像（build_device_profiles 输出）计算匹配得分，选出最优规则；
- 支持云端下发规则覆盖本地默认规则（refresh_rules）。

可处理空调多模式、复杂灯具、多载体窗帘等品类。
"""

from __future__ import annotations

from typing import Any

try:
    from .const import DOMAIN_PRIORITY_ORDER
except ImportError:
    from const import DOMAIN_PRIORITY_ORDER

# 本地默认规则表（云端可覆盖）
DEFAULT_RULES: list[dict[str, Any]] = [
    {
        "category": "smart_light",
        "primary_domain": "light",
        "required_dps": ["on"],
        "optional_dps": ["brightness", "color_temp", "color"],
        "dp_routes": {
            "on": {"service": "turn_on/turn_off", "property": "on"},
            "brightness": {"service": "light.turn_on", "arg": "brightness_pct", "scale": 100},
            "color_temp": {"service": "light.turn_on", "arg": "color_temp_kelvin"},
            "color": {"service": "light.turn_on", "arg": "rgb_color"},
        },
    },
    {
        "category": "smart_switch",
        "primary_domain": "switch",
        "required_dps": ["on"],
        "optional_dps": [],
        "dp_routes": {"on": {"service": "turn_on/turn_off", "property": "on"}},
    },
    {
        "category": "air_conditioner",
        "primary_domain": "climate",
        "required_dps": ["temperature"],
        "optional_dps": ["hvac_mode", "fan_mode", "current_temperature", "hvac_action"],
        "dp_routes": {
            "on": {"service": "turn_on/turn_off", "property": "on"},
            "target_temperature": {"service": "climate.set_temperature", "arg": "temperature"},
            "mode": {"service": "climate.set_hvac_mode", "arg": "hvac_mode"},
            "fan_mode": {"service": "climate.set_fan_mode", "arg": "fan_mode"},
        },
    },
    {
        "category": "curtain",
        "primary_domain": "cover",
        "required_dps": ["open_percent"],
        "optional_dps": ["control"],
        "dp_routes": {
            "open_percent": {"service": "cover.set_cover_position", "arg": "position"},
            "control": {"service": "cover.open_cover/close_cover/stop_cover"},
        },
    },
    {
        "category": "fan_device",
        "primary_domain": "fan",
        "required_dps": ["on"],
        "optional_dps": ["speed", "oscillate"],
        "dp_routes": {
            "on": {"service": "turn_on/turn_off", "property": "on"},
            "speed": {"service": "fan.set_percentage", "arg": "percentage"},
            "oscillate": {"service": "fan.oscillate", "arg": "oscillating"},
        },
    },
]


class RuleMatcher:
    """按品类规则匹配设备画像，输出最优 DP 路由表。"""

    def __init__(self, rules: list[dict[str, Any]] | None = None) -> None:
        self.rules = rules or DEFAULT_RULES

    def refresh_rules(self, rules: list[dict[str, Any]]) -> None:
        """用云端下发的规则覆盖本地规则。"""
        if isinstance(rules, list) and rules:
            self.rules = rules

    @staticmethod
    def _score(profile: dict[str, Any], rule: dict[str, Any]) -> float:
        domains = set(profile.get("domains") or [])
        attrs: set[str] = set()
        for ent in profile.get("entities") or []:
            attrs.update((ent.get("attributes") or {}).keys())
        # 主域命中权重最高，并按域优先级破平
        score = 0.0
        if rule["primary_domain"] in domains:
            score += 10
            try:
                score += DOMAIN_PRIORITY_ORDER.index(rule["primary_domain"]) * 0.1
            except ValueError:
                pass
        else:
            return -1
        # 必需属性命中
        required = rule.get("required_dps") or []
        hit_required = sum(1 for dp in required if dp in attrs)
        score += hit_required * 3
        if hit_required < len(required):
            score -= (len(required) - hit_required) * 5
        # 可选属性命中加分
        score += sum(1 for dp in rule.get("optional_dps") or [] if dp in attrs)
        return score

    def match(self, profile: dict[str, Any]) -> dict[str, Any] | None:
        """返回得分最高且非负的规则；无匹配返回 None。"""
        best, best_score = None, 0.0
        for rule in self.rules:
            s = self._score(profile, rule)
            if s > best_score:
                best, best_score = rule, s
        return best

    def low_confidence(self, profile: dict[str, Any], threshold: float = 12.0) -> bool:
        """低置信度判定：用于上报云端补充规则。"""
        best = self.match(profile)
        if best is None:
            return True
        return self._score(profile, best) < threshold
