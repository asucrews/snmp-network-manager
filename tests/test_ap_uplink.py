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
        switch_macs: dict[str, str] | None = None,
    ) -> list:
        hass = _FakeHass(states)
        with patch.object(
            topology_mod.er,
            "async_entries_for_device",
            side_effect=lambda reg, did: [e for e in reg.entities if e.device_id == did],
        ):
            return topology_mod.apply_ap_uplink_overrides(
                hass, merged_nodes, edges, dev_reg, ent_reg,
                switch_macs=switch_macs,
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


class TestSharedMacUplinkParentNode(unittest.TestCase):
    def test_node_mac_match_unchanged(self):
        ap_nid = "device:ap:020000000101"
        switch_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:01:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": "02:00:00:00:01:02",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry()

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02-00-00-00-01-02", ap_nid=ap_nid
        )
        self.assertEqual(result, switch_nid)

    def test_direct_owner_match_including_multiple_owners(self):
        ap_nid = "device:ap:020000000201"
        gw_nid = "device:Test-Gateway"
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:02:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Gateway",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "owner_with_node",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("owner_without_node", "Tracker Entry", {("mac", "02:00:00:00:02:99")}),
            _FakeDevice("owner_with_node", "Gateway Entry", {("mac", "02:00:00:00:02:99")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:02:99", ap_nid=ap_nid
        )
        self.assertEqual(result, gw_nid)

    def test_sibling_sharing_another_mac_matches_node_when_owner_has_none(self):
        ap_nid = "device:ap:020000000301"
        gw_nid = "device:Test-Router"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:03:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Router",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "sibling_upnp_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("ap_dev", "Test AP", {(conn_mac, "02:00:00:00:03:01")}),
            _FakeDevice(
                "owner_ports_dev",
                "Router Ports",
                {
                    (conn_mac, "02:00:00:00:03:10"),
                    (conn_mac, "02:00:00:00:03:11"),
                    ("mac", "02:00:00:00:03:12"),
                },
            ),
            _FakeDevice("sibling_upnp_dev", "Router UPnP", {(conn_mac, "02:00:00:00:03:10")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:03:12", ap_nid=ap_nid
        )
        self.assertEqual(result, gw_nid)

        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev")]
        )
        hass = _FakeHass({"sensor.test_ap_uplink_mac": "02:00:00:00:03:12"})
        with patch.object(
            topology_mod.er,
            "async_entries_for_device",
            side_effect=lambda reg, did: [e for e in reg.entities if e.device_id == did],
        ):
            edges = topology_mod.apply_ap_uplink_overrides(
                hass, merged_nodes, [], dev_reg, ent_reg
            )

        self.assertEqual(
            edges,
            [
                {
                    "kind": "lldp",
                    "src": gw_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
                }
            ],
        )

    def test_two_hops_away_returns_none(self):
        ap_nid = "device:ap:020000000401"
        far_nid = "device:Far-Switch"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:04:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            far_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Far Switch",
                    "mac": None,
                    "device_id": "hop2_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "owner_dev",
                "Owner",
                {(conn_mac, "02:00:00:00:04:10"), (conn_mac, "02:00:00:00:04:11")},
            ),
            _FakeDevice(
                "hop1_dev",
                "Hop 1",
                {(conn_mac, "02:00:00:00:04:11"), (conn_mac, "02:00:00:00:04:12")},
            ),
            _FakeDevice("hop2_dev", "Hop 2", {(conn_mac, "02:00:00:00:04:12")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:04:10", ap_nid=ap_nid
        )
        self.assertIsNone(result)

    def test_skips_ap_itself_and_endpoint_nodes(self):
        ap_nid = "device:ap:020000000501"
        endpoint_nid = "endpoint:02:00:00:00:05:02"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:05:01",
                    "is_ap": True,
                    "device_id": "owner_dev",
                },
            },
            endpoint_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test Endpoint",
                    "mac": "02:00:00:00:05:02",
                    "device_id": "sibling_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "owner_dev",
                "Owner AP",
                {(conn_mac, "02:00:00:00:05:10"), (conn_mac, "02:00:00:00:05:11")},
            ),
            _FakeDevice("sibling_dev", "Sibling Client", {(conn_mac, "02:00:00:00:05:11")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:05:10", ap_nid=ap_nid
        )
        self.assertIsNone(result)

    def test_direct_owner_beats_sibling_regardless_of_order(self):
        ap_nid = "device:ap:020000000601"
        sibling_nid = "device:Sibling-Gateway"
        owner_nid = "device:ap:020000000602"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:06:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            sibling_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Sibling Gateway",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "sibling_dev",
                },
            },
            owner_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Owner Mesh AP",
                    "mac": None,
                    "is_ap": True,
                    "device_id": "owner_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "owner_dev",
                "Owner Device",
                {(conn_mac, "02:00:00:00:06:10"), (conn_mac, "02:00:00:00:06:11")},
            ),
            _FakeDevice("sibling_dev", "Sibling Gateway", {(conn_mac, "02:00:00:00:06:11")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:06:10", ap_nid=ap_nid
        )
        self.assertEqual(result, owner_nid)

    def test_gateway_or_device_beats_is_ap_within_same_tier(self):
        ap_nid = "device:ap:020000000701"
        sibling_ap_nid = "device:ap:020000000702"
        sibling_gw_nid = "device:Sibling-Gateway"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Child AP",
                    "mac": "02:00:00:00:07:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            sibling_ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Other AP",
                    "mac": None,
                    "is_ap": True,
                    "device_id": "sibling_ap_dev",
                },
            },
            sibling_gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Gateway",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "sibling_gw_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "owner_dev",
                "Owner",
                {(conn_mac, "02:00:00:00:07:10"), (conn_mac, "02:00:00:00:07:11")},
            ),
            _FakeDevice("sibling_ap_dev", "Other AP", {(conn_mac, "02:00:00:00:07:11")}),
            _FakeDevice("sibling_gw_dev", "Gateway", {(conn_mac, "02:00:00:00:07:11")}),
        ])

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:07:10", ap_nid=ap_nid
        )
        self.assertEqual(result, sibling_gw_nid)

    def test_preserves_merged_nodes_order_on_tie_and_handles_empty_inputs(self):
        first_nid = "device:First-Switch"
        second_nid = "device:Second-Switch"
        merged_nodes = {
            first_nid: {
                "kind": "device",
                "attrs": {"name": "First Switch", "mac": None, "device_id": "sib_1"},
            },
            second_nid: {
                "kind": "device",
                "attrs": {"name": "Second Switch", "mac": None, "device_id": "sib_2"},
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("owner_dev", "Owner", {("mac", "02:00:00:00:08:10"), ("mac", "02:00:00:00:08:11")}),
            _FakeDevice("sib_1", "First Switch", {("mac", "02:00:00:00:08:11")}),
            _FakeDevice("sib_2", "Second Switch", {("mac", "02:00:00:00:08:11")}),
        ])

        self.assertEqual(
            topology_mod.find_uplink_parent_node(merged_nodes, dev_reg, "02:00:00:00:08:10"),
            first_nid,
        )
        self.assertEqual(
            topology_mod.get_uplink_candidate_device_ids(None, "02:00:00:00:08:10"),
            (set(), set()),
        )
        self.assertEqual(
            topology_mod.get_uplink_candidate_device_ids(dev_reg, ""),
            (set(), set()),
        )


