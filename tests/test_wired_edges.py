import asyncio
import os
import sys
import types
import unittest
from types import MappingProxyType
from unittest.mock import AsyncMock, MagicMock, patch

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
    def __init__(
        self,
        dev_id: str,
        name: str,
        connections: set | None = None,
        identifiers: set | None = None,
        config_entries: set | None = None,
        model: str | None = None,
        manufacturer: str | None = None,
        name_by_user: str | None = None,
    ):
        self.id = dev_id
        self.name = name
        self.name_by_user = name_by_user
        self.connections = connections or set()
        self.identifiers = identifiers or set()
        self.config_entries = config_entries or set()
        self.model = model
        self.manufacturer = manufacturer


class _FakeEntityEntry:
    def __init__(
        self,
        entity_id: str,
        device_id: str,
        platform: str = "other",
        unique_id: str | None = None,
    ):
        self.entity_id = entity_id
        self.device_id = device_id
        self.platform = platform
        self.unique_id = unique_id


class _FakeState:
    def __init__(
        self,
        entity_id: str,
        state: str,
        attributes: dict | MappingProxyType | None = None,
    ):
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes if attributes is not None else {}


class _FakeDeviceRegistry:
    def __init__(self, devices: list[_FakeDevice] | None = None):
        self.devices = list(devices or [])


class _FakeEntityRegistry:
    def __init__(self, entities: list[_FakeEntityEntry] | None = None):
        self.entities = list(entities or [])


