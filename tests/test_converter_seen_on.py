import asyncio
import os
import sys
import types
import unittest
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
        name_by_user: str | None = None,
        model: str | None = None,
        manufacturer: str | None = None,
        config_entries: set | None = None,
    ):
        self.id = dev_id
        self.name = name
        self.name_by_user = name_by_user
        self.connections = connections or set()
        self.identifiers = identifiers or set()
        self.model = model
        self.manufacturer = manufacturer
        self.config_entries = config_entries or set()


class _FakeDeviceRegistry:
    def __init__(self, devices: list | None = None):
        self.devices = list(devices or [])


class TestGetMediaConverterMacs(unittest.TestCase):
    def test_gocoax_mac_connection_detected(self):
        from custom_components.snmp_network_manager import media_converter

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "conv_dev",
                "Converter",
                {("mac", "02:00:00:00:00:a1")},
                {("gocoax", "aa1122334455")},
            ),
        ])
        self.assertEqual(
            media_converter.get_media_converter_macs(dev_reg), {"0200000000A1"}
        )

    def test_other_domain_ignored(self):
        from custom_components.snmp_network_manager import media_converter

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "other_dev",
                "Other",
                {("mac", "02:00:00:00:00:a2")},
                {("other_domain", "aa1122334455")},
            ),
        ])
        self.assertEqual(media_converter.get_media_converter_macs(dev_reg), set())

    def test_non_mac_connection_ignored(self):
        from custom_components.snmp_network_manager import media_converter

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "conv_dev",
                "Converter",
                {("upnp", "uuid:1234")},
                {("gocoax", "aa1122334455")},
            ),
        ])
        self.assertEqual(media_converter.get_media_converter_macs(dev_reg), set())

    def test_device_without_identifiers_ignored(self):
        from custom_components.snmp_network_manager import media_converter

        dev_reg = _FakeDeviceRegistry([
            _FakeDevice(
                "plain_dev",
                "Plain",
                {("mac", "02:00:00:00:00:a3")},
                set(),
            ),
        ])
        self.assertEqual(media_converter.get_media_converter_macs(dev_reg), set())


class TestApplyConverterSeenOn(unittest.TestCase):
    def test_hits_set_sorted_unique_and_capped(self):
        merged_nodes = {
            "endpoint:02:00:00:00:00:A1": {
                "kind": "endpoint",
                "attrs": {"mac": "02:00:00:00:00:A1"},
            },
        }
        hits = {
            "0200000000A1": [
                ("device:Switch-B", "Port2", 1000),
                ("device:Switch-A", "Port1", 2500),
                ("device:Switch-A", "Port1", 2500),
                ("device:Switch-A", "Port1", None),
            ]
            + [("device:Switch-C", f"Port{i}", 100) for i in range(10)]
        }
        topology_mod.apply_converter_seen_on(
            merged_nodes, hits, {"0200000000A1"}
        )
        seen_on = merged_nodes["endpoint:02:00:00:00:00:A1"]["attrs"][
            "converter_seen_on"
        ]
        self.assertEqual(len(seen_on), 8)
        expected = sorted(
            {tuple(entry) for entry in hits["0200000000A1"]},
            key=lambda t: (t[0], t[1], t[2] if t[2] is not None else -1),
        )
        self.assertEqual(seen_on, [list(entry) for entry in expected][:8])

    def test_no_hits_keeps_stored_value(self):
        merged_nodes = {
            "endpoint:02:00:00:00:00:A1": {
                "kind": "endpoint",
                "attrs": {
                    "mac": "02:00:00:00:00:A1",
                    "converter_seen_on": [
                        ["device:Switch-A", "Port1", 2500]
                    ],
                },
            },
        }
        topology_mod.apply_converter_seen_on(
            merged_nodes, {}, {"0200000000A1"}
        )
        self.assertEqual(
            merged_nodes["endpoint:02:00:00:00:00:A1"]["attrs"][
                "converter_seen_on"
            ],
            [["device:Switch-A", "Port1", 2500]],
        )

    def test_non_endpoint_node_never_stamped(self):
        merged_nodes = {
            "device:Switch-A": {
                "kind": "device",
                "attrs": {"mac": "02:00:00:00:00:A1"},
            },
        }
        topology_mod.apply_converter_seen_on(
            merged_nodes,
            {"0200000000A1": [("device:Switch-A", "Port1", 2500)]},
            {"0200000000A1"},
        )
        self.assertNotIn(
            "converter_seen_on", merged_nodes["device:Switch-A"]["attrs"]
        )

    def test_mac_no_longer_converter_pops_value(self):
        merged_nodes = {
            "endpoint:02:00:00:00:00:A1": {
                "kind": "endpoint",
                "attrs": {
                    "mac": "02:00:00:00:00:A1",
                    "converter_seen_on": [
                        ["device:Switch-A", "Port1", 2500]
                    ],
                },
            },
            "endpoint:02:00:00:00:00:B2": {
                "kind": "endpoint",
                "attrs": {"mac": "02:00:00:00:00:B2"},
            },
        }
        topology_mod.apply_converter_seen_on(
            merged_nodes,
            {"0200000000A1": [("device:Switch-A", "Port1", 2500)]},
            set(),
        )
        self.assertNotIn(
            "converter_seen_on",
            merged_nodes["endpoint:02:00:00:00:00:A1"]["attrs"],
        )
        self.assertNotIn(
            "converter_seen_on",
            merged_nodes["endpoint:02:00:00:00:00:B2"]["attrs"],
        )


