"""ÖTV Dacia entegrasyonu testleri.

Tüm testler sabit (fixture) verilerle çalışır; canlı Dacia veya Bakanlık
servislerine ağ çağrısı yapılmaz.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

import otv_service as otv

HEADER = [
    "SIRA",
    "FİRMA",
    "MARKA",
    "TİCARİ AD (MODEL)",
    "ARAÇ KATEGORİSİ VE SINIFI",
    "MOTOR HACMİ/GÜCÜ",
    "YAKIT TÜRÜ",
    "ŞANZIMAN TİPİ",
    "DONANIM PAKET TÜRÜ",
    "YERLİ KATKI ORANI (%)",
    "SON GEÇERLİLİK TARİHİ",
]


def ministry_row(sira, marka, model, kategori, motor, yakit, sanziman, donanim, oran,
                 firma="Oyak Renault Otomobil Fabrikaları A.Ş."):
    return [str(sira), firma, marka, model, kategori, motor, yakit, sanziman, donanim, oran, "10.11.2027"]


# 2026 Bakanlık yerli katkı PDF'indeki 7 Dacia satırının karşılığı.
DACIA_TABLE = [
    HEADER,
    ministry_row(118, "DACIA", "STRIKER", "M1", "1.789 cm3", "HİBRİT", "OTOMATİK", "EXPRESSION", "43,81"),
    ministry_row(119, "DACIA", "STRIKER", "M1", "1.789 cm3", "HİBRİT", "OTOMATİK", "JOURNEY", "44,06"),
    ministry_row(120, "DACIA", "STRIKER", "M1", "1.199 cm3", "BENZİN", "OTOMATİK", "EXTREME 4X4", "41,62"),
    ministry_row(121, "DACIA", "STRIKER", "M1", "1.199 cm3", "BENZİN", "OTOMATİK", "JOURNEY 4X4", "41,86"),
    ministry_row(122, "DACIA", "STRIKER", "M1", "1.199 cm3", "BENZİN/LPG", "OTOMATİK", "EXPRESSION", "41,15"),
    ministry_row(123, "DACIA", "STRIKER", "M1", "1.199 cm3", "BENZİN/LPG", "OTOMATİK", "JOURNEY", "41,89"),
    ministry_row(124, "DACIA", "STRIKER", "M1", "1.199 cm3", "BENZİN/LPG", "MANUEL", "EXPRESSION", "40,63"),
]


def model_state(label, grades):
    return {"page": {"data": {"modelParams": {"data": {"label": label, "grades": grades}}}}}


def version(label, energy, gearbox, price, engine_size=None, fuel_type=None):
    data = {
        "label": label,
        "energyCategory": energy,
        "gearboxTypeCode": gearbox,
        "startingPrice": price,
    }
    if engine_size is not None:
        data["engineSize"] = engine_size
    if fuel_type is not None:
        data["fuelType"] = fuel_type
    return data


def state_html(state):
    """Dacia sayfasındaki window.APP_STATE=JSON.parse("...") bloğunu taklit eder."""
    inner = json.dumps(state, ensure_ascii=False)
    return "<html><script>window.APP_STATE=JSON.parse(%s);</script></html>" % json.dumps(
        inner, ensure_ascii=False
    )


STRIKER_URL = "https://www.dacia.com.tr/hybrid-araclar/striker.html"
LOGAN_URL = "https://www.dacia.com.tr/modeller/yeni-logan.html"
SANDERO_URL = "https://www.dacia.com.tr/modeller/yeni-sandero-bi1-ph2.html"
STEPWAY_URL = "https://www.dacia.com.tr/modeller/yeni-sandero-stepway-bi1-ph2.html"

STRIKER_STATE = model_state("Striker", [
    {"label": "Expression", "versions": [
        version("expression mild hybrid-G 140 auto", "icebifuellpg", "6ATGB", 1998999.99,
                engine_size=1199, fuel_type="LPG Benzinli"),
    ]},
    {"label": "Journey", "versions": [
        version("journey mild hybrid-G 140 auto", "icebifuellpg", "6ATGB", 2099000,
                engine_size=1199, fuel_type="LPG Benzinli"),
        version("journey hybrid 155", "hev", "BVH4", 2248999.99,
                engine_size=1789, fuel_type="Full Hybrid"),
    ]},
    {"label": "Extreme", "versions": [
        version("extreme 4x4 TCe 110", "icemonofuel", "BVM6", 2400000,
                engine_size=1199, fuel_type="Benzinli"),
    ]},
])

LOGAN_STATE = model_state("Yeni Logan", [
    {"label": "essential", "versions": [
        version("essential TCe 100", "icemonofuel", "BVM6", 1328000),
    ]},
    {"label": "expression", "versions": [
        version("expression Eco-G 120 auto", "icebifuellpg", "BVA6", 1614999.99),
    ]},
])

SANDERO_STATE = model_state("Yeni Sandero", [
    {"label": "Expression", "versions": [
        version("expression TCe 100", "icemonofuel", "BVM6", 1390000.01),
    ]},
])

STEPWAY_STATE = model_state("Yeni Sandero", [
    {"label": "Expression", "versions": [
        version("stepway expression Eco-G 120 auto", "icebifuellpg", "BVA6", 1630000),
    ]},
])


class DaciaMinistryParsingTest(unittest.TestCase):
    def test_reads_all_seven_dacia_rows(self):
        rows = [
            r for r in otv._ministry_rows_from_tables([DACIA_TABLE])
            if r["brand_key"] == "DACIA"
        ]
        self.assertEqual(7, len(rows))
        first = rows[0]
        self.assertEqual("Dacia", first["brand"])
        self.assertEqual("STRIKER", first["model"])
        self.assertEqual("EXPRESSION", first["trim"])
        self.assertEqual("HİBRİT", first["fuel"])
        self.assertEqual("OTOMATİK", first["transmission"])
        self.assertAlmostEqual(43.81, first["locality"], places=2)

    def test_existing_brand_layouts_still_parsed(self):
        renault = ministry_row(1, "RENAULT", "CLIO", "M1", "999 cm3", "BENZİN", "OTOMATİK", "EVOLUTION PLUS", "45,10")
        togg = ["TOGG", "T10X", "M1", "V1 88 kW", "ELEKTRİK", "OTOMATİK", "V1 RWD STANDART MENZİL", "50,00", "1.12.2027"]
        rows = otv._ministry_rows_from_tables([[HEADER, renault, togg]])

        renault_row = next(r for r in rows if r["brand_key"] == "RENAULT")
        self.assertEqual("CLIO", renault_row["model"])
        self.assertEqual("EVOLUTION PLUS", renault_row["trim"])
        self.assertAlmostEqual(45.10, renault_row["locality"], places=2)

        togg_row = next(r for r in rows if r["brand_key"] == "TOGG")
        self.assertEqual("T10X", togg_row["model"])
        self.assertEqual("V1 RWD STANDART MENZİL", togg_row["trim"])
        self.assertAlmostEqual(50.00, togg_row["locality"], places=2)


class DaciaCandidateTest(unittest.TestCase):
    def test_locality_floor_filters_candidates(self):
        rows = otv._ministry_rows_from_tables([DACIA_TABLE])
        candidates = otv._dacia_candidates_from_ministry(rows)
        self.assertTrue(candidates)
        self.assertTrue(all(c["locality"] >= otv.MIN_LOCALITY for c in candidates))

        low = dict(candidates[0])
        low["trim"] = "DÜŞÜK YERLİLİK"
        low["locality"] = otv.MIN_LOCALITY - 0.5
        self.assertEqual(len(candidates), len(otv._dacia_candidates_from_ministry(rows + [low])))

    def test_engine_variants_are_kept_separate(self):
        rows = otv._ministry_rows_from_tables([DACIA_TABLE])
        journey = [
            c for c in otv._dacia_candidates_from_ministry(rows) if c["trim"] == "JOURNEY"
        ]
        self.assertEqual(2, len(journey))
        self.assertEqual({"HİBRİT", "BENZİN/LPG"}, {c["fuel"] for c in journey})

    def test_other_brands_are_not_dacia_candidates(self):
        renault = ministry_row(1, "RENAULT", "CLIO", "M1", "999 cm3", "BENZİN", "OTOMATİK", "EVOLUTION PLUS", "45,10")
        rows = otv._ministry_rows_from_tables([[HEADER, renault]])
        self.assertEqual([], otv._dacia_candidates_from_ministry(rows))


class DaciaFuelTypeFallbackTest(unittest.TestCase):
    def test_official_lpg_petrol_text_matches_even_if_energy_code_changes(self):
        self.assertTrue(
            otv._dacia_fuel_ok(
                "BENZİN/LPG", "HYBRID48", "LPG Benzinli", "mild hybrid-G 140 auto"
            )
        )

    def test_full_hybrid_ministry_row_does_not_match_mild_hybrid_lpg(self):
        self.assertFalse(
            otv._dacia_fuel_ok(
                "HİBRİT", "HEV", "LPG Benzinli", "mild hybrid-G 140 auto"
            )
        )

    def test_full_hybrid_row_matches_explicit_full_hybrid(self):
        self.assertTrue(
            otv._dacia_fuel_ok(
                "HİBRİT", "HEV", "Full Hybrid", "hybrid 155"
            )
        )


class DaciaOfficialPriceTest(unittest.TestCase):
    @staticmethod
    def cache_for(entries):
        cache = {"DACIA_MODEL_PAGES": [(name, url) for name, url, _ in entries]}
        for _name, url, state in entries:
            cache[otv._dacia_version_url(url)] = (None, "", state_html(state))
        return cache

    @staticmethod
    def item(**overrides):
        base = {
            "brand": "Dacia",
            "brand_key": "DACIA",
            "model": "STRIKER",
            "model_key": "STRIKER",
            "trim": "EXPRESSION",
            "locality": 41.15,
        }
        base.update(overrides)
        return base

    def striker_cache(self):
        return self.cache_for([("STRIKER", STRIKER_URL, STRIKER_STATE)])

    def test_expression_mild_hybrid_price(self):
        info = otv._dacia_price(self.item(fuel="BENZİN/LPG", transmission="OTOMATİK"), self.striker_cache())
        self.assertIsNotNone(info)
        price, url = info
        self.assertEqual(1999000, price)  # 1.998.999,99 TL -> resmî liste fiyatı yuvarlanır
        self.assertTrue(url.endswith("/striker/modeller-versiyonlar.html"))

    def test_journey_mild_hybrid_price(self):
        info = otv._dacia_price(
            self.item(trim="JOURNEY", fuel="BENZİN/LPG", transmission="OTOMATİK"),
            self.striker_cache(),
        )
        self.assertEqual(2099000, info[0])

    def test_journey_full_hybrid_price(self):
        info = otv._dacia_price(
            self.item(trim="JOURNEY", fuel="HİBRİT", transmission="OTOMATİK"),
            self.striker_cache(),
        )
        self.assertEqual(2249000, info[0])

    def test_four_wheel_drive_row_has_no_official_version(self):
        info = otv._dacia_price(
            self.item(trim="EXTREME 4X4", fuel="BENZİN", transmission="OTOMATİK"),
            self.striker_cache(),
        )
        self.assertIsNone(info)

    def test_manual_and_automatic_are_not_mixed(self):
        info = otv._dacia_price(
            self.item(fuel="BENZİN/LPG", transmission="MANUEL"),
            self.striker_cache(),
        )
        self.assertIsNone(info)

    def test_expression_full_hybrid_is_not_offered(self):
        info = otv._dacia_price(
            self.item(fuel="HİBRİT", transmission="OTOMATİK"),
            self.striker_cache(),
        )
        self.assertIsNone(info)

    def test_multiple_dacia_models_are_supported(self):
        cache = self.cache_for([
            ("LOGAN", LOGAN_URL, LOGAN_STATE),
            ("SANDERO", SANDERO_URL, SANDERO_STATE),
            ("SANDERO STEPWAY", STEPWAY_URL, STEPWAY_STATE),
        ])

        logan = otv._dacia_price(
            self.item(model="LOGAN", model_key="LOGAN", trim="EXPRESSION",
                      fuel="BENZİN/LPG", transmission="OTOMATİK"),
            cache,
        )
        self.assertEqual(1615000, logan[0])

        sandero = otv._dacia_price(
            self.item(model="SANDERO", model_key="SANDERO", trim="EXPRESSION",
                      fuel="BENZİN", transmission="MANUEL"),
            cache,
        )
        self.assertEqual(1390000, sandero[0])

        stepway = otv._dacia_price(
            self.item(model="SANDERO STEPWAY", model_key="SANDERO STEPWAY", trim="EXPRESSION",
                      fuel="BENZİN/LPG", transmission="OTOMATİK"),
            cache,
        )
        self.assertEqual(1630000, stepway[0])

    def test_unknown_model_has_no_price(self):
        cache = self.cache_for([("STRIKER", STRIKER_URL, STRIKER_STATE)])
        info = otv._dacia_price(
            self.item(model="DUSTER", model_key="DUSTER", fuel="BENZİN", transmission="OTOMATİK"),
            cache,
        )
        self.assertIsNone(info)


class DaciaEligibilityRuleTest(unittest.TestCase):
    def test_price_cap_boundary(self):
        self.assertTrue(otv._price_within_limit(otv.LIMIT_2026))
        self.assertFalse(otv._price_within_limit(otv.LIMIT_2026 + 1))
        self.assertFalse(otv._price_within_limit(None))

    def test_vehicle_above_cap_is_rejected(self):
        self.assertGreater(3_500_000, otv.LIMIT_2026)
        self.assertFalse(otv._price_within_limit(3_500_000))


class DaciaCacheFallbackTest(unittest.TestCase):
    def test_source_failure_keeps_previous_cache(self):
        old = {
            "cache_version": otv.CACHE_VERSION,
            "limit": otv.LIMIT_2026,
            "updated_at": "01.01.2026 08:00",
            "vehicles": [
                {"brand": "Fiat", "model": "Egea Sedan", "trim": "Standart Donanım", "price": 1_100_000},
            ],
        }
        with mock.patch.object(otv, "_load", return_value=dict(old)), \
                mock.patch.object(otv, "_find_ministry_pdf", side_effect=RuntimeError("kaynak kapalı")):
            result = otv.refresh_otv_data(force=True)

        self.assertEqual(old["vehicles"], result["vehicles"])
        self.assertIn("refresh_error", result)


class DaciaAssetWiringTest(unittest.TestCase):
    def test_logo_asset_exists(self):
        root = Path(otv.__file__).resolve().parent
        logo = root / "brand-logos" / "dacia.svg"
        self.assertTrue(logo.is_file(), "brand-logos/dacia.svg eksik")
        svg = logo.read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("Dacia", svg)
        self.assertIn("<path", svg)

    def test_frontend_serves_and_maps_logo(self):
        root = Path(otv.__file__).resolve().parent
        source = (root / "excel_vlookup_api.py").read_text(encoding="utf-8")
        self.assertIn('"dacia.svg"', source)
        self.assertIn("dacia:'dacia.svg'", source)


class DaciaEngineAndTaxClassTest(unittest.TestCase):
    @staticmethod
    def cache():
        cache = {"DACIA_MODEL_PAGES": [("STRIKER", STRIKER_URL)]}
        cache[otv._dacia_version_url(STRIKER_URL)] = (None, "", state_html(STRIKER_STATE))
        return cache

    @staticmethod
    def item(**overrides):
        base = {
            "brand": "Dacia",
            "brand_key": "DACIA",
            "model": "STRIKER",
            "model_key": "STRIKER",
            "trim": "JOURNEY",
            "locality": 41.89,
        }
        base.update(overrides)
        return base

    def resolve(self, fuel, **overrides):
        item = self.item(fuel=fuel, transmission="OTOMATİK", **overrides)
        info = otv._dacia_price(item, self.cache())
        self.assertIsNotNone(info, "resmî sürüm eşleşmedi: %s" % fuel)
        return item, info[0]

    def test_mild_hybrid_fields_are_separate_and_verified(self):
        item, price = self.resolve("BENZİN/LPG")
        self.assertEqual(2099000, price)
        self.assertEqual(1199, item["engine_cc"])
        self.assertEqual("Mild Hybrid", item["hybrid_type"])
        # Resmî kaynakta yayımlanmayan güçler uydurulmaz, boş kalır.
        self.assertIsNone(item["electric_motor_kw"])
        self.assertIsNone(item["hsg_kw"])
        self.assertEqual(0.80, item["otv_rate"])
        self.assertTrue(item["tax_verified"])
        self.assertEqual("Journey Mild Hybrid-G 140", otv._display_trim(item))

    def test_full_hybrid_tax_class_is_not_verified(self):
        item, price = self.resolve("HİBRİT")
        self.assertEqual(2249000, price)
        self.assertEqual(1789, item["engine_cc"])
        self.assertEqual("Full Hybrid", item["hybrid_type"])
        self.assertIsNone(item["electric_motor_kw"])
        self.assertIsNone(item["hsg_kw"])
        self.assertIsNone(item["otv_rate"])
        self.assertFalse(item["tax_verified"])
        self.assertIn("50 kW", item["tax_note"])
        self.assertIn("68 HP", item["tax_note"])
        self.assertIn("36 kW", item["tax_note"])
        self.assertIn("dacia.com.tr", item["tax_note"])
        self.assertIn("cdn.group.renault.com", item["tax_note"])
        self.assertEqual("Journey Full Hybrid 155", otv._display_trim(item))

    def test_journey_mild_and_full_hybrid_stay_separate(self):
        rows = otv._ministry_rows_from_tables([DACIA_TABLE])
        candidates = [
            c for c in otv._dacia_candidates_from_ministry(rows) if c["trim"] == "JOURNEY"
        ]
        resolved = {}
        for candidate in candidates:
            info = otv._dacia_price(candidate, self.cache())
            if info:
                resolved[candidate["fuel"]] = candidate
        self.assertEqual({"BENZİN/LPG", "HİBRİT"}, set(resolved))
        mild, full = resolved["BENZİN/LPG"], resolved["HİBRİT"]
        self.assertAlmostEqual(41.89, mild["locality"], places=2)
        self.assertAlmostEqual(44.06, full["locality"], places=2)
        self.assertNotEqual(otv._display_trim(mild), otv._display_trim(full))

    def test_rate_bands_use_official_matrah_thresholds(self):
        bands = otv.DACIA_OTV_BANDS_1400
        self.assertEqual(0.70, otv._otv_rate_from_bands(1_000_000, bands))
        self.assertEqual(0.75, otv._otv_rate_from_bands(1_600_000, bands))
        self.assertEqual(0.80, otv._otv_rate_from_bands(1_999_000, bands))
        self.assertEqual(0.90, otv._otv_rate_from_bands(2_500_000, bands))

    def test_engine_cc_reads_official_and_ministry_formats(self):
        self.assertEqual(1199, otv._engine_cc(1199))
        self.assertEqual(1789, otv._engine_cc("1789"))
        self.assertEqual(1789, otv._engine_cc(None, "1.789 cm3"))
        self.assertEqual(1199, otv._engine_cc(None, "1.199 cm3"))
        self.assertEqual(1199, otv._engine_cc(None, "1.199"))
        self.assertEqual(1199, otv._engine_cc(None, "1,199"))
        self.assertEqual(999, otv._engine_cc(None, "999 cm3"))
        self.assertIsNone(otv._engine_cc(None, ""))


class DaciaRefreshIntegrationTest(unittest.TestCase):
    def test_refresh_exposes_engine_and_tax_fields(self):
        rows = otv._ministry_rows_from_tables([DACIA_TABLE])
        state_cache = {
            otv._dacia_version_url(STRIKER_URL): (None, "", state_html(STRIKER_STATE))
        }
        real_versions = otv._dacia_versions

        def fake_versions(page_url, cache):
            return real_versions(page_url, state_cache)

        with mock.patch.object(otv, "_load", return_value=None), \
                mock.patch.object(otv, "_save", side_effect=lambda data: data), \
                mock.patch.object(otv, "_fetch_official_otv_limit", return_value=2_873_900), \
                mock.patch.object(
                    otv, "_find_ministry_pdf",
                    return_value=("https://example.test/yerli.pdf", b"pdf"),
                ), \
                mock.patch.object(otv, "_parse_ministry_pdf", return_value=rows), \
                mock.patch.object(otv, "_togg_candidates_from_ministry", return_value=[]), \
                mock.patch.object(otv, "_dacia_page_candidates", return_value=[STRIKER_URL]), \
                mock.patch.object(otv, "_dacia_versions", side_effect=fake_versions):
            data = otv.refresh_otv_data(force=True)

        dacia = [v for v in data["vehicles"] if v["brand"] == "Dacia"]
        self.assertEqual(3, len(dacia))
        by_trim = {v["trim"]: v for v in dacia}

        mild = by_trim["Journey Mild Hybrid-G 140"]
        self.assertEqual(2099000, mild["price"])
        self.assertEqual(1199, mild["engine_cc"])
        self.assertEqual("Mild Hybrid", mild["hybrid_type"])
        self.assertAlmostEqual(41.89, mild["locality"], places=2)
        self.assertEqual(0.80, mild["otv_rate"])
        self.assertTrue(mild["tax_verified"])

        # Vergi sınıfı doğrulanamasa da araç listede kalır; muaf fiyat oranı boş kalır.
        full = by_trim["Journey Full Hybrid 155"]
        self.assertEqual(2249000, full["price"])
        self.assertEqual(1789, full["engine_cc"])
        self.assertIsNone(full["otv_rate"])
        self.assertFalse(full["tax_verified"])
        self.assertIn("Expression Mild Hybrid-G 140", by_trim)


if __name__ == "__main__":
    unittest.main()
