"""Media converter (pass-through) helpers for SNMP Network Manager.

A media converter (such as a goCoax coax adapter) is an in-line,
pass-through device with a management IP. It is never classified as a
switch, router, gateway or AP, and the stored topology keeps the SNMP
truth: no path edge is ever stored. The view built at ``get_topology``
time draws the converter segments from the stored data.

This module imports nothing from Home Assistant so the pure view logic
stays testable with plain dicts.
"""

import collections.abc
import re

MEDIA_CONVERTER_DOMAINS = frozenset({"gocoax"})

# A room counts as gone only after this many successful walks in a row
# without its LLDP row. One empty or partial walk never takes a room
# offline; a failed walk is "unknown" and doesn't move the count.
LLDP_ABSENT_POLLS = 2


def _normalize_mac(mac) -> str:
    """Normalize a MAC address by stripping delimiters and uppercasing."""
    if mac is None or isinstance(mac, bool):
        return ""
    s = str(mac).strip()
    if not s:
        return ""
    return s.replace(":", "").replace("-", "").upper()


def get_media_converter_macs(dev_reg) -> set:
    """Return normalized MACs of ``mac`` connections on converter devices.

    A device counts when any of its identifier domains is in
    ``MEDIA_CONVERTER_DOMAINS``. One pass over ``dev_reg.devices``.
    """
    macs: set = set()
    # Direct iteration: on current HA ``dev_reg.devices`` is a view whose
    # iteration yields entries, while mapping access on it is deprecated.
    devices = getattr(dev_reg, "devices", None) or []
    for dev in devices:
        identifiers = getattr(dev, "identifiers", None) or []
        identified = False
        for ident in identifiers:
            try:
                domain = ident[0] if len(ident) >= 1 else None
            except TypeError:
                continue
            if domain in MEDIA_CONVERTER_DOMAINS:
                identified = True
                break
        if not identified:
            continue
        connections = getattr(dev, "connections", None) or []
        for conn in connections:
            try:
                if len(conn) < 2:
                    continue
                c_type, c_val = conn[0], conn[1]
            except TypeError:
                continue
            if c_type != "mac" or c_val is None:
                continue
            norm = _normalize_mac(c_val)
            if norm:
                macs.add(norm)
    return macs


def _iter_devices(dev_reg):
    """Yield device entries from a real or stub device registry."""
    # Direct iteration: on current HA ``dev_reg.devices`` is a view whose
    # iteration yields entries, while mapping access on it is deprecated,
    # so never probe or use it as a mapping here.
    devices = getattr(dev_reg, "devices", None)
    if devices is None:
        return []
    if isinstance(devices, dict):
        return list(devices.values())
    return list(devices)


def _entries_for_device(ent_reg, device_id):
    """Return registry entries for a device from a real or stub registry."""
    if ent_reg is None or not device_id:
        return []
    entities = getattr(ent_reg, "entities", None)
    if entities is None:
        return []
    getter = getattr(entities, "get_entries_for_device_id", None)
    if callable(getter):
        # Real EntityRegistryItems path: iterating ``entities`` yields keys,
        # so the indexed lookup is the only correct one. It excludes disabled
        # entities by default, which is what the status readers want.
        try:
            return list(getter(device_id) or [])
        except Exception:
            return []
    if isinstance(entities, collections.abc.Mapping):
        values = entities.values()
    else:
        values = entities
    return [
        entry
        for entry in values
        if getattr(entry, "device_id", None) == device_id
        and not getattr(entry, "disabled_by", None)
    ]


def _device_area(dev) -> str | None:
    area = getattr(dev, "area_id", None)
    if area is None or (isinstance(area, bool)):
        return None
    area = str(area).strip()
    return area or None


def _converter_domain(dev) -> str | None:
    for ident in getattr(dev, "identifiers", None) or []:
        try:
            domain = ident[0] if len(ident) >= 1 else None
        except TypeError:
            continue
        if domain in MEDIA_CONVERTER_DOMAINS:
            return domain
    return None


def _mac_connections(dev) -> set:
    macs: set = set()
    for conn in getattr(dev, "connections", None) or []:
        try:
            if len(conn) < 2:
                continue
            c_type, c_val = conn[0], conn[1]
        except TypeError:
            continue
        if c_type != "mac" or c_val is None:
            continue
        norm = _normalize_mac(c_val)
        if norm:
            macs.add(norm)
    return macs