class TestApplyConverterStamps(unittest.TestCase):
    NID = "endpoint:02:00:00:00:00:A1"
    MAC = "0200000000A1"
    ROWS = [["device:Switch-A", "Port1", 2500]]

    def _node(self, **attrs):
        base = {"mac": "02:00:00:00:00:A1"}
        base.update(attrs)
        return {self.NID: {"kind": "endpoint", "attrs": base}}

    def _fdb_edge(self, dst, port, historical=False):
        attrs = {"bridge_port": port}
        if historical:
            attrs["is_historical"] = True
        return {"kind": "fdb", "src": self.NID, "dst": dst, "attrs": attrs}

    def test_hits_write_seen_at(self):
        nodes = self._node()
        topology_mod.apply_converter_seen_on(
            nodes,
            {self.MAC: [("device:Switch-A", "Port1", 2500)]},
            {self.MAC},
            [],
            100.0,
        )
        attrs = nodes[self.NID]["attrs"]
        self.assertEqual(attrs["converter_seen_on"], self.ROWS)
        self.assertEqual(attrs["converter_seen_at"], 100.0)
        self.assertNotIn("converter_elsewhere_at", attrs)

    def test_no_hits_keep_both_stamps(self):
        nodes = self._node(
            converter_seen_on=[list(r) for r in self.ROWS],
            converter_seen_at=50.0,
            converter_elsewhere_at=40.0,
        )
        topology_mod.apply_converter_seen_on(
            nodes, {}, {self.MAC}, [], 100.0
        )
        attrs = nodes[self.NID]["attrs"]
        self.assertEqual(attrs["converter_seen_on"], self.ROWS)
        self.assertEqual(attrs["converter_seen_at"], 50.0)
        self.assertEqual(attrs["converter_elsewhere_at"], 40.0)

    def test_live_non_own_parent_edge_writes_elsewhere(self):
        nodes = self._node(converter_seen_on=[list(r) for r in self.ROWS])
        edges = [self._fdb_edge("device:Switch-B", "Port9")]
        topology_mod.apply_converter_seen_on(
            nodes, {}, {self.MAC}, edges, 100.0
        )
        self.assertEqual(
            nodes[self.NID]["attrs"]["converter_elsewhere_at"], 100.0
        )

    def test_live_lldp_parent_edge_writes_elsewhere(self):
        nodes = self._node(converter_seen_on=[list(r) for r in self.ROWS])
        edges = [{
            "kind": "lldp",
            "src": "device:Switch-B",
            "dst": self.NID,
            "attrs": {"bridge_port": "Port9"},
        }]
        topology_mod.apply_converter_seen_on(
            nodes, {}, {self.MAC}, edges, 100.0
        )
        self.assertEqual(
            nodes[self.NID]["attrs"]["converter_elsewhere_at"], 100.0
        )

    def test_live_own_trunk_edge_writes_no_elsewhere(self):
        # Reboot window: no LLDP rows, the converter gets a live edge to
        # the trunk port. That edge is the FDB saying the same thing as
        # the row, so it must not count as elsewhere.
        nodes = self._node(converter_seen_on=[list(r) for r in self.ROWS])
        edges = [self._fdb_edge("device:Switch-A", "port1 ")]
        topology_mod.apply_converter_seen_on(
            nodes, {}, {self.MAC}, edges, 100.0
        )
        self.assertNotIn(
            "converter_elsewhere_at", nodes[self.NID]["attrs"]
        )

    def test_historical_non_own_edge_writes_no_elsewhere(self):
        nodes = self._node(converter_seen_on=[list(r) for r in self.ROWS])
        edges = [self._fdb_edge("device:Switch-B", "Port9", historical=True)]
        topology_mod.apply_converter_seen_on(
            nodes, {}, {self.MAC}, edges, 100.0
        )
        self.assertNotIn(
            "converter_elsewhere_at", nodes[self.NID]["attrs"]
        )

    def test_mac_no_longer_converter_pops_all_three(self):
        nodes = self._node(
            converter_seen_on=[list(r) for r in self.ROWS],
            converter_seen_at=50.0,
            converter_elsewhere_at=40.0,
        )
        topology_mod.apply_converter_seen_on(
            nodes,
            {self.MAC: [("device:Switch-A", "Port1", 2500)]},
            set(),
            [],
            100.0,
        )
        attrs = nodes[self.NID]["attrs"]
        self.assertNotIn("converter_seen_on", attrs)
        self.assertNotIn("converter_seen_at", attrs)
        self.assertNotIn("converter_elsewhere_at", attrs)

    def test_missing_edges_or_now_writes_no_stamps(self):
        for edges, now in ((None, 100.0), ([], None), (None, None)):
            nodes = self._node()
            topology_mod.apply_converter_seen_on(
                nodes,
                {self.MAC: [("device:Switch-A", "Port1", 2500)]},
                {self.MAC},
                edges,
                now,
            )
            attrs = nodes[self.NID]["attrs"]
            self.assertEqual(attrs["converter_seen_on"], self.ROWS)
            self.assertNotIn("converter_seen_at", attrs)
            self.assertNotIn("converter_elsewhere_at", attrs)


