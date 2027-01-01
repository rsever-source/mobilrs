"""ÖTV eski önbelleğinin yenileme hatasında korunması testleri."""

import unittest
from unittest import mock

import otv_service as otv


class PreviousOtvCacheTest(unittest.TestCase):
    def previous_cache(self, **overrides):
        year = otv.datetime.now(otv.TZ).year
        limit = 3_673_700 if year == 2027 else otv.LIMIT_2026
        data = {
            "cache_version": otv.CACHE_VERSION - 1,
            "limit": limit,
            "limit_year": year,
            "vehicles": [
                {
                    "brand": "Fiat",
                    "model": "Egea Sedan",
                    "trim": "Standart Donanım",
                    "price": 1_100_000,
                }
            ],
        }
        data.update(overrides)
        return data

    def test_loads_previous_version_from_gcs_for_same_year_fallback(self):
        previous = self.previous_cache()
        with mock.patch.object(otv, "gcs_load_json", return_value=previous):
            result = otv._load_previous_cache()
        self.assertEqual(previous["vehicles"], result["vehicles"])
        self.assertEqual(otv.CACHE_VERSION - 1, result["cache_version"])

    def test_rejects_previous_year_cache(self):
        previous = self.previous_cache(limit_year=otv.datetime.now(otv.TZ).year - 1)
        with mock.patch.object(otv, "gcs_load_json", return_value=previous):
            self.assertIsNone(otv._load_previous_cache())

    def test_rejects_current_or_newer_cache_as_previous(self):
        current = self.previous_cache(cache_version=otv.CACHE_VERSION)
        with mock.patch.object(otv, "gcs_load_json", return_value=current):
            self.assertIsNone(otv._load_previous_cache())

    def test_refresh_failure_returns_previous_version_vehicles(self):
        previous = self.previous_cache()
        with mock.patch.object(otv, "_load", return_value=None), \
             mock.patch.object(otv, "_load_previous_cache", return_value=previous), \
             mock.patch.object(otv, "_fetch_official_otv_limit",
                               side_effect=RuntimeError("GİB geçici olarak erişilemiyor")), \
             mock.patch.object(otv, "_find_ministry_pdf",
                               side_effect=RuntimeError("Bakanlık PDF geçici olarak erişilemiyor")) as ministry_pdf:
            result = otv.refresh_otv_data(force=True)

        ministry_pdf.assert_called_once_with(otv.datetime.now(otv.TZ).year)

        self.assertEqual(previous["vehicles"], result["vehicles"])
        self.assertIn("refresh_error", result)
        self.assertIn("refresh_failed_at", result)


if __name__ == "__main__":
    unittest.main()
