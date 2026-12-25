"""Multi-poll converter sequences through the real fetch_topology.

Shape (placeholders only): one polled switch SW0 with LLDP port 1 -> GW
and port 3 -> two room switches RA and RB (two rows on one local port);
FDB: a client on port 2, converters C0 (near), CA, CB on port 3, and the
room switches' base MACs on port 3 (RA/RB are polled too, so Pass 3 can
link them by FDB when port 3 has no rows). A new engine is built for every
poll, so state crosses polls only through the store (as after an HA
restart). goCoax status is given per step as plain dicts.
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

# Stubs and component imports happen in setUpModule, like the other test
# files: importing topology at module scope would bind it to the wrong HA
# stubs and break test_correlation, which installs its own at import time.
topo = None
mc = None
OIDS = {}
N = None
OK = None
DARK = None


def setUpModule():
    global topo, mc, OIDS, N, OK, DARK
    T._ensure_ha_stubs()
    from custom_components.snmp_network_manager import topology as _topo  # noqa: E402
    from custom_components.snmp_network_manager import media_converter as _mc  # noqa: E402
    topo = _topo
    mc = _mc
    OIDS.update(
        if_name=topo.OID_IF_NAME, hs="1.3.6.1.2.1.31.1.1.1.15", bp="1.3.6.1.2.1.17.1.4.1.2",
        ln=topo.OID_LLDP_REM_SYS_NAME, lc=topo.OID_LLDP_REM_CHASSIS_ID,
        lcap=topo.OID_LLDP_REM_SYS_CAP_ENABLED, lloc=topo.OID_LLDP_LOC_PORT_ID,
        q=topo.OID_Q_FDB_PORT,
    )
    N = topo.normalize_mac
    OK = gc((True, [CA, CB]), (True, [C0, CB]), (True, [C0, CA]))
    DARK = gc()
C0, CA, CB = "02:00:00:00:00:a0", "02:00:00:00:00:a1", "02:00:00:00:00:a2"
CL = "02:00:00:00:00:b1"
RA_MAC, RB_MAC = "02:00:00:00:00:21", "02:00:00:00:00:22"
SW0_MAC, GW_MAC = "02:00:00:00:00:10", "02:00:00:00:00:30"
SW0, RA, RB = "device:sw0", "device:room-a-sw", "device:room-b-sw"
C0N = "endpoint:02:00:00:00:00:A0"
CAN = "endpoint:02:00:00:00:00:A1"
CBN = "endpoint:02:00:00:00:00:A2"
ALL_FDB = [(CL, 2), (C0, 3), (CA, 3), (CB, 3), (RA_MAC, 3), (RB_MAC, 3)]
FDB_NO_ROOMS = [(CL, 2), (C0, 3)]
FDB_NO_A = [(CL, 2), (C0, 3), (CB, 3), (RB_MAC, 3)]
FDB_NO_ROOMSW = [(CL, 2), (C0, 3), (CA, 3), (CB, 3)]


def mac_oid(mac):
    return ".".join(str(int(p, 16)) for p in mac.split(":"))


class SwitchClient:
    def __init__(self, base):
        self.host = None
        self.base = base
        self.fail = False
        self.rows3 = {"a", "b"}
        self.room_port = 3
        self.extra_rooms = []
        self.fdb = list(ALL_FDB) if base == SW0_MAC else []
        self.is_root = base == SW0_MAC

    async def _async_get_one(self, oid):
        if self.fail:
            raise RuntimeError("timeout")
        if oid == topo.OID_BASE_MAC:
            return self.base
        if oid == "1.3.6.1.2.1.1.1.0":
            return "Managed Switch"
        return None

    async def _async_walk(self, oid):
        if self.fail:
            raise RuntimeError("timeout")
        if not self.is_root:
            # A polled room switch with its own small tables, so a test
            # can show a converter live on its plain port.
            if oid == OIDS["if_name"]:
                return [(f"{OIDS['if_name']}.1", "Slot0/1")]
            if oid == OIDS["hs"]:
                return [(f"{OIDS['hs']}.1", "2500")]
            if oid == OIDS["bp"]:
                return [(f"{OIDS['bp']}.1", "1")]
            if oid == OIDS["q"]:
                return [(f"{OIDS['q']}.1.{mac_oid(m)}", str(p)) for m, p in self.fdb]
            return []
        if oid == OIDS["if_name"]:
            return [(f"{OIDS['if_name']}.{i}", f"Slot0/{i}") for i in (1, 2, 3)]
        if oid == OIDS["hs"]:
            return [(f"{OIDS['hs']}.{i}", "2500") for i in (1, 2, 3)]
        if oid == OIDS["bp"]:
            return [(f"{OIDS['bp']}.{i}", str(i)) for i in (1, 2, 3)]
        rows = [(1, 1, "gw", GW_MAC)]
        if "a" in self.rows3:
            rows.append((self.room_port, 1, "room-a-sw", RA_MAC))
        if "b" in self.rows3:
            rows.append((self.room_port, 2, "room-b-sw", RB_MAC))
        for room, port in self.extra_rooms:
            if room == "a":
                rows.append((port, 3, "room-a-sw", RA_MAC))
            elif room == "b":
                rows.append((port, 4, "room-b-sw", RB_MAC))
        if oid == OIDS["ln"]:
            return [(f"{OIDS['ln']}.0.{p}.{i}", n) for p, i, n, _ in rows]
        if oid == OIDS["lc"]:
            return [(f"{OIDS['lc']}.0.{p}.{i}", m) for p, i, _, m in rows]
        if oid == OIDS["lcap"]:
            return [(f"{OIDS['lcap']}.0.{p}.{i}", b"\x04") for p, i, _, m in rows]
        if oid == OIDS["lloc"]:
            return [(f"{OIDS['lloc']}.{i}", f"Slot0/{i}") for i in (1, 2, 3)]
        if oid == OIDS["q"]:
            return [(f"{OIDS['q']}.1.{mac_oid(m)}", str(p)) for m, p in self.fdb]
        return []


def mk_entry(title, client):
    e = MagicMock()
    e.title = title
    e.data = {}
    e.domain = "snmp_switch_manager"
    e.entry_id = "e_" + title
    e.runtime_data = MagicMock(client=client)
    return e


class Dev(T._FakeDevice):
    def __init__(self, *a, area_id=None, **k):
        super().__init__(*a, **k)
        self.area_id = area_id


SUF = {C0: "0000A0", CA: "0000A1", CB: "0000A2"}


def gc(c0=None, ca=None, cb=None):
    """goCoax per converter: None=unreadable, else (link, peers set of mac)."""
    out = {}
    specs = ((C0, "area_n", "c0", c0), (CA, "area_a", "c1", ca),
               (CB, "area_b", "c2", cb))
    for mac, area, did, st in specs:
        if st is None:
            status = {"readable": False, "link": False, "peers": set(), "peer_rates": {}}
        else:
            link, peers = st
            ps = {SUF[p] for p in peers}
            rates = {s: 3500 for s in ps}
            status = {"readable": True, "link": link, "peers": ps,
                        "peer_rates": rates}
        out[N(mac)] = {"device_id": did, "area_id": area, "domain": "gocoax", "status": status}
    return {"converters": out,
            "switch_areas": {SW0: {"area_n"}, RA: {"area_a"}, RB: {"area_b"}, "device:gw": set()}}


class Harness:
    """Fresh switches, registries and store per test; polls run for real."""

    def __init__(self):
        self.sw0 = SwitchClient(SW0_MAC)
        self.ra = SwitchClient(RA_MAC)
        self.rb = SwitchClient(RB_MAC)
        self.entries = [mk_entry("sw0", self.sw0),
                        mk_entry("room-a-sw", self.ra),
                        mk_entry("room-b-sw", self.rb)]
        devices = [
            Dev("c0", "Conv 0", {("mac", C0)}, {("gocoax", "c0")}, area_id="area_n"),
            Dev("c1", "Conv A", {("mac", CA)}, {("gocoax", "c1")}, area_id="area_a"),
            Dev("c2", "Conv B", {("mac", CB)}, {("gocoax", "c2")}, area_id="area_b"),
        ]
        self.dev_reg = T._FakeDeviceRegistry(devices)
        self.dev_reg.async_get = lambda did: next((d for d in devices if d.id == did), None)
        by_mac = {topo.normalize_mac(m): d for d in devices for t, m in d.connections}
        self.by_mac = by_mac
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
        self.hass.config_entries.async_entries.return_value = self.entries
        self.hass.config_entries.async_get_entry.return_value = None
        self.hass.states.async_all.return_value = []
        self.hass.states.get = lambda eid: None
        self.saved = {"data": {"nodes": {}, "last_snapshot": {"graph": {"nodes": {}, "edges": []}}}}
        self.store = MagicMock()
        self.store.async_load = AsyncMock(side_effect=lambda: copy.deepcopy(self.saved["data"]))

        async def _save(d):
            self.saved["data"] = copy.deepcopy(d)

        self.store.async_save = AsyncMock(side_effect=_save)

    def correlate(self, _h, mac, ip, name):
        return self.by_mac.get(topo.normalize_mac(mac))

    def poll(self, rows3=("a", "b"), fdb=None, fail=False, room_port=3,
             extra_rooms=None, ra_fdb=None):
        self.sw0.rows3 = set(rows3)
        self.sw0.room_port = room_port
        self.sw0.extra_rooms = list(extra_rooms or [])
        self.sw0.fdb = list(ALL_FDB if fdb is None else fdb)
        self.ra.fdb = list(ra_fdb or [])
        for c in (self.sw0, self.ra, self.rb):
            c.fail = fail
        with (
            patch.object(topo, "Store", return_value=self.store),
            patch.object(topo.dr, "async_get", return_value=self.dev_reg),
            patch.object(topo.er, "async_entries_for_device", side_effect=lambda *a, **k: []),
            patch.object(topo, "read_local_arp", return_value={}),
            patch.object(topo, "find_correlated_device", side_effect=self.correlate),
        ):
            eng = topo.TopologyEngine(self.hass, entry_id=None)
            eng.async_sync_device_registry = MagicMock()
            return asyncio.run(eng.fetch_topology())


def analyze(snap, inputs):
    """Split one poll's stored snapshot and map view into plain asserts."""
    g = snap["graph"]
    conv = [C0N, CAN, CBN]
    stored_conv = {
        e["src"]: bool(e["attrs"].get("is_historical"))
        for e in g["edges"]
        if e.get("kind") == "fdb" and e["src"] in conv and e["dst"] == SW0
    }
    conv_edges = sorted(
        (e.get("src"), (e.get("attrs", {}) or {}).get("bridge_port"),
         bool((e.get("attrs", {}) or {}).get("is_historical")))
        for e in g["edges"]
        if e.get("src") in conv
    )
    stamps = {
        nid: {
            key: n["attrs"].get(key)
            for key in ("converter_seen_on", "converter_seen_at",
                        "converter_elsewhere_at")
        }
        for nid, n in g["nodes"].items() if nid in conv
    }
    counts = {r[2]: r[3] for r in snap.get("lldp_absent", []) if r[1] == "Slot0/3"}
    v = mc.build_view(copy.deepcopy(snap), inputs, True)
    vg = v["graph"]["edges"]
    seg = any((e.get("attrs") or {}).get("via") == "media_converter" for e in vg)
    direct = sorted(e["dst"] for e in vg if e["kind"] == "lldp"
                      and e["src"] == SW0 and e["dst"] in (RA, RB))
    leak = sorted(e["src"] for e in vg if e["src"] in conv
                    and e["dst"] == SW0
                    and not (e.get("attrs") or {}).get("via"))
    offline = {nid for nid, n in v["graph"]["nodes"].items()
                 if (n["attrs"].get("path_note") or "").startswith("offline")}
    notes = {}
    for nid, n in v["graph"]["nodes"].items():
        if n["attrs"].get("path_note"):
            notes[nid] = (n["attrs"].get("state"), n["attrs"].get("path_note"))
    return {"stored_conv": stored_conv, "counts": counts, "seg": seg,
            "direct": direct, "leak": leak, "offline": offline,
            "notes": notes, "view": v, "stamps": stamps,
            "conv_edges": conv_edges,
            "absent": list(snap.get("lldp_absent", []))}


