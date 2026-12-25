import asyncio
import collections
import copy
import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

media_converter = None
pkg = None
config_flow_mod = None


def _ensure_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    mock_vol = mock.MagicMock()
    mock_vol.Required = lambda x, **kwargs: x
    mock_vol.Optional = lambda x, **kwargs: x
    mock_vol.Any = lambda *x, **kwargs: mock.MagicMock()
    mock_vol.Coerce = lambda x: x
    sys.modules.setdefault("voluptuous", mock_vol)

    ha = types.ModuleType("homeassistant")
    ha_core = types.ModuleType("homeassistant.core")
    ha_core.HomeAssistant = mock.MagicMock
    ha_core.callback = lambda f: f

    ha_components = types.ModuleType("homeassistant.components")
    ha_components.__path__ = []
    ha_components_ws = types.ModuleType("homeassistant.components.websocket_api")
    ha_components_ws.websocket_command = lambda schema: lambda f: f
    ha_components_ws.require_admin = lambda f: f
    ha_components_ws.async_response = lambda f: f
    ha_components_ws.ActiveConnection = mock.MagicMock
    ha_components.websocket_api = ha_components_ws

    ha_components_http = types.ModuleType("homeassistant.components.http")
    ha_components_http.StaticPathConfig = mock.MagicMock
    ha_components.http = ha_components_http

    ha_components_dt = types.ModuleType("homeassistant.components.device_tracker")
    ha_components_dt.SourceType = mock.MagicMock()
    ha_components_dt.TrackerEntity = object
    ha_components_dt.ScannerEntity = object

    ha_config_entries = types.ModuleType("homeassistant.config_entries")
    ha_config_entries.ConfigEntry = mock.MagicMock

    mock_cv = mock.MagicMock()
    mock_cv.config_entry_only_config_schema = lambda domain: mock.MagicMock()

    ha_helpers = types.ModuleType("homeassistant.helpers")
    ha_helpers.__path__ = []
    ha_helpers.device_registry = mock.MagicMock()
    ha_helpers.entity_registry = mock.MagicMock()
    ha_helpers.storage = mock.MagicMock()
    ha_helpers.config_validation = mock_cv

    ha_helpers_dr = types.ModuleType("homeassistant.helpers.device_registry")
    ha_helpers_er = types.ModuleType("homeassistant.helpers.entity_registry")
    ha_helpers_storage = types.ModuleType("homeassistant.helpers.storage")
    ha_helpers_storage.Store = mock.MagicMock
    ha_helpers_cv = mock_cv
    ha_helpers_dispatcher = types.ModuleType("homeassistant.helpers.dispatcher")
    ha_helpers_dispatcher.async_dispatcher_connect = mock.MagicMock()
    ha_helpers_ep = types.ModuleType("homeassistant.helpers.entity_platform")
    ha_helpers_ep.AddEntitiesCallback = mock.MagicMock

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
    global media_converter, pkg, config_flow_mod
    _ensure_ha_stubs()
    ha_config_entries = sys.modules["homeassistant.config_entries"]
    if getattr(ha_config_entries, "ConfigFlow", None) is None:
        class _StubConfigFlow:
            def __init_subclass__(cls, **kwargs):
                super().__init_subclass__()

        class _StubOptionsFlow:
            def async_show_form(self, **kwargs):
                return ("form", kwargs)

            def async_create_entry(self, **kwargs):
                return ("entry", kwargs)

        ha_config_entries.ConfigFlow = _StubConfigFlow
        ha_config_entries.OptionsFlow = _StubOptionsFlow
    from custom_components.snmp_network_manager import (
        media_converter as _media_converter,
    )

    media_converter = _media_converter
    frontend_key = "custom_components.snmp_network_manager.frontend"
    if frontend_key not in sys.modules:
        frontend_stub = types.ModuleType(frontend_key)
        frontend_stub.async_register_frontend = mock.MagicMock()
        sys.modules[frontend_key] = frontend_stub
    import custom_components.snmp_network_manager as _pkg
    from custom_components.snmp_network_manager import config_flow as _cf

    pkg = _pkg
    config_flow_mod = _cf


A0_MAC = "02:00:00:00:00:A0"
F1_MAC = "02:00:00:00:00:B1"
F2_MAC = "02:00:00:00:00:C2"
A0N = "0200000000A0"
F1N = "0200000000B1"
F2N = "0200000000C2"
A0_ID = "endpoint:02:00:00:00:00:A0"
F1_ID = "endpoint:02:00:00:00:00:B1"
F2_ID = "endpoint:02:00:00:00:00:C2"
SW_A = "device:switch_a"
SW_B = "device:switch_b"
SW_C = "device:switch_c"
AP_B = "device:ap_b"
CLIENT_B = "endpoint:02:00:00:00:00:D4"
CLIENT_C = "endpoint:02:00:00:00:00:E5"
WIFI_B = "endpoint:02:00:00:00:00:F6"


def make_status(readable=True, link=True, peer_rates=None):
    rates = dict(peer_rates or {})
    return {
        "readable": readable,
        "link": link,
        "peers": set(rates),
        "peer_rates": rates,
    }


HEALTHY_A0 = make_status(True, True, {"0000B1": 3526, "0000C2": 3482})
HEALTHY_F1 = make_status(True, True, {"0000A0": 3526})
HEALTHY_F2 = make_status(True, True, {"0000A0": 3482})
DARK = make_status(False, False, {})


