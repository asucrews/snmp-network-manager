import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

topology_mod = None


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
    global topology_mod
    _ensure_ha_stubs()
    from custom_components.snmp_network_manager import topology as _topology_mod

    topology_mod = _topology_mod


class _FakeDevice:
    def __init__(self, dev_id: str, name: str, connections: set | None = None):
        self.id = dev_id
        self.name = name
        self.connections = connections or set()


class _FakeEntityEntry:
    def __init__(self, entity_id: str, device_id: str):
        self.entity_id = entity_id
        self.device_id = device_id


class _FakeState:
    def __init__(self, state: str):
        self.state = state


class _FakeDeviceRegistry:
    def __init__(self, devices: list[_FakeDevice] | None = None):
        self.devices = list(devices or [])


class _FakeEntityRegistry:
    def __init__(self, entities: list[_FakeEntityEntry] | None = None):
        self.entities = list(entities or [])


class _FakeHass:
    def __init__(self, states: dict[str, str] | None = None):
        self._states = {k: _FakeState(v) for k, v in (states or {}).items()}
        self.states = MagicMock()
        self.states.get = lambda eid: self._states.get(eid)


class TestApUplinkOverrides(unittest.TestCase):
    def _run_override(
        self,
        merged_nodes: dict,
        edges: list,
        dev_reg: _FakeDeviceRegistry,
        ent_reg: _FakeEntityRegistry,
        states: dict[str, str],
    ) -> list:
        hass = _FakeHass(states)
        with patch.object(
            topology_mod.er,
            "async_entries_for_device",
            side_effect=lambda reg, did: [e for e in reg.entities if e.device_id == did],
        ):
            return topology_mod.apply_ap_uplink_overrides(
                hass, merged_nodes, edges, dev_reg, ent_reg
            )

    def test_parent_found_by_node_mac_unchanged(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        switch_nid = "device:Switch-1"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Core Switch",
                    "mac": "11:22:33:44:55:66",
                },
            },
        }
        edges = [
            {"kind": "fdb", "src": ap_nid, "dst": "device:Other", "attrs": {}},
        ]
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Office AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            edges,
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "11:22:33:44:55:66"},
        )

        self.assertEqual(
            result_edges,
            [
                {
                    "kind": "lldp",
                    "src": switch_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
                }
            ],
        )

    def test_parent_found_via_device_registry_mac_when_node_mac_missing(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        gw_nid = "device:Gateway"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Gateway",
                    "mac": None,
                    "device_id": "gw_dev_1",
                },
            },
        }
        edges = []
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev_1", "Office AP", {(conn_mac, "aa:bb:cc:dd:ee:01")}),
            _FakeDevice("gw_dev_1", "Gateway", {(conn_mac, "66:77:88:99:aa:bb")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            edges,
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "66:77:88:99:aa:bb"},
        )

        self.assertEqual(
            result_edges,
            [
                {
                    "kind": "lldp",
                    "src": gw_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
                }
            ],
        )

    def test_registry_device_without_matching_node_adds_no_edge(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            "device:Unrelated": {
                "kind": "device",
                "attrs": {
                    "name": "Unrelated Switch",
                    "mac": None,
                    "device_id": "other_dev",
                },
            },
        }
        existing_edge = {"kind": "fdb", "src": ap_nid, "dst": "device:Unrelated", "attrs": {}}
        edges = [existing_edge]
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev_1", "Office AP", {(conn_mac, "aa:bb:cc:dd:ee:01")}),
            _FakeDevice("orphan_dev", "Orphan Router", {(conn_mac, "66:77:88:99:aa:bb")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            edges,
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "66:77:88:99:aa:bb"},
        )

        self.assertEqual(result_edges, [existing_edge])

    def test_uplink_mac_resolving_to_ap_own_device_adds_no_self_edge(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": None,
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
        }
        existing_edge = {"kind": "fdb", "src": ap_nid, "dst": "device:Switch-1", "attrs": {}}
        edges = [existing_edge]
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev_1", "Office AP", {(conn_mac, "aa:bb:cc:dd:ee:02")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            edges,
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "aa:bb:cc:dd:ee:02"},
        )

        self.assertEqual(result_edges, [existing_edge])

    def test_registry_fallback_skips_endpoint_nodes_sharing_device_id(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        client_nid = "endpoint:99:88:77:66:55:44"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            client_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Workstation",
                    "mac": "99:88:77:66:55:44",
                    "device_id": "gw_dev_1",
                },
            },
        }
        existing_edge = {"kind": "fdb", "src": ap_nid, "dst": "device:Switch-1", "attrs": {}}
        edges = [existing_edge]
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev_1", "Office AP", {(conn_mac, "aa:bb:cc:dd:ee:01")}),
            _FakeDevice("gw_dev_1", "Gateway", {(conn_mac, "66:77:88:99:aa:bb")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            edges,
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "66:77:88:99:aa:bb"},
        )

        self.assertEqual(result_edges, [existing_edge])

    def test_registry_fallback_skips_ap_own_node_and_picks_device_node(self):
        ap_nid = "endpoint:AA:BB:CC:DD:EE:01"
        parent_nid = "device:Parent-Switch"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Office AP",
                    "mac": None,
                    "is_ap": True,
                    "device_id": "shared_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Parent Switch",
                    "mac": None,
                    "device_id": "shared_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("shared_dev_1", "Parent Switch", {(conn_mac, "66:77:88:99:aa:bb")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "shared_dev_1")]
        )

        result_edges = self._run_override(
            merged_nodes,
            [],
            dev_reg,
            ent_reg,
            {"sensor.office_ap_uplink_mac": "66:77:88:99:aa:bb"},
        )

        self.assertEqual(
            result_edges,
            [
                {
                    "kind": "lldp",
                    "src": parent_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
                }
            ],
        )

    def test_second_pass_after_device_re_tie_and_idempotent(self):
        ap_nid = "device:ap:AABBCCDDEE01"
        gw_nid = "device:Gateway"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Office AP",
                    "mac": "AA:BB:CC:DD:EE:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Gateway",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "dev_x",
                },
            },
        }
        client_edge = {
            "kind": "fdb",
            "src": "endpoint:11:22:33:44:55:66",
            "dst": ap_nid,
            "attrs": {"type": "wifi"},
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev_1", "Office AP", {(conn_mac, "aa:bb:cc:dd:ee:01")}),
            _FakeDevice("dev_x", "Gateway"),
            _FakeDevice("dev_y", "Gateway", {(conn_mac, "66:77:88:99:aa:bb")}),
        ])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.office_ap_uplink_mac", "ap_dev_1")]
        )
        states = {"sensor.office_ap_uplink_mac": "66:77:88:99:aa:bb"}

        # First pass (Step 5.5): Gateway still tied to dev_x -> no uplink edge yet
        edges_pass_1 = self._run_override(
            merged_nodes, [client_edge], dev_reg, ent_reg, states
        )
        self.assertEqual(edges_pass_1, [client_edge])

        # Simulate Step 7.5 correlation re-tying Gateway to MAC-owning dev_y
        merged_nodes[gw_nid]["attrs"]["device_id"] = "dev_y"

        # Second pass (post-7.5): uplink edge is created
        edges_pass_2 = self._run_override(
            merged_nodes, edges_pass_1, dev_reg, ent_reg, states
        )
        expected_uplink = {
            "kind": "lldp",
            "src": gw_nid,
            "dst": ap_nid,
            "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
        }
        self.assertEqual(edges_pass_2, [client_edge, expected_uplink])

        # Third pass (already linked): idempotent, exactly one uplink edge
        edges_pass_3 = self._run_override(
            merged_nodes, edges_pass_2, dev_reg, ent_reg, states
        )
        self.assertEqual(edges_pass_3, [client_edge, expected_uplink])


if __name__ == "__main__":
    unittest.main()