class TestFindSwitchNode(unittest.TestCase):
    def test_matches_by_node_mac(self):
        merged_nodes = {
            "device:Switch-A": {
                "kind": "device",
                "attrs": {"name": "Switch-A", "mac": "02:00:00:00:00:10"},
            }
        }
        result = topology_mod.find_switch_node(
            merged_nodes, _FakeDeviceRegistry(), "02-00-00-00-00-10"
        )
        self.assertEqual(result, "device:Switch-A")

    def test_matches_by_registry_owner_and_sibling(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            "device:Switch-Owner": {
                "kind": "device",
                "attrs": {"name": "Switch-Owner", "mac": None, "device_id": "owner_dev"},
            },
            "device:Switch-Sibling": {
                "kind": "device",
                "attrs": {"name": "Switch-Sibling", "mac": None, "device_id": "sib_dev"},
            },
        }
        dev_reg_owner = _FakeDeviceRegistry([
            _FakeDevice("owner_dev", "Switch Owner", {(conn_mac, "02:00:00:00:00:20")}),
        ])
        self.assertEqual(
            topology_mod.find_switch_node(
                merged_nodes, dev_reg_owner, "02:00:00:00:00:20"
            ),
            "device:Switch-Owner",
        )

        dev_reg_sib = _FakeDeviceRegistry([
            _FakeDevice(
                "other_owner",
                "Switch Port Owner",
                {
                    (conn_mac, "02:00:00:00:00:21"),
                    ("mac", "02:00:00:00:00:22"),
                },
            ),
            _FakeDevice("sib_dev", "Switch Sibling", {(conn_mac, "02:00:00:00:00:22")}),
        ])
        self.assertEqual(
            topology_mod.find_switch_node(
                merged_nodes, dev_reg_sib, "02:00:00:00:00:21"
            ),
            "device:Switch-Sibling",
        )

    def test_name_fallback_when_no_mac_or_device_match(self):
        merged_nodes = {
            "device:edge.switch.one": {
                "kind": "device",
                "attrs": {
                    "name": "edge.switch.one",
                    "mac": None,
                    "device_id": "snmp_sw_dev",
                },
            }
        }
        result = topology_mod.find_switch_node(
            merged_nodes,
            _FakeDeviceRegistry(),
            "02:00:00:00:00:30",
            switch_name="Edge Switch One",
        )
        self.assertEqual(result, "device:edge.switch.one")

    def test_never_matches_endpoint_or_ap_node(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            "endpoint:02:00:00:00:00:40": {
                "kind": "endpoint",
                "attrs": {
                    "name": "Edge Switch",
                    "mac": "02:00:00:00:00:40",
                    "device_id": "owner_dev",
                },
            },
            "device:ap:020000000041": {
                "kind": "device",
                "attrs": {
                    "name": "Edge Switch",
                    "mac": "02:00:00:00:00:41",
                    "is_ap": True,
                    "device_id": "owner_dev",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("owner_dev", "Edge Switch", {(conn_mac, "02:00:00:00:00:40")}),
        ])
        self.assertIsNone(
            topology_mod.find_switch_node(
                merged_nodes,
                dev_reg,
                "02:00:00:00:00:40",
                switch_name="Edge Switch",
            )
        )
        self.assertIsNone(
            topology_mod.find_switch_node(
                merged_nodes,
                dev_reg,
                "02:00:00:00:00:41",
                switch_name="Edge Switch",
            )
        )

    def test_owner_beats_sibling_regardless_of_order_and_none_when_missing(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        merged_nodes = {
            "device:Sibling-First": {
                "kind": "device",
                "attrs": {"name": "Sibling-First", "mac": None, "device_id": "sib_dev"},
            },
            "device:Owner-Second": {
                "kind": "device",
                "attrs": {"name": "Owner-Second", "mac": None, "device_id": "owner_dev"},
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "owner_dev",
                "Owner",
                {(conn_mac, "02:00:00:00:00:50"), (conn_mac, "02:00:00:00:00:51")},
            ),
            _FakeDevice("sib_dev", "Sibling", {(conn_mac, "02:00:00:00:00:51")}),
        ])
        self.assertEqual(
            topology_mod.find_switch_node(merged_nodes, dev_reg, "02:00:00:00:00:50"),
            "device:Owner-Second",
        )
        self.assertIsNone(
            topology_mod.find_switch_node(
                merged_nodes, dev_reg, "02:00:00:00:00:99", switch_name="Unknown"
            )
        )


class TestWiredTrackerEdges(unittest.TestCase):
    def test_wired_host_uses_ifname_and_falls_back_to_str_port(self):
        switch_nid = "device:Switch-1"
        host_nid = "endpoint:02:00:00:00:01:01"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {"name": "Switch-1", "mac": "02:00:00:00:00:10"},
            },
            host_nid: {
                "kind": "endpoint",
                "attrs": {"name": "Wired-Host-1", "mac": "02:00:00:00:01:01", "state": "down"},
            },
        }
        states = [
            _FakeState(
                "device_tracker.wired_host_1",
                "home",
                MappingProxyType({
                    "is_wired": True,
                    "mac": "02:00:00:00:01:01",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 3,
                }),
            )
        ]
        switch_data = {
            "Switch-1": {
                "if_names": [("1.3.6.1.2.1.31.1.1.1.1.3", "Port-3")],
            }
        }
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes, [], states, _FakeDeviceRegistry(), switch_data=switch_data
        )
        self.assertEqual(
            edges,
            [
                {
                    "kind": "fdb",
                    "src": host_nid,
                    "dst": switch_nid,
                    "attrs": {
                        "bridge_port": "Port-3",
                        "port_name": "Port-3",
                        "via": "ha_tracker",
                    },
                }
            ],
        )
        self.assertEqual(merged_nodes[host_nid]["attrs"]["state"], "up")

        edges_no_sdata = topology_mod.apply_wired_tracker_edges(
            merged_nodes, [], states, _FakeDeviceRegistry(), switch_data=None
        )
        self.assertEqual(edges_no_sdata[0]["attrs"]["bridge_port"], "3")
        self.assertEqual(edges_no_sdata[0]["attrs"]["port_name"], "3")

    def test_skips_invalid_and_infra_trackers(self):
        switch_nid = "device:Switch-1"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {"name": "Switch-1", "mac": "02:00:00:00:00:10"},
            },
            "device:AP-1": {
                "kind": "device",
                "attrs": {"name": "AP-1", "mac": "02:00:00:00:00:20", "is_ap": True},
            },
        }
        states = [
            _FakeState(
                "device_tracker.away_host",
                "not_home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:10",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            ),
            _FakeState(
                "device_tracker.wifi_host",
                "home",
                {
                    "is_wired": False,
                    "mac": "02:00:00:00:01:11",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            ),
            _FakeState(
                "device_tracker.no_switch_mac",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:12",
                    "switch_port": 2,
                },
            ),
            _FakeState(
                "device_tracker.str_port",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:13",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": "2",
                },
            ),
            _FakeState(
                "device_tracker.bool_port",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:14",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": True,
                },
            ),
            _FakeState(
                "device_tracker.infra_ap",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:00:20",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            ),
            _FakeState(
                "device_tracker.known_infra",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:00:30",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            ),
        ]
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes,
            [],
            states,
            _FakeDeviceRegistry(),
            known_macs={"02:00:00:00:00:30"},
        )
        self.assertEqual(edges, [])
        self.assertEqual(set(merged_nodes.keys()), {switch_nid, "device:AP-1"})

    def test_precedence_live_snmp_wins_and_historical_replaced(self):
        switch_nid = "device:Switch-1"
        live_host = "endpoint:02:00:00:00:01:21"
        hist_host = "endpoint:02:00:00:00:01:22"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {"name": "Switch-1", "mac": "02:00:00:00:00:10"},
            },
            live_host: {
                "kind": "endpoint",
                "attrs": {"name": "Live-Host", "mac": "02:00:00:00:01:21"},
            },
            hist_host: {
                "kind": "endpoint",
                "attrs": {"name": "Hist-Host", "mac": "02:00:00:00:01:22"},
            },
        }
        initial_edges = [
            {
                "kind": "fdb",
                "src": live_host,
                "dst": "device:Switch-Other",
                "attrs": {"bridge_port": "5"},
            },
            {
                "kind": "fdb",
                "src": hist_host,
                "dst": "device:Switch-Old",
                "attrs": {"bridge_port": "9", "is_historical": True},
            },
        ]
        states = [
            _FakeState(
                "device_tracker.live_host",
                "up",
                {
                    "connection_type": "wired",
                    "mac": "02:00:00:00:01:21",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            ),
            _FakeState(
                "device_tracker.hist_host",
                "home",
                {
                    "network_type": "wired",
                    "mac": "02:00:00:00:01:22",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 4,
                },
            ),
        ]
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes, initial_edges, states, _FakeDeviceRegistry()
        )
        self.assertEqual(
            edges,
            [
                {
                    "kind": "fdb",
                    "src": live_host,
                    "dst": "device:Switch-Other",
                    "attrs": {"bridge_port": "5"},
                },
                {
                    "kind": "fdb",
                    "src": hist_host,
                    "dst": switch_nid,
                    "attrs": {
                        "bridge_port": "4",
                        "port_name": "4",
                        "via": "ha_tracker",
                    },
                },
            ],
        )

    def test_unknown_host_mac_creates_endpoint_node_with_host_name(self):
        switch_nid = "device:Switch-1"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {"name": "Switch-1", "mac": "02:00:00:00:00:10"},
            }
        }
        active_macs: set[str] = set()
        states = [
            _FakeState(
                "device_tracker.new_wired",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:30",
                    "host_name": "media-box",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_port": 2,
                },
            )
        ]
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes,
            [],
            states,
            _FakeDeviceRegistry(),
            active_macs=active_macs,
        )
        new_nid = "endpoint:02:00:00:00:01:30"
        self.assertIn(new_nid, merged_nodes)
        self.assertEqual(merged_nodes[new_nid]["kind"], "endpoint")
        self.assertEqual(merged_nodes[new_nid]["attrs"]["name"], "Media Box")
        self.assertEqual(merged_nodes[new_nid]["attrs"]["state"], "up")
        self.assertIn("020000000130", active_macs)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["src"], new_nid)
        self.assertEqual(edges[0]["dst"], switch_nid)

    def test_idempotent_across_two_passes_and_device_id_transition(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        switch_nid = "device:edge.switch.two"
        host_nid = "endpoint:02:00:00:00:01:40"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "edge.switch.two",
                    "mac": None,
                    "device_id": "snmp_sw_dev",
                },
            },
            host_nid: {
                "kind": "endpoint",
                "attrs": {"name": "Wired-Host", "mac": "02:00:00:00:01:40"},
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("snmp_sw_dev", "edge.switch.two"),
            _FakeDevice(
                "fw_sw_dev",
                "Switch Two",
                {(conn_mac, "02:00:00:00:00:44")},
            ),
        ])
        states = [
            _FakeState(
                "device_tracker.wired_host",
                "home",
                {
                    "is_wired": True,
                    "mac": "02:00:00:00:01:40",
                    "switch_mac": "02:00:00:00:00:44",
                    "switch_name": "Edge Switch Two",
                    "switch_port": 2,
                },
            )
        ]
        switch_data = {
            "edge.switch.two": {
                "if_names": [("1.3.6.1.2.1.31.1.1.1.1.2", "2")],
            }
        }

        # Pass 1 (Step 5.3): switch is tied to SNMP Switch Manager device (no MAC), matched by name
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes, [], states, dev_reg, switch_data=switch_data
        )
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["dst"], switch_nid)

        # Simulate Step 7.5 re-tying device_id to MAC-owning device and renaming node
        merged_nodes[switch_nid]["attrs"]["device_id"] = "fw_sw_dev"
        merged_nodes[switch_nid]["attrs"]["name"] = "Renamed Switch"

        # Pass 2 (post-7.5): matched by device_id MAC, single edge preserved
        edges = topology_mod.apply_wired_tracker_edges(
            merged_nodes, edges, states, dev_reg, switch_data=switch_data
        )
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["src"], host_nid)
        self.assertEqual(edges[0]["dst"], switch_nid)
        self.assertEqual(edges[0]["attrs"]["bridge_port"], "2")