def make_fixture(
    live_b=True,
    live_c=True,
    a0_status=None,
    f1_status=None,
    f2_status=None,
    lldp_ok=(SW_A,),
    absent_b=None,
    absent_c=None,
    a0_area="area_a",
    f1_area="area_b",
    f2_area="area_c",
    seen_on_speed=2500,
    switch_b_state="up",
    switch_c_state="up",
    extra_converters=None,
):
    nodes = {
        A0_ID: {
            "kind": "endpoint",
            "attrs": {
                "mac": A0_MAC,
                "name": "Near Adapter",
                "state": "up",
                "converter_seen_on": [[SW_A, "Port1", seen_on_speed]],
            },
        },
        F1_ID: {
            "kind": "endpoint",
            "attrs": {
                "mac": F1_MAC,
                "name": "Far One Adapter",
                "state": "up",
                "converter_seen_on": [[SW_A, "Port1", seen_on_speed]],
            },
        },
        F2_ID: {
            "kind": "endpoint",
            "attrs": {
                "mac": F2_MAC,
                "name": "Far Two Adapter",
                "state": "up",
                "converter_seen_on": [[SW_A, "Port1", seen_on_speed]],
            },
        },
        SW_A: {"kind": "device", "attrs": {"name": "switch_a", "state": "up"}},
        SW_B: {
            "kind": "device",
            "attrs": {"name": "switch_b", "state": switch_b_state},
        },
        SW_C: {
            "kind": "device",
            "attrs": {"name": "switch_c", "state": switch_c_state},
        },
        AP_B: {"kind": "device", "attrs": {"name": "ap_b", "state": "up"}},
        CLIENT_B: {
            "kind": "endpoint",
            "attrs": {"mac": "02:00:00:00:00:D4", "name": "wired-b", "state": "up"},
        },
        CLIENT_C: {
            "kind": "endpoint",
            "attrs": {"mac": "02:00:00:00:00:E5", "name": "wired-c", "state": "up"},
        },
        WIFI_B: {
            "kind": "endpoint",
            "attrs": {"mac": "02:00:00:00:00:F6", "name": "wifi-b", "state": "up"},
        },
    }
    edges = [
        {
            "kind": "lldp",
            "src": SW_A,
            "dst": SW_B,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        },
        {
            "kind": "lldp",
            "src": SW_A,
            "dst": SW_C,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        },
        {
            "kind": "fdb",
            "src": CLIENT_B,
            "dst": SW_B,
            "attrs": {"bridge_port": "Port2", "port_name": "Port2"},
        },
        {
            "kind": "fdb",
            "src": CLIENT_C,
            "dst": SW_C,
            "attrs": {"bridge_port": "Port2", "port_name": "Port2"},
        },
        {
            "kind": "lldp",
            "src": SW_B,
            "dst": AP_B,
            "attrs": {"bridge_port": "Port5", "port_name": "Port5"},
        },
        {
            "kind": "fdb",
            "src": WIFI_B,
            "dst": AP_B,
            "attrs": {"type": "wifi"},
        },
    ]
    if not live_b:
        edges[0] = {
            **edges[0],
            "attrs": {**edges[0]["attrs"], "is_historical": True},
        }
    if not live_c:
        edges[1] = {
            **edges[1],
            "attrs": {**edges[1]["attrs"], "is_historical": True},
        }
    converters = {
        A0N: {
            "device_id": "dev_a0",
            "area_id": a0_area,
            "domain": "gocoax",
            "status": copy.deepcopy(a0_status if a0_status is not None else HEALTHY_A0),
        },
        F1N: {
            "device_id": "dev_f1",
            "area_id": f1_area,
            "domain": "gocoax",
            "status": copy.deepcopy(f1_status if f1_status is not None else HEALTHY_F1),
        },
        F2N: {
            "device_id": "dev_f2",
            "area_id": f2_area,
            "domain": "gocoax",
            "status": copy.deepcopy(f2_status if f2_status is not None else HEALTHY_F2),
        },
    }
    if extra_converters:
        converters.update(copy.deepcopy(extra_converters))
    # Gone means missing from two successful walks in a row: a historical
    # edge from the store plus a count of 2. A historical edge with count
    # 0 is present (one empty walk never takes a room offline).
    if absent_b is None:
        absent_b = 0 if live_b else 2
    if absent_c is None:
        absent_c = 0 if live_c else 2
    snapshot = {
        "graph": {"nodes": nodes, "edges": edges},
        "lldp_ok": list(lldp_ok),
        "lldp_absent": [
            [SW_A, "Port1", SW_B, absent_b],
            [SW_A, "Port1", SW_C, absent_c],
        ],
    }
    inputs = {
        "converters": converters,
        "switch_areas": {
            SW_A: {"area_a"},
            SW_B: {"area_b"},
            SW_C: {"area_c"},
        },
    }
    return snapshot, inputs


def edge_key(edge):
    return (
        edge.get("kind"),
        edge.get("src"),
        edge.get("dst"),
        tuple(sorted((edge.get("attrs", {}) or {}).items())),
    )


def edge_keys(edges):
    return sorted(edge_key(e) for e in edges)


class _FakeState:
    def __init__(self, entity_id, state):
        self.entity_id = entity_id
        self.state = state


class _FakeEntry:
    def __init__(
        self, entity_id, device_id, platform, unique_id, disabled_by=None
    ):
        self.entity_id = entity_id
        self.device_id = device_id
        self.platform = platform
        self.unique_id = unique_id
        self.disabled_by = disabled_by


class _FakeDevice:
    def __init__(self, dev_id, name, connections=None, identifiers=None, area_id=None):
        self.id = dev_id
        self.name = name
        self.connections = connections or set()
        self.identifiers = identifiers or set()
        self.area_id = area_id


