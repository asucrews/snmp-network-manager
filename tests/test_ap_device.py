import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

is_access_point_device = None
recheck_stored_ap_nodes = None


def _ensure_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    mock_vol = MagicMock()
    mock_vol.Required = lambda x, **kwargs: x
    mock_vol.Optional = lambda x, **kwargs: x
    mock_vol.Any = lambda *x, **kwargs: MagicMock()
    mock_vol.Coerce = lambda x: x
    sys.modules.setdefault("voluptuous", mock_vol)

    ha = types.ModuleType("homeassistant")
    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = MagicMock
    ha_core.callback = lambda f: f

    ha_components = types.ModuleType("homeassistant.components")
    ha_components.__path__ = []
    ha_components_ws = types.ModuleType("homeassistant.components.websocket_api")
    ha_components_ws.websocket_command = lambda schema: lambda f: f
    ha_components_ws.require_admin = lambda f: f
    ha_components_ws.async_response = lambda f: f
    ha_components_ws.ActiveConnection = MagicMock
    ha_components.websocket_api = ha_components_ws

    ha_components_http = types.ModuleType("homeassistant.components.http")
    ha_components_http.StaticPathConfig = MagicMock
    ha_components.http = ha_components_http

    ha_components_dt = types.ModuleType("homeassistant.components.device_tracker")
    ha_components_dt.SourceType = MagicMock()
    ha_components_dt.TrackerEntity = object
    ha_components_dt.ScannerEntity = object

    ha_config_entries = types.ModuleType("homeassistant.config_entries")
    ha_config_entries.ConfigEntry = MagicMock

    mock_cv = MagicMock()
    mock_cv.config_entry_only_config_schema = lambda domain: MagicMock()

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []
    ha_helpers.device_registry = MagicMock()
    ha_helpers.entity_registry = MagicMock()
    ha_helpers.storage = MagicMock()
    ha_helpers.config_validation = mock_cv

    ha_helpers_dr = types.ModuleType("homeassistant.helpers.device_registry")
    ha_helpers_er = types.ModuleType("homeassistant.helpers.entity_registry")
    ha_helpers_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_helpers_storage.Store = MagicMock
    ha_helpers_cv = mock_cv
    ha_helpers_dispatcher = types.ModuleType("homeassistant.helpers.dispatcher")
    ha_helpers_dispatcher.async_dispatcher_connect = MagicMock()
    ha_helpers_ep = types.ModuleType("homeassistant.helpers.entity_platform")
    ha_helpers_ep.AddEntitiesCallback = MagicMock

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.core"] = ha_core
    sys.modules["homeassistant.components"] = ha_components
    sys.modules["homeassistant.components.websocket_api"] = ha_components_ws
    sys.modules["homeassistant.components.http"] = ha_components_http
    sys.modules["homeassistant.components.device_tracker"] = ha_components_dt
    sys.modules["homeassistant.config_entries"] = ha_config_entries
    sys.modules["homeassistant.helpers"] = ha_helpers
    sys.modules["homeassistant.helpers.device_registry"] = ha_helpers_dr
    sys.modules["homeassistant.helpers.entity_registry"] = ha_helpers_er
    sys.modules["homeassistant.helpers.storage"] = ha_helpers_storage
    sys.modules["homeassistant.helpers.config_validation"] = ha_helpers_cv
    sys.modules["homeassistant.helpers.dispatcher"] = ha_helpers_dispatcher
    sys.modules["homeassistant.helpers.entity_platform"] = ha_helpers_ep


def setUpModule():
    global is_access_point_device, recheck_stored_ap_nodes
    _ensure_ha_stubs()
    from custom_components.snmp_network_manager.topology import (
        is_access_point_device as _fn,
        recheck_stored_ap_nodes as _recheck_fn,
    )

    is_access_point_device = _fn
    recheck_stored_ap_nodes = _recheck_fn


