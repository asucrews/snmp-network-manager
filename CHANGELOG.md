# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.16] - 2026-12-25

### 🐛 Fixed
- 🗺️ **Whole-word gateway matching (`topology.py`)**: switch names, registry entries and sysDescr text that merely contain "gateway", "router" or "firewall" as part of a longer word — a plural, compound, or a number attached (e.g. "Routers", "RouterOS", "Router1") — no longer count as gateways by name ("Router 1" with a space still matches); real routers are still detected through SNMP forwarding (`ip_forwarding`) and public-IP evidence, and Firewalla boxes through their brand token.
- 🗺️ **Converter freshness stamps (`media_converter.py`, `topology.py`)**: each adapter records when it was last seen on a trunk (`converter_seen_at`) and when it was last seen somewhere else (`converter_elsewhere_at`), so a fresh trunk sighting outranks a stale stored parent edge across cable moves and restarts; a `_children_of` descendant guard keeps the remap from looping through a converter's own subtree.
- 🗺️ **Switch keeps its gateway flag on a failed poll (`topology.py`)**: only a successful poll that says "not a gateway" clears the flag; when the SNMP inputs were never fetched, the stored flag is kept so a failed poll never flips a root.
- 🗺️ **Plain-layout fallback with one warning (`snmp-network-manager-card.js`)**: if the converter-path placer fails, the map falls back to the plain clustered layout and warns once per card (naming the failed key) instead of retrying or logging every poll.
- 🗺️ **Access points and media converters are never gateways by name (`snmp-network-manager-card.js`)**: name matching no longer makes an access point or a media converter a gateway, while access points that the old name rule placed on their own keep that spot as their own root in every layout mode.
- 🗺️ **Converter path in concentric, grid and force layouts (`snmp-network-manager-card.js`)**: concentric and grid draw each media-converter segment as one chain while every other node stays where those layouts put it (apart from seating a large leaf-only device with its ring clear of the path's anchor, and pushing a device sitting on the anchor itself out to clearance), and force pins the placed chain while the simulation settles the rest around it. An area rename re-places the path with clean labels instead of reusing sides chosen for the old text; path nodes keep their clearance on wide maps and around saved layouts.
- 🗺️ **Path stable under client churn (`snmp-network-manager-card.js`)**: infrastructure nodes are held still while clients come and go, the path cache no longer keys on the held-set size, and a reversed churn heals back to the earlier placement instead of sticking with churn-time parameters.
- 🗺️ **Long converter area names wrap on narrow maps (`snmp-network-manager-card.js`)**: an area name longer than 14 characters wraps at the last space at or before the middle, below 600 px only.
- 🗺️ **Overflowing client clusters shifted inside the map (`snmp-network-manager-card.js`)**: a cluster that would spill past the map edge shifts inward by the overflow (every dot by the same offset, parent unchanged) instead of stacking dots on each other; maps without a converter path keep the per-dot clamp.
- 🗺️ **Converter paths and icons kept off other labels (`snmp-network-manager-card.js`)**: non-path node labels count as obstacles for the path anywhere on the map, so a path line through one costs like a line through a node.
- 🗺️ **One narrow-map threshold across layout modes (`snmp-network-manager-card.js`)**: below 420 px every mode reads the same narrow flag for label variants, search ranges and clearance instead of each using its own cutoff.

## [0.1.15] - 2026-12-24

### 🐛 Fixed
- 🗺️ **AP uplink parent from polled switch MACs (`topology.py`)**: when an access point's uplink sensor reports a MAC that no node or device-registry entry carries, the uplink lookup now also checks the switch MACs already polled each round (bridge and interface addresses) before giving up, so the access point is drawn under its real parent switch instead of keeping a stale historical edge. The new edge keeps a real port label when one is available from this round's link data (a live forwarding-table or LLDP entry for the access point); otherwise it reads "Uplink".

## [0.1.14] - 2026-12-24

### ✨ Added
- 🗺️ **Media converter paths on the map (`media_converter.py`, `topology.py`, `snmp-network-manager-card.js`)**: when the stored data proves it (matching device areas plus forwarding-table proof that the adapters sit behind one shared switch port), the map draws each media converter segment (such as goCoax coax adapters) as a star from the near-side adapter: the near-side adapter on the switch port, a coax line to each far-side adapter, and each far-side adapter to the switch in its own area, hiding the direct switch-to-switch lines it replaces. Adapters show as their own **Media converter** kind (icon, label, hover, list type, grouped parents, info panel) and are never counted or labelled as switches, routers, gateways, APs or clients. The path itself is never stored; it is worked out from the last snapshot each time the map is opened. Each poll keeps three small bookkeeping fields: where each adapter was last seen in a switch's forwarding table, which switches answered LLDP, and how many polls in a row each LLDP link has been missing. Where the mapping is unclear or incomplete, no path is drawn for that segment and its adapters still show as Media converter.
- 🗺️ **Outage shown along the converter path (`media_converter.py`)**: a room behind a converter shows offline only after its switch's link row has been missing from two successful polls in a row, so a single missed check, a quick switch restart or an unreadable adapter status never takes a room offline. The cut room's coax and switch lines are marked, the failed adapter shows "coax link down" or goes down, and everything below the cut room reads "offline: behind …". A failed switch poll is "unknown" and shows no outage. Clears at the next map fetch once the path is back.
- 🗺️ **Readable converter path in clustered mode (`snmp-network-manager-card.js`)**: the clustered map places each converter path as one readable chain (switch → adapter → adapters → room switches → their clients) in free space, labels adapters by their area, and says "offline" in words (label, hover, info panel) with a dashed ring or hollow dot, not by colour alone. While a converter path is drawn, an access point's clients that would otherwise spread across the whole map sit in a compact circle around it (two rows on narrow maps) to make room.
- ⚙️ **"Draw media converter paths" option (`config_flow.py`)**: options-flow checkbox, default on, that turns the path, the converter kind and the outage overlay off; the map is then drawn exactly as in 0.1.13 (the bookkeeping fields above are still kept).

### 🐛 Fixed
- 🗺️ **Switch upstream edges from switch status (`topology.py`)**: with a live LLDP parent, `via: ha_switch_status` upstream edges to that switch are dropped instead of kept alongside it.
- 🗺️ **Wired-tracker historical restore (`topology.py`)**: restored `via: ha_tracker` edges skip the port-validity check, so wired hosts mapped by tracker attributes keep their switch and port across restarts.
- 🗺️ **Duplicate switch upstream pass removed (`topology.py`)**: the pre-correlation upstream pass is gone; the single post-correlation pass resolves switch parents once device correlation has run.

## [0.1.13] - 2026-12-23

### ✨ Added
- 🗺️ **Wired Host Edges from Tracker Attributes (`topology.py`)**: Wired hosts reported by a `device_tracker` with `is_wired`, `switch_mac` and an integer `switch_port` now get a host-to-switch edge on that port (using the switch's ifName when known), creating an endpoint node for unknown hosts. SNMP forwarding-table edges take precedence; historical edges are replaced.
- 🗺️ **Switch Upstream Fallback from Switch Status (`topology.py`)**: A switch with no SNMP/LLDP parent now gets an upstream edge from the `upstream_mac`, `upstream_port` and `uplink_port` attributes of its switch-status entity. Added `find_switch_node()` to resolve switch nodes by MAC, registry owner or sibling, or name. Both passes are idempotent and run again after device correlation.

## [0.1.12] - 2026-12-22

### 🐛 Fixed
- 🗺️ **Shared-MAC Sibling AP Uplink Fallback (`topology.py`)**: Added `get_uplink_candidate_device_ids()` and updated `find_uplink_parent_node()` to collect all Home Assistant devices owning the uplink MAC plus one-hop sibling devices that share any MAC connection with an owner, ranking direct owners ahead of one-hop siblings and `device`/`is_gateway` nodes ahead of `is_ap` nodes while keeping the existing `ap_nid` and infrastructure-node filters.

## [0.1.11] - 2026-12-22

### 🐛 Fixed
- 🗺️ **AP Device Keyword Matching (`topology.py`)**: Updated `is_access_point_device()` so single-word AP keywords (`wap`, `mesh`, `extender`, `repeater`, `booster`, `airport`) match whole `[a-z0-9]+` tokens rather than substrings, required `satellite` to match as a whole word alongside a networking token or manufacturer hint so voice satellites and unrelated devices (e.g., `Satellite1`, `Meshtastic`, `Swapit`) are not misclassified as access points, kept multi-word AP substring matches and existing AP model tokens/regexes, added the `fwap` token so Firewalla access points remain detected when renamed, and added `recheck_stored_ap_nodes()` to re-check saved AP flags on load and demote non-AP devices back to `endpoint:` nodes while remapping their edges.

## [0.1.10] - 2026-12-22

### 🐛 Fixed
- 🗺️ **AP Uplink Registry Fallback (`topology.py`)**: Extracted Step 5.5 into `apply_ap_uplink_overrides()` and `find_uplink_parent_node()`, added a Home Assistant device registry MAC lookup fallback via `get_device_by_mac()` when no topology node carries the uplink MAC directly (matching qualifying infrastructure nodes with that `device_id` while skipping endpoints and the AP node itself), and re-ran `apply_ap_uplink_overrides()` idempotently after Step 7.5 device correlation while preserving existing `lldp`/`Uplink` edge shape.

## [0.1.9] - 2026-12-22

### 🐛 Fixed
- 🗺️ **AP Node & Endpoint Purge (`topology.py`)**: Extracted Step 5.6 into `purge_infrastructure_endpoints()` and excluded nodes marked `is_ap` or `is_gateway` from being purged while keeping their MACs in `infra_macs_all` so duplicate plain endpoints are still removed before Step 7 promotes AP nodes, and switched name-based purge matching from normalized prefix/substring checks to word-based regex patterns on lower-cased raw names so ordinary devices (e.g., `SwitchBot`, `Apple`, `APC`) are not misclassified as switches or access points.

## [0.1.8] - 2026-12-22

### 🐛 Fixed
- 📡 **Device Tracker `home` / `not_home` State Reporting (`device_tracker.py`)**: Subclassed `ScannerEntity` instead of `TrackerEntity` so `is_connected` drives `home` / `not_home` states instead of reporting `unknown`, preserved existing `{entry_id}_tracker_{mac}` unique IDs, enabled state by default, `device_info`, and `extra_state_attributes`, exposed `mac_address` and `ip_address`, and seeded initial tracker state from the cached snapshot.

## [0.1.7] - 2026-12-13

### ✨ Added
- 🔌 **Multi-NIC Network Interfaces Section (`snmp-network-manager-card.js`)**: The Device Details modal now groups sibling endpoints (same linked HA device or same name) into a **Network Interfaces** list showing each NIC's Wi-Fi/Wired type, MAC, IP, state, and switch/AP port, with a **View** button to jump between NICs and an overall best-state header badge.
- 📡 **Aruba Instant (`AI-AP-MIB`) Wireless Client Mapping (`topology.py`)**: Automatically detects Aruba Instant APs/Virtual Controllers (`sysObjectID` `1.3.6.1.4.1.14823.*` / `AOS-8`) and walks `aiAccessPointTable` and `aiClientTable` to map Wi-Fi clients directly to their associated AP nodes (fixing `#4`).

### ⚡ Improved
- 🔌 **Bounded SNMP Concurrency & Conditional Fallbacks (`topology.py`)**: Throttled per-device SNMP queries to 4 concurrent streams to avoid overwhelming embedded switch agents, added `ifDescr` fallback when `ifName` is empty, only walked `BRIDGE-MIB` when `Q-BRIDGE-MIB` returns empty, and replaced single-strike `unsupported_fdb_devices` blacklisting with error-aware retry tracking.
- 🗺️ **Enterprise LLDP Port & Chassis Resolution (`topology.py`)**: Added IEEE 802.1AB `lldpLocPortId` / `lldpLocPortDesc` + `dot1dBasePortIfIndex` local-port resolution (fixing Cisco IOS-XE `local_port` vs `ifIndex` mismatches), `lldpRemChassisId` neighbor matching, non-clobbering LLDP node updates, and cycle-safe FDB fallback linking for unlinked switches and APs.

### 🐛 Fixed
- 🛡️ **Non-String Registry Identifier & Connection Crashes (`__init__.py`, `topology.py`, `device_tracker.py`)**: Hardened MAC/name normalization, device correlation, and topology enrichment against integer, `None`, and non-string Home Assistant `identifiers`, `connections`, `unique_id`, and node attributes (fixing `#2` and `#3`), and guarded Step 7.5 per-node correlation against aborting snapshot saves.
- 📡 **Binary PySNMP `IpAddress` & `OctetString` Parsing (`topology.py`)**: Added `parse_ip()` and updated `parse_mac()` to read `asOctets()` before string stripping so binary MACs starting/ending with whitespace bytes (`0x20`, `0x0A`) and PySNMP `IpAddress` values decode cleanly.
- 💻 **Multi-NIC Cross-Binding Isolation (`topology.py`)**: Prevented secondary NICs on multi-NIC devices (e.g., an unplugged wired Ethernet dock MAC) from cross-binding by name or IP to an HA `device_tracker` bound to a different NIC's MAC address, and self-healed stale cross-bound attributes so each NIC tracks its own IP, state, and `last_seen` independently.
- 📶 **Preserved Monitored AP Nodes Across Polls (`topology.py`)**: Restricted `known_macs` node cleanup strictly to `endpoint` nodes so SNMP-monitored Access Points are never deleted on subsequent polls.
- 🧩 **Home Assistant `DeviceInfo` Dataclass Compatibility (`device_tracker.py`)**: Passed `via_device_id` directly as a keyword argument to `dr.DeviceInfo(...)` instead of mutating `info["via_device_id"]`, resolving the Home Assistant 2027.12 deprecation warning.
- 🧹 **Strict FDB OID Index Validation (`topology.py`)**: Validated exact `Q-BRIDGE-MIB` (7-part) and `BRIDGE-MIB` (6-part) OID index suffixes and `0–255` octet bounds so misaligned enterprise FDB rows cannot produce phantom endpoint MACs.

## [0.1.6] - 2026-11-14

### Fixed
- 🔤 **Saved Layout Coordinate Validation (`snmp-network-manager-card.js`)**: Coerced saved layout `x` and `y` coordinates with `Number()` and skipped non-finite values in `_calculateLayout` before interpolating them into SVG `x1`/`y1`/`x2`/`y2` and `transform` attributes, and escaped `deviceId` in device link `href` attributes.
- 🔗 **Consistent MAC Normalization (`__init__.py`)**: Used shared `normalize_mac()` in `websocket_link_device` when matching device registry connections/identifiers and normalizing stored manual mappings.
- 📡 **Offline State Resolution for Devices Without Companion App & ARP Cache (`topology.py`)**:
  - Excluded non-GPS router/network `device_tracker` entities in `not_home`/`away` state from setting `ha_available = True` in `resolve_device_state()`, preventing laptops and phones without the Home Assistant Companion App or GPS tracking from showing as `Away` instead of `Offline` (`down`) when disconnected from the network.
  - Stopped adding switch ARP cache entries to `active_macs` during topology collection so recently shut-down or disconnected devices with stale switch ARP entries are properly ping-checked and transition to `Offline` (`down`) instead of remaining `Online` (`up`).
- 🔄 **Startup Polling Recovery (`sensor.py`)**: Rescheduled the initial 10-second polling timer in `_schedule_next_update` when Home Assistant is still starting up (`not self.hass.is_running`), preventing background topology polling from stopping permanently on slower startups.
- 🛡️ **Service Device Exclusion & Gateway FDB Linking (`topology.py`)**: Excluded Home Assistant `service` devices (`entry_type == "service"`, such as UniFi WLAN entries) from physical hardware device correlation so gateways like `hades.otispresley.com` are not renamed to domain service names, and linked gateways discovered in switch FDBs when no LLDP edge exists.

## [0.1.5] - 2026-11-06

### Fixed
- 🔤 **Card Config Injection**: Validated color config values (`*_color`) with `CSS.supports("color", value)` (falling back to defaults) and coerced `width`/`height` with `Number()` before they are interpolated into `<style>` blocks, `style=` attributes and `viewBox` in `snmp-network-manager-card.js`.

## [0.1.4] - 2026-11-05

### Fixed
- 🔤 **Comprehensive Attribute XSS Escaping**: 
  - Escaped DOM element `id` attributes (`hoverId`, `edgeId`, `nodeKey`) in `snmp-network-manager-card.js` for SVG map node and edge elements to prevent potential attribute breakout and script execution from arbitrary remote LLDP system names (`device:<sysName>`).
  - Escaped `icon` attribute bindings in `<ha-icon>` elements for custom icons, device icons, child icons, and switch icons.
  - Escaped search query `value` attributes in list and grouped search bars.

---

## [0.1.3] - 2026-11-04

### Fixed
- 🛡️ **Shared Device Registry Protection**: 
  - Restricted device registry removals and detachment in `topology.py` (`async_sync_device_registry` and `enrich_topology`) to devices solely owned by this integration. Shared devices belonging to other integrations (UniFi, router, mobile app, etc.) are now safely detached using `remove_config_entry_id` without deleting the device or wiping external entities.
  - Restricted manual link and unlink operations in `__init__.py` (`websocket_link_device`) to only move entities created by this integration (`platform == DOMAIN`), leaving other integrations' entities, names, identifiers, and connections intact.
  - Prevented overwriting device registry `name` attributes for shared devices in `device_tracker.py` during entity setup and state updates.
- 🎯 **Scoped Entity Cleanup**: Filtered legacy topology sensor registry cleanups in `sensor.py` strictly by `platform == DOMAIN` and the current `config_entry_id`.
- 🔒 **WebSocket Security & Command Validation**:
  - Enforced `@websocket_api.require_admin` on `snmp_network_manager/exclude_device`, `snmp_network_manager/link_device`, and `snmp_network_manager/ping_device`.
  - Added strict IP validation via `ipaddress.ip_address()` in both `websocket_ping_device` and `async_ping` to prevent injection of malicious arguments or options into the ping command.
- 🔤 **Frontend XSS Prevention & HTML Escaping**: Added HTML escaping across `snmp-network-manager-card.js` for all network-discovered and user-supplied strings, including node names, hostnames, IP addresses, MAC addresses, port names, switch names, integration titles, and SVG map/list/grouped view tooltips and labels.

---

## [0.1.2] - 2026-10-24

### Fixed
- 🗺️ **Map View State Synchronization**: Eliminated conflicting frontend `device_tracker` state overrides in `snmp-network-manager-card.js`. Map nodes now directly render using authoritative backend-correlated `node.attrs.state`, resolving discrepancies between Map view, Grouped view, List view, and Device Details modal.
- ⚡ **Non-blocking Event Loop Executor (`topology.py`)**: Wrapped `read_local_arp()` in `hass.async_add_executor_job` to prevent event loop blocking file I/O warnings when reading `/proc/net/arp`.
- 🛠️ **Device Registry Deprecation**: Replaced `device_registry.devices` mapping check with direct iteration in `get_composite_devices()`, eliminating the Home Assistant 2027.9.0 deprecation warning.
- 📋 **HACS Submission Compliance**: Updated `manifest.json` documentation URL to point to `https://github.com/OtisPresley/snmp-network-manager`.

### Added
- 🔄 **Debounced Real-Time Topology Refetching**: Added debounced topology updates in `snmp-network-manager-card.js` on linked entity state changes and client roaming events.

---

## [0.1.1] - 2026-10-24

### Fixed
- 📱 **Mobile Roaming Device Away Detection**:
  - Differentiated GPS geofence (`source_type: "gps"`) from actual local network connectivity.
  - Integrated mobile companion app Wi-Fi (`sensor.<device>_wi_fi_connection`), SSID, and cellular network sensors.
  - Aggregated composite roaming devices (e.g. UniFi client trackers + mobile app entities) so cellular or disconnected phones show `away` even when located at home.
- 🎨 **Layout Button Controls**: Fixed Delete Layout button visibility and enhanced battery device state resolution.

---

## [0.1.0] - 2026-10-20

### Added
- 🗺️ **Interactive Network Topology Map**: Dynamic SVG map card featuring pan, zoom, auto-layout, node dragging, and port-level link details.
- 🔌 **Native SNMP Switch Manager Synergy**: Directly interfaces with configured `snmp_switch_manager` switch clients, walking Bridge-MIB (`1.3.6.1.2.1.17.4.3.1.2`), Q-BRIDGE-MIB (`1.3.6.1.2.1.17.7.1.2.2.1.2`), and LLDP (`1.0.8802.1.1.2.1.4.1.1.9`) to map physical port connections.
- 📶 **Universal Wireless Client Mapping**: Correlates wireless endpoints to connected Access Points using live entity state attributes across UniFi, pfSense, Omada, ASUS, OpenWrt, or generic router integrations without manual configuration or external dependencies.
- 💤 **Smart Asleep vs. Down State Resolution**: Distinguishes active, sleeping/battery-standby (`asleep`), and truly unreachable (`down`) network nodes via native Home Assistant entity tracking.
- 🏷️ **End-to-End Friendly Naming**: Normalizes MAC addresses, reverse DNS lookups, and registry entries into clean, human-friendly names (e.g., `jamie's-macbook-pro` -> `Jamie's Macbook Pro`).
- 🔄 **Composite Device Merging & Entity Binding**: Correlates multi-interface or multi-integration endpoints into primary Home Assistant devices, exposing controls and status in one place.
- ⏱️ **Historical Edge & State Persistence**: Preserves historical topology links across restarts and tracks per-node state change history.
- 🚫 **Granular Exclusions & Purge Rules**: Config Flow options to exclude devices by MAC, IP, or Name regex, with automated cleanup of stale offline nodes.
- ⚡ **Zero-Overhead Asynchronous Architecture**: Optimized asynchronous table walks and event-driven dispatcher updates that never block the Home Assistant event loop.