class TestMapping(unittest.TestCase):
    def test_u1_shape_draws_path_with_p6_edges(self):
        snapshot, inputs = make_fixture()
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            edge_keys(out["graph"]["edges"]),
            edge_keys([
                {
                    "kind": "fdb",
                    "src": A0_ID,
                    "dst": SW_A,
                    "attrs": {
                        "bridge_port": "Port1",
                        "port_name": "Port1",
                        "speed": 2500,
                        "via": "media_converter",
                    },
                },
                {
                    "kind": "fdb",
                    "src": F1_ID,
                    "dst": A0_ID,
                    "attrs": {
                        "bridge_port": "Coax",
                        "link": "coax",
                        "via": "media_converter",
                        "phy_rate": 3526,
                    },
                },
                {
                    "kind": "fdb",
                    "src": F2_ID,
                    "dst": A0_ID,
                    "attrs": {
                        "bridge_port": "Coax",
                        "link": "coax",
                        "via": "media_converter",
                        "phy_rate": 3482,
                    },
                },
                {
                    "kind": "lldp",
                    "src": F1_ID,
                    "dst": SW_B,
                    "attrs": {"via": "media_converter"},
                },
                {
                    "kind": "lldp",
                    "src": F2_ID,
                    "dst": SW_C,
                    "attrs": {"via": "media_converter"},
                },
                {
                    "kind": "fdb",
                    "src": CLIENT_B,
                    "dst": SW_B,
                    "attrs": {"bridge_port": "Port2", "port_name": "Port2"},
                },
                {
                    "kind": "fdb",
                    "src": CLIENT_C,
                    "dst": SW_C,
                    "attrs": {"bridge_port": "Port2", "port_name": "Port2"},
                },
                {
                    "kind": "lldp",
                    "src": SW_B,
                    "dst": AP_B,
                    "attrs": {"bridge_port": "Port5", "port_name": "Port5"},
                },
                {
                    "kind": "fdb",
                    "src": WIFI_B,
                    "dst": AP_B,
                    "attrs": {"type": "wifi"},
                },
            ]),
        )
        for nid in (A0_ID, F1_ID, F2_ID):
            self.assertTrue(out["graph"]["nodes"][nid]["attrs"]["media_converter"])
        self.assertEqual(len(out["graph"]["nodes"]), len(snapshot["graph"]["nodes"]))

    def test_no_near_zero_matches_keeps_lines(self):
        snapshot, inputs = make_fixture(a0_area="area_x", f1_area="area_x")
        out = media_converter.build_view(snapshot, inputs, True)
        # No segment: the stored lines stay, but the adapters are still
        # flagged as media converters (P7: whether or not a segment is drawn).
        self.assertEqual(
            edge_keys(out["graph"]["edges"]),
            edge_keys(snapshot["graph"]["edges"]),
        )
        for nid in (A0_ID, F1_ID, F2_ID):
            self.assertTrue(out["graph"]["nodes"][nid]["attrs"]["media_converter"])

    def test_no_near_two_matches_keeps_lines(self):
        snapshot, inputs = make_fixture(f1_area="area_a")
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            edge_keys(out["graph"]["edges"]),
            edge_keys(snapshot["graph"]["edges"]),
        )

    def test_far_without_area_keeps_that_room(self):
        snapshot, inputs = make_fixture(f1_area=None)
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )
        self.assertNotIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_C,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )

    def test_two_converters_on_one_switch_contested(self):
        extra = {
            "0200000000B9": {
                "device_id": "dev_f1b",
                "area_id": "area_b",
                "domain": "gocoax",
                "status": make_status(True, True, {"0000A0": 3500}),
            },
        }
        snapshot, inputs = make_fixture(extra_converters=extra)
        snapshot["graph"]["nodes"]["endpoint:02:00:00:00:00:B9"] = {
            "kind": "endpoint",
            "attrs": {
                "mac": "02:00:00:00:00:B9",
                "name": "Far One Bee Adapter",
                "state": "up",
                "converter_seen_on": [[SW_A, "Port1", 2500]],
            },
        }
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        # Both claim switch_b: neither pairs, the direct line stays.
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        # The other room still draws.
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_converter_with_own_parent_not_member(self):
        snapshot, inputs = make_fixture()
        snapshot["graph"]["edges"].append({
            "kind": "fdb",
            "src": F1_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port9", "port_name": "Port9"},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_converter_with_parent_on_other_switch_not_member(self):
        snapshot, inputs = make_fixture()
        snapshot["graph"]["edges"].append({
            "kind": "fdb",
            "src": F1_ID,
            "dst": "device:other_sw",
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_converter_with_lldp_parent_not_member(self):
        snapshot, inputs = make_fixture()
        snapshot["graph"]["edges"].append({
            "kind": "lldp",
            "src": "device:other_sw",
            "dst": F1_ID,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_only_own_trunk_edges_stay_member_and_edges_hidden(self):
        # One poll without LLDP rows on the trunk port stores fdb edges
        # from the converters to the switch; historical restore keeps
        # them. They prove membership and are hidden while drawn.
        snapshot, inputs = make_fixture()
        own_live = {
            "kind": "fdb",
            "src": F1_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1",
                      "speed": 2500},
        }
        own_hist = {
            "kind": "fdb",
            "src": F2_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1",
                      "is_historical": True},
        }
        snapshot["graph"]["edges"].extend([own_live, own_hist])
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertNotIn(edge_key(own_live), kinds)
        self.assertNotIn(edge_key(own_hist), kinds)
        # Both rooms still drawn through the path.
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F1_ID,
                "dst": SW_B,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_own_trunk_edge_without_seen_on_is_member(self):
        snapshot, inputs = make_fixture()
        del snapshot["graph"]["nodes"][F1_ID]["attrs"]["converter_seen_on"]
        snapshot["graph"]["edges"].append({
            "kind": "fdb",
            "src": F1_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F1_ID,
                "dst": SW_B,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_unpaired_member_keeps_own_trunk_edge(self):
        snapshot, inputs = make_fixture(f2_area=None)
        own = {
            "kind": "fdb",
            "src": F2_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
        }
        snapshot["graph"]["edges"].append(own)
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        # The unpaired member keeps its own trunk edge, as in 0.1.13.
        self.assertIn(edge_key(own), kinds)
        # The other room is still drawn; its direct line is gone.
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F1_ID,
                "dst": SW_B,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_C,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )

    def test_near_speed_falls_back_to_own_trunk_edge(self):
        # No last-known place (e.g. the card before the first new poll):
        # the near side's own trunk edge supplies the uplink speed.
        snapshot, inputs = make_fixture()
        del snapshot["graph"]["nodes"][A0_ID]["attrs"]["converter_seen_on"]
        snapshot["graph"]["edges"].append({
            "kind": "fdb",
            "src": A0_ID,
            "dst": SW_A,
            "attrs": {"bridge_port": "Port1", "port_name": "Port1",
                      "speed": 2500},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        near = [
            e for e in out["graph"]["edges"]
            if e.get("src") == A0_ID and e.get("dst") == SW_A
        ]
        self.assertEqual(len(near), 1)
        self.assertEqual(near[0]["attrs"].get("speed"), 2500)
        self.assertEqual(near[0]["attrs"].get("via"), "media_converter")

    def test_near_without_speed_omits_speed(self):
        snapshot, inputs = make_fixture(seen_on_speed=None)
        out = media_converter.build_view(snapshot, inputs, True)
        near = [
            e for e in out["graph"]["edges"]
            if e.get("src") == A0_ID and e.get("dst") == SW_A
        ]
        self.assertEqual(len(near), 1)
        self.assertNotIn("speed", near[0]["attrs"])

    def test_phy_rate_falls_back_to_far_tx(self):
        snapshot, inputs = make_fixture(a0_status=make_status(True, True, {}))
        out = media_converter.build_view(snapshot, inputs, True)
        coax = [
            e for e in out["graph"]["edges"]
            if e.get("src") == F1_ID and e.get("dst") == A0_ID
        ]
        self.assertEqual(coax[0]["attrs"].get("phy_rate"), 3526)

    def test_phy_rate_omitted_when_unknown(self):
        snapshot, inputs = make_fixture(
            a0_status=make_status(True, True, {}),
            f1_status=make_status(True, True, {}),
        )
        out = media_converter.build_view(snapshot, inputs, True)
        coax = [
            e for e in out["graph"]["edges"]
            if e.get("src") == F1_ID and e.get("dst") == A0_ID
        ]
        self.assertNotIn("phy_rate", coax[0]["attrs"])

    def test_disabled_returns_input_unchanged(self):
        snapshot, inputs = make_fixture()
        before = copy.deepcopy(snapshot)
        out = media_converter.build_view(snapshot, inputs, False)
        self.assertIs(out, snapshot)
        self.assertEqual(snapshot, before)
        for node in out["graph"]["nodes"].values():
            self.assertNotIn("media_converter", node.get("attrs", {}))

    def test_input_not_mutated(self):
        # Outage case: the view rewrites converter and room nodes and edge
        # attrs, so shared nested dicts would leak into the input.
        snapshot, inputs = make_fixture(
            live_b=False, live_c=False,
            a0_status=DARK, f1_status=DARK, f2_status=DARK,
        )
        before_snapshot = copy.deepcopy(snapshot)
        before_inputs = copy.deepcopy(inputs)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(snapshot, before_snapshot)
        self.assertEqual(inputs, before_inputs)
        # Every node dict the view changed is a copy: writing through the
        # output must not leak back into the input.
        out["graph"]["nodes"][A0_ID]["attrs"]["state"] = "tampered"
        out["graph"]["nodes"][SW_B]["attrs"]["state"] = "tampered"
        self.assertEqual(snapshot, before_snapshot)


def via_edges(out):
    return {
        (e.get("kind"), e.get("src"), e.get("dst"))
        for e in out["graph"]["edges"]
        if (e.get("attrs", {}) or {}).get("via") == "media_converter"
    }


def direct_room_lines(out):
    return sorted(
        e.get("dst")
        for e in out["graph"]["edges"]
        if e.get("kind") == "lldp"
        and e.get("src") == SW_A
        and e.get("dst") in (SW_B, SW_C)
        and not (e.get("attrs", {}) or {}).get("via")
    )


class TestFreshTrunkSighting(unittest.TestCase):
    """A fresh trunk sighting outranks older historical parent edges."""

    def _stamped(self, **kwargs):
        snapshot, inputs = make_fixture(**kwargs)
        for nid in (A0_ID, F1_ID, F2_ID):
            snapshot["graph"]["nodes"][nid]["attrs"][
                "converter_seen_at"
            ] = 200.0
        return snapshot, inputs

    def _old_edge_fixture(self, live, kind="fdb"):
        snapshot, inputs = self._stamped()
        attrs = {"bridge_port": "Port9"}
        if not live:
            attrs["is_historical"] = True
        edge = {"kind": kind, "attrs": attrs}
        if kind == "fdb":
            edge.update({"src": A0_ID, "dst": SW_B})
        else:
            edge.update({"src": SW_B, "dst": A0_ID})
        snapshot["graph"]["edges"].append(edge)
        return snapshot, inputs

    def test_historical_fdb_edge_outranked_when_fresh(self):
        out = media_converter.build_view(
            *self._old_edge_fixture(False), True
        )
        self.assertTrue(via_edges(out))
        self.assertEqual(direct_room_lines(out), [])
        self.assertEqual(
            [
                e for e in out["graph"]["edges"]
                if e.get("src") == A0_ID and e.get("dst") == SW_B
                and not (e.get("attrs", {}) or {}).get("via")
            ],
            [],
        )

    def test_historical_lldp_edge_outranked_when_fresh(self):
        out = media_converter.build_view(
            *self._old_edge_fixture(False, kind="lldp"), True
        )
        self.assertTrue(via_edges(out))
        self.assertEqual(direct_room_lines(out), [])
        self.assertEqual(
            [
                e for e in out["graph"]["edges"]
                if e.get("src") == SW_B and e.get("dst") == A0_ID
            ],
            [],
        )

    def test_live_non_own_edge_still_disqualifies(self):
        out = media_converter.build_view(
            *self._old_edge_fixture(True), True
        )
        self.assertEqual(via_edges(out), set())
        self.assertEqual(direct_room_lines(out), [SW_B, SW_C])

    def test_missing_stamps_fall_back(self):
        # A store from before the stamps existed keeps the 0.1.15 rule.
        snapshot, inputs = make_fixture()
        snapshot["graph"]["edges"].append({
            "kind": "fdb",
            "src": A0_ID,
            "dst": SW_B,
            "attrs": {"bridge_port": "Port9", "is_historical": True},
        })
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(via_edges(out), set())
        self.assertEqual(direct_room_lines(out), [SW_B, SW_C])

    def test_string_or_bool_stamp_not_fresh(self):
        for bad in ("200.0", True):
            snapshot, inputs = self._old_edge_fixture(False)
            snapshot["graph"]["nodes"][A0_ID]["attrs"][
                "converter_seen_at"
            ] = bad
            out = media_converter.build_view(snapshot, inputs, True)
            self.assertEqual(via_edges(out), set())
            self.assertEqual(direct_room_lines(out), [SW_B, SW_C])

    def test_elsewhere_equal_or_newer_not_fresh(self):
        for elsewhere in (200.0, 300.0, "older", True):
            snapshot, inputs = self._old_edge_fixture(False)
            snapshot["graph"]["nodes"][A0_ID]["attrs"][
                "converter_elsewhere_at"
            ] = elsewhere
            out = media_converter.build_view(snapshot, inputs, True)
            self.assertEqual(via_edges(out), set())
            self.assertEqual(direct_room_lines(out), [SW_B, SW_C])

    def test_fresh_row_port_compare_ignores_case_and_spaces(self):
        # D3: the row-to-trunk port compare is stripped and
        # case-insensitive, as in the view's own-trunk-edge compare.
        for row_port in (" port1 ", "PORT1"):
            snapshot, inputs = self._old_edge_fixture(False)
            attrs = snapshot["graph"]["nodes"][A0_ID]["attrs"]
            attrs["converter_seen_on"] = [[SW_A, row_port, 2500]]
            # FDB proof through a live own trunk edge; the historical
            # old-port edge is outranked when the row is fresh.
            snapshot["graph"]["edges"].append({
                "kind": "fdb",
                "src": A0_ID,
                "dst": SW_A,
                "attrs": {"bridge_port": "Port1"},
            })
            out = media_converter.build_view(snapshot, inputs, True)
            self.assertTrue(via_edges(out), row_port)
            self.assertEqual(direct_room_lines(out), [])
            self.assertEqual(
                [
                    e for e in out["graph"]["edges"]
                    if e.get("src") == A0_ID and e.get("dst") == SW_B
                    and not (e.get("attrs", {}) or {}).get("via")
                ],
                [],
            )

    def test_elsewhere_older_is_fresh(self):
        snapshot, inputs = self._old_edge_fixture(False)
        snapshot["graph"]["nodes"][A0_ID]["attrs"][
            "converter_elsewhere_at"
        ] = 100.0
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertTrue(via_edges(out))
        self.assertEqual(direct_room_lines(out), [])

    def test_unpaired_outranked_member_keeps_edges(self):
        # A member that pairs with no room is not part of the segment,
        # so its own old edge stays exactly as stored.
        f3_mac = "02:00:00:00:00:D3"
        f3_id = "endpoint:02:00:00:00:00:D3"
        f3_norm = "0200000000D3"
        snapshot, inputs = self._stamped(extra_converters={
            f3_norm: {
                "device_id": "dev_f3",
                "area_id": "area_nowhere",
                "domain": "gocoax",
                "status": copy.deepcopy(DARK),
            },
        })
        snapshot["graph"]["nodes"][f3_id] = {
            "kind": "endpoint",
            "attrs": {
                "mac": f3_mac,
                "name": "Far Three Adapter",
                "state": "up",
                "converter_seen_on": [[SW_A, "Port1", 2500]],
                "converter_seen_at": 200.0,
            },
        }
        old_edge = {
            "kind": "fdb",
            "src": f3_id,
            "dst": SW_B,
            "attrs": {"bridge_port": "Port9", "is_historical": True},
        }
        snapshot["graph"]["edges"].append(old_edge)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertTrue(via_edges(out))
        self.assertIn(edge_key(old_edge), edge_keys(out["graph"]["edges"]))

    def test_outranked_draw_does_not_mutate_input(self):
        snapshot, inputs = self._old_edge_fixture(False)
        before_snapshot = copy.deepcopy(snapshot)
        before_inputs = copy.deepcopy(inputs)
        media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(snapshot, before_snapshot)
        self.assertEqual(inputs, before_inputs)

    def test_cut_room_uplink_edge_does_not_climb(self):
        # The cut room reports an LLDP neighbour above the shared
        # switch; the outage walk must stop instead of taking the
        # upstream network (and the other room) offline too.
        sw_p = "device:switch_p"
        snapshot, inputs = make_fixture(
            live_b=False,
            a0_status=DARK,
            f1_status=DARK,
            f2_status=DARK,
            f2_area="area_nowhere",
        )
        snapshot["graph"]["nodes"][sw_p] = {
            "kind": "device", "attrs": {"name": "switch_p", "state": "up"},
        }
        snapshot["graph"]["edges"].extend([
            {
                "kind": "lldp",
                "src": SW_B,
                "dst": sw_p,
                "attrs": {"bridge_port": "Port9", "port_name": "Port9"},
            },
            {
                "kind": "lldp",
                "src": sw_p,
                "dst": SW_A,
                "attrs": {"bridge_port": "Port0", "port_name": "Port0"},
            },
        ])
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertIn((SW_B, sw_p), {
            (e.get("src"), e.get("dst")) for e in out["graph"]["edges"]
        })
        down = down_nodes(out)
        self.assertIn(SW_B, down)
        # Nothing above the shared switch goes down: its parent, itself
        # and the other room (which kept its direct line) stay up.
        for nid in (sw_p, SW_A, SW_C, CLIENT_C):
            self.assertNotIn(nid, down)
            self.assertIsNone(
                out["graph"]["nodes"][nid]["attrs"].get("path_note")
            )
        self.assertEqual(
            out["graph"]["nodes"][SW_B]["attrs"].get("path_note"),
            "offline: behind Near Adapter",
        )


def down_nodes(out):
    return {
        nid
        for nid, node in out["graph"]["nodes"].items()
        if node.get("attrs", {}).get("state") == "down"
    }


def path_down_edges(out):
    return {
        (e.get("src"), e.get("dst"))
        for e in out["graph"]["edges"]
        if (e.get("attrs", {}) or {}).get("path_down")
    }


def notes(out):
    return {
        nid: node.get("attrs", {}).get("path_note")
        for nid, node in out["graph"]["nodes"].items()
        if node.get("attrs", {}).get("path_note")
    }


class TestOutageTable(unittest.TestCase):
    def test_row01_normal(self):
        snapshot, inputs = make_fixture()
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_row02_unreadable_everywhere_lldp_live(self):
        snapshot, inputs = make_fixture(
            a0_status=DARK, f1_status=DARK, f2_status=DARK
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(
            notes(out),
            {
                A0_ID: "status not readable",
                F1_ID: "status not readable",
                F2_ID: "status not readable",
            },
        )
        self.assertEqual(
            {nid for nid, n in out["graph"]["nodes"].items()
             if n["attrs"].get("state") == "up"},
            set(out["graph"]["nodes"]),
        )

    def test_row03_near_adapter_dead(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            live_c=False,
            a0_status=DARK,
            f1_status=DARK,
            f2_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            down_nodes(out),
            {A0_ID, F1_ID, F2_ID, SW_B, SW_C, AP_B, CLIENT_B, CLIENT_C,
             WIFI_B},
        )
        self.assertEqual(
            path_down_edges(out),
            {
                (A0_ID, SW_A),
                (F1_ID, A0_ID),
                (F2_ID, A0_ID),
                (F1_ID, SW_B),
                (F2_ID, SW_C),
            },
        )
        self.assertEqual(out["graph"]["nodes"][A0_ID]["attrs"].get("path_note"), None)
        for nid in (F1_ID, F2_ID, SW_B, SW_C, AP_B, CLIENT_B, CLIENT_C,
                    WIFI_B):
            self.assertEqual(
                out["graph"]["nodes"][nid]["attrs"].get("path_note"),
                "offline: behind Near Adapter",
            )

    def test_row04_far_adapter_dead(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            a0_status=make_status(True, True, {"0000C2": 3482}),
            f1_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {F1_ID, SW_B, AP_B, CLIENT_B, WIFI_B})
        self.assertEqual(
            path_down_edges(out), {(F1_ID, A0_ID), (F1_ID, SW_B)}
        )
        for nid in (SW_B, AP_B, CLIENT_B, WIFI_B):
            self.assertEqual(
                out["graph"]["nodes"][nid]["attrs"].get("path_note"),
                "offline: behind Far One Adapter",
            )

    def test_row05_far_dead_while_unreadable(self):
        snapshot, inputs = make_fixture(
            live_b=False, a0_status=DARK, f1_status=DARK, f2_status=DARK
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {F1_ID, SW_B, AP_B, CLIENT_B, WIFI_B})
        self.assertEqual(
            path_down_edges(out), {(F1_ID, A0_ID), (F1_ID, SW_B)}
        )

    def test_row04_other_far_unreadable_gets_not_readable(self):
        # The cut room's adapter is down; the other far adapter is
        # unreadable but its room is present, so it is proven working.
        snapshot, inputs = make_fixture(
            live_b=False,
            a0_status=make_status(True, True, {"0000C2": 3482}),
            f1_status=DARK,
            f2_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {F1_ID, SW_B, AP_B, CLIENT_B, WIFI_B})
        self.assertEqual(
            out["graph"]["nodes"][F2_ID]["attrs"].get("path_note"),
            "status not readable",
        )
        self.assertEqual(
            out["graph"]["nodes"][F2_ID]["attrs"].get("state"), "up"
        )

    def test_row06_switch_off_adapter_fine(self):
        snapshot, inputs = make_fixture(
            live_b=False, switch_b_state="down"
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {SW_B})
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_row07_single_unreadable_working(self):
        snapshot, inputs = make_fixture(f1_status=DARK)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {F1_ID: "status not readable"})

    def test_row08_walk_failed(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            lldp_ok=[],
            a0_status=DARK,
            f1_status=DARK,
            f2_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        # Path drawn, but no outage is shown when the walk failed.
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F1_ID,
                "dst": SW_B,
                "attrs": {"via": "media_converter"},
            }),
            edge_keys(out["graph"]["edges"]),
        )

    def test_row09_single_poll_flap(self):
        snapshot, inputs = make_fixture(a0_status=DARK)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {A0_ID: "status not readable"})

    def test_row10_lost_advert_ttl(self):
        # One lost advert: the edge is live, one walk missed it. Present.
        snapshot, inputs = make_fixture(absent_b=1, absent_c=1)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_historical_edge_with_zero_count_is_present(self):
        # The store keeps the edge as historical while the room lives; a
        # zero count means the last good walk saw it. All dark proves the
        # count, not is_historical, decides: the old rule would cut here.
        snapshot, inputs = make_fixture(
            live_b=False,
            live_c=False,
            absent_b=0,
            absent_c=0,
            a0_status=DARK,
            f1_status=DARK,
            f2_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {
            A0_ID: "status not readable",
            F1_ID: "status not readable",
            F2_ID: "status not readable",
        })
        self.assertNotIn(SW_B, [
            e.get("dst") for e in out["graph"]["edges"]
            if e.get("kind") == "lldp" and e.get("src") == SW_A
            and not (e.get("attrs", {}) or {}).get("via")
        ])

    def test_first_missed_walk_stays_present(self):
        # The first successful walk without the row is not an outage yet.
        snapshot, inputs = make_fixture(
            live_b=False, live_c=False, absent_b=1, absent_c=1
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_missing_absent_row_is_present(self):
        # A snapshot without counts (e.g. written before the upgrade)
        # reads every room as present.
        snapshot, inputs = make_fixture(live_b=False, live_c=False)
        del snapshot["lldp_absent"]
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_malformed_absent_rows_ignored(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            live_c=False,
            a0_status=make_status(True, True, {"0000C2": 3482}),
            f1_status=DARK,
        )
        snapshot["lldp_absent"] = [
            [SW_A, "Port1", SW_B, 2],
            "bad-row",
            [SW_A, "Port1"],
            [SW_A, "Port1", SW_C, "not-a-count"],
            None,
        ]
        out = media_converter.build_view(snapshot, inputs, True)
        # Only the well-formed row 2 counts as gone; the malformed row
        # for the other room reads as present.
        self.assertEqual(down_nodes(out), {F1_ID, SW_B, AP_B, CLIENT_B, WIFI_B})

    def test_row11_coax_cut_at_near_side(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            live_c=False,
            a0_status=make_status(True, False, {}),
            f1_status=DARK,
            f2_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            down_nodes(out),
            {F1_ID, F2_ID, SW_B, SW_C, AP_B, CLIENT_B, CLIENT_C, WIFI_B},
        )
        self.assertEqual(
            out["graph"]["nodes"][A0_ID]["attrs"].get("state"), "up"
        )
        self.assertEqual(
            out["graph"]["nodes"][A0_ID]["attrs"].get("path_note"),
            "coax link down",
        )
        for nid in (F1_ID, F2_ID):
            self.assertEqual(
                out["graph"]["nodes"][nid]["attrs"].get("path_note"),
                "offline: behind Near Adapter",
            )
        # A readable cause leaves its own uplink line unmarked.
        self.assertEqual(
            path_down_edges(out),
            {
                (F1_ID, A0_ID),
                (F2_ID, A0_ID),
                (F1_ID, SW_B),
                (F2_ID, SW_C),
            },
        )

    def test_row12_both_switches_off_adapters_fine(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            live_c=False,
            switch_b_state="down",
            switch_c_state="down",
        )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {SW_B, SW_C})
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_row13_recovery(self):
        dead_snapshot, dead_inputs = make_fixture(
            live_b=False,
            live_c=False,
            a0_status=DARK,
            f1_status=DARK,
            f2_status=DARK,
        )
        dead_before = copy.deepcopy(dead_snapshot)
        out_dead = media_converter.build_view(dead_snapshot, dead_inputs, True)
        self.assertNotEqual(down_nodes(out_dead), set())
        self.assertEqual(dead_snapshot, dead_before)
        live_snapshot, live_inputs = make_fixture()
        out_live = media_converter.build_view(live_snapshot, live_inputs, True)
        self.assertEqual(down_nodes(out_live), set())
        self.assertEqual(path_down_edges(out_live), set())
        self.assertEqual(notes(out_live), {})

    def test_row14_no_pair_draws_nothing(self):
        snapshot, inputs = make_fixture(f1_area=None, f2_area=None)
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            edge_keys(out["graph"]["edges"]),
            edge_keys(snapshot["graph"]["edges"]),
        )
        self.assertEqual(down_nodes(out), set())
        self.assertEqual(notes(out), {})

    def test_row15_adapter_removed_from_store(self):
        snapshot, inputs = make_fixture()
        del snapshot["graph"]["nodes"][F1_ID]
        del inputs["converters"][F1N]
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_row15_near_removed_from_store(self):
        snapshot, inputs = make_fixture()
        del snapshot["graph"]["nodes"][A0_ID]
        del inputs["converters"][A0N]
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(
            edge_keys(out["graph"]["edges"]),
            edge_keys(snapshot["graph"]["edges"]),
        )

    def test_row15_switch_removed_from_store(self):
        snapshot, inputs = make_fixture()
        del snapshot["graph"]["nodes"][SW_B]
        del inputs["switch_areas"][SW_B]
        out = media_converter.build_view(snapshot, inputs, True)
        kinds = edge_keys(out["graph"]["edges"])
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": SW_A,
                "dst": SW_B,
                "attrs": {"bridge_port": "Port1", "port_name": "Port1"},
            }),
            kinds,
        )
        self.assertIn(
            edge_key({
                "kind": "lldp",
                "src": F2_ID,
                "dst": SW_C,
                "attrs": {"via": "media_converter"},
            }),
            kinds,
        )

    def test_descendants_below_cut_room_go_down(self):
        snapshot, inputs = make_fixture(
            live_b=False,
            a0_status=make_status(True, True, {"0000C2": 3482}),
            f1_status=DARK,
        )
        out = media_converter.build_view(snapshot, inputs, True)
        for nid in (AP_B, WIFI_B, CLIENT_B):
            self.assertEqual(
                out["graph"]["nodes"][nid]["attrs"].get("state"), "down"
            )
        for nid in (CLIENT_C,):
            self.assertEqual(out["graph"]["nodes"][nid]["attrs"].get("state"), "up")
            self.assertNotIn("path_note", out["graph"]["nodes"][nid]["attrs"])