class SequencesBase(unittest.TestCase):
    def setUp(self):
        self.h = Harness()

    def check(self, snap, inputs, seg=True, direct=(), leak=(), offline=frozenset(),
              counts=None, stored_conv=None):
        rep = analyze(snap, inputs)
        self.assertTrue(rep["seg"] == seg, f"seg={rep['seg']}")
        self.assertEqual(rep["direct"], sorted(direct))
        self.assertEqual(rep["leak"], sorted(leak))
        self.assertEqual(rep["offline"], set(offline))
        if counts is not None:
            self.assertEqual(rep["counts"], counts)
        if stored_conv is not None:
            self.assertEqual(rep["stored_conv"], stored_conv)
        return rep


class TestB1Window(SequencesBase):
    """One poll with no LLDP rows on port 3, everything healthy."""

    def test_window(self):
        rep = self.check(self.h.poll(), OK, counts={RA: 0, RB: 0}, stored_conv={})
        snap = self.h.poll(rows3=())
        rep = self.check(snap, OK, counts={RA: 1, RB: 1}, offline=frozenset())
        # The stored layer writes live converter edges; the view hides them.
        self.assertEqual(len(rep["stored_conv"]), 3)
        self.assertFalse(any(rep["stored_conv"].values()))
        rep = self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # Historical restore keeps the old edges; they still prove members.
        self.assertEqual(len(rep["stored_conv"]), 3)
        self.assertTrue(all(rep["stored_conv"].values()))
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestReboot(SequencesBase):
    """Switch reboots: walks fail, then one good poll with empty tables."""

    def test_reboot(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # Rebooting: the walk fails, counts are kept, the map is unknown.
        self.check(self.h.poll(fail=True), DARK, counts={RA: 0, RB: 0}, offline=frozenset())
        # First good poll: empty LLDP, partial FDB, goCoax dark. Present.
        rep = self.check(
            self.h.poll(rows3=(), fdb=[(C0, 3), (CA, 3)]), DARK,
            counts={RA: 1, RB: 1}, offline=frozenset(),
        )
        self.assertEqual(rep["notes"].get(C0N), ("up", "status not readable"))
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})

    def test_reboot_slow_limit(self):
        """Two good polls with no rows while goCoax is dark: shown as row 3."""
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        rep = self.check(
            self.h.poll(rows3=()), DARK, counts={RA: 2, RB: 2},
            offline={RA, RB, CAN, CBN},
        )
        self.assertNotIn(C0N, rep["notes"])
        # goCoax back while LLDP is still empty: recovery without a poll.
        self.check(self.h.poll(rows3=()), OK, counts={RA: 3, RB: 3}, offline=frozenset())
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestRow03(SequencesBase):
    """Near adapter dead: all goCoax dark, LLDP rows go after the TTL."""

    def test_row03_near_adapter_dead(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # Onset: the TTL has not expired, rows still there.
        rep = self.check(self.h.poll(), DARK, counts={RA: 0, RB: 0}, offline=frozenset())
        self.assertEqual(rep["notes"].get(C0N), ("up", "status not readable"))
        # First miss: FDB not aged yet, still present.
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        # Second miss: gone, everything behind the near side is offline.
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 2, RB: 2}, offline={RA, RB, CAN, CBN})
        self.check(self.h.poll(rows3=(), fdb=[(CL, 2)]), DARK, counts={RA: 3, RB: 3},
                    offline={RA, RB, CAN, CBN})
        # Recovery: the adapter is up and the FDB is back before LLDP.
        self.check(self.h.poll(rows3=()), OK, offline=frozenset())
        self.check(self.h.poll(rows3=()), DARK, offline={RA, RB, CAN, CBN})
        self.check(self.h.poll(), DARK, counts={RA: 0, RB: 0}, offline=frozenset())
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestRow04(SequencesBase):
    """Room A adapter dead: near and room B readable, neither lists room A."""

    def test_row04_far_adapter_dead(self):
        dead = gc((True, [CB]), None, (True, [C0]))
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        rep = self.check(self.h.poll(), dead, counts={RA: 0, RB: 0}, offline=frozenset())
        self.assertEqual(rep["notes"].get(CAN), ("up", "status not readable"))
        self.check(self.h.poll(rows3=("b",)), dead, counts={RA: 1, RB: 0}, offline=frozenset())
        # The room and its cause adapter go down; the cause itself carries
        # no "offline: behind" note, so only the room shows in offline.
        rep = self.check(self.h.poll(rows3=("b",)), dead, counts={RA: 2, RB: 0}, offline={RA})
        self.assertEqual(rep["view"]["graph"]["nodes"][CAN]["attrs"].get("state"), "down")
        self.check(self.h.poll(rows3=("b",), fdb=FDB_NO_A), dead,
                   counts={RA: 3, RB: 0}, offline={RA})
        # Row 5: goCoax dark everywhere too; the LLDP count alone proves it.
        self.check(self.h.poll(rows3=("b",), fdb=FDB_NO_A), DARK,
                   counts={RA: 4, RB: 0}, offline={RA})
        # Recovery: room A readable again while its row is still missing.
        self.check(self.h.poll(rows3=("b",)), OK, offline=frozenset())
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestRow11(SequencesBase):
    """Coax cut at the near side: near readable, link off, no peers."""

    def test_row11_coax_cut_at_near_side(self):
        cut = gc((False, []), None, None)
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        rep = self.check(self.h.poll(), cut, counts={RA: 0, RB: 0}, offline=frozenset())
        self.assertEqual(rep["notes"].get(CAN), ("up", "status not readable"))
        self.check(self.h.poll(rows3=()), cut, counts={RA: 1, RB: 1}, offline=frozenset())
        rep = self.check(self.h.poll(rows3=()), cut,
                         counts={RA: 2, RB: 2},
                         offline={RA, RB, CAN, CBN})
        self.assertEqual(rep["notes"].get(C0N), ("up", "coax link down"))
        self.check(self.h.poll(rows3=(), fdb=FDB_NO_ROOMS), cut, counts={RA: 3, RB: 3},
                    offline={RA, RB, CAN, CBN})
        self.check(self.h.poll(rows3=()), OK, offline=frozenset())
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestRow12(SequencesBase):
    """Both room switches off, adapters fine: never a path outage."""

    def test_row12_switches_off(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # Room switch MACs still in the FDB on the polled switch: Pass 3 adds
        # live edges, which must not reset the missed-row counts.
        self.check(self.h.poll(rows3=()), OK, counts={RA: 1, RB: 1}, offline=frozenset())
        self.check(self.h.poll(rows3=()), OK, counts={RA: 2, RB: 2}, offline=frozenset())
        self.check(self.h.poll(rows3=(), fdb=FDB_NO_ROOMSW), OK, counts={RA: 3, RB: 3},
                    offline=frozenset())
        # Known limit: with goCoax dark too it looks like row 3.
        self.check(self.h.poll(rows3=(), fdb=FDB_NO_ROOMSW), DARK, offline={RA, RB, CAN, CBN})
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})