class TestApUplinkSwitchMacs(unittest.TestCase):
    def _run_override(
        self,
        merged_nodes: dict,
        edges: list,
        dev_reg: _FakeDeviceRegistry,
        ent_reg: _FakeEntityRegistry,
        states: dict[str, str],
        switch_macs: dict[str, str] | None = None,
    ) -> list:
        hass = _FakeHass(states)
        with patch.object(
            topology_mod.er,
            "async_entries_for_device",
            side_effect=lambda reg, did: [e for e in reg.entities if e.device_id == did],
        ):
            return topology_mod.apply_ap_uplink_overrides(
                hass, merged_nodes, edges, dev_reg, ent_reg,
                switch_macs=switch_macs,
            )

    def test_switch_mac_hit_returns_switch_node(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        switch_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): switch_nid}

        result_edges = self._run_override(
            merged_nodes,
            [],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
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

    def test_node_mac_still_wins_over_switch_macs(self):
        ap_nid = "device:ap:020000000A01"
        switch_a_nid = "device:Switch-A"
        switch_b_nid = "device:Switch-B"
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            switch_a_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch A",
                    "mac": "02:00:00:00:0B:01",
                },
            },
            switch_b_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch B",
                    "mac": None,
                },
            },
        }
        dev_reg = _FakeDeviceRegistry()
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): switch_b_nid}

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:0B:01", ap_nid=ap_nid,
            switch_macs=switch_macs,
        )
        self.assertEqual(result, switch_a_nid)

    def test_switch_macs_pointing_at_ap_falls_through_to_registry(self):
        ap_nid = "device:ap:020000000A01"
        gw_nid = "device:Test-Gateway"
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
            gw_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Gateway",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "owner_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("owner_dev", "Gateway Entry", {(conn_mac, "02:00:00:00:0B:01")}),
        ])
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): ap_nid}

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:0B:01", ap_nid=ap_nid,
            switch_macs=switch_macs,
        )
        self.assertEqual(result, gw_nid)

    def test_switch_macs_pointing_at_unknown_node_returns_none(self):
        ap_nid = "device:ap:020000000A01"
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry()
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): "device:Ghost"}

        result = topology_mod.find_uplink_parent_node(
            merged_nodes, dev_reg, "02:00:00:00:0B:01", ap_nid=ap_nid,
            switch_macs=switch_macs,
        )
        self.assertIsNone(result)

    def test_override_with_switch_macs_replaces_historical_edge(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        old_parent_nid = "device:Old-Gateway"
        new_parent_nid = "device:New-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            old_parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Old Gateway",
                    "mac": None,
                    "is_gateway": True,
                },
            },
            new_parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "New Switch",
                    "mac": None,
                },
            },
        }
        historical_edge = {
            "kind": "lldp",
            "src": old_parent_nid,
            "dst": ap_nid,
            "attrs": {"type": "ethernet", "bridge_port": "Uplink", "is_historical": True},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): new_parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [historical_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
        )

        self.assertEqual(
            result_edges,
            [
                {
                    "kind": "lldp",
                    "src": new_parent_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Uplink"},
                }
            ],
        )

    def test_bridge_port_copied_from_live_fdb_edge(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        fdb_edge = {
            "kind": "fdb",
            "src": ap_nid,
            "dst": parent_nid,
            "attrs": {"bridge_port": "Slot0/2"},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [fdb_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
        )

        self.assertEqual(
            result_edges,
            [
                {
                    "kind": "lldp",
                    "src": parent_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Slot0/2"},
                }
            ],
        )

    def test_bridge_port_copied_from_ap_mac_endpoint_edge(self):
        ap_nid = "device:ap:020000000A01"
        ap_endpoint_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        fdb_edge = {
            "kind": "fdb",
            "src": ap_endpoint_nid,
            "dst": parent_nid,
            "attrs": {"bridge_port": "Slot0/2"},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [fdb_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
        )

        self.assertEqual(
            result_edges,
            [
                fdb_edge,
                {
                    "kind": "lldp",
                    "src": parent_nid,
                    "dst": ap_nid,
                    "attrs": {"type": "ethernet", "bridge_port": "Slot0/2"},
                },
            ],
        )

    def test_historical_fdb_edge_keeps_uplink_label(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        fdb_edge = {
            "kind": "fdb",
            "src": ap_nid,
            "dst": parent_nid,
            "attrs": {"bridge_port": "Slot0/2", "is_historical": True},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [fdb_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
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

    def test_port_survives_second_override_pass_without_fdb_edge(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        fdb_edge = {
            "kind": "fdb",
            "src": ap_nid,
            "dst": parent_nid,
            "attrs": {"bridge_port": "Slot0/2"},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        states = {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"}
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}
        expected_uplink = {
            "kind": "lldp",
            "src": parent_nid,
            "dst": ap_nid,
            "attrs": {"type": "ethernet", "bridge_port": "Slot0/2"},
        }

        # First pass (Step 5.5): live FDB edge supplies the real port.
        pass_1 = self._run_override(
            merged_nodes, [fdb_edge], dev_reg, ent_reg, states,
            switch_macs=switch_macs,
        )
        self.assertEqual(pass_1, [expected_uplink])

        # Second pass (post-7.5, FDB edge gone): the live lldp port is kept.
        pass_2 = self._run_override(
            merged_nodes, pass_1, dev_reg, ent_reg, states,
            switch_macs=switch_macs,
        )
        self.assertEqual(pass_2, [expected_uplink])

    def test_historical_lldp_port_is_not_reused(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        historical_edge = {
            "kind": "lldp",
            "src": parent_nid,
            "dst": ap_nid,
            "attrs": {"type": "ethernet", "bridge_port": "Slot0/2", "is_historical": True},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [historical_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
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

    def test_unknown_fdb_port_keeps_uplink_label(self):
        ap_nid = "endpoint:02:00:00:00:0A:01"
        parent_nid = "device:Test-Switch"
        merged_nodes = {
            ap_nid: {
                "kind": "endpoint",
                "attrs": {
                    "name": "Test AP",
                    "mac": "02:00:00:00:0A:01",
                    "is_ap": True,
                    "device_id": "ap_dev_1",
                },
            },
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Test Switch",
                    "mac": None,
                },
            },
        }
        fdb_edge = {
            "kind": "fdb",
            "src": ap_nid,
            "dst": parent_nid,
            "attrs": {"bridge_port": "Unknown"},
        }
        dev_reg = _FakeDeviceRegistry([_FakeDevice("ap_dev_1", "Test AP")])
        ent_reg = _FakeEntityRegistry(
            [_FakeEntityEntry("sensor.test_ap_uplink_mac", "ap_dev_1")]
        )
        switch_macs = {topology_mod.normalize_mac("02:00:00:00:0B:01"): parent_nid}

        result_edges = self._run_override(
            merged_nodes,
            [fdb_edge],
            dev_reg,
            ent_reg,
            {"sensor.test_ap_uplink_mac": "02:00:00:00:0B:01"},
            switch_macs=switch_macs,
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


if __name__ == "__main__":
    unittest.main()