class TestUpdateLldpAbsent(unittest.TestCase):
    def _edge(self, src="device:Agg-Switch", dst="device:Edge-Switch",
              port="Port1", via=None, historical=False):
        attrs = {"bridge_port": port}
        if via is not None:
            attrs["via"] = via
        if historical:
            attrs["is_historical"] = True
        return {"kind": "lldp", "src": src, "dst": dst, "attrs": attrs}

    def test_live_edge_on_row_port_resets(self):
        out = topology_mod.update_lldp_absent(
            [self._edge()],
            ["device:Agg-Switch"],
            {("device:Agg-Switch", "Port1")},
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 0]]
        )

    def test_live_edge_without_rows_counts_up(self):
        # A Pass 3 FDB-derived edge shares the key but adds no row port.
        out = topology_mod.update_lldp_absent(
            [self._edge()],
            ["device:Agg-Switch"],
            set(),
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 2]]
        )

    def test_historical_edge_counts_up_despite_rows(self):
        out = topology_mod.update_lldp_absent(
            [self._edge(historical=True)],
            ["device:Agg-Switch"],
            {("device:Agg-Switch", "Port1")},
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 0]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]]
        )

    def test_failed_walk_keeps_count(self):
        out = topology_mod.update_lldp_absent(
            [self._edge(historical=True)],
            [],
            set(),
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]]
        )

    def test_missing_prev_row_starts_at_zero(self):
        out = topology_mod.update_lldp_absent(
            [self._edge()],
            ["device:Agg-Switch"],
            set(),
            [],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]]
        )

    def test_count_capped_at_99(self):
        out = topology_mod.update_lldp_absent(
            [self._edge(historical=True)],
            ["device:Agg-Switch"],
            set(),
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 99]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 99]]
        )

    def test_via_edges_skipped(self):
        out = topology_mod.update_lldp_absent(
            [self._edge(via="media_converter")],
            ["device:Agg-Switch"],
            set(),
            [],
        )
        self.assertEqual(out, [])

    def test_malformed_prev_ignored(self):
        out = topology_mod.update_lldp_absent(
            [self._edge()],
            ["device:Agg-Switch"],
            set(),
            ["bad-row", ["device:Agg-Switch", "Port1"], None,
             ["device:Agg-Switch", "Port1", "device:Edge-Switch",
              "not-a-count"]],
        )
        self.assertEqual(
            out, [["device:Agg-Switch", "Port1", "device:Edge-Switch", 1]]
        )

    def test_edges_without_port_or_device_src_skipped(self):
        edges = [
            {"kind": "lldp", "src": "device:Agg-Switch",
             "dst": "device:Edge-Switch", "attrs": {}},
            {"kind": "lldp", "src": "endpoint:02:00:00:00:00:A1",
             "dst": "device:Agg-Switch",
             "attrs": {"bridge_port": "Port1"}},
            {"kind": "fdb", "src": "endpoint:02:00:00:00:00:A1",
             "dst": "device:Agg-Switch",
             "attrs": {"bridge_port": "Port1"}},
        ]
        out = topology_mod.update_lldp_absent(
            edges, ["device:Agg-Switch"],
            {("device:Agg-Switch", "Port1")}, [],
        )
        self.assertEqual(out, [])

    def test_output_sorted(self):
        edges = [
            self._edge(dst="device:Other-Switch"),
            self._edge(dst="device:Edge-Switch"),
        ]
        out = topology_mod.update_lldp_absent(
            edges, ["device:Agg-Switch"],
            {("device:Agg-Switch", "Port1")}, [],
        )
        self.assertEqual(out, [
            ["device:Agg-Switch", "Port1", "device:Edge-Switch", 0],
            ["device:Agg-Switch", "Port1", "device:Other-Switch", 0],
        ])


