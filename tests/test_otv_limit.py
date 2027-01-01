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


    def test_refresh_continues_vehicle_update_with_cached_same_year_limit_when_gib_fails(self):
        year = otv.datetime.now(otv.TZ).year
        current_limit = 3_673_700 if year == 2027 else otv.LIMIT_2026
        old_cache = {
            "cache_version": otv.CACHE_VERSION,
            "vehicles": [{"brand": "Old", "model": "Vehicle"}],
            "limit": current_limit,
            "limit_year": year,
            "limit_source": otv.OTV_LIMIT_SOURCE_URL,
            "limit_checked_at": "12.12.2026 23:32",
            "updated_at": "12.12.2026 23:32",
        }
        ministry_item = {
            "brand": "Renault",
            "brand_key": "RENAULT",
            "model": "Clio",
            "model_key": "CLIO",
            "trim": "Evolution",
            "locality": 80.0,
        }

        with (
            mock.patch.object(otv, "_load", return_value=old_cache),
            mock.patch.object(otv, "_fetch_official_otv_limit", side_effect=RuntimeError("GİB erişilemiyor")),
            mock.patch.object(
                otv, "_find_ministry_pdf",
                return_value=("https://example.test/yerli.pdf", b"pdf"),
            ) as ministry_pdf,
            mock.patch.object(otv, "_parse_ministry_pdf", return_value=[ministry_item]),
            mock.patch.object(otv, "_eligible_packages", return_value=[ministry_item]),
            mock.patch.object(otv, "_togg_candidates_from_ministry", return_value=[]),
            mock.patch.object(otv, "_dacia_candidates_from_ministry", return_value=[]),
            mock.patch.object(otv, "_resolve_price", return_value=(2_000_000, "https://renault.example/price")),
            mock.patch.object(otv, "_save", side_effect=lambda data: data),
        ):
            refreshed = otv.refresh_otv_data(force=True)

        ministry_pdf.assert_called_once_with(year)
        self.assertEqual(current_limit, refreshed["limit"])
        self.assertEqual("cached_same_year", refreshed["limit_status"])
        self.assertEqual("12.12.2026 23:32", refreshed["limit_checked_at"])
        self.assertEqual("GİB erişilemiyor", refreshed["limit_fetch_error"])
        self.assertEqual("Clio", refreshed["vehicles"][0]["model"])

    def test_refresh_excludes_unverified_tax_packages_even_when_old_cache_is_fresh(self):
        year = otv.datetime.now(otv.TZ).year
        timestamp = otv.datetime.now(otv.TZ).strftime("%d.%m.%Y %H:%M")
        old_cache = {
            "cache_version": otv.CACHE_VERSION,
            "vehicles": [
                {
                    "brand": "Dacia",
                    "model": "Striker",
                    "trim": "Journey Full Hybrid 155",
                    "price": 2_249_000,
                    "tax_verified": False,
                },
                {
                    "brand": "Dacia",
                    "model": "Striker",
                    "trim": "Expression Mild Hybrid-G 140",
                    "price": 1_999_000,
                    "tax_verified": True,
                },
            ],
            "limit": 2_873_900,
            "limit_year": year,
            "updated_at": timestamp,
        }
        verified = {
            "brand": "Dacia",
            "brand_key": "DACIA",
            "model": "Striker",
            "model_key": "STRIKER",
            "trim": "Expression Mild Hybrid-G 140",
            "fuel": "Hibrit",
            "transmission": "Otomatik",
            "locality": 41.15,
        }
        unverified = {
            "brand": "Dacia",
            "brand_key": "DACIA",
            "model": "Striker",
            "model_key": "STRIKER",
            "trim": "Journey Full Hybrid 155",
            "fuel": "Hibrit",
            "transmission": "Otomatik",
            "locality": 44.06,
        }

        def resolve_price(item, _cache):
            if item["trim"] == unverified["trim"]:
                item.update({
                    "tax_verified": False,
                    "otv_rate": None,
                    "tax_note": "Teknik doğrulama bulunamadı.",
                })
            else:
                item.update({"tax_verified": True, "otv_rate": 0.80})
            return 1_500_000, "https://www.dacia.com.tr/fiyat-listesi"

        with (
            mock.patch.object(otv, "_load", return_value=old_cache),
            mock.patch.object(otv, "_fetch_official_otv_limit", return_value=2_873_900),
            mock.patch.object(
                otv, "_find_ministry_pdf",
                return_value=("https://example.test/yerli.pdf", b"pdf"),
            ) as ministry_pdf,
            mock.patch.object(otv, "_parse_ministry_pdf", return_value=[verified, unverified]),
            mock.patch.object(otv, "_eligible_packages", return_value=[]),
            mock.patch.object(otv, "_togg_candidates_from_ministry", return_value=[]),
            mock.patch.object(otv, "_dacia_candidates_from_ministry", return_value=[verified, unverified]),
            mock.patch.object(otv, "_resolve_price", side_effect=resolve_price),
            mock.patch.object(otv, "_save", side_effect=lambda data: data),
        ):
            refreshed = otv.refresh_otv_data(force=False)

        ministry_pdf.assert_called_once_with(year)
        self.assertEqual(otv.CACHE_VERSION, refreshed["cache_version"])
        self.assertEqual(1, len(refreshed["vehicles"]))
        self.assertEqual("Expression Mild Hybrid-G 140", refreshed["vehicles"][0]["trim"])
        self.assertTrue(refreshed["vehicles"][0]["tax_verified"])
        self.assertNotIn(
            "Journey Full Hybrid 155",
            [vehicle["trim"] for vehicle in refreshed["vehicles"]],
        )

    def test_refresh_failure_does_not_restore_unverified_cached_vehicles(self):
        year = otv.datetime.now(otv.TZ).year
        timestamp = otv.datetime.now(otv.TZ).strftime("%d.%m.%Y %H:%M")
        old_cache = {
            "cache_version": otv.CACHE_VERSION,
            "vehicles": [
                {"brand": "Dacia", "trim": "Journey Full Hybrid 155", "tax_verified": False},
                {"brand": "Dacia", "trim": "Expression Mild Hybrid-G 140", "tax_verified": True},
            ],
            "limit": 2_873_900,
            "limit_year": year,
            "updated_at": timestamp,
        }
        with (
            mock.patch.object(otv, "_load", return_value=old_cache),
            mock.patch.object(otv, "_fetch_official_otv_limit", return_value=2_873_900),
            mock.patch.object(
                otv, "_find_ministry_pdf",
                side_effect=RuntimeError("Bakanlık PDF erişilemiyor"),
            ),
        ):
            refreshed = otv.refresh_otv_data(force=False)

        self.assertEqual(
            ["Expression Mild Hybrid-G 140"],
            [vehicle["trim"] for vehicle in refreshed["vehicles"]],
        )
        self.assertIn("refresh_error", refreshed)


    def test_parses_2027_limit_from_official_gazette_amendment(self):
        text = (
            "ÖZEL TÜKETİM VERGİSİ (II) SAYILI LİSTE UYGULAMA GENEL TEBLİĞİ "
            "2.873.900 TL ibareleri 3.673.700 TL'nin şeklinde değiştirilmiştir. "
            "Bu Tebliğ 1/1/2027 tarihinde yürürlüğe girer."
        )
        self.assertEqual(
            3_673_700,
            otv._parse_official_otv_limit_amendment_text(text, 2027),
        )

    def test_gib_stale_pages_fall_back_to_official_2027_gazette(self):
        primary = SimpleNamespace(
            text="<p>87.03 2026 yılı için 2.873.900 TL</p>",
            content=b"html",
        )
        mirror = SimpleNamespace(
            text="<p>87.03 2026 yılı için 2.873.900 TL</p>",
            content=b"html",
        )
        gazette = SimpleNamespace(content=b"%PDF-1.7")
        with (
            mock.patch.object(otv, "_get", side_effect=[primary, mirror, gazette]) as get,
            mock.patch.object(
                otv, "_parse_official_otv_limit_amendment", return_value=3_673_700
            ),
        ):
            self.assertEqual(3_673_700, otv._fetch_official_otv_limit(2027))
        self.assertEqual(3, get.call_count)
        self.assertEqual(
            otv.OTV_LIMIT_AMENDMENT_URLS[2027],
            get.call_args_list[2].args[0],
        )

    def test_finds_latest_available_ministry_pdf_when_2027_file_is_not_published(self):
        target_url = (
            "https://www.sanayi.gov.tr/assets/pdf/birimler/"
            "2027YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf"
        )
        old_url = (
            "https://www.sanayi.gov.tr/assets/pdf/birimler/"
            "2026YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf"
        )
        page = SimpleNamespace(
            text=(
                f'<a href="{old_url}">'
                "2026 Yılı Motorlu Araçlar Yerli Katkı Oranı Beyanları</a>"
            )
        )
        pdf = SimpleNamespace(content=b"%PDF-1.7")

        def fake_get(url, timeout=35):
            if url == target_url:
                raise RuntimeError("2027 PDF henüz yayımlanmadı")
            if url == otv.MINISTRY_PAGE:
                return page
            if url == old_url:
                return pdf
            raise RuntimeError(f"Unexpected URL: {url}")

        with mock.patch.object(otv, "_get", side_effect=fake_get):
            url, content = otv._find_ministry_pdf(2027)
        self.assertEqual(old_url, url)
        self.assertEqual(b"%PDF-1.7", content)

    def test_ministry_rows_keep_expiry_date_and_filter_expired_entries(self):
        rows = otv._ministry_rows_from_tables([[
            ["118", "Oyak Renault", "DACIA", "STRIKER", "M1", "1.789 cm3",
             "HIBRIT", "OTOMATIK", "JOURNEY", "44,06", "4.12.2027"],
            ["117", "Oyak Renault", "DACIA", "DUSTER", "M1", "1.789 cm3",
             "BENZIN", "OTOMATIK", "JOURNEY", "41,00", "31.12.2026"],
        ]])
        self.assertEqual(2, len(rows))
        self.assertEqual(otv.datetime(2027, 12, 4).date(), rows[0]["valid_until"])
        filtered = otv._filter_ministry_rows_by_validity(
            rows, otv.datetime(2027, 1, 1).date(), require_known=True
        )
        self.assertEqual(["STRIKER"], [row["model"] for row in filtered])

    def test_previous_year_ministry_rows_without_expiry_are_not_accepted(self):
        rows = [{"brand": "Renault", "model": "Clio", "valid_until": None}]
        self.assertEqual(
            [],
            otv._filter_ministry_rows_by_validity(
                rows, otv.datetime(2027, 1, 1).date(), require_known=True
            ),
        )


if __name__ == "__main__":
    unittest.main()