class TestSwitchUpstreamEdges(unittest.TestCase):
    def test_adds_upstream_edge_when_no_lldp_parent(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        parent_nid = "device:Core-Router"
        switch_nid = "device:Switch-1"
        merged_nodes = {
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Core-Router",
                    "mac": "02:00:00:00:00:01",
                    "is_gateway": True,
                },
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                MappingProxyType({
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:01",
                    "upstream_port": "eth3",
                    "uplink_port": 1,
                }),
            )
        ]

        edges = topology_mod.apply_switch_upstream_edges(
            merged_nodes, [], states, dev_reg, ent_reg
        )
        self.assertEqual(
            edges,
            [
                {
                    "kind": "lldp",
                    "src": parent_nid,
                    "dst": switch_nid,
                    "attrs": {
                        "type": "ethernet",
                        "bridge_port": "eth3",
                        "port_name": "eth3",
                        "local_port": "1",
                        "via": "ha_switch_status",
                    },
                }
            ],
        )

    def test_existing_live_or_historical_lldp_parent_blocks_override(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        parent_nid = "device:Core-Router"
        switch_nid = "device:Switch-1"
        merged_nodes = {
            parent_nid: {
                "kind": "device",
                "attrs": {"name": "Core-Router", "mac": "02:00:00:00:00:01"},
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:01",
                    "upstream_port": "eth3",
                    "uplink_port": 1,
                },
            )
        ]

        live_lldp = [
            {
                "kind": "lldp",
                "src": "device:Agg-Switch",
                "dst": switch_nid,
                "attrs": {"bridge_port": "Port1"},
            }
        ]
        self.assertEqual(
            topology_mod.apply_switch_upstream_edges(
                merged_nodes, live_lldp, states, dev_reg, ent_reg
            ),
            live_lldp,
        )

        hist_lldp = [
            {
                "kind": "lldp",
                "src": "device:Agg-Switch",
                "dst": switch_nid,
                "attrs": {"bridge_port": "Port1", "is_historical": True},
            }
        ]
        self.assertEqual(
            topology_mod.apply_switch_upstream_edges(
                merged_nodes, hist_lldp, states, dev_reg, ent_reg
            ),
            hist_lldp,
        )

    def test_lldp_parent_drops_stale_live_via_edge(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        switch_nid = "device:Switch-1"
        merged_nodes = {
            "device:Core-Router": {
                "kind": "device",
                "attrs": {"name": "Core-Router", "mac": "02:00:00:00:00:01"},
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:01",
                    "upstream_port": "eth3",
                    "uplink_port": 1,
                },
            )
        ]
        live_lldp = {
            "kind": "lldp",
            "src": "device:Agg-Switch",
            "dst": switch_nid,
            "attrs": {"bridge_port": "Port1"},
        }
        stale_via = {
            "kind": "lldp",
            "src": "device:Old-Parent",
            "dst": switch_nid,
            "attrs": {
                "type": "ethernet",
                "bridge_port": "eth3",
                "port_name": "eth3",
                "via": "ha_switch_status",
            },
        }
        self.assertEqual(
            topology_mod.apply_switch_upstream_edges(
                merged_nodes, [live_lldp, stale_via], states, dev_reg, ent_reg
            ),
            [live_lldp],
        )

    def test_historical_lldp_parent_drops_stale_historical_via_edge(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        switch_nid = "device:Switch-1"
        merged_nodes = {
            "device:Core-Router": {
                "kind": "device",
                "attrs": {"name": "Core-Router", "mac": "02:00:00:00:00:01"},
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:01",
                    "upstream_port": "eth3",
                    "uplink_port": 1,
                },
            )
        ]
        hist_lldp = {
            "kind": "lldp",
            "src": "device:Agg-Switch",
            "dst": switch_nid,
            "attrs": {"bridge_port": "Port1", "is_historical": True},
        }
        stale_hist_via = {
            "kind": "lldp",
            "src": "device:Old-Parent",
            "dst": switch_nid,
            "attrs": {
                "type": "ethernet",
                "bridge_port": "eth3",
                "port_name": "eth3",
                "via": "ha_switch_status",
                "is_historical": True,
            },
        }
        self.assertEqual(
            topology_mod.apply_switch_upstream_edges(
                merged_nodes,
                [hist_lldp, stale_hist_via],
                states,
                dev_reg,
                ent_reg,
            ),
            [hist_lldp],
        )

    def test_no_resolvable_parent_keeps_historical_via_edge(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        switch_nid = "device:Switch-1"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "switch",
                    "upstream_mac": "02:00:00:00:00:99",
                    "upstream_port": "1",
                },
            )
        ]
        kept_hist_via = [
            {
                "kind": "lldp",
                "src": "device:Old-Parent",
                "dst": switch_nid,
                "attrs": {
                    "type": "ethernet",
                    "bridge_port": "eth1",
                    "port_name": "eth1",
                    "via": "ha_switch_status",
                    "is_historical": True,
                },
            }
        ]
        self.assertEqual(
            topology_mod.apply_switch_upstream_edges(
                merged_nodes, kept_hist_via, states, dev_reg, ent_reg
            ),
            kept_hist_via,
        )

    def test_replaces_earlier_via_edge_and_resolves_parent_via_sibling(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        parent_nid = "device:Core-Router"
        switch_nid = "device:Switch-1"
        merged_nodes = {
            parent_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Core-Router",
                    "mac": None,
                    "is_gateway": True,
                    "device_id": "upnp_gw_dev",
                },
            },
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
            _FakeDevice(
                "fw_gw_dev",
                "Router Ports",
                {
                    (conn_mac, "02:00:00:00:00:01"),
                    (conn_mac, "02:00:00:00:00:02"),
                },
            ),
            _FakeDevice(
                "upnp_gw_dev",
                "Router UPnP",
                {(conn_mac, "02:00:00:00:00:01")},
            ),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:02",
                    "upstream_port": "",
                },
            )
        ]
        earlier_edges = [
            {
                "kind": "lldp",
                "src": "device:Old-Parent",
                "dst": switch_nid,
                "attrs": {
                    "type": "ethernet",
                    "bridge_port": "eth1",
                    "port_name": "eth1",
                    "via": "ha_switch_status",
                },
            }
        ]
        edges = topology_mod.apply_switch_upstream_edges(
            merged_nodes, earlier_edges, states, dev_reg, ent_reg
        )
        self.assertEqual(
            edges,
            [
                {
                    "kind": "lldp",
                    "src": parent_nid,
                    "dst": switch_nid,
                    "attrs": {
                        "type": "ethernet",
                        "bridge_port": "Uplink",
                        "port_name": "Uplink",
                        "via": "ha_switch_status",
                    },
                }
            ],
        )

    def test_upstream_mac_without_node_adds_no_edge(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        switch_nid = "device:Switch-1"
        merged_nodes = {
            switch_nid: {
                "kind": "device",
                "attrs": {
                    "name": "Switch-1",
                    "mac": "02:00:00:00:00:10",
                    "device_id": "sw_dev_1",
                },
            },
        }
        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("sw_dev_1", "Switch-1", {(conn_mac, "02:00:00:00:00:10")}),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.switch_1_status", "sw_dev_1"),
        ])
        states = [
            _FakeState(
                "binary_sensor.switch_1_status",
                "on",
                {
                    "upstream_type": "switch",
                    "upstream_mac": "02:00:00:00:00:99",
                    "upstream_port": "1",
                },
            )
        ]
        edges = topology_mod.apply_switch_upstream_edges(
            merged_nodes, [], states, dev_reg, ent_reg
        )
        self.assertEqual(edges, [])


