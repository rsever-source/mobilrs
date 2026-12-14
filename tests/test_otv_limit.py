"""GİB resmî ÖTV muafiyet üst limiti ayrıştırma testleri."""

import unittest
from unittest import mock
from types import SimpleNamespace

import otv_service as otv


class OfficialOtvLimitTest(unittest.TestCase):
    def test_parses_target_year_limit_from_gib_page(self):
        html = (
            "<html><body><p>87.03 (2027 yılı için; hesaplanması gereken özel tüketim vergisi"
            " ve diğer her türlü vergiler dahil bedeli 3.673.700 TL’yi aşanlar hariç)</p></body></html>"
        )
        self.assertEqual(3_673_700, otv._parse_official_otv_limit(html, 2027))

    def test_parses_current_official_gib_page_wording(self):
        html = (
            "<html><body><p>87.03 (2026 yılı için; hesaplanması gereken özel tüketim vergisi "
            "ve diğer her türlü vergiler dahil bedeli 2.873.900 TL’yi aşanlar hariç)</p></body></html>"
        )
        self.assertEqual(2_873_900, otv._parse_official_otv_limit(html, 2026))

    def test_falls_back_to_official_gib_mirror_when_primary_page_has_no_limit(self):
        primary = SimpleNamespace(text="<html><body>GİB geçici sayfası</body></html>")
        mirror = SimpleNamespace(
            text=(
                "<html><body><p>87.03 (2026 yılı için; hesaplanması gereken özel tüketim vergisi "
                "ve diğer her türlü vergiler dahil bedeli 2.873.900 TL’yi aşanlar hariç)</p></body></html>"
            )
        )
        with mock.patch.object(otv, "_get", side_effect=[primary, mirror]) as get:
            self.assertEqual(2_873_900, otv._fetch_official_otv_limit(2026))
        self.assertEqual(2, get.call_count)
        self.assertEqual(otv.OTV_LIMIT_SOURCE_URL, get.call_args_list[0].args[0])
        self.assertEqual(otv.OTV_LIMIT_FALLBACK_URLS[0], get.call_args_list[1].args[0])

    def test_uses_current_official_gib_page_url(self):
        self.assertEqual(
            "https://gib.gov.tr/vergi-konulari/1_bireysel/8_engelliler_icin_vergi_avantajlari/8",
            otv.OTV_LIMIT_SOURCE_URL,
        )

    def test_parses_target_year_limit_when_gib_wording_changes(self):
        html = (
            "<html><body><p>87.03 kapsamında taşıtlar için 2026 yılı uygulamasında "
            "vergiler dahil üst sınır 2.873.900 TL’yi aşanlar hariçtir.</p></body></html>"
        )
        self.assertEqual(2_873_900, otv._parse_official_otv_limit(html, 2026))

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


    def test_ministry_pdf_url_tracks_target_year(self):
        fake_response = SimpleNamespace(content=b"%PDF-1.7")
        with mock.patch.object(otv, "_get", return_value=fake_response) as get:
            url, content = otv._find_ministry_pdf(2027)
        self.assertEqual(
            "https://www.sanayi.gov.tr/assets/pdf/birimler/2027YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf",
            url,
        )
        self.assertEqual(b"%PDF-1.7", content)
        get.assert_called_once_with(url)

    def test_legacy_cache_year_is_inferred_only_for_2026_limit(self):
        self.assertEqual(2026, otv._cached_limit_year({"limit": 2_873_900}))
        self.assertEqual(0, otv._cached_limit_year({"limit": 3_673_700}))


if __name__ == "__main__":
    unittest.main()
