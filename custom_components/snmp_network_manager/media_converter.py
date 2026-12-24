"""Media converter (pass-through) helpers for SNMP Network Manager.

A media converter (such as a goCoax coax adapter) is an in-line,
pass-through device with a management IP. It is never classified as a
switch, router, gateway or AP, and the stored topology keeps the SNMP
truth: no path edge is ever stored. The view built at ``get_topology``
time draws the converter segments from the stored data.

This module imports nothing from Home Assistant so the pure view logic
stays testable with plain dicts.
"""

MEDIA_CONVERTER_DOMAINS = frozenset({"gocoax"})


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