class TestEndToEndPrune(unittest.TestCase):
    def test_wired_host_edge_survives_prune(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        oid_base_mac = topology_mod.OID_BASE_MAC
        oid_if_name = topology_mod.OID_IF_NAME
        oid_lldp_name = topology_mod.OID_LLDP_REM_SYS_NAME
        oid_lldp_chassis = topology_mod.OID_LLDP_REM_CHASSIS_ID
        oid_lldp_caps = topology_mod.OID_LLDP_REM_SYS_CAP_ENABLED
        oid_lldp_loc = topology_mod.OID_LLDP_LOC_PORT_ID
        oid_q_fdb = topology_mod.OID_Q_FDB_PORT
        oid_fdb = topology_mod.OID_FDB_PORT

        class FakeSnmpClient:
            def __init__(self, mode: str):
                self.host = None
                self.mode = mode

            async def _async_get_one(self, oid: str):
                if oid == oid_base_mac:
                    return (
                        "02:00:00:00:00:10"
                        if self.mode == "agg"
                        else "02:00:00:00:00:20"
                    )
                if oid == "1.3.6.1.2.1.1.1.0":
                    return "Managed Switch"
                return None

            async def _async_walk(self, oid: str):
                if self.mode == "agg":
                    if oid == oid_if_name:
                        return [(f"{oid_if_name}.1", "Port1")]
                    if oid == "1.3.6.1.2.1.17.1.4.1.2":
                        return [("1.3.6.1.2.1.17.1.4.1.2.1", "1")]
                    if oid == oid_lldp_name:
                        return [(f"{oid_lldp_name}.0.1.1", "Edge-Switch")]
                    if oid == oid_lldp_chassis:
                        return [(f"{oid_lldp_chassis}.0.1.1", "02:00:00:00:00:20")]
                    if oid == oid_lldp_caps:
                        return [(f"{oid_lldp_caps}.0.1.1", b"\x04")]
                    if oid == oid_lldp_loc:
                        return [(f"{oid_lldp_loc}.1", "Port1")]
                    if oid == oid_q_fdb:
                        # Host MAC 02:00:00:00:01:50 seen behind trunk Port1 (skipped by FDB trunk rule)
                        return [(f"{oid_q_fdb}.1.2.0.0.0.1.80", "1")]
                    if oid == oid_fdb:
                        return []
                    return []
                # Edge-Switch has ifName "2" for port 2, no FDB/LLDP
                if oid == oid_if_name:
                    return [(f"{oid_if_name}.2", "Port-2")]
                if oid == oid_fdb:
                    return []
                return []

        agg_entry = MagicMock()
        agg_entry.title = "Agg-Switch"
        agg_entry.data = {}
        agg_entry.runtime_data = MagicMock(client=FakeSnmpClient("agg"))

        edge_entry = MagicMock()
        edge_entry.title = "Edge-Switch"
        edge_entry.data = {}
        edge_entry.runtime_data = MagicMock(client=FakeSnmpClient("edge"))

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("agg_snmp_dev", "Agg-Switch"),
            _FakeDevice(
                "agg_fw_dev",
                "Agg Switch Local",
                {(conn_mac, "02:00:00:00:00:10")},
            ),
            _FakeDevice("edge_snmp_dev", "Edge-Switch"),
            _FakeDevice(
                "edge_fw_dev",
                "Edge Switch Local",
                {(conn_mac, "02:00:00:00:00:20")},
            ),
            _FakeDevice(
                "gw_dev",
                "Core-Router",
                {(conn_mac, "02:00:00:00:00:01")},
            ),
        ])
        ent_reg = _FakeEntityRegistry([
            _FakeEntityEntry("binary_sensor.agg_status", "agg_fw_dev"),
        ])

        states = [
            _FakeState(
                "device_tracker.wired_host",
                "home",
                MappingProxyType({
                    "is_wired": True,
                    "mac": "02:00:00:00:01:50",
                    "host_name": "Wired-Host",
                    "switch_mac": "02:00:00:00:00:20",
                    "switch_name": "Edge-Switch",
                    "switch_port": 2,
                }),
            ),
            _FakeState(
                "binary_sensor.agg_status",
                "on",
                MappingProxyType({
                    "upstream_type": "box",
                    "upstream_mac": "02:00:00:00:00:01",
                    "upstream_port": "eth1",
                    "uplink_port": 1,
                }),
            ),
        ]

        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(
            side_effect=lambda fn, *args: fn(*args)
        )
        hass.config_entries.async_entries.return_value = [agg_entry, edge_entry]
        hass.config_entries.async_get_entry.return_value = None
        hass.states.async_all.return_value = states
        hass.states.get = lambda eid: next((s for s in states if s.entity_id == eid), None)

        mock_store = MagicMock()
        mock_store.async_load = AsyncMock(
            return_value={
                "nodes": {
                    "device:Core-Router": {
                        "kind": "device",
                        "attrs": {
                            "name": "Core-Router",
                            "mac": "02:00:00:00:00:01",
                            "is_gateway": True,
                        },
                    },
                },
                "last_snapshot": {"graph": {"nodes": {}, "edges": []}},
            }
        )
        mock_store.async_save = AsyncMock()

        def _fake_correlate(_hass, mac, ip, name):
            if name == "Agg-Switch":
                return next(d for d in dev_reg.devices if d.id == "agg_fw_dev")
            if name == "Edge-Switch":
                return next(d for d in dev_reg.devices if d.id == "edge_fw_dev")
            return None

        with (
            patch.object(topology_mod, "Store", return_value=mock_store),
            patch.object(topology_mod.dr, "async_get", return_value=dev_reg),
            patch.object(topology_mod.er, "async_get", return_value=ent_reg),
            patch.object(
                topology_mod.er,
                "async_entries_for_device",
                side_effect=lambda reg, did, include_disabled_entities=False: [
                    e for e in reg.entities if e.device_id == did
                ],
            ),
            patch.object(topology_mod, "read_local_arp", return_value={}),
            patch.object(
                topology_mod,
                "find_correlated_device",
                side_effect=_fake_correlate,
            ),
        ):
            dev_reg.async_get = lambda did: next(
                (d for d in dev_reg.devices if d.id == did), None
            )
            ent_reg.async_get = lambda eid: next(
                (e for e in ent_reg.entities if e.entity_id == eid), None
            )
            engine = topology_mod.TopologyEngine(hass, entry_id=None)
            engine.async_sync_device_registry = MagicMock()
            snap = asyncio.run(engine.fetch_topology())

        edges = snap["graph"]["edges"]
        host_edges = [
            e for e in edges if e.get("src") == "endpoint:02:00:00:00:01:50"
        ]
        self.assertEqual(
            host_edges,
            [
                {
                    "kind": "fdb",
                    "src": "endpoint:02:00:00:00:01:50",
                    "dst": "device:Edge-Switch",
                    "attrs": {
                        "bridge_port": "Port-2",
                        "port_name": "Port-2",
                        "via": "ha_tracker",
                    },
                }
            ],
        )

        upstream_edges = [
            e
            for e in edges
            if (e.get("attrs") or {}).get("via") == "ha_switch_status"
        ]
        self.assertEqual(
            upstream_edges,
            [
                {
                    "kind": "lldp",
                    "src": "device:Core-Router",
                    "dst": "device:Agg-Switch",
                    "attrs": {
                        "type": "ethernet",
                        "bridge_port": "eth1",
                        "port_name": "eth1",
                        "local_port": "1",
                        "via": "ha_switch_status",
                    },
                }
            ],
        )

    def test_offline_tracker_edge_restored_despite_port_mismatch(self):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        oid_base_mac = topology_mod.OID_BASE_MAC
        oid_if_name = topology_mod.OID_IF_NAME

        class FakeSnmpClient:
            def __init__(self):
                self.host = None

            async def _async_get_one(self, oid: str):
                if oid == oid_base_mac:
                    return "02:00:00:00:00:10"
                if oid == "1.3.6.1.2.1.1.1.0":
                    return "Managed Switch"
                return None

            async def _async_walk(self, oid: str):
                if oid == oid_if_name:
                    return [(f"{oid_if_name}.2", "Port-2")]
                return []

        edge_entry = MagicMock()
        edge_entry.title = "Edge-Switch"
        edge_entry.data = {}
        edge_entry.runtime_data = MagicMock(client=FakeSnmpClient())

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice("edge_snmp_dev", "Edge-Switch"),
            _FakeDevice(
                "edge_fw_dev",
                "Edge Switch Local",
                {(conn_mac, "02:00:00:00:00:10")},
            ),
        ])
        ent_reg = _FakeEntityRegistry([])

        states = [
            _FakeState(
                "device_tracker.wired_host",
                "not_home",
                MappingProxyType({
                    "is_wired": True,
                    "mac": "02:00:00:00:01:60",
                    "host_name": "Wired-Host",
                    "switch_mac": "02:00:00:00:00:10",
                    "switch_name": "Edge-Switch",
                    "switch_port": 9,
                }),
            ),
        ]

        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(
            side_effect=lambda fn, *args: fn(*args)
        )
        hass.config_entries.async_entries.return_value = [edge_entry]
        hass.config_entries.async_get_entry.return_value = None
        hass.states.async_all.return_value = states
        hass.states.get = lambda eid: next((s for s in states if s.entity_id == eid), None)

        stored_tracker_edge = {
            "kind": "fdb",
            "src": "endpoint:02:00:00:00:01:60",
            "dst": "device:Edge-Switch",
            "attrs": {
                "bridge_port": "9",
                "port_name": "9",
                "via": "ha_tracker",
            },
        }
        stored_plain_edge = {
            "kind": "fdb",
            "src": "endpoint:02:00:00:00:01:61",
            "dst": "device:Edge-Switch",
            "attrs": {"bridge_port": "Bogus-Port"},
        }
        mock_store = MagicMock()
        mock_store.async_load = AsyncMock(
            return_value={
                "nodes": {
                    "endpoint:02:00:00:00:01:60": {
                        "kind": "endpoint",
                        "attrs": {
                            "name": "Wired-Host",
                            "mac": "02:00:00:00:01:60",
                        },
                    },
                    "endpoint:02:00:00:00:01:61": {
                        "kind": "endpoint",
                        "attrs": {
                            "name": "Other-Host",
                            "mac": "02:00:00:00:01:61",
                        },
                    },
                },
                "last_snapshot": {
                    "graph": {
                        "nodes": {},
                        "edges": [stored_tracker_edge, stored_plain_edge],
                    }
                },
            }
        )
        mock_store.async_save = AsyncMock()

        def _fake_correlate(_hass, mac, ip, name):
            if name == "Edge-Switch":
                return next(d for d in dev_reg.devices if d.id == "edge_fw_dev")
            return None

        with (
            patch.object(topology_mod, "Store", return_value=mock_store),
            patch.object(topology_mod.dr, "async_get", return_value=dev_reg),
            patch.object(topology_mod.er, "async_get", return_value=ent_reg),
            patch.object(
                topology_mod.er,
                "async_entries_for_device",
                side_effect=lambda reg, did, include_disabled_entities=False: [
                    e for e in reg.entities if e.device_id == did
                ],
            ),
            patch.object(topology_mod, "read_local_arp", return_value={}),
            patch.object(
                topology_mod,
                "find_correlated_device",
                side_effect=_fake_correlate,
            ),
        ):
            dev_reg.async_get = lambda did: next(
                (d for d in dev_reg.devices if d.id == did), None
            )
            ent_reg.async_get = lambda eid: next(
                (e for e in ent_reg.entities if e.entity_id == eid), None
            )
            engine = topology_mod.TopologyEngine(hass, entry_id=None)
            engine.async_sync_device_registry = MagicMock()
            snap = asyncio.run(engine.fetch_topology())

        edges = snap["graph"]["edges"]
        self.assertEqual(
            [e for e in edges if e.get("src") == "endpoint:02:00:00:00:01:60"],
            [
                {
                    "kind": "fdb",
                    "src": "endpoint:02:00:00:00:01:60",
                    "dst": "device:Edge-Switch",
                    "attrs": {
                        "bridge_port": "9",
                        "port_name": "9",
                        "via": "ha_tracker",
                        "is_historical": True,
                    },
                }
            ],
        )
        self.assertEqual(
            [e for e in edges if e.get("src") == "endpoint:02:00:00:00:01:61"],
            [],
        )


if __name__ == "__main__":
    unittest.main()