class TestReadGocoaxStatus(unittest.TestCase):
    def _entries(self):
        return [
            _FakeEntry(
                "sensor.conv_link_status", "dev_a0", "gocoax",
                "aa1122334455_link_status",
            ),
            _FakeEntry(
                "sensor.conv_phy_tx_b1", "dev_a0", "gocoax",
                "aa1122334455_phy_tx_0000B1",
            ),
            _FakeEntry(
                "sensor.conv_phy_tx_c2", "dev_a0", "gocoax",
                "aa1122334455_phy_tx_0000C2",
            ),
            _FakeEntry(
                "sensor.conv_other", "dev_a0", "other",
                "aa1122334455_phy_tx_0000D4",
            ),
        ]

    def test_link_on_with_numeric_peers(self):
        states = [
            _FakeState("sensor.conv_link_status", "on"),
            _FakeState("sensor.conv_phy_tx_b1", "3526"),
            _FakeState("sensor.conv_phy_tx_c2", "3482"),
            _FakeState("sensor.conv_other", "9"),
        ]
        status = media_converter.read_gocoax_status(states, self._entries())
        self.assertTrue(status["readable"])
        self.assertTrue(status["link"])
        self.assertEqual(
            status["peer_rates"], {"0000B1": 3526, "0000C2": 3482}
        )
        self.assertEqual(status["peers"], {"0000B1", "0000C2"})

    def test_link_off_is_readable_without_link(self):
        states = [_FakeState("sensor.conv_link_status", "off")]
        status = media_converter.read_gocoax_status(states, self._entries())
        self.assertTrue(status["readable"])
        self.assertFalse(status["link"])
        self.assertEqual(status["peers"], set())

    def test_unavailable_link_is_not_readable(self):
        states = [
            _FakeState("sensor.conv_link_status", "unavailable"),
            _FakeState("sensor.conv_phy_tx_b1", "3526"),
        ]
        status = media_converter.read_gocoax_status(states, self._entries())
        self.assertFalse(status["readable"])
        self.assertFalse(status["link"])

    def test_missing_link_entity_is_not_readable(self):
        states = [_FakeState("sensor.conv_phy_tx_b1", "3526")]
        entries = [e for e in self._entries() if "link_status" not in e.entity_id]
        status = media_converter.read_gocoax_status(states, entries)
        self.assertFalse(status["readable"])

    def test_unavailable_phy_sensor_skipped(self):
        states = [
            _FakeState("sensor.conv_link_status", "on"),
            _FakeState("sensor.conv_phy_tx_b1", "unavailable"),
            _FakeState("sensor.conv_phy_tx_c2", "unknown"),
        ]
        status = media_converter.read_gocoax_status(states, self._entries())
        self.assertTrue(status["readable"])
        self.assertEqual(status["peers"], set())

    def test_shared_suffix_ignored(self):
        states = [
            _FakeState("sensor.conv_link_status", "on"),
            _FakeState("sensor.conv_phy_tx_b1", "3526"),
            _FakeState("sensor.conv_phy_tx_c2", "3482"),
        ]
        status = media_converter.read_gocoax_status(
            states, self._entries(), ignore_suffixes={"0000b1"}
        )
        self.assertEqual(status["peers"], {"0000C2"})


