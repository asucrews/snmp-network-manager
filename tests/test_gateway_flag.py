"""A failed SNMP poll keeps a switch's gateway flag (unknown, not "no").

Shape (placeholders only): one polled switch with controllable SNMP
inputs, on a seeded store. A new engine is built for every poll, so
state crosses polls only through the store (as after an HA restart).
"""

import asyncio
import copy
import os
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

import test_converter_seen_on as T  # noqa: E402

topo = None


def setUpModule():
    global topo
    T._ensure_ha_stubs()
    from custom_components.snmp_network_manager import topology as _topo  # noqa: E402

    topo = _topo


class SwitchClient:
    def __init__(self):
        self.host = None
        self.fail = False
        self.sys_descr = "Managed Device"
        self.ip_addrs = []
        self.ip_forwarding = "2"

    async def _async_get_one(self, oid):
        if self.fail:
            raise RuntimeError("timeout")
        if oid == topo.OID_BASE_MAC:
            return "02:00:00:00:00:10"
        if oid == "1.3.6.1.2.1.1.1.0":
            return self.sys_descr
        if oid == "1.3.6.1.2.1.4.1.0":
            return self.ip_forwarding
        return None

    async def _async_walk(self, oid):
        if self.fail:
            raise RuntimeError("timeout")
        if oid == "1.3.6.1.2.1.4.20.1.1":
            return list(self.ip_addrs)
        if oid == topo.OID_IF_NAME:
            return [(f"{topo.OID_IF_NAME}.1", "Port1")]
        return []


class Harness:
    """One switch, controllable SNMP, seeded store, real fetch_topology."""

    def __init__(self, title, stored_gateway=False):
        self.title = title
        self.client = SwitchClient()
        self.entry = MagicMock()
        self.entry.title = title
        self.entry.data = {}
        self.entry.runtime_data = MagicMock(client=self.client)
        self.dev_reg = T._FakeDeviceRegistry([])
        self.dev_reg.async_get = lambda did: None
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(
            side_effect=lambda fn, *a: fn(*a)
        )
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_get_entry.return_value = None
        self.hass.states.async_all.return_value = []
        self.hass.states.get = lambda eid: None
        stored_nodes = {}
        if stored_gateway:
            stored_nodes[f"device:{title}"] = {
                "kind": "device",
                "attrs": {
                    "name": title,
                    "ip": "Unknown",
                    "is_gateway": True,
                    "state": "down",
                },
            }
        self.saved = {
            "data": {
                "nodes": stored_nodes,
                "last_snapshot": {"graph": {"nodes": {}, "edges": []}},
            }
        }
        self.store = MagicMock()
        self.store.async_load = AsyncMock(
            side_effect=lambda: copy.deepcopy(self.saved["data"])
        )

        async def _save(d):
            self.saved["data"] = copy.deepcopy(d)

        self.store.async_save = AsyncMock(side_effect=_save)

    def poll(self):
        with (
            patch.object(topo, "Store", return_value=self.store),
            patch.object(topo.dr, "async_get", return_value=self.dev_reg),
            patch.object(
                topo.er,
                "async_entries_for_device",
                side_effect=lambda *a, **k: [],
            ),
            patch.object(topo, "read_local_arp", return_value={}),
            patch.object(topo, "find_correlated_device", return_value=None),
        ):
            eng = topo.TopologyEngine(self.hass, entry_id=None)
            eng.async_sync_device_registry = MagicMock()
            return asyncio.run(eng.fetch_topology())


class TestGatewayFlagKept(unittest.TestCase):
    def _flag(self, snap, title):
        return snap["graph"]["nodes"][f"device:{title}"]["attrs"].get(
            "is_gateway"
        )

    def test_failed_poll_keeps_stored_gateway(self):
        h = Harness("edge-gw", stored_gateway=True)
        h.client.fail = True
        self.assertTrue(self._flag(h.poll(), "edge-gw"))

    def test_good_poll_without_evidence_clears(self):
        h = Harness("edge-gw", stored_gateway=True)
        self.assertFalse(self._flag(h.poll(), "edge-gw"))

    def test_failed_poll_without_stored_stays_false(self):
        h = Harness("edge-gw", stored_gateway=False)
        h.client.fail = True
        self.assertFalse(self._flag(h.poll(), "edge-gw"))

    def test_switch_override_still_wins(self):
        h = Harness("core-switch", stored_gateway=True)
        h.client.fail = True
        self.assertFalse(self._flag(h.poll(), "core-switch"))


class TestGatewayWholeWordName(unittest.TestCase):
    """The gateway name rule matches whole words only: the brand "Firewalla"
    contains "firewall" but is not a gateway by name. A box that is really a
    gateway (SNMP ip_forwarding) keeps its flag whatever it is called."""

    def _flag(self, snap, title):
        return snap["graph"]["nodes"][f"device:{title}"]["attrs"].get(
            "is_gateway"
        )

    def test_firewall_still_matches_by_name(self):
        h = Harness("Firewall 1")
        self.assertTrue(self._flag(h.poll(), "Firewall 1"))

    def test_firewalla_only_name_does_not_match(self):
        h = Harness("Firewalla Box 1")
        self.assertFalse(self._flag(h.poll(), "Firewalla Box 1"))

    def test_ap_named_like_firewall_brand_does_not_match(self):
        h = Harness("Access Point Firewalla AP7 1")
        self.assertFalse(self._flag(h.poll(), "Access Point Firewalla AP7 1"))

    def test_firewalla_box_stays_gateway_via_ip_forwarding(self):
        h = Harness("Firewalla Box 1")
        h.client.ip_forwarding = "1"
        self.assertTrue(self._flag(h.poll(), "Firewalla Box 1"))

    def test_router_and_gateway_still_match_by_name(self):
        for title in ("Router 1", "Gateway 2"):
            h = Harness(title)
            self.assertTrue(self._flag(h.poll(), title))


if __name__ == "__main__":
    unittest.main()
