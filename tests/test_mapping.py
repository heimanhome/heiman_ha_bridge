"""纯单元测试：属性映射、区域端点、topic 协议（无需 HA 运行时）。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from const import DOMAIN, GATEWAY_SUBSCRIBE_TOPICS
from property_mapping import properties_to_service_calls, state_to_properties
from region_mapping import get_region_endpoints, get_region_key_for_api_key


class TestStateToProperties(unittest.TestCase):
    def test_light_on(self):
        state = SimpleNamespace(state="on", attributes={"brightness": 128})
        props = state_to_properties("light", state)
        self.assertTrue(props["online"])
        self.assertTrue(props["on"])
        self.assertEqual(props["brightness"], 50)

    def test_unavailable(self):
        props = state_to_properties("switch", SimpleNamespace(state="unavailable", attributes={}))
        self.assertEqual(props, {"online": False})

    def test_cover_position(self):
        state = SimpleNamespace(state="open", attributes={"current_position": 40})
        props = state_to_properties("cover", state)
        self.assertEqual(props["open_percent"], 40)

    def test_none_state(self):
        self.assertEqual(state_to_properties("light", None), {"online": False})


class TestPropertiesToServiceCalls(unittest.TestCase):
    def test_switch_on(self):
        calls = properties_to_service_calls("switch", "switch.a", {"on": True})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["service"], "turn_on")
        self.assertEqual(calls[0]["service_data"]["entity_id"], "switch.a")

    def test_light_brightness(self):
        calls = properties_to_service_calls("light", "light.a", {"brightness": 80})
        self.assertTrue(any(c["service"] == "turn_on" and c["service_data"].get("brightness_pct") == 80 for c in calls))

    def test_cover_control(self):
        calls = properties_to_service_calls("cover", "cover.a", {"control": "close"})
        self.assertEqual(calls[0]["service"], "close_cover")

    def test_disallowed_domain(self):
        self.assertEqual(properties_to_service_calls("malicious", "x.y", {"on": True}), [])

    def test_climate_temperature(self):
        calls = properties_to_service_calls("climate", "climate.a", {"target_temperature": 22})
        self.assertTrue(any(c["service"] == "set_temperature" for c in calls))


class TestRegionMapping(unittest.TestCase):
    def test_eu_key(self):
        self.assertEqual(get_region_key_for_api_key("sk-EU123456"), "eu")
        self.assertEqual(get_region_endpoints(None, "eu").key, "eu")

    def test_default(self):
        self.assertEqual(get_region_key_for_api_key("invalid"), "cn")


class TestTopicProtocol(unittest.TestCase):
    def test_subscribe_topics_not_empty(self):
        self.assertGreaterEqual(len(GATEWAY_SUBSCRIBE_TOPICS), 9)
        self.assertIn("thing/property/set", GATEWAY_SUBSCRIBE_TOPICS)
        self.assertIn("device/topo/get_response", GATEWAY_SUBSCRIBE_TOPICS)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestRuleMatcher(unittest.TestCase):
    def test_match_light(self):
        from rule_mapping import RuleMatcher
        matcher = RuleMatcher()
        profile = {"domains": ["light"], "entities": [{"attributes": {"on": None, "brightness": None}}]}
        rule = matcher.match(profile)
        self.assertEqual(rule["category"], "smart_light")

    def test_match_climate(self):
        from rule_mapping import RuleMatcher
        matcher = RuleMatcher()
        profile = {"domains": ["climate", "switch"], "entities": [{"attributes": {"on": None, "temperature": None}}]}
        rule = matcher.match(profile)
        self.assertEqual(rule["category"], "air_conditioner")

    def test_refresh_rules(self):
        from rule_mapping import RuleMatcher
        matcher = RuleMatcher()
        matcher.refresh_rules([{"category": "custom", "primary_domain": "fan", "required_dps": ["on"], "dp_routes": {}}])
        self.assertEqual(matcher.rules[0]["category"], "custom")

    def test_low_confidence(self):
        from rule_mapping import RuleMatcher
        matcher = RuleMatcher()
        self.assertTrue(matcher.low_confidence({"domains": ["camera"], "entities": []}))
