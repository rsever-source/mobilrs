"""GİB resmî ÖTV muafiyet üst limiti ayrıştırma testleri."""

import unittest

import otv_service as otv


class OfficialOtvLimitTest(unittest.TestCase):
    def test_parses_target_year_limit_from_gib_page(self):
        html = (
            "<html><body><p>87.03 (2027 yılı için; hesaplanması gereken özel tüketim vergisi"
            " ve diğer her türlü vergiler dahil bedeli 3.673.700 TL’yi aşanlar hariç)</p></body></html>"
        )
        self.assertEqual(3_673_700, otv._parse_official_otv_limit(html, 2027))

    def test_does_not_reuse_previous_year_limit(self):
        html = "<p>87.03 (2026 yılı için; vergiler dahil bedeli 2.873.900 TL’yi aşanlar hariç)</p>"
        with self.assertRaises(RuntimeError):
            otv._parse_official_otv_limit(html, 2027)

    def test_rejects_unreasonable_limit(self):
        html = "<p>87.03 (2027 yılı için; vergiler dahil bedeli 99 TL’yi aşanlar hariç)</p>"
        with self.assertRaises(RuntimeError):
            otv._parse_official_otv_limit(html, 2027)

    def test_price_comparison_uses_supplied_official_limit(self):
        self.assertTrue(otv._price_within_limit(3_600_000, 3_673_700))
        self.assertFalse(otv._price_within_limit(3_673_701, 3_673_700))

    def test_legacy_cache_year_is_inferred_only_for_2026_limit(self):
        self.assertEqual(2026, otv._cached_limit_year({"limit": 2_873_900}))
        self.assertEqual(0, otv._cached_limit_year({"limit": 3_673_700}))


if __name__ == "__main__":
    unittest.main()