def read_gocoax_status(states, entries, ignore_suffixes=()):
    """Read link status and PHY peer suffixes for one goCoax device.

    ``states`` are state objects with ``entity_id``/``state`` (for example
    ``hass.states.async_all()``); ``entries`` are that device's registry
    entries with ``entity_id``/``platform``/``unique_id``. Suffixes in
    ``ignore_suffixes`` match more than one converter and cannot identify a
    peer, so they are dropped from ``peers``.
    """
    ignored = {str(s).upper() for s in ignore_suffixes or ()}
    states_by_id = {}
    for state in states or ():
        entity_id = getattr(state, "entity_id", None)
        if entity_id:
            states_by_id[entity_id] = state
    link_state = None
    peer_rates: dict = {}
    for entry in entries or ():
        if getattr(entry, "platform", None) != "gocoax":
            continue
        unique_id = str(getattr(entry, "unique_id", "") or "")
        entity_id = getattr(entry, "entity_id", None)
        state_obj = states_by_id.get(entity_id)
        state_val = getattr(state_obj, "state", None)
        if unique_id.endswith("_link_status") or str(entity_id or "").endswith(
            "_link_status"
        ):
            link_state = state_val
            continue
        match = re.match(r"^.*_phy_tx_([0-9A-Fa-f]{6})$", unique_id)
        if not match:
            continue
        suffix = match.group(1).upper()
        if suffix in ignored:
            continue
        try:
            rate = float(str(state_val).strip())
        except (ValueError, TypeError, AttributeError):
            continue
        peer_rates[suffix] = int(rate) if rate.is_integer() else rate
    readable = link_state in ("on", "off")
    return {
        "readable": readable,
        "link": link_state == "on",
        "peers": set(peer_rates),
        "peer_rates": peer_rates,
    }


CONVERTER_STATUS_READERS = {"gocoax": read_gocoax_status}


def _unknown_status():
    return {"readable": False, "link": False, "peers": set(), "peer_rates": {}}


def collect_inputs(hass, dev_reg, ent_reg, snapshot):
    """Build the plain-dict inputs ``build_view`` needs from HA registries.

    Returns ``{"converters": ..., "switch_areas": ...}`` where converters
    maps normalized MAC to device id, area id, domain and resolved status,
    and switch_areas maps switch node id to its set of area ids.
    """
    devices = _iter_devices(dev_reg)
    by_id = {}
    for dev in devices:
        dev_id = getattr(dev, "id", None)
        if dev_id is not None:
            by_id[dev_id] = dev
    converters: dict = {}
    for dev in devices:
        domain = _converter_domain(dev)
        if domain is None:
            continue
        area_id = _device_area(dev)
        for norm in _mac_connections(dev):
            converters[norm] = {
                "device_id": getattr(dev, "id", None),
                "area_id": area_id,
                "domain": domain,
            }
    try:
        states = hass.states.async_all() if hass is not None else []
    except Exception:
        states = []
    suffix_counts: dict = {}
    for norm in converters:
        suffix = norm[-6:] if len(norm) >= 6 else norm
        suffix_counts[suffix] = suffix_counts.get(suffix, 0) + 1
    shared = {s for s, c in suffix_counts.items() if c > 1}
    for norm, info in converters.items():
        reader = CONVERTER_STATUS_READERS.get(info.get("domain"))
        entries = _entries_for_device(ent_reg, info.get("device_id"))
        if reader is None:
            info["status"] = _unknown_status()
        else:
            info["status"] = reader(states, entries, shared)
    nodes = ((snapshot or {}).get("graph", {}) or {}).get("nodes", {}) or {}
    ssm_by_name: dict = {}
    mac_areas: dict = {}
    for dev in devices:
        area_id = _device_area(dev)
        if area_id is None:
            continue
        name = getattr(dev, "name", None)
        if name:
            ssm_by_name.setdefault(str(name), []).append(dev)
        for norm in _mac_connections(dev):
            mac_areas.setdefault(norm, set()).add(area_id)
    switch_areas: dict = {}
    for nid, node in nodes.items():
        if not nid.startswith("device:"):
            continue
        areas: set = set()
        attrs = (node or {}).get("attrs", {}) or {}
        owned = by_id.get(attrs.get("device_id"))
        if owned is not None:
            area_id = _device_area(owned)
            if area_id is not None:
                areas.add(area_id)
        suffix = nid.split(":", 1)[1]
        for dev in ssm_by_name.get(suffix, []):
            for ident in getattr(dev, "identifiers", None) or []:
                try:
                    domain = ident[0] if len(ident) >= 1 else None
                except TypeError:
                    continue
                if domain == "snmp_switch_manager":
                    area_id = _device_area(dev)
                    if area_id is not None:
                        areas.add(area_id)
                    break
        node_mac = _normalize_mac(attrs.get("mac"))
        if node_mac:
            areas |= mac_areas.get(node_mac, set())
        switch_areas[nid] = areas
    return {"converters": converters, "switch_areas": switch_areas}