class TestConverterSeenOnEndToEnd(unittest.TestCase):
    def _run_fetch(self, with_converter_device: bool):
        conn_mac = topology_mod.dr.CONNECTION_NETWORK_MAC
        oid_base_mac = topology_mod.OID_BASE_MAC
        oid_if_name = topology_mod.OID_IF_NAME
        oid_if_highspeed = "1.3.6.1.2.1.31.1.1.1.15"
        oid_baseports = "1.3.6.1.2.1.17.1.4.1.2"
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
                    if oid == oid_if_highspeed:
                        return [(f"{oid_if_highspeed}.1", "2500")]
                    if oid == oid_baseports:
                        return [(f"{oid_baseports}.1", "1")]
                    if oid == oid_lldp_name:
                        return [(f"{oid_lldp_name}.0.1.1", "Edge-Switch")]
                    if oid == oid_lldp_chassis:
                        return [(f"{oid_lldp_chassis}.0.1.1", "02:00:00:00:00:20")]
                    if oid == oid_lldp_caps:
                        return [(f"{oid_lldp_caps}.0.1.1", b"\x04")]
                    if oid == oid_lldp_loc:
                        return [(f"{oid_lldp_loc}.1", "Port1")]
                    if oid == oid_q_fdb:
                        # Converter MAC behind trunk Port1 (skipped by FDB rule)
                        return [(f"{oid_q_fdb}.1.2.0.0.0.0.161", "1")]
                    if oid == oid_fdb:
                        return []
                    return []
                # Edge-Switch: LLDP walk fails, so it stays out of lldp_ok
                if oid in (oid_lldp_name, oid_lldp_chassis):
                    raise RuntimeError("walk failed")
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

        devices = [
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
        ]
        if with_converter_device:
            devices.append(
                _FakeDevice(
                    "conv_dev",
                    "Converter",
                    {("mac", "02:00:00:00:00:a1")},
                    {("gocoax", "aa1122334455")},
                )
            )
        dev_reg = _FakeDeviceRegistry(devices)

        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(
            side_effect=lambda fn, *args: fn(*args)
        )
        hass.config_entries.async_entries.return_value = [agg_entry, edge_entry]
        hass.config_entries.async_get_entry.return_value = None
        hass.states.async_all.return_value = []
        hass.states.get = lambda eid: None

        mock_store = MagicMock()
        mock_store.async_load = AsyncMock(
            return_value={
                "nodes": {},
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
            patch.object(
                topology_mod.er,
                "async_entries_for_device",
                side_effect=lambda reg, did, include_disabled_entities=False: [],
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
            engine = topology_mod.TopologyEngine(hass, entry_id=None)
            engine.async_sync_device_registry = MagicMock()
            snap = asyncio.run(engine.fetch_topology())
        return snap

    def test_converter_hit_recorded_and_lldp_ok(self):
        snap = self._run_fetch(with_converter_device=True)

        node = snap["graph"]["nodes"].get("endpoint:02:00:00:00:00:A1")
        self.assertIsNotNone(node)
        # Edgeless, as before: the trunk skip still drops the FDB edge.
        self.assertEqual(
            [
                e
                for e in snap["graph"]["edges"]
                if e.get("src") == "endpoint:02:00:00:00:00:A1"
            ],
            [],
        )
        self.assertEqual(
            node["attrs"].get("converter_seen_on"),
            [["device:Agg-Switch", "Port1", 2500]],
        )
        # End to end: the poll writes converter_seen_at, and with no live
        # non-trunk parent edge there is no elsewhere stamp.
        seen_at = node["attrs"].get("converter_seen_at")
        self.assertIsInstance(seen_at, float)
        self.assertNotIn("converter_elsewhere_at", node["attrs"])
        self.assertEqual(snap.get("lldp_ok"), ["device:Agg-Switch"])
        self.assertEqual(
            snap.get("lldp_absent"),
            [["device:Agg-Switch", "Port1", "device:Edge-Switch", 0]],
        )

    def test_stored_edges_identical_without_converter_device(self):
        with_conv = self._run_fetch(with_converter_device=True)
        without_conv = self._run_fetch(with_converter_device=False)
        self.assertEqual(
            with_conv["graph"]["edges"], without_conv["graph"]["edges"]
        )
        node = without_conv["graph"]["nodes"].get("endpoint:02:00:00:00:00:A1")
        self.assertIsNotNone(node)
        self.assertNotIn("converter_seen_on", node["attrs"])


if __name__ == "__main__":
    unittest.main()