def _dev(model=None, manufacturer=None, name=None, name_by_user=None):
    return SimpleNamespace(
        model=model,
        manufacturer=manufacturer,
        name=name,
        name_by_user=name_by_user,
    )


class TestIsAccessPointDevice(unittest.TestCase):
    def test_none_and_empty_device(self):
        self.assertFalse(is_access_point_device(None))
        self.assertFalse(is_access_point_device(_dev()))

    def test_non_ap_devices_return_false(self):
        cases = [
            ("Satellite1 + FutureProofHomes", _dev(model="Satellite1", manufacturer="FutureProofHomes")),
            (
                "Satellite1 named speaker",
                _dev(model="Satellite1", manufacturer="FutureProofHomes", name="Speaker Satellite1 1"),
            ),
            ("Kitchen Satellite", _dev(name="Kitchen Satellite")),
            ("Meshtastic node", _dev(name="Meshtastic node")),
            ("Swapit manufacturer", _dev(manufacturer="Swapit")),
        ]
        for label, dev in cases:
            with self.subTest(label=label):
                self.assertFalse(is_access_point_device(dev))

    def test_ap_devices_return_true(self):
        cases = [
            ("fwap-F model alone", _dev(model="fwap-F")),
            ("Loft Access Point", _dev(name="Loft Access Point")),
            ("Orbi Satellite (name)", _dev(name="Orbi Satellite")),
            ("Orbi Satellite (model)", _dev(model="Orbi Satellite")),
            ("RBS50 NETGEAR Orbi satellite", _dev(model="RBS50", manufacturer="NETGEAR", name="Orbi satellite")),
            ("Deco M5", _dev(model="Deco M5")),
            ("Wi-Fi Mesh Extender", _dev(name="Wi-Fi Mesh Extender")),
            ("AirPort Extreme", _dev(model="AirPort Extreme")),
            ("UAP-AC-Pro", _dev(model="UAP-AC-Pro")),
            ("EAP225", _dev(model="EAP225")),
        ]
        for label, dev in cases:
            with self.subTest(label=label):
                self.assertTrue(is_access_point_device(dev))

    def test_multi_word_keywords_match_substrings(self):
        for kw in ("AccessPoint-1", "wireless-ap-pro", "My Wireless AP", "Cisco A.P. 123"):
            with self.subTest(kw=kw):
                self.assertTrue(is_access_point_device(_dev(name=kw)))

    def test_single_word_keywords_require_whole_token(self):
        for token in ("WAP", "Mesh", "Extender", "Repeater", "Booster", "AirPort"):
            with self.subTest(token=token):
                self.assertTrue(is_access_point_device(_dev(manufacturer=token)))

        for non_match in ("Swapping", "Meshing", "Boosters", "Airports"):
            with self.subTest(non_match=non_match):
                self.assertFalse(is_access_point_device(_dev(name=non_match)))

    def test_satellite_network_hints(self):
        self.assertTrue(is_access_point_device(_dev(name="Living Room Satellite", model="Velop")))
        self.assertTrue(is_access_point_device(_dev(name="Hallway Satellite", manufacturer="TP-Link")))
        self.assertTrue(is_access_point_device(_dev(name="Garage Satellite", manufacturer="ASUS")))
        self.assertFalse(is_access_point_device(_dev(name="Voice Satellite", manufacturer="FutureProofHomes")))

    def test_name_by_user_precedence(self):
        self.assertTrue(is_access_point_device(_dev(name="Generic", name_by_user="Guest Access Point")))
        self.assertFalse(is_access_point_device(_dev(name="Mesh Node", name_by_user="Kitchen Satellite")))


class _FakeDeviceRegistry:
    def __init__(self, devices=None):
        self._by_id = {dev.id: dev for dev in (devices or [])}

    def async_get(self, device_id):
        return self._by_id.get(device_id)