def _edge_attrs(edge):
    attrs = (edge or {}).get("attrs", {}) or {}
    return attrs if isinstance(attrs, dict) else {}


def _is_live(edge) -> bool:
    return not _edge_attrs(edge).get("is_historical")


def _is_number(value) -> bool:
    # Bools are ints in Python, so they are rejected explicitly: a stamp
    # is a float timestamp, never True/False.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same_port(a, b) -> bool:
    # The rows and the trunk key come from different resolution paths,
    # so the compare is stripped and case-insensitive, as in the
    # own-trunk-edge rule.
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def _converter_fresh(stored_nodes, nid, switch_id, port) -> bool:
    """True when the converter was last seen on this trunk after any move.

    A fresh trunk sighting outranks older historical parent edges, so the
    path comes back after a cable move. Every condition must hold: the
    rows name this trunk, ``converter_seen_at`` is a number, and
    ``converter_elsewhere_at`` is missing or older (strict). A store from
    before the stamps existed is never fresh: the 0.1.15 rule applies.
    """
    attrs = ((stored_nodes.get(nid) or {}).get("attrs", {}) or {})
    seen_on = attrs.get("converter_seen_on") or []
    if not isinstance(seen_on, list) or not any(
        isinstance(hit, (list, tuple))
        and len(hit) >= 2
        and hit[0] == switch_id
        and _same_port(hit[1], port)
        for hit in seen_on
    ):
        return False
    seen_at = attrs.get("converter_seen_at")
    if not _is_number(seen_at):
        return False
    elsewhere_at = attrs.get("converter_elsewhere_at")
    if elsewhere_at is None:
        return True
    if not _is_number(elsewhere_at):
        return False
    return elsewhere_at < seen_at


def _status_of(converters, norm) -> dict:
    info = (converters or {}).get(norm) or {}
    status = info.get("status") or {}
    return {
        "readable": bool(status.get("readable")),
        "link": bool(status.get("link")),
        "peers": set(status.get("peers") or ()),
        "peer_rates": dict(status.get("peer_rates") or {}),
    }


def _suffix(norm) -> str:
    return norm[-6:] if len(norm) >= 6 else norm


def _children_of(edges, nid) -> set:
    children = set()
    for edge in edges:
        kind = edge.get("kind")
        if kind == "fdb" and edge.get("dst") == nid:
            children.add(edge.get("src"))
        elif kind == "lldp" and edge.get("src") == nid:
            children.add(edge.get("dst"))
    return {c for c in children if c}


