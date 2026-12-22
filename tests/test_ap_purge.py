import os
import sys
import types
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

purge_infrastructure_endpoints = None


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
    global purge_infrastructure_endpoints
    _ensure_ha_stubs()
    from custom_components.snmp_network_manager.topology import (
        purge_infrastructure_endpoints as _purge_fn,
    )

    purge_infrastructure_endpoints = _purge_fn


class TestApNodePurge(unittest.TestCase):
    def test_ap_endpoint_and_wifi_edges_survive_and_duplicate_purged(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        dup_nid = "endpoint:AA:BB:CC:DD:EE:01:dup"
        client_nid = "endpoint:11:22:33:44:55:66"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office Access Point",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                },
            },
            dup_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Unknown Host",
                    "mac": "aa:bb:cc:dd:ee:01",
                },
            },
            client_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Phone",
                    "mac": "11:22:33:44:55:66",
                },
            },
        }
        edges = [
            {
                "kind": "fdb",
                "src": client_nid,
                "dst": ap_nid,
                "attrs": {"type": "wifi"},
            },
            {
                "kind": "fdb",
                "src": dup_nid,
                "dst": "device:switch1",
                "attrs": {"type": "ethernet"},
            },
        ]

        result_edges = purge_infrastructure_endpoints(merged_nodes, edges)

        self.assertIn(ap_nid, merged_nodes)
        self.assertIn(client_nid, merged_nodes)
        self.assertNotIn(dup_nid, merged_nodes)
        self.assertEqual(len(result_edges), 1)
        self.assertEqual(result_edges[0]["dst"], ap_nid)
        self.assertEqual(result_edges[0]["attrs"]["type"], "wifi")

    def test_gateway_endpoint_survives_and_duplicate_purged(self):
        gw_nid = "endpoint:AA:BB:CC:DD:EE:02"
        dup_nid = "endpoint:AA:BB:CC:DD:EE:02:dup"
        merged_nodes = {
            gw_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Router",
                    "mac": "AA:BB:CC:DD:EE:02",
                    "is_gateway": True,
                },
            },
            dup_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Router Dup",
                    "mac": "aa-bb-cc-dd-ee-02",
                },
            },
        }
        edges = [
            {"kind": "lldp", "src": gw_nid, "dst": "device:switch1", "attrs": {}},
            {"kind": "fdb", "src": dup_nid, "dst": "device:switch1", "attrs": {}},
        ]

        result_edges = purge_infrastructure_endpoints(merged_nodes, edges)

        self.assertIn(gw_nid, merged_nodes)
        self.assertNotIn(dup_nid, merged_nodes)
        self.assertEqual(len(result_edges), 1)
        self.assertEqual(result_edges[0]["src"], gw_nid)

    def test_non_infra_names_kept(self):
        kept_names = [
            "SwitchBot Hub",
            "switchbot-hubminimatter-000001",
            "Apple TV",
            "APC UPS",
            "MyGatewayHost",
        ]
        merged_nodes = {}
        edges = []
        for idx, name in enumerate(kept_names):
            nid = f"endpoint:00:11:22:33:44:{idx:02X}"
            merged_nodes[nid] = {
                "kind": "endpoint",
                "attrs": {"name": name, "mac": f"00:11:22:33:44:{idx:02X}"},
            }
            edges.append({"kind": "fdb", "src": nid, "dst": "device:switch1", "attrs": {}})

        result_edges = purge_infrastructure_endpoints(merged_nodes, edges)

        for idx in range(len(kept_names)):
            self.assertIn(f"endpoint:00:11:22:33:44:{idx:02X}", merged_nodes)
        self.assertEqual(len(result_edges), len(kept_names))

    def test_infra_names_purged(self):
        purged_names = [
            "AP-Loft",
            "AP",
            "AP7",
            "ap_1",
            "switch-2",
            "Switch",
            "switch2",
            "Home Gateway",
            "Gateway",
        ]
        merged_nodes = {
            "endpoint:FF:FF:FF:FF:FF:01": {
                "kind": "endpoint",
                "attrs": {"name": "Living Room Sensor", "mac": "FF:FF:FF:FF:FF:01"},
            }
        }
        edges = [
            {
                "kind": "fdb",
                "src": "endpoint:FF:FF:FF:FF:FF:01",
                "dst": "device:switch1",
                "attrs": {},
            }
        ]
        for idx, name in enumerate(purged_names):
            nid = f"endpoint:00:AA:BB:CC:DD:{idx:02X}"
            merged_nodes[nid] = {
                "kind": "endpoint",
                "attrs": {"name": name, "mac": f"00:AA:BB:CC:DD:{idx:02X}"},
            }
            edges.append({"kind": "fdb", "src": nid, "dst": "device:switch1", "attrs": {}})

        result_edges = purge_infrastructure_endpoints(merged_nodes, edges)

        self.assertIn("endpoint:FF:FF:FF:FF:FF:01", merged_nodes)
        for idx in range(len(purged_names)):
            self.assertNotIn(f"endpoint:00:AA:BB:CC:DD:{idx:02X}", merged_nodes)
        self.assertEqual(len(result_edges), 1)
        self.assertEqual(result_edges[0]["src"], "endpoint:FF:FF:FF:FF:FF:01")

    def test_device_node_mac_purges_duplicate_endpoint_and_handles_edge_attrs(self):
        merged_nodes = {
            "device:switch1": {
                "kind": "device",
                "attrs": {"name": "Core Switch", "mac": "11:22:33:44:55:00"},
            },
            "endpoint:dup_sw": {
                "kind": "endpoint",
                "attrs": {"name": "Plain Host", "mac": "11-22-33-44-55-00"},
            },
            "endpoint:null_attrs": {
                "kind": "endpoint",
                "attrs": None,
            },
            "endpoint:int_name": {
                "kind": "endpoint",
                "attrs": {"name": 12345, "mac": "AA:11:22:33:44:55"},
            },
        }
        edges = [
            {"kind": "fdb", "src": "endpoint:dup_sw", "dst": "device:switch1", "attrs": {}},
            {"kind": "fdb", "src": "endpoint:int_name", "dst": "device:switch1", "attrs": {}},
        ]

        result_edges = purge_infrastructure_endpoints(merged_nodes, edges)

        self.assertIn("device:switch1", merged_nodes)
        self.assertNotIn("endpoint:dup_sw", merged_nodes)
        self.assertIn("endpoint:null_attrs", merged_nodes)
        self.assertIn("endpoint:int_name", merged_nodes)
        self.assertEqual(len(result_edges), 1)
        self.assertEqual(result_edges[0]["src"], "endpoint:int_name")


if __name__ == "__main__":
    unittest.main()
