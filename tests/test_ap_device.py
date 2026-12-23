import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

is_access_point_device = None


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
    global is_access_point_device
    _ensure_ha_stubs()
    from custom_components.snmp_network_manager.topology import (
        is_access_point_device as _fn,
    )

    is_access_point_device = _fn


def _dev(model=None, manufacturer=None, name=None, name_by_user=None):
    return SimpleNamespace(
        model=model,
        manufacturer=manufacturer,
        name=name,
        name_by_user=name_by_user,
    )


class TestIsAccessPointDevice(unittest.TestCase):
    def test_none_and_empty_device(self):
        self.assertFalse(is_access_point_device(None))
        self.assertFalse(is_access_point_device(_dev()))

    def test_non_ap_devices_return_false(self):
        cases = [
            ("Satellite1 + FutureProofHomes", _dev(model="Satellite1", manufacturer="FutureProofHomes")),
            (
                "Satellite1 named speaker",
                _dev(model="Satellite1", manufacturer="FutureProofHomes", name="Speaker Satellite1 1"),
            ),
            ("Kitchen Satellite", _dev(name="Kitchen Satellite")),
            ("Meshtastic node", _dev(name="Meshtastic node")),
            ("Swapit manufacturer", _dev(manufacturer="Swapit")),
        ]
        for label, dev in cases:
            with self.subTest(label=label):
                self.assertFalse(is_access_point_device(dev))

    def test_ap_devices_return_true(self):
        cases = [
            ("fwap-F model alone", _dev(model="fwap-F")),
            ("Loft Access Point", _dev(name="Loft Access Point")),
            ("Orbi Satellite (name)", _dev(name="Orbi Satellite")),
            ("Orbi Satellite (model)", _dev(model="Orbi Satellite")),
            ("RBS50 NETGEAR Orbi satellite", _dev(model="RBS50", manufacturer="NETGEAR", name="Orbi satellite")),
            ("Deco M5", _dev(model="Deco M5")),
            ("Wi-Fi Mesh Extender", _dev(name="Wi-Fi Mesh Extender")),
            ("AirPort Extreme", _dev(model="AirPort Extreme")),
            ("UAP-AC-Pro", _dev(model="UAP-AC-Pro")),
            ("EAP225", _dev(model="EAP225")),
        ]
        for label, dev in cases:
            with self.subTest(label=label):
                self.assertTrue(is_access_point_device(dev))

    def test_multi_word_keywords_match_substrings(self):
        for kw in ("AccessPoint-1", "wireless-ap-pro", "My Wireless AP", "Cisco A.P. 123"):
            with self.subTest(kw=kw):
                self.assertTrue(is_access_point_device(_dev(name=kw)))

    def test_single_word_keywords_require_whole_token(self):
        for token in ("WAP", "Mesh", "Extender", "Repeater", "Booster", "AirPort"):
            with self.subTest(token=token):
                self.assertTrue(is_access_point_device(_dev(manufacturer=token)))

        for non_match in ("Swapping", "Meshing", "Boosters", "Airports"):
            with self.subTest(non_match=non_match):
                self.assertFalse(is_access_point_device(_dev(name=non_match)))

    def test_satellite_network_hints(self):
        self.assertTrue(is_access_point_device(_dev(name="Living Room Satellite", model="Velop")))
        self.assertTrue(is_access_point_device(_dev(name="Hallway Satellite", manufacturer="TP-Link")))
        self.assertTrue(is_access_point_device(_dev(name="Garage Satellite", manufacturer="ASUS")))
        self.assertFalse(is_access_point_device(_dev(name="Voice Satellite", manufacturer="FutureProofHomes")))

    def test_name_by_user_precedence(self):
        self.assertTrue(is_access_point_device(_dev(name="Generic", name_by_user="Guest Access Point")))
        self.assertFalse(is_access_point_device(_dev(name="Mesh Node", name_by_user="Kitchen Satellite")))


if __name__ == "__main__":
    unittest.main()