def build_view(snapshot, inputs, enabled):
    """Build the map output with media converter segments and outages.

    Stored data stays truth: no path edge is stored, and the snapshot given
    is never mutated. Copies are made of every node/edge dict that changes,
    and a new edge list is returned. With ``enabled`` off, the snapshot is
    returned unchanged.
    """
    if not enabled:
        return snapshot
    graph = ((snapshot or {}).get("graph", {}) or {})
    stored_nodes = graph.get("nodes", {}) or {}
    stored_edges = graph.get("edges", []) or []
    converters = (inputs or {}).get("converters", {}) or {}
    switch_areas = (inputs or {}).get("switch_areas", {}) or {}
    walk_ok = set((snapshot or {}).get("lldp_ok", []) or [])
    absent = {}
    for row in (snapshot or {}).get("lldp_absent", []) or []:
        try:
            absent[(row[0], row[1], row[2])] = int(row[3])
        except (TypeError, ValueError, IndexError):
            continue

    node_by_mac = {}
    for nid, node in stored_nodes.items():
        if (node or {}).get("kind") != "endpoint":
            continue
        mac = _normalize_mac(((node or {}).get("attrs", {}) or {}).get("mac"))
        if mac:
            node_by_mac.setdefault(mac, nid)

    new_nodes = {}
    for nid, node in stored_nodes.items():
        attrs = ((node or {}).get("attrs", {}) or {})
        mac = _normalize_mac(attrs.get("mac"))
        if mac and mac in converters:
            node = {**node, "attrs": {**attrs, "media_converter": True}}
        new_nodes[nid] = node

    def writable(nid):
        node = new_nodes[nid]
        attrs = (node.get("attrs", {}) or {})
        fresh = {**node, "attrs": {**attrs}}
        new_nodes[nid] = fresh
        return fresh

    trunks: dict = {}
    for edge in stored_edges:
        if edge.get("kind") != "lldp":
            continue
        attrs = _edge_attrs(edge)
        if attrs.get("via") is not None:
            continue
        src = edge.get("src")
        port = attrs.get("bridge_port")
        if not isinstance(src, str) or not src.startswith("device:"):
            continue
        if not port:
            continue
        trunks.setdefault((src, port), []).append(edge)

    def stored_parents(nid):
        return [
            e
            for e in stored_edges
            if (e.get("kind") == "fdb" and e.get("src") == nid)
            or (e.get("kind") == "lldp" and e.get("dst") == nid)
        ]

    def own_trunk_edge(edge, nid, switch_id, port):
        # The stored layer writes one of these whenever a poll has no LLDP
        # row on the trunk port, and historical restore keeps it. It is the
        # FDB saying the converter sits behind that port, not a parent
        # elsewhere, so it proves membership instead of disqualifying it.
        return (
            edge.get("kind") == "fdb"
            and edge.get("src") == nid
            and edge.get("dst") == switch_id
            and str(_edge_attrs(edge).get("bridge_port") or "").strip().lower()
            == str(port).strip().lower()
        )

    drop_indices: set = set()
    added_edges: list = []
    ordered_trunks = sorted(trunks.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))
    for (switch_id, port), _lldp_edges in ordered_trunks:
        members = []
        for norm in sorted(converters):
            nid = node_by_mac.get(norm)
            if nid is None:
                continue
            seen_on = (
                ((stored_nodes[nid].get("attrs", {}) or {}).get(
                    "converter_seen_on"
                )
                    or [])
            )
            parents = stored_parents(nid)
            own = [e for e in parents if own_trunk_edge(e, nid, switch_id, port)]
            if len(own) != len(parents):
                # A historical non-own parent edge is outranked when this
                # trunk sighting is fresher (a cable move since). A live
                # one still disqualifies: the FDB sees the converter
                # somewhere else right now, so drawing nothing is safer.
                fresh = _converter_fresh(stored_nodes, nid, switch_id, port)
                outranked = True
                for parent in parents:
                    if own_trunk_edge(parent, nid, switch_id, port):
                        continue
                    if _is_live(parent) or not fresh:
                        outranked = False
                        break
                if not outranked:
                    continue
            if not own and not any(
                list(hit)[:2] == [switch_id, port] for hit in seen_on
            ):
                continue
            members.append(norm)
        near = [
            norm
            for norm in members
            if (converters[norm] or {}).get("area_id")
            and (converters[norm] or {}).get("area_id")
            in (switch_areas.get(switch_id) or set())
        ]
        if len(near) != 1:
            continue
        near_mac = near[0]
        near_nid = node_by_mac[near_mac]
        candidates: dict = {}
        for norm in members:
            if norm == near_mac:
                continue
            area_id = (converters[norm] or {}).get("area_id")
            if not area_id:
                continue
            matches = [
                e
                for e in trunks[(switch_id, port)]
                if area_id in (switch_areas.get(e.get("dst")) or set())
                and stored_parents(e.get("dst")) == [e]
            ]
            if len(matches) == 1:
                candidates[norm] = matches[0]
        by_dst: dict = {}
        for norm, edge in candidates.items():
            by_dst.setdefault(edge.get("dst"), []).append(norm)
        pairs = {
            norm: edge
            for norm, edge in candidates.items()
            if len(by_dst[edge.get("dst")]) == 1
        }
        if not pairs:
            continue
        seg_nids = {node_by_mac[m] for m in [near_mac, *pairs]}

        def outranked(edge, nid):
            # The view twin of the membership rule: a historical parent
            # edge of this member, outranked there, must not show up as
            # a second parent on the card either. Unpaired members keep
            # their edges, and so does every other node.
            kind = edge.get("kind")
            if kind == "fdb":
                if edge.get("src") != nid:
                    return False
            elif kind == "lldp":
                if edge.get("dst") != nid:
                    return False
            else:
                return False
            if _is_live(edge):
                return False
            if own_trunk_edge(edge, nid, switch_id, port):
                return False
            return _converter_fresh(stored_nodes, nid, switch_id, port)

        for index, edge in enumerate(stored_edges):
            if edge in trunks[(switch_id, port)] and edge.get("dst") in {
                e.get("dst") for e in pairs.values()
            }:
                drop_indices.add(index)
            elif any(own_trunk_edge(edge, n, switch_id, port) for n in seg_nids):
                drop_indices.add(index)
            elif any(outranked(edge, n) for n in seg_nids):
                drop_indices.add(index)
        seen_hits = [
            list(hit)
            for hit in (
                (stored_nodes[near_nid].get("attrs", {}) or {}).get(
                    "converter_seen_on"
                )
                or []
            )
            if list(hit)[:2] == [switch_id, port]
        ]
        near_speed = next(
            (hit[2] for hit in seen_hits if len(hit) > 2 and hit[2] is not None),
            None,
        )
        if near_speed is None:
            # No last-known place (e.g. the card before the first new poll):
            # fall back to the near side's own trunk edge speed.
            for edge in stored_edges:
                if own_trunk_edge(edge, near_nid, switch_id, port):
                    speed = _edge_attrs(edge).get("speed")
                    if speed is not None:
                        near_speed = speed
                        break
        near_attrs = {"bridge_port": port, "port_name": port,
                      "via": "media_converter"}
        if near_speed is not None:
            near_attrs["speed"] = near_speed
        seg_edges = [{
            "kind": "fdb",
            "src": near_nid,
            "dst": switch_id,
            "attrs": near_attrs,
        }]
        near_status = _status_of(converters, near_mac)
        for norm, edge in sorted(pairs.items()):
            far_nid = node_by_mac[norm]
            far_status = _status_of(converters, norm)
            rate = near_status["peer_rates"].get(_suffix(norm))
            if rate is None:
                rate = far_status["peer_rates"].get(_suffix(near_mac))
            coax_attrs = {"bridge_port": "Coax", "link": "coax",
                          "via": "media_converter"}
            if rate is not None:
                coax_attrs["phy_rate"] = rate
            seg_edges.append({
                "kind": "fdb",
                "src": far_nid,
                "dst": near_nid,
                "attrs": coax_attrs,
            })
            seg_edges.append({
                "kind": "lldp",
                "src": far_nid,
                "dst": edge.get("dst"),
                "attrs": {"via": "media_converter"},
            })
        added_edges.extend(seg_edges)
        if switch_id not in walk_ok:
            continue
        # Gone means missing from two successful walks in a row. A Pass 3
        # FDB-derived edge looks exactly like the real LLDP edge in the
        # store, so is_historical is not read here; no row means present.
        live_by_dst = {
            e.get("dst"): absent.get((switch_id, port, e.get("dst")), 0)
            < LLDP_ABSENT_POLLS
            for e in trunks[(switch_id, port)]
        }

        def seen(norm, others):
            for other in others:
                if other == norm:
                    continue
                other_status = _status_of(converters, other)
                if (
                    other_status["readable"]
                    and _suffix(norm) in other_status["peers"]
                ):
                    return True
            return False

        all_members = [near_mac] + sorted(pairs)
        a0_status = _status_of(converters, near_mac)
        a0_ok = (
            any(live_by_dst.get(e.get("dst")) for e in pairs.values())
            or (a0_status["readable"] and a0_status["link"])
            or seen(near_mac, all_members)
        )
        cut: dict = {}
        for norm, edge in pairs.items():
            dst = edge.get("dst")
            if live_by_dst.get(dst):
                continue
            far_status = _status_of(converters, norm)
            if not a0_ok:
                cut[dst] = near_mac
            elif not (far_status["readable"] or seen(norm, all_members)):
                cut[dst] = norm
        causes = set(cut.values())
        if near_mac in causes:
            # HA only reaches the far side through the near adapter.
            near_name = new_nodes[near_nid]["attrs"].get("name") or near_nid
            for norm in pairs:
                node = writable(node_by_mac[norm])
                node["attrs"]["state"] = "down"
                node["attrs"]["path_note"] = f"offline: behind {near_name}"
        for norm in all_members:
            if norm in causes or (near_mac in causes):
                continue
            status = _status_of(converters, norm)
            if status["readable"]:
                continue
            if norm == near_mac:
                proven = a0_ok
            else:
                proven = (
                    bool(live_by_dst.get(pairs[norm].get("dst")))
                    or seen(norm, all_members)
                )
            if proven:
                node = writable(node_by_mac[norm])
                node["attrs"]["state"] = "up"
                node["attrs"]["path_note"] = "status not readable"
        if not cut:
            continue
        for dst, cause in cut.items():
            cause_status = _status_of(converters, cause)
            cause_node = writable(node_by_mac[cause])
            if cause_status["readable"]:
                cause_node["attrs"]["state"] = "up"
                cause_node["attrs"]["path_note"] = "coax link down"
            else:
                cause_node["attrs"]["state"] = "down"
        cause_nids = {node_by_mac[cause] for cause in cut.values()}
        for edge in seg_edges:
            attrs = edge.get("attrs", {}) or {}
            if attrs.get("via") != "media_converter":
                continue
            if edge.get("kind") == "lldp" and edge.get("dst") in cut:
                attrs["path_down"] = True
            elif edge.get("kind") == "fdb" and edge.get("dst") == near_nid:
                # Coax line: all of them when the near adapter is a cause,
                # else only the cause's own line.
                if near_mac in set(cut.values()) or edge.get("src") in cause_nids:
                    attrs["path_down"] = True
            elif (
                edge.get("src") == near_nid
                and edge.get("dst") == switch_id
                and near_mac in set(cut.values())
                and not _status_of(converters, near_mac)["readable"]
            ):
                attrs["path_down"] = True
        output_edges = [
            e for i, e in enumerate(stored_edges) if i not in drop_indices
        ] + added_edges
        # The outage walk must never climb back above the shared
        # switch: a cut room can report an LLDP neighbour up there, and
        # marking it would take the upstream network (and the other rooms)
        # offline too. The shared switch, its output-tree ancestors and
        # this segment's converters are off limits; their subtrees keep
        # their own states.
        climb_guard = set(seg_nids) | {switch_id}
        frontier = [switch_id]
        while frontier:
            current = frontier.pop()
            for edge in output_edges:
                parent = None
                if edge.get("kind") == "fdb" and edge.get("src") == current:
                    parent = edge.get("dst")
                elif edge.get("kind") == "lldp" and edge.get("dst") == current:
                    parent = edge.get("src")
                if parent and parent not in climb_guard:
                    climb_guard.add(parent)
                    frontier.append(parent)
        for dst, cause in cut.items():
            cause_name = (
                new_nodes[node_by_mac[cause]]["attrs"].get("name")
                or node_by_mac[cause]
            )
            # The cut room itself is the outage even when its own
            # upward edge put it in the guard; the guard stops what the
            # walk reaches past it.
            guarded = climb_guard - {dst}
            queue = [dst]
            visited = set()
            while queue:
                current = queue.pop(0)
                if current in visited or current in guarded:
                    continue
                visited.add(current)
                if current in new_nodes:
                    node = writable(current)
                    node["attrs"]["state"] = "down"
                    node["attrs"]["path_note"] = f"offline: behind {cause_name}"
                queue.extend(_children_of(output_edges, current) - visited)

    out_edges = [
        e for i, e in enumerate(stored_edges) if i not in drop_indices
    ] + added_edges
    out_graph = {**graph, "nodes": new_nodes, "edges": out_edges}
    return {**snapshot, "graph": out_graph}
