import unittest
from unittest.mock import MagicMock

from infra_intelligence.ingest.vayla_client import (
    MAINTENANCE_AREAS_LAYER,
    VAYLA_WFS_URL,
    MaintenanceArea,
    VaylaApiError,
    VaylaClient,
    parse_areas,
    parse_period,
)


def _feature(**props) -> dict:
    return {"type": "Feature", "geometry": None, "properties": props}


PAYLOAD = {"features": [
    _feature(urakka_nimi="Pello", kesto="2022-2027", urakoitsija="A Oy ", urakkakoodi="123", elinvoimakeskus="Lappi"),
    _feature(urakka_nimi="Kemijärvi - Posio", kesto="2025 – 2030", urakoitsija=None, urakkakoodi="", elinvoimakeskus="Lappi"),
    _feature(urakka_nimi="Ei kautta", kesto=None),
    _feature(urakka_nimi="", kesto="2024-2029"),
    _feature(urakka_nimi="Väärin päin", kesto="2029-2024"),
]}


def _resp(status: int, payload: dict | None = None) -> MagicMock:
    r = MagicMock(status_code=status, text="err")
    r.json.return_value = payload or {}
    return r


class ParsePeriodTest(unittest.TestCase):
    def test_valid_periods(self):
        self.assertEqual(parse_period("2022-2027"), (2022, 2027))
        self.assertEqual(parse_period(" 2025 – 2030 "), (2025, 2030))

    def test_invalid_periods(self):
        for value in [None, "", "2027", "22-27", "2029-2024", "2022-2027-2029"]:
            self.assertIsNone(parse_period(value), value)


class ParseAreasTest(unittest.TestCase):
    def test_keeps_named_areas_with_a_period(self):
        self.assertEqual(parse_areas(PAYLOAD), [
            MaintenanceArea("Pello", 2022, 2027, "A Oy", "123", "Lappi"),
            MaintenanceArea("Kemijärvi - Posio", 2025, 2030, None, None, "Lappi"),
        ])

    def test_empty_payload(self):
        self.assertEqual(parse_areas({}), [])
        self.assertEqual(parse_areas({"features": None}), [])


class VaylaClientTest(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.sleep = MagicMock()
        self.client = VaylaClient(self.session, sleep=self.sleep)

    def test_requests_layer_without_geometry(self):
        self.session.get.return_value = _resp(200, PAYLOAD)
        self.assertEqual(len(self.client.get_maintenance_areas()), 2)
        args, kwargs = self.session.get.call_args
        self.assertEqual(args[0], VAYLA_WFS_URL)
        self.assertEqual(kwargs["params"]["typeNames"], MAINTENANCE_AREAS_LAYER)
        self.assertNotIn("geom", kwargs["params"]["propertyName"])

    def test_retries_server_errors(self):
        self.session.get.side_effect = [_resp(503), _resp(200, PAYLOAD)]
        self.assertEqual(len(self.client.get_maintenance_areas()), 2)
        self.sleep.assert_called_once()

    def test_raises_on_client_error(self):
        self.session.get.return_value = _resp(400)
        with self.assertRaises(VaylaApiError):
            self.client.get_maintenance_areas()

    def test_gives_up_after_retries(self):
        self.session.get.return_value = _resp(503)
        with self.assertRaises(VaylaApiError):
            self.client.get_maintenance_areas()
        self.assertEqual(self.session.get.call_count, 3)


if __name__ == "__main__":
    unittest.main()