class _RealisticEntityItems(collections.UserDict):
    """Mimics EntityRegistryItems: iterating yields keys, not entries."""

    def get_entries_for_device_id(
        self, device_id, include_disabled_entities=False
    ):
        found = []
        for entry in self.data.values():
            if getattr(entry, "device_id", None) != device_id:
                continue
            if (
                getattr(entry, "disabled_by", None)
                and not include_disabled_entities
            ):
                continue
            found.append(entry)
        return found


class _PlainEntityItems(collections.UserDict):
    """Mapping-shaped entities without the indexed lookup."""


class _StrictDevices:
    """Mimics the live devices view: iteration yields entries.

    Any mapping-style access raises, like the deprecated container
    methods do for core code on current HA.
    """

    def __init__(self, entries):
        self._entries = list(entries)

    def __iter__(self):
        return iter(self._entries)

    def __len__(self):
        return len(self._entries)

    def __getitem__(self, key):
        raise AssertionError("mapping-style access is deprecated")

    def values(self):
        raise AssertionError("mapping-style access is deprecated")

    def get(self, *args, **kwargs):
        raise AssertionError("mapping-style access is deprecated")


class TestCollectInputs(unittest.TestCase):
    def _registries(self):
        dev_reg = SimpleNamespace(devices=_StrictDevices([
            _FakeDevice(
                "dev_a0", "Near Adapter",
                {("mac", "02:00:00:00:00:a0")},
                {("gocoax", "aa1122334455")},
                area_id="area_a",
            ),
            _FakeDevice(
                "owner_dev", "switch_b",
                {("mac", "02:00:00:00:00:20")},
                set(),
                area_id="area_x",
            ),
            _FakeDevice(
                "ssm_dev", "switch_b",
                set(),
                {("snmp_switch_manager", "10.0.0.9")},
                area_id="area_b",
            ),
            _FakeDevice(
                "plain_dev", "Plain",
                {("mac", "02:00:00:00:00:99")},
                {("other_domain", "zz")},
                area_id="area_b",
            ),
        ]))
        by_id = {
            "sensor.near_link_status": _FakeEntry(
                "sensor.near_link_status", "dev_a0", "gocoax",
                "aa1122334455_link_status",
            ),
        }
        ent_reg = SimpleNamespace(
            entities=_RealisticEntityItems(by_id)
        )
        return dev_reg, ent_reg

    def test_detection_and_status(self):
        dev_reg, ent_reg = self._registries()
        hass = SimpleNamespace(
            states=SimpleNamespace(
                async_all=lambda: [
                    _FakeState("sensor.near_link_status", "on"),
                ]
            )
        )
        snapshot = {"graph": {"nodes": {}, "edges": []}}
        inputs = media_converter.collect_inputs(hass, dev_reg, ent_reg, snapshot)
        # gocoax + mac connection detected; other domain or non-mac ignored.
        self.assertEqual(set(inputs["converters"]), {A0N})
        info = inputs["converters"][A0N]
        self.assertEqual(info["area_id"], "area_a")
        self.assertTrue(info["status"]["readable"])
        self.assertTrue(info["status"]["link"])

    def test_switch_areas_union(self):
        dev_reg, ent_reg = self._registries()
        hass = SimpleNamespace(
            states=SimpleNamespace(async_all=lambda: [])
        )
        snapshot = {
            "graph": {
                "nodes": {
                    SW_B: {
                        "kind": "device",
                        "attrs": {
                            "name": "switch_b",
                            "device_id": "owner_dev",
                            "mac": "02:00:00:00:00:20",
                        },
                    },
                },
                "edges": [],
            }
        }
        inputs = media_converter.collect_inputs(hass, dev_reg, ent_reg, snapshot)
        # device_id area, SSM-name device area and mac-connection area unite,
        # even though device_id points elsewhere.
        self.assertEqual(inputs["switch_areas"][SW_B], {"area_x", "area_b"})

    def test_domain_without_reader_gets_lldp_only(self):
        dev_reg, ent_reg = self._registries()
        hass = SimpleNamespace(
            states=SimpleNamespace(async_all=lambda: [])
        )
        snapshot = {"graph": {"nodes": {}, "edges": []}}
        with mock.patch.dict(media_converter.CONVERTER_STATUS_READERS, {}):
            inputs = media_converter.collect_inputs(hass, dev_reg, ent_reg, snapshot)
        self.assertEqual(
            inputs["converters"][A0N]["status"],
            {"readable": False, "link": False, "peers": set(), "peer_rates": {}},
        )