class TestRecheckStoredApNodes(unittest.TestCase):
    def test_speaker_ap_node_demoted_and_edges_remapped(self):
        old_id = "device:ap:AABBCCDDEE01"
        new_id = "endpoint:AA:BB:CC:DD:EE:01"
        ap_id = "device:ap:AABBCCDDEE02"
        merged_nodes = {
            old_id: {
                "kind": "device",
                "attrs": {
                    "name": "Voice Satellite 2",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "device_id": "speaker_dev",
                    "is_ap": True,
                    "state": "up",
                },
            },
            ap_id: {
                "kind": "device",
                "attrs": {
                    "name": "Office Access Point",
                    "mac": "AA:BB:CC:DD:EE:02",
                    "device_id": "ap_dev",
                    "is_ap": True,
                },
            },
        }
        edges = [
            {"kind": "fdb", "src": old_id, "dst": "device:Core Switch", "attrs": {"bridge_port": "1"}},
            {"kind": "lldp", "src": "device:Core Switch", "dst": old_id, "attrs": {}},
        ]
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="speaker_dev", model="Satellite1", manufacturer="FutureProofHomes", name="Voice Satellite 2", name_by_user=None),
            SimpleNamespace(id="ap_dev", model="fwap-F", manufacturer="Vendor", name="Office Access Point", name_by_user=None),
        ])

        edges = recheck_stored_ap_nodes(merged_nodes, edges, dev_reg)

        self.assertNotIn(old_id, merged_nodes)
        self.assertIn(new_id, merged_nodes)
        demoted = merged_nodes[new_id]
        self.assertEqual(demoted["kind"], "endpoint")
        self.assertNotIn("is_ap", demoted["attrs"])
        self.assertEqual(edges[0]["src"], new_id)
        self.assertEqual(edges[1]["dst"], new_id)
        self.assertIn(ap_id, merged_nodes)
        self.assertTrue(merged_nodes[ap_id]["attrs"]["is_ap"])

    def test_ap_node_whose_device_passes_is_kept(self):
        ap_id = "device:ap:AABBCCDDEE02"
        merged_nodes = {
            ap_id: {
                "kind": "device",
                "attrs": {
                    "name": "Office Access Point",
                    "mac": "AA:BB:CC:DD:EE:02",
                    "device_id": "ap_dev",
                    "is_ap": True,
                },
            }
        }
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="ap_dev", model="fwap-F", manufacturer="Vendor", name="Office Access Point", name_by_user=None),
        ])

        edges = recheck_stored_ap_nodes(merged_nodes, [], dev_reg)

        self.assertEqual(edges, [])
        self.assertIn(ap_id, merged_nodes)
        self.assertEqual(merged_nodes[ap_id]["kind"], "device")
        self.assertTrue(merged_nodes[ap_id]["attrs"]["is_ap"])

    def test_ap_node_without_device_id_or_missing_device_is_kept(self):
        no_dev_id = "device:ap:AABBCCDDEEFF"
        missing_dev_id = "device:ap:112233445566"
        merged_nodes = {
            no_dev_id: {
                "kind": "device",
                "attrs": {"name": "Quiet AP", "mac": "AA:BB:CC:DD:EE:FF", "is_ap": True},
            },
            missing_dev_id: {
                "kind": "device",
                "attrs": {"name": "Offline AP", "mac": "11:22:33:44:55:66", "device_id": "gone", "is_ap": True},
            },
        }
        dev_reg = _FakeDeviceRegistry([])

        recheck_stored_ap_nodes(merged_nodes, [], dev_reg)

        self.assertIn(no_dev_id, merged_nodes)
        self.assertTrue(merged_nodes[no_dev_id]["attrs"]["is_ap"])
        self.assertIn(missing_dev_id, merged_nodes)
        self.assertTrue(merged_nodes[missing_dev_id]["attrs"]["is_ap"])

    def test_gateway_and_snmp_switch_nodes_never_demoted(self):
        gw_id = "device:Gateway"
        sw_id = "device:Core Switch"
        merged_nodes = {
            gw_id: {
                "kind": "device",
                "attrs": {
                    "name": "Router",
                    "mac": "AA:00:00:00:00:01",
                    "device_id": "gw_dev",
                    "is_gateway": True,
                    "is_ap": True,
                },
            },
            sw_id: {
                "kind": "device",
                "attrs": {
                    "name": "Core Switch",
                    "mac": "AA:00:00:00:00:02",
                    "device_id": "sw_dev",
                    "integration": "snmp_switch_manager",
                    "is_ap": True,
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="gw_dev", model="RouterModel", manufacturer="Vendor", name="Router", name_by_user=None),
            SimpleNamespace(id="sw_dev", model="Managed Switch", manufacturer="Vendor", name="Core Switch", name_by_user=None),
        ])

        recheck_stored_ap_nodes(merged_nodes, [], dev_reg)

        self.assertIn(gw_id, merged_nodes)
        self.assertEqual(merged_nodes[gw_id]["kind"], "device")
        self.assertTrue(merged_nodes[gw_id]["attrs"]["is_ap"])
        self.assertIn(sw_id, merged_nodes)
        self.assertEqual(merged_nodes[sw_id]["kind"], "device")
        self.assertTrue(merged_nodes[sw_id]["attrs"]["is_ap"])

    def test_ap_name_node_kept_and_mac_from_id_demoted(self):
        named_ap_id = "device:ap:AA1122334455"
        speaker_no_mac_attr = "device:ap:AABBCCDDEE03"
        merged_nodes = {
            named_ap_id: {
                "kind": "device",
                "attrs": {"name": "AP-Hallway", "mac": "AA:11:22:33:44:55", "device_id": "plain_dev", "is_ap": True},
            },
            speaker_no_mac_attr: {
                "kind": "device",
                "attrs": {"name": "Voice Satellite 1", "device_id": "speaker_dev", "is_ap": True},
            },
        }
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="plain_dev", model="Custom", manufacturer="Vendor", name="Hallway", name_by_user=None),
            SimpleNamespace(id="speaker_dev", model="Satellite1", manufacturer="FutureProofHomes", name="Voice Satellite 1", name_by_user=None),
        ])

        recheck_stored_ap_nodes(merged_nodes, [], dev_reg)

        self.assertIn(named_ap_id, merged_nodes)
        self.assertTrue(merged_nodes[named_ap_id]["attrs"]["is_ap"])
        self.assertNotIn(speaker_no_mac_attr, merged_nodes)
        self.assertIn("endpoint:AA:BB:CC:DD:EE:03", merged_nodes)
        self.assertEqual(merged_nodes["endpoint:AA:BB:CC:DD:EE:03"]["attrs"]["mac"], "AA:BB:CC:DD:EE:03")

    def test_demotion_merges_into_existing_endpoint_node(self):
        old_id = "device:ap:AABBCCDDEE04"
        existing_id = "endpoint:AA:BB:CC:DD:EE:04"
        merged_nodes = {
            old_id: {
                "kind": "device",
                "attrs": {
                    "name": "Voice Satellite 3",
                    "mac": "AA:BB:CC:DD:EE:04",
                    "device_id": "speaker_dev",
                    "ip": "192.0.2.50",
                    "is_ap": True,
                    "state": "up",
                },
            },
            existing_id: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Voice Satellite 3",
                    "mac": "AA:BB:CC:DD:EE:04",
                    "state": "down",
                },
            },
        }
        edges = [{"kind": "fdb", "src": old_id, "dst": "device:Switch", "attrs": {}}]
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="speaker_dev", model="Satellite1", manufacturer="FutureProofHomes", name="Voice Satellite 3", name_by_user=None),
        ])

        edges = recheck_stored_ap_nodes(merged_nodes, edges, dev_reg)

        self.assertNotIn(old_id, merged_nodes)
        self.assertIn(existing_id, merged_nodes)
        self.assertEqual(merged_nodes[existing_id]["attrs"]["ip"], "192.0.2.50")
        self.assertEqual(merged_nodes[existing_id]["attrs"]["state"], "up")
        self.assertEqual(edges[0]["src"], existing_id)

    def test_fresh_ap_node_kept_by_id_or_mac_even_with_non_ap_device(self):
        by_id_nid = "device:LLDP-AP-1"
        by_mac_nid = "device:ap:AABBCCDDEE05"
        merged_nodes = {
            by_id_nid: {
                "kind": "device",
                "attrs": {
                    "name": "LLDP-AP-1",
                    "mac": "AA:BB:CC:DD:EE:10",
                    "device_id": "plain_dev_1",
                    "is_ap": True,
                },
            },
            by_mac_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Ceiling Unit",
                    "mac": "aa:bb:cc:dd:ee:05",
                    "device_id": "plain_dev_2",
                    "is_ap": True,
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="plain_dev_1", model="GenericBox", manufacturer="Vendor", name="Unit 1", name_by_user=None),
            SimpleNamespace(id="plain_dev_2", model="GenericBox", manufacturer="Vendor", name="Unit 2", name_by_user=None),
        ])
        fresh_ap_keys = {by_id_nid, "AA:BB:CC:DD:EE:05"}

        edges = recheck_stored_ap_nodes(merged_nodes, [], dev_reg, fresh_ap_keys)

        self.assertEqual(edges, [])
        self.assertIn(by_id_nid, merged_nodes)
        self.assertEqual(merged_nodes[by_id_nid]["kind"], "device")
        self.assertTrue(merged_nodes[by_id_nid]["attrs"]["is_ap"])
        self.assertIn(by_mac_nid, merged_nodes)
        self.assertEqual(merged_nodes[by_mac_nid]["kind"], "device")
        self.assertTrue(merged_nodes[by_mac_nid]["attrs"]["is_ap"])

    def test_remap_drops_exact_duplicate_edge_and_preserves_unrelated_edges(self):
        old_id = "device:ap:AABBCCDDEE06"
        new_id = "endpoint:AA:BB:CC:DD:EE:06"
        merged_nodes = {
            old_id: {
                "kind": "device",
                "attrs": {
                    "name": "Voice Satellite 4",
                    "mac": "AA:BB:CC:DD:EE:06",
                    "device_id": "speaker_dev",
                    "is_ap": True,
                },
            },
            new_id: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Voice Satellite 4",
                    "mac": "AA:BB:CC:DD:EE:06",
                },
            },
        }
        existing_edge = {"kind": "fdb", "src": new_id, "dst": "device:AP-1", "attrs": {"type": "wifi"}}
        remapped_dup_edge = {"kind": "fdb", "src": old_id, "dst": "device:AP-1", "attrs": {"type": "wifi", "extra": "dup"}}
        different_type_edge = {"kind": "fdb", "src": old_id, "dst": "device:AP-1", "attrs": {"type": "ethernet"}}
        unrelated_a = {"kind": "fdb", "src": "endpoint:11:22:33:44:55:66", "dst": "device:Switch", "attrs": {"type": "ethernet"}}
        unrelated_b = {"kind": "lldp", "src": "endpoint:11:22:33:44:55:66", "dst": "device:Switch", "attrs": {"type": "ethernet"}}
        edges = [existing_edge, unrelated_a, remapped_dup_edge, different_type_edge, unrelated_b]
        dev_reg = _FakeDeviceRegistry([
            SimpleNamespace(id="speaker_dev", model="Satellite1", manufacturer="FutureProofHomes", name="Voice Satellite 4", name_by_user=None),
        ])

        result = recheck_stored_ap_nodes(merged_nodes, edges, dev_reg)

        self.assertEqual(
            result,
            [
                existing_edge,
                unrelated_a,
                {"kind": "fdb", "src": new_id, "dst": "device:AP-1", "attrs": {"type": "ethernet"}},
                unrelated_b,
            ],
        )


if __name__ == "__main__":
    unittest.main()