class TestN3Pass3(SequencesBase):
    """Rows gone but room switch MACs still in FDB: the Pass 3 live edge
    must not hide the outage past the second missed walk."""

    def test_pass3_edge_does_not_reset_counts(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        live_lldp = [e for e in self.h.saved["data"]["last_snapshot"]["graph"]["edges"]
                     if e.get("kind") == "lldp" and e.get("src") == SW0 and e.get("dst") == RA]
        self.assertTrue(live_lldp)
        self.assertFalse(any(e["attrs"].get("is_historical") for e in live_lldp))
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 2, RB: 2}, offline={RA, RB, CAN, CBN})


class TestWalkFail(SequencesBase):
    """Failed walks never count; counts survive and resume."""

    def test_walk_failures_keep_counts(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(rows3=()), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        self.check(self.h.poll(fail=True), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        self.check(self.h.poll(fail=True), DARK, counts={RA: 1, RB: 1}, offline=frozenset())
        self.check(self.h.poll(), DARK, counts={RA: 0, RB: 0}, offline=frozenset())


class TestPartialWalk(SequencesBase):
    """One partial walk drops room A for a single poll: never an outage."""

    def test_partial_walk(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(rows3=("b",)), DARK, counts={RA: 1, RB: 0}, offline=frozenset())
        self.check(self.h.poll(), DARK, counts={RA: 0, RB: 0}, offline=frozenset())


class TestUpgrade(SequencesBase):
    """A store written before this change: converter edges but no counts."""

    def test_upgrade(self):
        self.h.poll(rows3=())
        self.h.poll()
        for nid, n in self.h.saved["data"]["last_snapshot"]["graph"]["nodes"].items():
            n["attrs"].pop("converter_seen_on", None)
        for nid, n in self.h.saved["data"]["nodes"].items():
            n["attrs"].pop("converter_seen_on", None)
        self.h.saved["data"]["last_snapshot"].pop("lldp_absent", None)
        self.h.saved["data"]["last_snapshot"].pop("lldp_ok", None)
        old = copy.deepcopy(self.h.saved["data"]["last_snapshot"])
        # The card before the first new poll draws the path from the old
        # trunk edges, and reads every room as present.
        self.check(old, OK, offline=frozenset())
        snap = self.h.poll()
        self.check(snap, OK, counts={RA: 0, RB: 0}, offline=frozenset())
        for nid in (C0N, CAN, CBN):
            self.assertEqual(len(snap["graph"]["nodes"][nid]["attrs"]["converter_seen_on"]), 1)
        self.check(self.h.poll(), DARK, counts={RA: 0, RB: 0}, offline=frozenset())


class TestTwoNeighbourEndToEnd(SequencesBase):
    """One poll draws exactly the path edges for both rooms."""

    def test_one_poll_draws_path(self):
        snap = self.h.poll()
        rep = self.check(snap, OK, counts={RA: 0, RB: 0}, offline=frozenset())
        vg = rep["view"]["graph"]["edges"]
        path = {(e.get("kind"), e.get("src"), e.get("dst")) for e in vg
                if (e.get("attrs") or {}).get("via") == "media_converter"}
        self.assertEqual(path, {
            ("fdb", C0N, SW0),
            ("fdb", CAN, C0N),
            ("fdb", CBN, C0N),
            ("lldp", CAN, RA),
            ("lldp", CBN, RB),
        })
        by_key = {(e.get("kind"), e.get("src"), e.get("dst")): e for e in vg}
        near = by_key[("fdb", C0N, SW0)]["attrs"]
        self.assertEqual(near["bridge_port"], "Slot0/3")
        seen_on = snap["graph"]["nodes"][C0N]["attrs"]["converter_seen_on"]
        self.assertEqual(near["speed"], seen_on[0][2])
        for key in (("fdb", CAN, C0N), ("fdb", CBN, C0N)):
            attrs = by_key[key]["attrs"]
            self.assertEqual(attrs["bridge_port"], "Coax")
            self.assertEqual(attrs["link"], "coax")
            self.assertEqual(attrs["phy_rate"], 3500)


P2 = "Slot0/2"
ALL_FDB_P2 = [(CL, 2), (C0, 2), (CA, 2), (CB, 2), (RA_MAC, 2), (RB_MAC, 2)]
EARLY_FDB = [(CL, 2), (C0, 2), (CA, 2), (CB, 2), (RA_MAC, 3), (RB_MAC, 3)]
DIRECT_A_FDB = [(CL, 2), (CA, 2), (C0, 3), (CB, 3), (RB_MAC, 3)]
DARK_A_FDB = [(CL, 2), (C0, 3), (CB, 3), (RB_MAC, 3)]


def path_keys(view):
    return {
        (e.get("kind"), e.get("src"), e.get("dst"))
        for e in view["graph"]["edges"]
        if (e.get("attrs", {}) or {}).get("via") == "media_converter"
    }


def via_edges(view):
    return [
        e for e in view["graph"]["edges"]
        if (e.get("attrs", {}) or {}).get("via") == "media_converter"
    ]


def absent_on(rep, port):
    return {r[2]: r[3] for r in rep["absent"] if r[1] == port}


class TestNearMoveAfterWindow(SequencesBase):
    """Move 1: the near converter and the rooms move to another port."""

    def test_near_move_after_window(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0},
                   stored_conv={})
        self.check(self.h.poll(rows3=()), OK, counts={RA: 1, RB: 1},
                   offline=frozenset())
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # The cable moves to port 2: rows and trunk hits follow, the
        # old port-3 edges stay stored as historical. The path is back
        # on the new trunk at that poll.
        rep = self.check(
            self.h.poll(rows3=("a", "b"), room_port=2, fdb=ALL_FDB_P2),
            OK, offline=frozenset(),
        )
        self.assertEqual(
            [r[:2] for r in rep["stamps"][C0N]["converter_seen_on"]],
            [[SW0, P2]],
        )
        self.assertIsInstance(
            rep["stamps"][C0N]["converter_seen_at"], float
        )
        self.assertIsNone(
            rep["stamps"][C0N]["converter_elsewhere_at"]
        )
        self.assertIn((C0N, "Slot0/3", True), rep["conv_edges"])
        near = [
            e for e in via_edges(rep["view"])
            if e.get("kind") == "fdb" and e.get("src") == C0N
        ]
        self.assertEqual(len(near), 1)
        self.assertEqual(near[0]["attrs"]["bridge_port"], P2)
        self.assertEqual(absent_on(rep, P2), {RA: 0, RB: 0})
        # A failed walk keeps the path; then a normal poll on the port.
        rep = self.check(
            self.h.poll(fail=True), DARK, offline=frozenset()
        )
        self.assertTrue(rep["seg"])
        rep = self.check(
            self.h.poll(room_port=2, fdb=ALL_FDB_P2), OK,
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        self.assertEqual(absent_on(rep, P2), {RA: 0, RB: 0})


class TestNearMoveWithOverlap(SequencesBase):
    """Move 1 with overlap: FDB first, then rows on both ports at once."""

    def test_near_move_with_overlap(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(self.h.poll(rows3=()), OK, counts={RA: 1, RB: 1})
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # The converters show up on port 2 while the rows are still on
        # port 3: live plain edges, ambiguous, so the map falls back to
        # the direct lines with no outage and no wrong parent.
        rep = self.check(
            self.h.poll(fdb=EARLY_FDB), OK, seg=False, direct=[RA, RB],
            leak=[C0N, CAN, CBN], offline=frozenset(),
        )
        self.assertEqual(via_edges(rep["view"]), [])
        # TTL overlap: rows on both ports. Each room has two parents,
        # so no pair proves itself; still no outage, still no path.
        rep = analyze(
            self.h.poll(fdb=ALL_FDB_P2, extra_rooms=[("a", 2), ("b", 2)]),
            OK,
        )
        self.assertFalse(rep["seg"], f"seg={rep['seg']}")
        self.assertEqual(set(rep["direct"]), {RA, RB})
        self.assertEqual(via_edges(rep["view"]), [])
        self.assertEqual(rep["offline"], set())
        # First poll with rows on the new port only: the path is back.
        rep = self.check(
            self.h.poll(room_port=2, fdb=ALL_FDB_P2), OK,
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        self.assertEqual(absent_on(rep, P2), {RA: 0, RB: 0})


class TestFarDirectThenBack(SequencesBase):
    """Move 2: a far converter plugged straight into a switch port."""

    def _seed_seen(self, nid, value):
        scopes = (
            self.h.saved["data"]["nodes"],
            self.h.saved["data"]["last_snapshot"]["graph"]["nodes"],
        )
        for scope in scopes:
            node = scope.get(nid)
            if node is not None:
                node["attrs"]["converter_seen_at"] = value

    def test_far_direct_then_back(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self._seed_seen(CAN, 100.0)
        # CA on a plain port with its room's row gone: a live parent
        # edge elsewhere, so it is not a member; B stays paired.
        rep = self.check(
            self.h.poll(rows3=("b",), fdb=DIRECT_A_FDB), OK,
            direct=[RA], leak=[CAN], counts={RA: 1, RB: 0},
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        stamps = rep["stamps"][CAN]
        self.assertEqual(stamps["converter_seen_at"], 100.0)
        self.assertGreater(stamps["converter_elsewhere_at"], 100.0)
        # The row stays gone: A is gone but never cut, because its
        # converter is not a member; the other room is still drawn.
        rep = self.check(
            self.h.poll(rows3=("b",), fdb=DIRECT_A_FDB), OK,
            direct=[RA], leak=[CAN], counts={RA: 2, RB: 0},
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        # Back behind the coax: row and trunk hit return, A pairs again
        # at that poll.
        rep = self.check(
            self.h.poll(), OK, counts={RA: 0, RB: 0}, offline=frozenset()
        )
        self.assertIn(("lldp", CAN, RA), path_keys(rep["view"]))
        stamps = rep["stamps"][CAN]
        self.assertGreater(
            stamps["converter_seen_at"], stamps["converter_elsewhere_at"]
        )


class TestFarDirectThenDark(SequencesBase):
    """Move 2, then dark: the converter's last place stays the port."""

    def test_far_direct_then_dark(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        rep = self.check(
            self.h.poll(rows3=("b",), fdb=DIRECT_A_FDB), OK,
            direct=[RA], leak=[CAN], counts={RA: 1, RB: 0},
            offline=frozenset(),
        )
        stamps = rep["stamps"][CAN]
        self.assertGreater(
            stamps["converter_elsewhere_at"], stamps["converter_seen_at"]
        )
        # CA goes dark: no hits anywhere, so its stamps are kept and
        # its last place is the plain port. Not a member; B is drawn.
        rep = self.check(
            self.h.poll(rows3=("b",), fdb=DARK_A_FDB), OK,
            direct=[RA], leak=[CAN], counts={RA: 2, RB: 0},
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        stamps = rep["stamps"][CAN]
        self.assertGreater(
            stamps["converter_elsewhere_at"], stamps["converter_seen_at"]
        )
        rep = self.check(
            self.h.poll(rows3=("b",), fdb=DARK_A_FDB), OK,
            direct=[RA], leak=[CAN], offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        self.assertNotIn(("lldp", CAN, RA), path_keys(rep["view"]))


class TestUpgradeWithOldEdge(SequencesBase):
    """A pre-0.1.16 store with a historical non-own converter edge."""

    def test_upgrade_with_old_edge(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # A window first, so the store holds a historical non-own edge
        # on the old port after the move.
        self.check(self.h.poll(rows3=()), OK, counts={RA: 1, RB: 1})
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        self.check(
            self.h.poll(room_port=2, fdb=ALL_FDB_P2), OK,
            offline=frozenset(),
        )
        # Strip the stamps: rows stay 3-element, as a 0.1.15 store has.
        for scope in (
            self.h.saved["data"]["nodes"],
            self.h.saved["data"]["last_snapshot"]["graph"]["nodes"],
        ):
            for nid in (C0N, CAN, CBN):
                scope[nid]["attrs"].pop("converter_seen_at", None)
                scope[nid]["attrs"].pop("converter_elsewhere_at", None)
        self.assertIn(
            (C0N, "Slot0/3", True),
            analyze(self.h.saved["data"]["last_snapshot"], OK)[
                "conv_edges"
            ],
        )
        old = copy.deepcopy(self.h.saved["data"]["last_snapshot"])
        # The card before the first new poll: the 0.1.15 result.
        rep = analyze(old, OK)
        self.assertFalse(rep["seg"])
        self.assertEqual(sorted(rep["direct"]), [RA, RB])
        # First new poll: stamps are written, the old edge is
        # outranked, and the path is drawn.
        rep = self.check(
            self.h.poll(room_port=2, fdb=ALL_FDB_P2), OK,
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        for nid in (C0N, CAN, CBN):
            self.assertIsInstance(
                rep["stamps"][nid]["converter_seen_at"], float
            )


class TestSeenTwiceSamePoll(SequencesBase):
    """A converter on the trunk and live on another switch's port."""

    def test_seen_twice_same_poll(self):
        self.check(self.h.poll(), OK, counts={RA: 0, RB: 0})
        # CA is on the trunk and live on room-a-sw's plain port in the
        # same poll: ambiguous, so it is not a member, while B pairs.
        rep = self.check(
            self.h.poll(ra_fdb=[(CA, 1)]), OK, direct=[RA],
            offline=frozenset(),
        )
        self.assertTrue(rep["seg"])
        via = path_keys(rep["view"])
        self.assertNotIn(("fdb", CAN, C0N), via)
        self.assertNotIn(("lldp", CAN, RA), via)
        stamps = rep["stamps"][CAN]
        self.assertEqual(
            stamps["converter_elsewhere_at"], stamps["converter_seen_at"]
        )


class TestPortCompareCaseInsensitive(SequencesBase):
    """The own-trunk-edge port compare strips spaces, ignores case."""

    def _snapshot(self, c0_port):
        nodes = {
            C0N: {
                "kind": "endpoint",
                "attrs": {
                    "mac": C0, "name": "Conv 0", "state": "up",
                    "converter_seen_on": [],
                },
            },
            CAN: {
                "kind": "endpoint",
                "attrs": {
                    "mac": CA, "name": "Conv A", "state": "up",
                    "converter_seen_on": [[SW0, "Slot0/3", 2500]],
                },
            },
            SW0: {"kind": "device",
                  "attrs": {"name": "sw0", "state": "up"}},
            RA: {"kind": "device",
                 "attrs": {"name": "room-a-sw", "state": "up"}},
        }
        edges = [
            {"kind": "lldp", "src": SW0, "dst": RA,
             "attrs": {"bridge_port": "Slot0/3",
                       "port_name": "Slot0/3"}},
            {"kind": "fdb", "src": C0N, "dst": SW0,
             "attrs": {"bridge_port": c0_port}},
            {"kind": "fdb", "src": CAN, "dst": SW0,
             "attrs": {"bridge_port": "Slot0/3"}},
        ]
        return {
            "graph": {"nodes": nodes, "edges": edges},
            "lldp_ok": [SW0],
            "lldp_absent": [[SW0, "Slot0/3", RA, 0]],
        }

    def test_port_compare_case_insensitive(self):
        for port in (" slot0/3 ", "SLOT0/3", "Slot0/3"):
            rep = analyze(self._snapshot(port), OK)
            self.assertTrue(rep["seg"], port)
            near = [
                e for e in via_edges(rep["view"])
                if e.get("kind") == "fdb" and e.get("src") == C0N
            ]
            self.assertEqual(len(near), 1)
            self.assertEqual(near[0]["attrs"]["bridge_port"], "Slot0/3")


if __name__ == "__main__":
    unittest.main()