class TestEntriesForDevice(unittest.TestCase):
    def _by_id(self):
        return {
            "sensor.a_link_status": _FakeEntry(
                "sensor.a_link_status", "dev_a0", "gocoax",
                "aa1122334455_link_status",
            ),
            "sensor.a_phy": _FakeEntry(
                "sensor.a_phy", "dev_a0", "gocoax",
                "aa1122334455_phy_tx_0000B1",
            ),
            "sensor.a_disabled": _FakeEntry(
                "sensor.a_disabled", "dev_a0", "gocoax",
                "aa1122334455_phy_tx_0000C2",
                disabled_by="user",
            ),
            "sensor.b_link_status": _FakeEntry(
                "sensor.b_link_status", "dev_b", "gocoax",
                "bb1122334455_link_status",
            ),
        }

    def test_indexed_lookup(self):
        ent_reg = SimpleNamespace(
            entities=_RealisticEntityItems(self._by_id())
        )
        found = media_converter._entries_for_device(ent_reg, "dev_a0")
        self.assertEqual(
            {e.entity_id for e in found},
            {"sensor.a_link_status", "sensor.a_phy"},
        )

    def test_mapping_fallback_without_index(self):
        ent_reg = SimpleNamespace(
            entities=_PlainEntityItems(self._by_id())
        )
        found = media_converter._entries_for_device(ent_reg, "dev_a0")
        self.assertEqual(
            {e.entity_id for e in found},
            {"sensor.a_link_status", "sensor.a_phy"},
        )

    def test_list_stub_fallback(self):
        ent_reg = SimpleNamespace(
            entities=list(self._by_id().values())
        )
        found = media_converter._entries_for_device(ent_reg, "dev_a0")
        self.assertEqual(
            {e.entity_id for e in found},
            {
                "sensor.a_link_status",
                "sensor.a_phy",
            },
        )

    def test_missing_registry_or_device(self):
        by_id = self._by_id()
        ent_reg = SimpleNamespace(
            entities=_RealisticEntityItems(by_id)
        )
        self.assertEqual(
            media_converter._entries_for_device(None, "dev_a0"), []
        )
        self.assertEqual(
            media_converter._entries_for_device(ent_reg, None), []
        )
        self.assertEqual(
            media_converter._entries_for_device(ent_reg, "nope"), []
        )
        self.assertEqual(
            media_converter._entries_for_device(
                SimpleNamespace(), "dev_a0"
            ),
            [],
        )


class TestRealisticRegistryPath(unittest.TestCase):
    """collect_inputs + build_view through live-shaped registries."""

    CONVERTERS = (
        ("dev_a0", "Near Adapter", "02:00:00:00:00:a0", "area_a"),
        ("dev_f1", "Far One Adapter", "02:00:00:00:00:b1", "area_b"),
        ("dev_f2", "Far Two Adapter", "02:00:00:00:00:c2", "area_c"),
    )

    def _registries(self, healthy=True):
        devices = []
        by_id = {}
        states = []
        for dev_id, name, mac, area in self.CONVERTERS:
            devices.append(_FakeDevice(
                dev_id, name,
                {("mac", mac)},
                {("gocoax", "placeholder")},
                area_id=area,
            ))
            link_id = f"sensor.{dev_id}_link_status"
            by_id[link_id] = _FakeEntry(
                link_id, dev_id, "gocoax", "placeholder_link_status"
            )
            states.append(_FakeState(link_id, "on" if healthy else "unavailable"))
        mac_peer = {
            "dev_a0": (["0000B1", "0000C2"], ["3526", "3482"]),
            "dev_f1": (["0000A0"], ["3526"]),
            "dev_f2": (["0000A0"], ["3482"]),
        }
        for dev_id, (suffixes, rates) in mac_peer.items():
            for suffix, rate in zip(suffixes, rates):
                entity_id = f"sensor.{dev_id}_phy_tx_{suffix.lower()}"
                by_id[entity_id] = _FakeEntry(
                    entity_id, dev_id, "gocoax",
                    f"placeholder_phy_tx_{suffix}",
                )
                states.append(_FakeState(
                    entity_id, rate if healthy else "unavailable"
                ))
        for sw, area in (("switch_a", "area_a"), ("switch_b", "area_b"),
                         ("switch_c", "area_c")):
            devices.append(_FakeDevice(
                f"owner_{sw}", sw, set(), set(), area_id=area,
            ))
            devices.append(_FakeDevice(
                f"ssm_{sw}", sw, set(),
                {("snmp_switch_manager", "placeholder")},
                area_id=area,
            ))
        dev_reg = SimpleNamespace(devices=_StrictDevices(devices))
        ent_reg = SimpleNamespace(
            entities=_RealisticEntityItems(by_id)
        )
        hass = SimpleNamespace(
            states=SimpleNamespace(async_all=lambda: list(states))
        )
        return hass, dev_reg, ent_reg

    def _snapshot(self, live_b=True, live_c=True, switch_b_state="up",
                  switch_c_state="up"):
        snapshot, _inputs = make_fixture(
            live_b=live_b, live_c=live_c,
            switch_b_state=switch_b_state, switch_c_state=switch_c_state,
        )
        snapshot["graph"]["nodes"][SW_A]["attrs"]["device_id"] = (
            "owner_switch_a"
        )
        snapshot["graph"]["nodes"][SW_B]["attrs"]["device_id"] = (
            "owner_switch_b"
        )
        snapshot["graph"]["nodes"][SW_C]["attrs"]["device_id"] = (
            "owner_switch_c"
        )
        return snapshot

    def test_row06_switch_off_adapter_fine(self):
        hass, dev_reg, ent_reg = self._registries()
        snapshot = self._snapshot(live_b=False, switch_b_state="down")
        inputs = media_converter.collect_inputs(
            hass, dev_reg, ent_reg, snapshot
        )
        for norm in (A0N, F1N, F2N):
            self.assertTrue(
                inputs["converters"][norm]["status"]["readable"], norm
            )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {SW_B})
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})

    def test_row12_both_switches_off_adapters_fine(self):
        hass, dev_reg, ent_reg = self._registries()
        snapshot = self._snapshot(
            live_b=False, live_c=False,
            switch_b_state="down", switch_c_state="down",
        )
        inputs = media_converter.collect_inputs(
            hass, dev_reg, ent_reg, snapshot
        )
        for norm in (A0N, F1N, F2N):
            self.assertTrue(
                inputs["converters"][norm]["status"]["readable"], norm
            )
        out = media_converter.build_view(snapshot, inputs, True)
        self.assertEqual(down_nodes(out), {SW_B, SW_C})
        self.assertEqual(path_down_edges(out), set())
        self.assertEqual(notes(out), {})


class _FakeVol:
    def __init__(self):
        self.required = []
        self.optional = []

    def Required(self, key, **kwargs):
        self.required.append((key, kwargs))
        return key

    def Optional(self, key, **kwargs):
        self.optional.append((key, kwargs))
        return key

    def Coerce(self, value):
        return value

    def Schema(self, schema):
        return schema


class TestOptionsFlow(unittest.TestCase):
    def test_converter_checkbox_default_on(self):
        fake_vol = _FakeVol()
        handler = config_flow_mod.SnmpNetworkManagerOptionsFlowHandler(
            SimpleNamespace(options={})
        )
        with mock.patch.object(config_flow_mod, "vol", fake_vol):
            asyncio.run(handler.async_step_init(None))
        self.assertIn(
            ("draw_media_converter_paths", {"default": True}),
            fake_vol.required,
        )

    def test_existing_option_still_present(self):
        fake_vol = _FakeVol()
        handler = config_flow_mod.SnmpNetworkManagerOptionsFlowHandler(
            SimpleNamespace(options={})
        )
        with mock.patch.object(config_flow_mod, "vol", fake_vol):
            asyncio.run(handler.async_step_init(None))
        self.assertIn(("scan_interval", {"default": 60}), fake_vol.required)


class TestViewWiring(unittest.TestCase):
    def _run_handler(self, options, snapshot, devices):
        engine = pkg.TopologyEngine.__new__(pkg.TopologyEngine)
        engine.entry_id = "entry1"
        engine.get_last_snapshot = mock.AsyncMock(return_value=snapshot)
        engine.store = SimpleNamespace(
            async_load=mock.AsyncMock(return_value={})
        )
        hass = SimpleNamespace(
            data={pkg.DOMAIN: {"entry1": engine}},
            config_entries=SimpleNamespace(
                async_get_entry=lambda eid: SimpleNamespace(
                    options=dict(options)
                )
            ),
            states=SimpleNamespace(
                async_all=lambda: [],
                get=lambda eid: None,
            ),
        )
        sent = {}
        connection = SimpleNamespace(
            send_result=lambda mid, result: sent.update({"ok": (mid, result)}),
            send_error=lambda *args: sent.update({"err": args}),
        )
        msg = {"id": 7, "type": "snmp_network_manager/get_topology"}
        with (
            mock.patch.object(
                pkg.dr, "async_get", return_value=SimpleNamespace(devices=list(devices))
            ),
            mock.patch.object(
                pkg.er, "async_get", return_value=SimpleNamespace(entities=[])
            ),
            mock.patch.object(
                pkg, "find_correlated_device", return_value=None
            ),
        ):
            asyncio.run(pkg.websocket_get_topology(hass, connection, msg))
        return sent

    def test_option_off_returns_input_unchanged(self):
        snapshot, _inputs = make_fixture()
        before = copy.deepcopy(snapshot)
        devices = [
            _FakeDevice(
                "dev_a0",
                "Near Adapter",
                {("mac", "02:00:00:00:00:a0")},
                {("gocoax", "aa1122334455")},
            ),
        ]
        with mock.patch.object(
            pkg, "build_view", wraps=pkg.build_view
        ) as view_mock:
            sent = self._run_handler(
                {"draw_media_converter_paths": False}, snapshot, devices
            )
        self.assertIn("ok", sent)
        self.assertEqual(sent["ok"][1], before)
        view_mock.assert_called_once()
        _snap_arg, _inputs_arg, enabled = view_mock.call_args[0]
        self.assertFalse(enabled)
        for node in sent["ok"][1]["graph"]["nodes"].values():
            self.assertNotIn("media_converter", node.get("attrs", {}))

    def test_option_on_default_flags_converters(self):
        snapshot, _inputs = make_fixture()
        devices = [
            _FakeDevice(
                "dev_a0",
                "Near Adapter",
                {("mac", "02:00:00:00:00:a0")},
                {("gocoax", "aa1122334455")},
            ),
        ]
        with mock.patch.object(
            pkg, "build_view", wraps=pkg.build_view
        ) as view_mock:
            sent = self._run_handler({}, snapshot, devices)
        self.assertIn("ok", sent)
        view_mock.assert_called_once()
        _snap_arg, _inputs_arg, enabled = view_mock.call_args[0]
        self.assertTrue(enabled)
        out_nodes = sent["ok"][1]["graph"]["nodes"]
        self.assertTrue(out_nodes[A0_ID]["attrs"].get("media_converter"))

    def test_view_error_still_sends_snapshot(self):
        snapshot, _inputs = make_fixture()
        before = copy.deepcopy(snapshot)
        with mock.patch.object(
            pkg, "build_view", side_effect=RuntimeError("boom")
        ):
            sent = self._run_handler({}, snapshot, [])
        self.assertIn("ok", sent)
        self.assertEqual(sent["ok"][1], before)


if __name__ == "__main__":
    unittest.main()


