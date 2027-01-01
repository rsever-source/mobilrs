import io
import json
import re
import threading
import unicodedata
from datetime import datetime
from urllib.parse import urljoin, parse_qs, unquote
from zoneinfo import ZoneInfo

from cloud_storage import load_json as gcs_load_json, save_json as gcs_save_json

import pdfplumber
import requests
from bs4 import BeautifulSoup

LIMIT_2026 = 2_873_900
MIN_LOCALITY = 40.0
OTV_REFRESH_LOCK = threading.Lock()
CACHE_FILE = "otv_cache.json"
CACHE_VERSION = 10
TZ = ZoneInfo("Europe/Istanbul")

MINISTRY_PAGE = "https://www.sanayi.gov.tr/merkez-birimi/6f188a931f68/yerli-mali"
MINISTRY_PDF = "https://www.sanayi.gov.tr/assets/pdf/birimler/2026YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/136.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.7",
    "Cache-Control": "no-cache",
}

# Uygun araç listesi burada tutulmaz. Adaylar yalnız Bakanlığın 2026 yerli katkı
# beyanından gelir; aşağıdakiler üretici/marka bazlı fiyat okuma kaynaklarıdır.
RENAULT_PACKAGE_URLS = {
    ("BOREAL", "EVOLUTION"): "https://www.renault.com.tr/hybrid-araclar/boreal/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM1",
    ("BOREAL", "TECHNO"): "https://www.renault.com.tr/hybrid-araclar/boreal/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM2",
    ("BOREAL", "ICONIC"): "https://www.renault.com.tr/hybrid-araclar/boreal/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM3",
    ("DUSTER", "EVOLUTION"): "https://www.renault.com.tr/hybrid-araclar/yeni-renault-duster/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM1",
    ("DUSTER", "TECHNO"): "https://www.renault.com.tr/hybrid-araclar/yeni-renault-duster/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM2",
    ("CLIO", "EVOLUTION PLUS"): "https://www.renault.com.tr/hybrid-araclar/yeni-clio/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM1",
    ("CLIO", "ESPRIT ALPINE"): "https://www.renault.com.tr/hybrid-araclar/yeni-clio/modeller-versiyonlar.html?gradeCode=ENS_MDL2P1SERIELIM2",
    ("MEGANE", "TOUCH"): "https://www.renault.com.tr/binek-araclar/megane-sedan.html",
    ("MEGANE", "ICON"): "https://www.renault.com.tr/binek-araclar/megane-sedan.html",
}

TOYOTA_MODEL_IDS = {
    "COROLLA": "65bfd91d-f2a8-4cbb-bdbc-3834b400492a",
    "C HR": "6c193d6b-514c-436f-ab43-654d97e601d8",
}
TOYOTA_MODEL_URLS = {
    "COROLLA": "https://www.toyota.com.tr/araba-modelleri/corolla-sedan",
    "C HR": "https://www.toyota.com.tr/araba-modelleri/c-hr",
}
TOYOTA_GRADE_URL = "https://dxp-webcarconfig.toyota-europe.com/v1/grade-selector/tr/tr?modelId={}"
HYUNDAI_CAMPAIGN_URL = "https://www.hyundai.com/tr/tr/satis/ozel-teklifler/arac-indirimi-programi.html"
HYUNDAI_PRICE_URL = "https://www.hyundai.com/tr/tr/satis/fiyat-listesi.html"
FIAT_DEALER_URL = "https://www.tanoto.com.tr/fiat-fiyat-listesi/"
FIAT_ULYSSE_URL = "https://www.tanoto.com.tr/arac-detay/ulysse/"
TOGG_URLS = {
    "T10X": "https://togg.com.tr/price-list",
    "T10F": "https://www.togg.com.tr/t10f-price-list",
}
TOGG_FALLBACK_TRIMS = {
    "T10X": ("V1 SR", "V2 LR", "V2 LR AWD"),
    "T10F": ("V1 SR", "V2 LR", "V2 LR AWD"),
}

# ---------- Dacia ----------
# Dacia Türkiye sitesi React tabanlı; sürüm, motor ve fiyat verisi sayfa HTML'ine
# sunucu tarafında gömülü geliyor (window.APP_STATE). Bu yüzden fiyatlar sonradan
# JavaScript ile yüklenmiyor ve tarayıcı çalıştırmadan okunabiliyor.
# Kaynak sayfa: <model>/modeller-versiyonlar.html
DACIA_MODELS_PAGE = "https://www.dacia.com.tr/modeller.html"
DACIA_VERSION_SUFFIX = "/modeller-versiyonlar.html"
# /modeller.html keşfi çalışmazsa kullanılacak doğrulanmış model sayfaları.
DACIA_MODEL_PAGES = (
    ("STRIKER", "https://www.dacia.com.tr/hybrid-araclar/striker.html"),
    ("LOGAN", "https://www.dacia.com.tr/modeller/yeni-logan.html"),
    ("SANDERO", "https://www.dacia.com.tr/modeller/yeni-sandero-bi1-ph2.html"),
    ("SANDERO STEPWAY", "https://www.dacia.com.tr/modeller/yeni-sandero-stepway-bi1-ph2.html"),
    ("JOGGER", "https://www.dacia.com.tr/modeller/yeni-jogger.html"),
)
# Bakanlık yakıt tanımı -> Dacia resmî energyCategory değerleri.
DACIA_FUEL_ENERGY = {
    "HIBRIT": {"HEV"},
    "BENZIN LPG": {"ICEBIFUELLPG"},
    "BENZIN": {"ICEMONOFUEL"},
    "DIZEL": {"ICEDIESEL"},
    "ELEKTRIK": {"EV"},
}
# 4760 sayılı Kanun (II) sayılı liste 1.87: 1400 cm³'ü geçmeyen sınıfta oran
# hibrit türüne göre ayrılmaz, yalnızca ÖTV matrahına bağlıdır.
# 1600-2000 cm³ hibrit sınıfı ise elektrik motoru gücünün 50 kW'ı geçmesine
# bağlıdır. Dacia Türkiye sayfası Hybrid 155 elektrik motorunu 68 HP olarak tanıtır
# (yaklaşık 50,7 kW); Dacia'nın Avrupa teknik föyü aynı sürüm için 36 kW verir.
# Bu çelişki ve Türkiye tip onay belgesi eksikliği nedeniyle eşik doğrulanmış sayılmaz.
DACIA_HYBRID_POWER_SOURCES = (
    "https://www.dacia.com.tr/hybrid-araclar/striker/guc-aktarma-sistemleri.html",
    "https://cdn.group.renault.com/dac/de/vehicles/broschueren-download/striker/Preisliste_Dacia_Striker.pdf.asset.pdf/1795515947796.pdf",
)
DACIA_OTV_BANDS_1400 = (
    (650_000, 0.70),
    (900_000, 0.75),
    (1_100_000, 0.80),
    (None, 0.90),
)
# Doğrulanmış Dacia sürümünden araca kopyalanan vergi/motor alanları.
DACIA_VEHICLE_FIELDS = (
    "engine_cc",
    "electric_motor_kw",
    "hsg_kw",
    "hybrid_type",
    "otv_rate",
    "tax_verified",
    "tax_note",
)


def _clean(v):
    return re.sub(r"\s+", " ", str(v or "").replace("\n", " ")).strip()


def _norm(v):
    s = unicodedata.normalize("NFKD", _clean(v))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).upper().replace("İ", "I")
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9]+", " ", s)).strip()


def _ratio(v):
    m = re.search(r"(\d{1,3}(?:[.,]\d{1,2})?)", str(v or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def _money(v):
    d = re.sub(r"\D", "", str(v or ""))
    return int(d) if d else None


OTV_LIMIT_SOURCE_URL = "https://gib.gov.tr/vergi-konulari/1_bireysel/8_engelliler_icin_vergi_avantajlari/8"
OTV_LIMIT_AMENDMENT_URLS = {
    2027: "https://www.resmigazete.gov.tr/eskiler/2026/12/20261231M5-11.pdf",
}

def _parse_official_otv_limit_amendment_text(text, target_year):
    """Resmî Gazete'deki yıl değişikliği tebliğinden doğrulanmış limiti al."""
    if int(target_year) != 2027:
        raise RuntimeError(f"{target_year} yılı için tanımlı ÖTV limit değişiklik tebliği yok")
    normalized = _clean(text).replace("’", "'").replace("“", '"').replace("”", '"')
    replacement = re.search(
        r"2\\.873\\.900\\s*TL.{0,250}?3\\.673\\.700\\s*TL",
        normalized,
        re.IGNORECASE,
    )
    effective = re.search(r"1\\s*/\\s*1\\s*/\\s*2027", normalized)
    if not replacement or not effective or "ÖZEL TÜKETİM VERGİSİ" not in normalized.upper():
        raise RuntimeError("2027 ÖTV limiti Resmî Gazete tebliğinde doğrulanamadı")
    return 3_673_700


def _parse_official_otv_limit_amendment(pdf_bytes, target_year):
    if not bytes(pdf_bytes).startswith(b"%PDF"):
        raise RuntimeError("ÖTV limit değişiklik kaynağı geçerli PDF değil")
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = " ".join(page.extract_text() or "" for page in pdf.pages)
    return _parse_official_otv_limit_amendment_text(text, target_year)


def _parse_official_otv_limit(html, target_year):
    """GİB sayfasından ilgili yılın resmî ÖTV muafiyet üst limitini okur."""
    soup = BeautifulSoup(html, "html.parser")
    text = _clean(soup.get_text(" ", strip=True))
    # GİB sayfasının metin yapısı değişebildiği için önce bilinen paragraf
    # biçimini, ardından hedef yıl + 87.03 bağlamındaki TL tutarını dene.
    pattern = rf"87\.03\s*\(\s*{int(target_year)}\s*yılı\s+için[^)]*?bedeli\s*([\d.]+)\s*TL"
    match = re.search(pattern, text, re.IGNORECASE)
    amount_text = match.group(1) if match else None

    if amount_text is None:
        year_positions = [m.start() for m in re.finditer(rf"\b{int(target_year)}\s*yılı\b", text, re.IGNORECASE)]
        for year_pos in year_positions:
            context = text[max(0, year_pos - 500):min(len(text), year_pos + 1200)]
            if not re.search(r"87\.03", context):
                continue
            amounts = re.findall(
                r"(?<!\d)(\d{1,2}(?:[. ]\d{3}){1,2})\s*(?:TL|₺)",
                context,
                re.IGNORECASE,
            )
            if amounts:
                amount_text = amounts[0]
                break

    if amount_text is None:
        raise RuntimeError(f"GİB sayfasında {target_year} yılı ÖTV üst limiti bulunamadı")
    amount = _money(amount_text)
    if amount is None or not 1_000_000 <= amount <= 20_000_000:
        raise RuntimeError(f"GİB sayfasındaki {target_year} yılı ÖTV limiti geçersiz")
    return amount

OTV_LIMIT_FALLBACK_URLS = (
    "https://sinop.gib.gov.tr/vergi-konulari/1_bireysel/8_engelliler_icin_vergi_avantajlari/8",
)

def _fetch_official_otv_limit(target_year):
    errors = []
    # GİB sayfası önce denenir; yıl sayfası güncellenmemişse ilgili Resmî
    # Gazete değişiklik tebliği ikinci doğrulama kaynağıdır.
    for url in (OTV_LIMIT_SOURCE_URL, *OTV_LIMIT_FALLBACK_URLS):
        try:
            response = _get(url, timeout=25)
            return _parse_official_otv_limit(response.text, target_year)
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    amendment_url = OTV_LIMIT_AMENDMENT_URLS.get(int(target_year))
    if amendment_url:
        try:
            response = _get(amendment_url, timeout=25)
            return _parse_official_otv_limit_amendment(response.content, target_year)
        except Exception as exc:
            errors.append(f"{amendment_url}: {exc}")

    raise RuntimeError(
        f"GİB/Resmî Gazete resmî kaynaklarından {target_year} yılı ÖTV limiti okunamadı: "
        + " | ".join(errors)
    )

def _cached_limit_year(data):
    try:
        if data.get("limit_year") is not None:
            return int(data["limit_year"])
        # Eski önbellek sürümlerinde yıl alanı yoktu.
        if int(data.get("limit") or 0) == LIMIT_2026:
            return 2026
    except (TypeError, ValueError):
        pass
    return 0

def _price_within_limit(price, limit=LIMIT_2026):
    """Araç fiyatını doğrulanmış resmî üst limit ile karşılaştır."""
    return price is not None and limit is not None and price <= limit


def _get(url, timeout=35):
    r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    r.raise_for_status()
    return r


def _page(url):
    r = _get(url)
    soup = BeautifulSoup(r.text, "html.parser")
    visible = BeautifulSoup(r.text, "html.parser")
    for tag in visible(["script", "style", "noscript"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", visible.get_text(" ", strip=True))
    raw = re.sub(r"\s+", " ", r.text)
    return soup, text, raw


def _find_ministry_pdf(target_year=None):
    """Hedef yılın PDF'i yoksa en yeni önceki resmî listeyi bul."""
    target_year = int(target_year or datetime.now(TZ).year)
    direct_url = (
        "https://www.sanayi.gov.tr/assets/pdf/birimler/"
        f"{target_year}YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf"
    )
    attempted = set()
    errors = []

    try:
        response = _get(direct_url)
        attempted.add(direct_url)
        if response.content[:4] == b"%PDF":
            return direct_url, response.content
        errors.append(f"{direct_url}: yanıt PDF değil")
    except Exception as exc:
        attempted.add(direct_url)
        errors.append(f"{direct_url}: {exc}")

    available = {}
    try:
        soup = BeautifulSoup(_get(MINISTRY_PAGE).text, "html.parser")
        for anchor in soup.find_all("a", href=True):
            label = _norm(anchor.get_text(" ", strip=True))
            href = urljoin(MINISTRY_PAGE, anchor["href"])
            candidate = _norm(label + " " + href)
            year_match = re.search(r"20\\d{2}", candidate)
            if (
                not year_match
                or "MOTORLU" not in candidate
                or "YERLI" not in candidate
            ):
                continue
            year = int(year_match.group(0))
            if year <= target_year:
                available[year] = href
    except Exception as exc:
        errors.append(f"{MINISTRY_PAGE}: {exc}")

    # Sayfadaki bağlantılar önceliklidir. Bağlantı listesi eksikse yıllık PDF
    # adlandırmasının önceki 3 yılını da sırayla dene.
    for year in range(target_year - 1, max(2019, target_year - 4) - 1, -1):
        available.setdefault(
            year,
            "https://www.sanayi.gov.tr/assets/pdf/birimler/"
            f"{year}YiliMotorluAraclarYerliKatkiOraniBeyanlari.pdf",
        )

    for year in sorted(available, reverse=True):
        url = available[year]
        if url in attempted:
            continue
        attempted.add(url)
        try:
            response = _get(url)
            if response.content[:4] == b"%PDF":
                return url, response.content
            errors.append(f"{url}: yanıt PDF değil")
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    raise RuntimeError(
        f"Bakanlık {target_year} yılı veya hâlen geçerli en yeni önceki yıl "
        "yerli katkı PDF dosyası indirilemedi: " + " | ".join(errors)
    )

def _parse_ministry_valid_until(value):
    """Bakanlık listesindeki tekil son geçerlilik tarihini gün olarak ayrıştır."""
    matches = re.findall(
        r"(?<!\\d)([0-3]?\\d)[./-]([01]?\\d)[./-](20\\d{2})(?!\\d)",
        _clean(value),
    )
    if len(matches) != 1:
        return None
    day, month, year = map(int, matches[0])
    try:
        return datetime(year, month, day).date()
    except ValueError:
        return None


def _filter_ministry_rows_by_validity(rows, as_of, require_known=False):
    """Eski yıl PDF'inde yalnız tarihi hâlâ geçerli beyanları tut."""
    filtered = []
    for row in rows or []:
        valid_until = row.get("valid_until")
        if valid_until is None:
            if require_known:
                continue
        elif valid_until < as_of:
            continue
        filtered.append(row)
    return filtered


def _ministry_rows_from_tables(tables):
    """Bakanlık tablolarını marka/model/paket satırlarına çevirir.

    PDF okuma işleminden ayrı tutulur; böylece ayrıştırma kuralları gerçek PDF
    olmadan sabit tablo verileriyle test edilebilir.
    """
    rows = []
    known_brands = {"TOGG", "RENAULT", "TOYOTA", "HYUNDAI", "FIAT", "KARSAN", "DACIA"}

    for table in tables or []:
        for row in table or []:
            if not row:
                continue
            c = [_clean(x) for x in row]

            # Togg'un güncel Bakanlık tablosu 9 sütunlu düzende geliyor:
            # Marka, Model, Gövde, Motor, Yakıt, Şanzıman, Donanım,
            # Yerli Katkı, Dönem.
            if (
                len(c) >= 8
                and _norm(c[0]) in known_brands
                and _norm(c[2]) == "M1"
            ):
                brand, model, category, trim, locality = (
                    c[0], c[1], c[2], c[6], _ratio(c[7])
                )
                fuel, transmission = c[4], c[5]
                motor = c[3]
                validity_value = c[8] if len(c) > 8 else None
            elif len(c) >= 11:
                # Mevcut diğer marka tablolarının 11+ sütunlu düzeni:
                # Sıra, Firma, Marka, Model, Kategori, Motor, Yakıt, Şanzıman,
                # Donanım, Yerli Katkı, Geçerlilik.
                brand, model, category, trim = c[2], c[3], c[4], c[8]
                fuel, transmission = c[6], c[7]
                motor = c[5]
                locality = _ratio(c[-2])
                validity_value = c[-1]
            else:
                continue

            if locality is None or not brand or not model or not trim:
                continue
            if not re.search(r"(?:^|\s)M1(?:\s|$|[-–])", category.upper()):
                continue
            rows.append({
                "brand": "Togg" if _norm(brand) == "TOGG" else brand.title(),
                "brand_key": _norm(brand),
                "model": model,
                "model_key": _norm(model),
                "trim": trim,
                "locality": locality,
                "fuel": fuel,
                "transmission": transmission,
                "motor": motor,
                "valid_until": _parse_ministry_valid_until(validity_value),
            })
    return rows


def _parse_ministry_pdf(pdf_bytes):
    tables = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            tables.extend(page.extract_tables() or [])
    rows = _ministry_rows_from_tables(tables)
    if not rows:
        raise RuntimeError("Bakanlık PDF'inden M1 araç kayıtları okunamadı")
    return rows


def _eligible_packages(rows):
    """Motor/şanzımanı kullanıcıya göstermeden model+paket düzeyinde tekilleştir."""
    out = {}
    for r in rows:
        if r["locality"] < MIN_LOCALITY:
            continue
        key = (r["brand_key"], r["model_key"], _norm(r["trim"]))
        old = out.get(key)
        if old is None or r["locality"] > old["locality"]:
            out[key] = dict(r)
    return list(out.values())


def _togg_candidates_from_ministry(rows):
    """Togg oranı varsa Bakanlık verisini kullan; yoksa oranı boş bırak."""
    ministry = {}
    for row in rows:
        if row.get("brand_key") != "TOGG":
            continue
        key = (_norm(row.get("model")), _norm(row.get("trim")))
        old = ministry.get(key)
        if old is None or (row.get("locality") or 0) > (old.get("locality") or 0):
            ministry[key] = dict(row)

    candidates = []
    for model, trims in TOGG_FALLBACK_TRIMS.items():
        for trim in trims:
            found = ministry.get((_norm(model), _norm(trim)))
            if found:
                candidates.append(found)
            else:
                candidates.append({
                    "brand": "Togg",
                    "brand_key": "TOGG",
                    "model": model,
                    "model_key": _norm(model),
                    "trim": trim,
                    "locality": None,
                })
    return candidates


def _prices(text, minimum=1_000_000, maximum=15_000_000):
    vals = []
    pat = r"(?:₺\s*)?([1-9]\d{0,2}(?:[.\s]\d{3}){1,2})(?:[,.]00)?\s*(?:₺|TL)?"
    for m in re.finditer(pat, text, re.I):
        v = _money(m.group(1))
        if v and minimum <= v <= maximum:
            vals.append((m.start(), v))
    return vals


def _first_price_after(text, phrase, max_chars=650):
    low = text.lower()
    p = low.find(phrase.lower())
    if p < 0:
        return None
    vals = _prices(text[p:p + max_chars])
    return vals[0][1] if vals else None


def _table_rows(soup):
    rows = []
    for tr in soup.find_all("tr"):
        cells = [_clean(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if len(cells) < 2:
            continue
        heading = tr.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
        context = _clean(heading.get_text(" ", strip=True)) if heading else ""
        rows.append((context, cells))
    return rows


def _section_after(text, heading, next_headings, start_at=0):
    low = text.lower()
    start = low.find(heading.lower(), max(0, start_at))
    if start < 0:
        return ""
    ends = []
    for h in next_headings:
        p = low.find(h.lower(), start + len(heading))
        if p > start:
            ends.append(p)
    end = min(ends) if ends else min(len(text), start + 16000)
    return text[start:end]


# ---------- Renault ----------

def _renault_model_key(value):
    """Bakanlık model adını Renault fiyat sayfasındaki model anahtarına eşler.

    Yalnızca açıkça doğrulanmış Clio 6 adlandırması eşlenir. Duster/Boreal/Megane
    gibi diğer Renault modelleri kendi model anahtarlarıyla ayrı kalır.
    """
    model = _norm(value)
    aliases = {
        "CLIO 6": "CLIO",
    }
    return aliases.get(model, model)


def _renault_price(item, cache):
    key = (_renault_model_key(item["model"]), _norm(item["trim"]))
    url = RENAULT_PACKAGE_URLS.get(key)
    if not url:
        return None
    if url not in cache:
        cache[url] = _page(url)
    _soup, text, raw = cache[url]
    trim = _clean(item["trim"])
    for source in (text, raw):
        for phrase in (f"versiyon {trim}", trim):
            price = _first_price_after(source, phrase, 750)
            if price:
                return price, url
    return None


# ---------- Toyota ----------

def _toyota_base_package(item):
    n = _norm(item["trim"])
    n = n.replace("TOYOTA", " ")
    model = _norm(item["model"])
    if model == "C HR":
        n = n.replace("C HR", " ")
    else:
        n = n.replace(model, " ")
    n = re.sub(r"\b1\s+[58]\b", " ", n)
    n = re.sub(r"\bHYBRID\b", " ", n)
    n = re.sub(r"\bMDS\b", " ", n)
    n = re.sub(r"\bE\s*CVT\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _toyota_is_hybrid(item):
    return "HYBRID" in _norm(item["trim"])


def _toyota_grade_base(name):
    n = _norm(name)
    n = re.sub(r"\bHYBRID\b", " ", n)
    n = re.sub(r"\bMULTIDRIVE\s+S\b", " ", n)
    n = re.sub(r"\bE\s*CVT\b", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _toyota_rows(model_key, cache):
    ck = ("TOYOTA_GRADES", model_key)
    if ck in cache:
        return cache[ck]
    model_id = TOYOTA_MODEL_IDS.get(model_key)
    model_url = TOYOTA_MODEL_URLS.get(model_key)
    if not model_id or not model_url:
        cache[ck] = []
        return []

    url = TOYOTA_GRADE_URL.format(model_id)
    headers = dict(HEADERS)
    headers.update({
        "Accept": "text/html,application/xhtml+xml,*/*",
        "Referer": model_url,
    })
    r = requests.post(url, headers=headers, timeout=40)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    data_div = soup.find("div", id=re.compile(r"-data$"))
    if not data_div:
        raise RuntimeError(f"Toyota {model_key} paket verisi bulunamadı")
    data = json.loads(data_div.get_text())
    model = (data.get("gradeSelectorModel") or {}).get("model") or {}

    rows = []
    for gb in model.get("gradeBodyTypes") or []:
        if not isinstance(gb, dict):
            continue
        grade = gb.get("grade") or {}
        grade_name = _clean(grade.get("name") if isinstance(grade, dict) else grade)
        if not grade_name:
            continue
        for engine in gb.get("engines") or []:
            if not isinstance(engine, dict):
                continue
            engine_name = _clean(engine.get("name"))
            category = engine.get("category") or {}
            category_code = _norm(category.get("code") if isinstance(category, dict) else category)
            is_hybrid = "HYBRID" in _norm(engine_name) or category_code == "HEV"
            for trans in engine.get("transmissions") or []:
                if not isinstance(trans, dict):
                    continue
                for wd in trans.get("wheeldrives") or []:
                    if not isinstance(wd, dict):
                        continue
                    price = wd.get("price") or {}
                    if not isinstance(price, dict):
                        continue
                    list_price = price.get("list")
                    try:
                        list_price = int(float(list_price))
                    except Exception:
                        list_price = None
                    if list_price and 1_000_000 <= list_price <= 10_000_000:
                        rows.append({
                            "grade": grade_name,
                            "base": _toyota_grade_base(grade_name),
                            "hybrid": is_hybrid,
                            "price": list_price,
                        })
    cache[ck] = rows
    print("OTV Toyota live grades", model_key, [(r["grade"], r["price"]) for r in rows])
    return rows


def _toyota_price(item, cache):
    model_key = _norm(item["model"])
    package = _toyota_base_package(item)
    want_hybrid = _toyota_is_hybrid(item)
    rows = _toyota_rows(model_key, cache)
    matches = [r["price"] for r in rows if r["base"] == package and r["hybrid"] == want_hybrid]
    if not matches:
        return None
    return min(matches), TOYOTA_MODEL_URLS[model_key]


# ---------- Genel web fallback ----------

# PDF'de eksik kalan model/paketler için arama kataloğu.
# Buradaki katalog fiyat kaynağı değil; yalnızca hangi bilinen model/paketlerin
# web üzerinde tekrar kontrol edileceğini belirler.
WEB_FALLBACK_CATALOG = {
    "RENAULT": {
        "BOREAL": ("EVOLUTION", "TECHNO", "ICONIC"),
        "DUSTER": ("EVOLUTION", "TECHNO"),
        "CLIO": ("EVOLUTION PLUS", "ESPRIT ALPINE"),
        "MEGANE": ("TOUCH", "ICON"),
    },
    "TOYOTA": {
        "COROLLA": (
            "VISION PLUS", "DREAM", "DREAM X PACK",
            "FLAME", "FLAME X PACK", "PASSION",
            "PASSION X PACK", "PASSION X SPORT", "GR SPORT",
        ),
        "C HR": ("FLAME", "PASSION", "PASSION X SPORT", "GR SPORT"),
    },
    "HYUNDAI": {
        "I20": ("JUMP", "STYLE", "ELITE"),
        "BAYON": ("JUMP", "STYLE", "ELITE"),
    },
    "FIAT": {
        "EGEA SEDAN": ("STANDART DONANIM",),
        "EGEA CROSS": ("STANDART DONANIM",),
    },
}


def _web_search_pages(query, max_results=6):
    """Google başarısızsa statik DuckDuckGo HTML aramasına düşen keşif katmanı."""
    providers = (
        ("google", "https://www.google.com/search", {"q": query, "hl": "tr", "gl": "TR", "num": max_results}),
        ("bing", "https://www.bing.com/search", {"q": query, "setlang": "tr-TR", "count": max_results}),
        ("duckduckgo", "https://html.duckduckgo.com/html/", {"q": query, "kl": "tr-tr"}),
    )

    for provider, url, params in providers:
        try:
            headers = dict(HEADERS)
            if provider == "duckduckgo":
                headers["Referer"] = "https://html.duckduckgo.com/"
            elif provider == "bing":
                headers["Referer"] = "https://www.bing.com/"
            r = requests.get(url, params=params, headers=headers, timeout=25)
            r.raise_for_status()
        except Exception as e:
            print(f"OTV web search failed ({provider}):", repr(e))
            continue

        soup = BeautifulSoup(r.text, "html.parser")
        pages = []
        seen = set()

        if provider == "duckduckgo":
            links = soup.select("a.result__a")
        elif provider == "bing":
            links = soup.select("li.b_algo h2 a[href]")
        else:
            links = soup.find_all("a", href=True)

        for a in links:
            href = a.get("href", "")
            if provider == "duckduckgo" and href.startswith("//duckduckgo.com/l/"):
                query_values = parse_qs(href.split("?", 1)[1] if "?" in href else "")
                href = unquote(query_values.get("uddg", [""])[0])
            elif provider == "google" and href.startswith("/url?q="):
                href = unquote(href.split("/url?q=", 1)[1].split("&", 1)[0])

            if not href.startswith("http"):
                continue
            low_href = href.lower()
            if any(host in low_href for host in ("google.", "bing.", "duckduckgo.", "googleusercontent.")):
                continue
            if href in seen:
                continue

            title = _clean(a.get_text(" ", strip=True))
            if not title:
                title = href
            seen.add(href)
            pages.append((href, title))
            if len(pages) >= max_results:
                break

        if pages:
            print("OTV web search provider:", provider, "query=", query)
            return pages

    return []


def _web_page_tables(url):
    """HTML veya PDF web sonucunu tablo satırlarına çevirir."""
    try:
        r = _get(url)
    except Exception:
        return [], ""

    if r.content[:4] == b"%PDF":
        rows = []
        try:
            with pdfplumber.open(io.BytesIO(r.content)) as pdf:
                for page in pdf.pages:
                    for table in page.extract_tables() or []:
                        for row in table or []:
                            cells = [_clean(x) for x in row]
                            cells = [x for x in cells if x]
                            if len(cells) >= 2:
                                rows.append(cells)
        except Exception:
            return [], ""
        return rows, ""

    soup = BeautifulSoup(r.text, "html.parser")
    visible = BeautifulSoup(r.text, "html.parser")
    for tag in visible(["script", "style", "noscript"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", visible.get_text(" ", strip=True))

    rows = []
    for tr in soup.find_all("tr"):
        cells = [_clean(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        cells = [x for x in cells if x]
        if len(cells) >= 2:
            rows.append(cells)
    return rows, text


def _web_locality_rows(parsed_rows):
    """PDF'de eksik kalan desteklenen marka/model/paketleri web üzerinden bulur.

    Arama yalnızca keşif içindir. Kabul edilen oran aynı sayfada 2026 + yerli katkı
    ifadesiyle ve model/paket ile birlikte bulunmalıdır. Böylece arama motoru
    sonucundaki rastgele bir yüzde tek başına veri kabul edilmez.
    """
    present = {}
    for row in parsed_rows:
        present.setdefault((row["brand_key"], row["model_key"]), set()).add(_norm(row["trim"]))

    targets = []
    for brand_key, models in WEB_FALLBACK_CATALOG.items():
        for model, trims in models.items():
            existing = present.get((brand_key, _norm(model)), set())
            missing = [trim for trim in trims if _norm(trim) not in existing]
            if missing:
                targets.append((brand_key, model, tuple(missing)))

    rows = []
    seen = set()

    for brand_key, model, trims in targets:
        trim_query = " ".join(f'"{trim}"' for trim in trims[:6])
        query = f'2026 "{brand_key}" "{model}" "yerli katkı" {trim_query}'.strip()
        model_key = _norm(model)
        target_keys = {(brand_key, model_key, _norm(trim)) for trim in trims}

        for url, title in _web_search_pages(query):
            try:
                table_rows, text = _web_page_tables(url)
            except Exception:
                continue

            combined = _norm(" ".join(" ".join(r) for r in table_rows) + " " + text)
            if "2026" not in combined or "YERLI KATKI" not in combined:
                continue
            if brand_key not in combined or model_key not in combined:
                continue

            for cells in table_rows:
                row_text = _norm(" ".join(cells))
                if brand_key not in row_text or model_key not in row_text:
                    continue

                ratio_values = []
                # Yüzde işaretli oranı önceliklendir; motor gücü/model yılı gibi
                # başka sayılar yanlışlıkla yerli katkı oranı kabul edilmesin.
                for cell in cells:
                    for match in re.findall(r"(\d{2,3}(?:[.,]\d{1,2})?)\s*%", cell):
                        ratio = float(match.replace(",", "."))
                        if 40 <= ratio <= 100:
                            ratio_values.append(ratio)
                if not ratio_values:
                    continue

                for trim in trims:
                    trim_key = _norm(trim)
                    if trim_key not in row_text:
                        continue
                    key = (brand_key, model_key, trim_key)
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append({
                        "brand": "Togg" if brand_key == "TOGG" else brand_key.title(),
                        "brand_key": brand_key,
                        "model": model,
                        "model_key": model_key,
                        "trim": trim,
                        "locality": ratio_values[0],
                        "locality_source_name": f"Web doğrulama: {title or url}",
                        "locality_source_url": url,
                    })

            found_for_model = {
                (r["brand_key"], r["model_key"], _norm(r["trim"]))
                for r in rows
                if r["brand_key"] == brand_key and r["model_key"] == model_key
            }
            if target_keys.issubset(found_for_model):
                break

    print(
        "OTV generic web fallback:",
        [(r["brand"], r["model"], r["trim"], r["locality"]) for r in rows],
    )
    return rows


# ---------- Togg ----------

def _togg_alias(item):
    n = _norm(item["trim"])
    model = _norm(item["model"])
    if n.startswith(model + " "):
        n = n[len(model):].strip()
    aliases = {
        "V1 SR": "V1 RWD STANDART MENZIL",
        "V1 LR": "V1 RWD UZUN MENZIL",
        "V2 LR": "V2 RWD UZUN MENZIL",
        "V2 LR AWD": "V2 4MORE",
    }
    return aliases.get(n)


TOGG_VERSIONS = (
    "V1 RWD STANDART MENZIL",
    "V1 RWD UZUN MENZIL",
    "V2 RWD UZUN MENZIL",
    "V2 4MORE",
)


def _togg_version_key(value):
    n = _norm(value)
    if n == "V2 4MORE OBSIDIYEN":
        return "V2 4MORE"
    return n


def _togg_live_prices(text):
    """Togg resmi fiyat listesinden dört versiyonun teslim fiyatlarını güvenilir biçimde çıkar."""
    clean_text = _clean(text)
    low = clean_text.lower()

    # Önce sürümleri metin içindeki gerçek sıralarına göre bul.
    version_positions = []
    for version in TOGG_VERSIONS:
        p = low.find(version.lower())
        if p >= 0:
            version_positions.append((p, version))
    version_positions.sort()

    # Fiyatlar "Teslim Fiyatları" başlığının hemen altında yer alıyor.
    delivery_pos = low.find("teslim fiyatları")
    if delivery_pos >= 0:
        delivery_section = clean_text[delivery_pos:delivery_pos + 1200]
    else:
        delivery_section = clean_text

    prices = [v for _, v in _prices(delivery_section, 1_000_000, 6_000_000)]

    if len(version_positions) != 4 or len(prices) < 4:
        print(
            "OTV Togg incomplete official price table:",
            "versions=", version_positions,
            "prices=", prices,
        )
        return {}

    result = {version_positions[i][1]: prices[i] for i in range(4)}
    print("OTV Togg live version-price pairs:", result)
    return result

def _togg_price(item, cache):
    model = _norm(item["model"])
    url = TOGG_URLS.get(model)
    alias = _togg_alias(item)
    if not url or not alias:
        return None
    if url not in cache:
        cache[url] = _page(url)
    soup, text, raw = cache[url]
    live = _togg_live_prices(text)
    if set(live) != set(TOGG_VERSIONS):
        missing = [v for v in TOGG_VERSIONS if v not in live]
        print("OTV Togg incomplete official price table:", model, "missing=", missing, "url=", url)
        return None
    key = _togg_version_key(alias)
    price = live.get(key)
    if not price:
        print("OTV Togg version not found:", model, alias, "url=", url)
        return None
    print("OTV Togg verified:", model, alias, price, url)
    return price, url

# ---------- Hyundai ----------

def _hyundai_model_ok(model_key, context):
    c = _norm(context)
    if model_key == "I20":
        return "I20" in c
    if model_key == "BAYON":
        return "BAYON" in c
    return False


def _hyundai_price(item, cache):
    # Fiyatı Hyundai Motor Türkiye'nin resmi fiyat listesinden oku.
    # ÖTV muafiyet programının resmi sayfası ayrıca kullanıcıya kaynak olarak gösterilir.
    price_url = HYUNDAI_PRICE_URL
    if price_url not in cache:
        cache[price_url] = _page(price_url)
    soup, text, _raw = cache[price_url]
    model = _norm(item["model"])
    trim = _norm(item["trim"]).replace("SYTLE", "STYLE")

    matches = []
    for context, cells in _table_rows(soup):
        if not _hyundai_model_ok(model, context):
            continue
        version = _norm(cells[0])
        if trim not in version:
            continue
        vals = []
        for cell in cells[1:]:
            vals.extend(v for _, v in _prices(cell, 1_000_000, 5_000_000))
        if vals:
            matches.append(vals[0])
    if matches:
        return min(matches), HYUNDAI_CAMPAIGN_URL

    marker = text.lower().find("azami / maksimum satış fiyatları")
    if marker < 0:
        marker = text.lower().find("maksimum satış fiyatları")
    if model == "I20":
        section = _section_after(text, "i20", ["i30", "BAYON"], marker)
    elif model == "BAYON":
        section = _section_after(text, "BAYON", ["KONA", "TUCSON"], marker)
    else:
        return None
    if not section:
        return None

    low = section.lower()
    prices = []
    aliases = [trim.lower()]
    if trim == "STYLE":
        aliases.append("sytle")
    for alias in aliases:
        for hit in re.finditer(r"\b" + re.escape(alias) + r"\b", low, re.I):
            vals = _prices(section[hit.start():hit.start() + 350], 1_000_000, 5_000_000)
            if vals:
                prices.append(vals[0][1])
    return (min(prices), HYUNDAI_CAMPAIGN_URL) if prices else None

# ---------- Fiat ----------

def _fiat_model_ok(model_key, context):
    c = _norm(context)
    if model_key == "EGEA SEDAN":
        return "EGEA SEDAN" in c
    if model_key == "EGEA CROSS":
        return "EGEA CROSS" in c and "WAGON" not in c
    return False


def _fiat_price(item, cache):
    model = _norm(item["model"])

    if model == "ULYSSE":
        url = FIAT_ULYSSE_URL
        if url not in cache:
            cache[url] = _page(url)
        _soup, text, _raw = cache[url]
        vals = _prices(text, 1_000_000, 6_000_000)
        if not vals:
            return None
        return vals[0][1], url

    url = FIAT_DEALER_URL
    if url not in cache:
        cache[url] = _page(url)
    soup, text, _raw = cache[url]

    if _norm(item["trim"]) != "STANDART DONANIM":
        return None

    matches = []
    for context, cells in _table_rows(soup):
        if not _fiat_model_ok(model, context):
            continue
        vals = []
        for cell in cells[1:]:
            vals.extend(v for _, v in _prices(cell, 1_000_000, 6_000_000))
        if vals:
            matches.append(vals[0])
    if matches:
        return min(matches), url

    marker = text.lower().find("güncelleme tarihi")
    if model == "EGEA SEDAN":
        section = _section_after(text, "Egea Sedan", ["Egea Cross", "Grande Panda"], marker)
    elif model == "EGEA CROSS":
        section = _section_after(text, "Egea Cross", ["Grande Panda", "500e", "600"], marker)
    else:
        return None
    vals = _prices(section, 1_000_000, 6_000_000)
    return (min(v for _, v in vals), url) if vals else None

# ---------- Dacia ----------

def _dacia_version_url(page_url):
    return page_url[: -len(".html")] + DACIA_VERSION_SUFFIX


def _dacia_model_pages(cache):
    """Model adı -> resmî model sayfası eşlemesi (keşif + doğrulanmış yedek)."""
    if "DACIA_MODEL_PAGES" in cache:
        return cache["DACIA_MODEL_PAGES"]
    pages = list(DACIA_MODEL_PAGES)
    try:
        html = _get(DACIA_MODELS_PAGE).text
        known = {url for _, url in pages}
        for href in set(re.findall(r'href="(/(?:modeller|hybrid-araclar)/[a-z0-9-]+\.html)"', html)):
            url = urljoin(DACIA_MODELS_PAGE, href)
            if url in known:
                continue
            # Keşfedilen sayfanın adı dosya adından türetilir (ör. yeni-logan.html).
            slug = href.rsplit("/", 1)[-1][: -len(".html")].replace("-", " ")
            pages.append((slug.upper(), url))
            known.add(url)
    except Exception as e:
        print("OTV Dacia model index read failed:", repr(e))
    cache["DACIA_MODEL_PAGES"] = pages
    return pages


def _dacia_page_candidates(model_key, cache):
    """Bakanlık model adına uyan resmî model sayfalarını döndürür.

    Sayfa adı ve dosya adı birlikte değerlendirilir; "SANDERO" ile
    "SANDERO STEPWAY" birbirine karışmasın diye stepway uyuşmazlığı cezalandırılır.
    """
    tokens = [t for t in _norm(model_key).split() if t]
    if not tokens:
        return []
    scored, seen = [], set()
    for name, url in _dacia_model_pages(cache):
        if url in seen:
            continue
        text = " " + " ".join(_norm(name).split()) + " "
        if not all((" " + t + " ") in text for t in tokens):
            continue
        seen.add(url)
        penalty = 0
        if ("STEPWAY" in text) != ("STEPWAY" in tokens):
            penalty += 5
        scored.append((penalty, url))
    scored.sort()
    return [url for _, url in scored]


def _dacia_state(raw):
    match = re.search(r'window\.APP_STATE\s*=\s*JSON\.parse\("((?:[^"\\]|\\.)*)"\);', raw)
    if not match:
        return None
    try:
        return json.loads(json.loads('"' + match.group(1) + '"'))
    except Exception:
        return None


def _dacia_versions(page_url, cache):
    """Resmî sürüm sayfasındaki gömülü APP_STATE'ten sürüm/fiyat listesi."""
    version_url = _dacia_version_url(page_url)
    if version_url not in cache:
        cache[version_url] = _page(version_url)
    _soup, _text, raw = cache[version_url]
    state = _dacia_state(raw) or {}
    params = ((state.get("page") or {}).get("data") or {}).get("modelParams") or {}
    versions = []
    for grade in ((params.get("data") or {}).get("grades") or []):
        if not isinstance(grade, dict):
            continue
        grade_label = _clean(grade.get("label"))
        for version in grade.get("versions") or []:
            if not isinstance(version, dict):
                continue
            price = version.get("startingPrice")
            if price is None:
                price = version.get("minPrice")
            try:
                price = int(round(float(price)))
            except Exception:
                continue
            if not 1_000_000 <= price <= 15_000_000:
                continue
            versions.append({
                "grade": grade_label,
                "label": _clean(version.get("label")),
                "price": price,
                "energy": _norm(version.get("energyCategory")),
                "gearbox": _norm(version.get("gearboxTypeCode")),
                "fuel_type": _clean(version.get("fuelType")),
                "engine_size": version.get("engineSize"),
                # Dacia resmî fiyat/sürüm verisinde elektrik motoru ve HSG gücü
                # yayımlanmıyor; bu alanlar uydurulmaz, boş bırakılır.
                "electric_motor_kw": None,
                "hsg_kw": None,
            })
    return versions, version_url


def _dacia_fuel_ok(fuel, energy, fuel_type=None, version_label=None):
    """Bakanlık yakıtını Dacia'nın resmî enerji/yakıt alanlarıyla eşleştir.

    Dacia'nın enerji kategorisi bazı pazarlarda/versiyonlarda değişebildiği için
    açıkça yayımlanan fuelType bilgisini öncelikli doğrulama olarak kullan.
    Mild hybrid-G 140'ın LPG+benzinli olduğu resmî teknik sayfada belirtilir;
    bu bilgi onu yalnızca enerji kodu farklı diye elememelidir.
    """
    ministry_fuel = _norm(fuel)
    official_fuel = _norm(fuel_type)
    official_label = _norm(version_label)
    allowed = DACIA_FUEL_ENERGY.get(ministry_fuel)

    if ministry_fuel == "BENZIN LPG":
        if "LPG" in official_fuel and "BENZIN" in official_fuel:
            return True
        return bool(allowed) and energy in allowed

    if ministry_fuel == "HIBRIT":
        # Full-hybrid Bakanlık satırı mild-hybrid LPG sürümüyle eşleşmemeli.
        if "MILD HYBRID" in official_label or "MILD HYBRID" in official_fuel:
            return False
        if "FULL HYBRID" in official_fuel or "HYBRID 155" in official_label:
            return True
        return bool(allowed) and energy in allowed

    if ministry_fuel == "BENZIN":
        if "LPG" in official_fuel:
            return False
        if "BENZIN" in official_fuel:
            return True
        return bool(allowed) and energy in allowed

    return bool(allowed) and energy in allowed


def _dacia_gearbox_ok(transmission, gearbox):
    text = _norm(transmission)
    if "OTOMATIK" in text:
        return "BVM" not in gearbox
    if "MANUEL" in text:
        return gearbox.startswith("BVM")
    return True


def _engine_cc(*values):
    """Motor hacmini cm³ olarak döndürür.

    Önce resmî Dacia `engineSize` değeri, yoksa Bakanlık PDF'sindeki
    "1.789 cm3" biçimli motor metni kullanılır.
    """
    for value in values:
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            if value > 0:
                return int(round(value))
            continue
        text = _clean(value)
        match = re.search(r"(\d{1,2}[.,]\d{3}|\d{3,5})\s*(?:cm|cc)", text, re.I)
        if match:
            return int(re.sub(r"\D", "", match.group(1)))
        # Bakanlık veya üretici verisi birim belirtmeden "1.199" biçiminde
        # gelebilir; bu da motor hacmi olarak okunur.
        unitless = re.fullmatch(r"(\d{1,2})[.,](\d{3})", text)
        if unitless:
            return int("".join(unitless.groups()))
        if text.isdigit() and int(text) > 0:
            return int(text)
    return None


def _dacia_hybrid_type(version_label, energy, fuel_type):
    """Resmî sürüm etiketinden hibrit türünü ayırır (Mild / Full Hybrid)."""
    text = _norm(" ".join(filter(None, [version_label, fuel_type])))
    if "MILD HYBRID" in text:
        return "Mild Hybrid"
    if "HYBRID" in text or _norm(energy) == "HEV":
        return "Full Hybrid"
    return None


def _dacia_display_label(grade_label, version_label):
    """Resmî sürüm etiketinden motor seçeneğini gösteren paket adı üretir.

    "journey mild hybrid-G 140 auto" -> "Journey Mild Hybrid-G 140"
    "journey hybrid 155"            -> "Journey Full Hybrid 155"
    Böylece aynı paketin iki motoru tekilleştirmede birbirine karışmaz.
    """
    raw = _clean(version_label) or _clean(grade_label)
    words = [w for w in raw.split() if _norm(w) != "AUTO"]
    text = " ".join(words)
    if "HYBRID" in _norm(text) and "MILD HYBRID" not in _norm(text):
        text = re.sub(r"(?i)hybrid", "Full Hybrid", text)
    return text.title() if text else _clean(grade_label).title()


def _otv_rate_from_bands(price, bands):
    """Liste fiyatından (KDV ve ÖTV dahil) matrahı çözerek tarife oranını bulur."""
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    for limit, rate in bands:
        matrah = price / 1.20 / (1 + rate)
        if limit is None or matrah <= limit:
            return rate
    return None


def _dacia_tax_class(price, engine_cc, hybrid_type):
    """Dacia satırı için ÖTV oranını ve doğrulama durumunu belirler.

    Dönen üçlü: (oran, doğrulandı mı, kısa açıklama). Oran None ise muaf fiyat
    hesaplanmaz; arayüz "doğrulanamadı" gösterir.
    """
    if not engine_cc:
        return None, False, "Motor hacmi doğrulanamadığı için ÖTV sınıfı belirlenemedi."
    if engine_cc <= 1400:
        rate = _otv_rate_from_bands(price, DACIA_OTV_BANDS_1400)
        if rate is None:
            return None, False, "ÖTV matrahı çözülemediği için sınıf doğrulanamadı."
        return rate, True, (
            "1400 cm³ ve altı tarife dilimi (1.87); oran ÖTV matrahına göre doğrulandı."
        )
    if engine_cc <= 1800 and hybrid_type == "Full Hybrid":
        return None, False, (
            "1600-2000 cm³ hibrit diliminde oran, elektrik motoru gücünün 50 kW'ı geçmesine "
            "bağlıdır. Dacia Türkiye sayfası Hybrid 155 için elektrik motorunu 68 HP "
            "(yaklaşık 50,7 kW) olarak tanıtırken Dacia Avrupa teknik föyü aynı sürüm için "
            "36 kW yayımlıyor. Bu çelişki nedeniyle 50 kW eşiği Türkiye tip onay belgesiyle "
            "doğrulanamadı; oran ve muaf fiyat gösterilmez. Kaynaklar: "
            + " | ".join(DACIA_HYBRID_POWER_SOURCES)
        )
    return None, False, "Bu motor hacmi için ÖTV sınıfı doğrulanamadı."


def _dacia_price(item, cache):
    """Bakanlık satırını resmî Dacia sürümüyle eşleştirip liste fiyatını döndürür.

    Eşleşen sürümün motor hacmi, hibrit türü ve ÖTV sınıfı ayrı alanlar olarak
    item üzerine yazılır; refresh_otv_data bu alanları araca kopyalar.
    """
    model_key = _norm(item.get("model"))
    trim_key = _norm(item.get("trim"))
    for page_url in _dacia_page_candidates(model_key, cache):
        versions, version_url = _dacia_versions(page_url, cache)
        matches = [
            v
            for v in versions
            if _norm(v["grade"]) == trim_key
            and _dacia_fuel_ok(
                item.get("fuel"), v["energy"], v.get("fuel_type"), v.get("label")
            )
            and _dacia_gearbox_ok(item.get("transmission"), v["gearbox"])
        ]
        if matches:
            best = min(matches, key=lambda v: v["price"])
            price = best["price"]
            engine_cc = _engine_cc(best.get("engine_size"), item.get("motor"))
            hybrid_type = _dacia_hybrid_type(
                best.get("label"), best.get("energy"), best.get("fuel_type")
            )
            rate, verified, note = _dacia_tax_class(price, engine_cc, hybrid_type)
            item.update({
                "display_trim": _dacia_display_label(best.get("grade"), best.get("label")),
                "engine_cc": engine_cc,
                "electric_motor_kw": best.get("electric_motor_kw"),
                "hsg_kw": best.get("hsg_kw"),
                "hybrid_type": hybrid_type,
                "otv_rate": rate,
                "tax_verified": verified,
                "tax_note": note,
            })
            print(
                "OTV Dacia verified:", item.get("model"), trim_key, price,
                "motor:", engine_cc, "hibrit:", hybrid_type,
                "otv:", rate, "dogrulandi:", verified, version_url,
            )
            return price, version_url
    print(
        "OTV Dacia version not matched:",
        item.get("brand"), item.get("model"), trim_key,
        item.get("fuel"), item.get("transmission"),
    )
    return None


def _dacia_candidates_from_ministry(rows):
    """Dacia adaylarını yakıt/şanzıman bazında korur.

    Bakanlık satırları model+paket düzeyinde tekilleştirilirse aynı paketin
    farklı motorları (ör. Striker Journey mild hybrid / full hybrid) birbirine
    karışır. Bu yüzden her satır motor bilgisiyle ayrı tutulur; nihai tekilleştirme
    marka+model+paket düzeyinde en düşük doğrulanmış fiyatla yapılır.
    """
    unique = {}
    for row in rows:
        if row.get("brand_key") != "DACIA":
            continue
        locality = row.get("locality")
        if locality is None or locality < MIN_LOCALITY:
            continue
        key = (
            row["model_key"],
            _norm(row.get("trim")),
            _norm(row.get("fuel")),
            _norm(row.get("transmission")),
        )
        old = unique.get(key)
        if old is None or locality > (old.get("locality") or 0):
            unique[key] = dict(row)
    return list(unique.values())


# ---------- Ortak ----------

def _resolve_price(item, cache):
    brand = _norm(item["brand"])
    if brand == "RENAULT":
        return _renault_price(item, cache)
    if brand == "TOYOTA":
        return _toyota_price(item, cache)
    if brand == "TOGG":
        return _togg_price(item, cache)
    if brand == "HYUNDAI":
        return _hyundai_price(item, cache)
    if brand == "FIAT":
        return _fiat_price(item, cache)
    if brand == "DACIA":
        return _dacia_price(item, cache)
    return None


def _pretty_package(n):
    mapping = {
        "VISION PLUS": "Vision Plus",
        "DREAM": "Dream",
        "DREAM X PACK": "Dream X-Pack",
        "FLAME": "Flame",
        "FLAME X PACK": "Flame X-Pack",
        "PASSION": "Passion",
        "PASSION X PACK": "Passion X-Pack",
        "PASSION X SPORT": "Passion X-Sport",
        "GR SPORT": "GR Sport",
    }
    return mapping.get(n, n.title())


def _display_trim(item):
    t = _clean(item["trim"])
    if _norm(item["brand"]) == "TOYOTA":
        base = _toyota_base_package(item)
        return _pretty_package(base) if base else t
    if _norm(item["brand"]) == "DACIA":
        return _clean(item.get("display_trim")) or t.title()
    if _norm(t) == "SYTLE":
        return "STYLE"
    return t


def _source_name(brand, url):
    if "hyundai.com" in url:
        return "Hyundai Motor Türkiye"
    if "hyundaiplaza.com.tr" in url:
        return "Hyundai Yetkili Satıcı"
    if "tanoto.com.tr" in url:
        return "Fiat Yetkili Satıcı"
    if "dacia.com.tr" in url:
        return "Dacia Türkiye"
    return f"{brand} Türkiye"


def _save(data):
    # Cloud Run'da kalıcı önbellek için GCS kullanılır.
    if gcs_save_json(CACHE_FILE, data):
        return data
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass
    return data


def _load():
    # GCS varsa önce kalıcı önbellekten oku; yerelde/Render'da mevcut dosya önbelleğine düş.
    data = gcs_load_json(CACHE_FILE)
    if data and data.get("cache_version") == CACHE_VERSION:
        return data
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if data.get("cache_version") == CACHE_VERSION else None
    except Exception:
        return None


def _load_previous_cache():
    """Yalnızca yenileme başarısızlığında kullanılmak üzere eski sürümün doğrulanmış listesini oku."""
    candidates = [gcs_load_json(CACHE_FILE)]
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            candidates.append(json.load(f))
    except Exception:
        pass

    current_year = datetime.now(TZ).year
    for data in candidates:
        if not isinstance(data, dict):
            continue
        try:
            version = int(data.get("cache_version", 0))
        except (TypeError, ValueError):
            continue
        if version >= CACHE_VERSION:
            continue
        vehicles = data.get("vehicles")
        if not isinstance(vehicles, list) or not vehicles:
            continue
        if not data.get("limit") or _cached_limit_year(data) != current_year:
            continue
        return data
    return None


def refresh_otv_data(force=False):
    now = datetime.now(TZ)
    old = _load() or _load_previous_cache()
    old_had_unverified_tax = False
    if isinstance(old, dict) and isinstance(old.get("vehicles"), list):
        safe_vehicles = [
            vehicle for vehicle in old["vehicles"]
            if not isinstance(vehicle, dict) or vehicle.get("tax_verified") is not False
        ]
        old_had_unverified_tax = len(safe_vehicles) != len(old["vehicles"])
        if old_had_unverified_tax:
            # Eski önbellekte görünen "doğrulanamadı" kayıtlarını da hiçbir
            # yenileme/önbellek geri dönüş yolunda siteye taşıma.
            old = dict(old)
            old["vehicles"] = safe_vehicles
    if (
        not force
        and not old_had_unverified_tax
        and old
        and old.get("vehicles")
        and _cached_limit_year(old) == now.year
    ):
        try:
            stamp=datetime.strptime(str(old.get("updated_at","")), "%d.%m.%Y %H:%M").replace(tzinfo=TZ)
            if (now-stamp).total_seconds() < 12*60*60:
                return old
        except Exception:
            pass
    if not OTV_REFRESH_LOCK.acquire(blocking=False):
        return old or {}
    limit = None
    limit_source = OTV_LIMIT_SOURCE_URL
    limit_checked_at = now.strftime("%d.%m.%Y %H:%M")
    limit_status = "official"
    limit_fetch_error = None
    try:
        # GİB yalnızca muafiyet üst limitini sağlar. GİB geçici olarak okunamazsa
        # aynı yılın daha önce doğrulanmış limitiyle (ve 2026'da eski sabit değerle)
        # araç/fiyat yenilemesi normal akışında devam eder.
        try:
            limit = _fetch_official_otv_limit(now.year)
            if now.year in OTV_LIMIT_AMENDMENT_URLS:
                limit_source = OTV_LIMIT_AMENDMENT_URLS[now.year]
        except Exception as exc:
            limit_fetch_error = str(exc)
            cached_year = _cached_limit_year(old) if isinstance(old, dict) else 0
            if cached_year == now.year and old.get("limit") is not None:
                try:
                    cached_limit = int(old["limit"])
                    if 1_000_000 <= cached_limit <= 20_000_000:
                        limit = cached_limit
                        limit_source = old.get("limit_source") or OTV_LIMIT_SOURCE_URL
                        limit_checked_at = old.get("limit_checked_at") or old.get("updated_at")
                        limit_status = "cached_same_year"
                except (TypeError, ValueError):
                    pass
            if limit is None and now.year == 2026:
                limit = LIMIT_2026
                limit_checked_at = None
                limit_status = "legacy_2026_fallback"
            if limit is None:
                raise RuntimeError(
                    f"GİB {now.year} yılı limiti okunamadı ve aynı yıla ait doğrulanmış limit yok: {exc}"
                ) from exc
            print(
                "OTV GIB limit unavailable; continuing vehicle refresh with fallback:",
                now.year, limit, limit_status, repr(exc),
            )
        ministry_url, pdf_bytes = _find_ministry_pdf(now.year)
        source_year_match = re.search(
            r"(20\\d{2})YiliMotorlu", unquote(ministry_url), re.IGNORECASE
        )
        ministry_source_year = int(source_year_match.group(1)) if source_year_match else now.year
        parsed_rows = _parse_ministry_pdf(pdf_bytes)
        parsed_rows = _filter_ministry_rows_by_validity(
            parsed_rows,
            now.date(),
            require_known=ministry_source_year < now.year,
        )
        if not parsed_rows:
            raise RuntimeError(
                f"Bakanlık {ministry_source_year} listesinde {now.date()} tarihinde "
                "geçerli M1 beyanı bulunamadı"
            )

        # Tüm markalarda yerlilik oranı yalnız Bakanlığın resmi PDF'sinden gelir.
        # Arama motoru / Gemini / üçüncü taraf web keşfi kullanılmaz.
        web_locality_source = {}

        # Dacia ve Togg satırları motor/yakıt/şanzıman bilgisiyle ayrı tutulur;
        # böylece resmî sürüm eşleşmesi motor seçeneklerini karıştırmaz.
        generic_rows = [r for r in parsed_rows if r.get("brand_key") not in {"TOGG", "DACIA"}]
        candidates = (
            _eligible_packages(generic_rows)
            + _togg_candidates_from_ministry(parsed_rows)
            + _dacia_candidates_from_ministry(parsed_rows)
        )
        cache, vehicles, unresolved, over_limit = {}, [], [], []

        for item in candidates:
            label = f"{item['brand']} {item['model']} — {_display_trim(item)}"
            try:
                info = _resolve_price(item, cache)
            except Exception as e:
                print("OTV official price read failed:", label, repr(e))
                info = None
            if not info:
                unresolved.append(label)
                continue
            price, source_url = info
            # ÖTV sınıfı açıkça doğrulanamayan paketler uygun araç listesine girmez.
            # Böylece UYGUN etiketi veya doğrulanmamış muaf fiyat sitede gösterilmez.
            if item.get("tax_verified") is False:
                print(
                    "OTV package excluded (tax class unverified):",
                    label, item.get("tax_note"),
                )
                continue
            if not _price_within_limit(price, limit):
                over_limit.append(label)
                continue
            vehicle = {
                "brand": item["brand"],
                "model": item["model"],
                "trim": _display_trim(item),
                "price": int(price),
                "source_name": _source_name(item["brand"], source_url),
                "source_url": source_url,
                "checked_at": now.strftime("%H:%M"),
            }
            if item.get("locality") is not None:
                vehicle["locality"] = round(float(item["locality"]), 2)
                vehicle["locality_source_name"] = "T.C. Sanayi ve Teknoloji Bakanlığı"
                vehicle["locality_source_url"] = ministry_url
            if _norm(item["brand"]) == "DACIA":
                # Motor hacmi, hibrit türü ve ÖTV sınıfı ayrı alanlarda tutulur.
                for field in DACIA_VEHICLE_FIELDS:
                    vehicle[field] = item.get(field)
            vehicles.append(vehicle)

        # Aynı marka/model/paket farklı motor satırlarından gelirse kullanıcı yalnız paket
        # istediği için doğrulanmış en düşük normal liste fiyatını tek satırda göster.
        unique = {}
        for v in vehicles:
            key = (v["brand"], v["model"], _norm(v["trim"]))
            old_v = unique.get(key)
            if old_v is None or v["price"] < old_v["price"]:
                unique[key] = v
        vehicles = sorted(unique.values(), key=lambda v: (v["brand"], v["model"], v["price"], v["trim"]))

        print("OTV package candidates:", len(candidates))
        print(
            "OTV web/ministry candidates:",
            [(r["brand"], r["model"], r["trim"], r.get("locality")) for r in candidates],
        )
        print("OTV unresolved packages:", unresolved)
        print("OTV over-limit packages:", over_limit)
        print(
            "OTV verified packages:",
            [(v["brand"], v["model"], v["trim"], v["price"], v.get("locality")) for v in vehicles],
        )

        if not vehicles:
            raise RuntimeError("Hiçbir paket fiyatı doğrulanamadı")

        return _save({
            "cache_version": CACHE_VERSION,
            "limit": limit,
            "limit_year": now.year,
            "limit_source": limit_source,
            "limit_checked_at": limit_checked_at,
            "limit_status": limit_status,
            "limit_fetch_error": limit_fetch_error,
            "min_locality": MIN_LOCALITY,
            "updated_at": now.strftime("%d.%m.%Y %H:%M"),
            "updated_time": now.strftime("%H:%M"),
            "source_mode": "ministry_package_live",
            "ministry_source": ministry_url,
            "ministry_source_year": ministry_source_year,
            "candidate_count": len(candidates),
            "unresolved": unresolved,
            "over_limit": over_limit,
            "vehicles": vehicles,
        })
    except Exception as e:
        if old and old.get("vehicles"):
            old = dict(old)
            # Aynı yıl ve aynı doğrulanmış limitte eski liste güvenle korunabilir.
            if _cached_limit_year(old) == now.year and (limit is None or old.get("limit") == limit):
                old["refresh_error"] = str(e)
                old["refresh_failed_at"] = now.strftime("%d.%m.%Y %H:%M")
                return old
            # Yeni yılın limiti doğrulanamadıysa eski yılın araçlarını uygun diye sunma.
            old.update({
                "limit": None,
                "limit_year": now.year,
                "limit_status": "official_source_unverified",
                "vehicles": [],
                "refresh_error": str(e),
                "refresh_failed_at": now.strftime("%d.%m.%Y %H:%M"),
            })
            return old
        raise
    finally:
        OTV_REFRESH_LOCK.release()


def get_otv_data():
    # Yeni takvim yılında eski yılın limitini kullanma; GİB kaynağını hemen doğrula.
    data = _load()
    if not data or _cached_limit_year(data) != datetime.now(TZ).year:
        return refresh_otv_data(force=True)
    return data


if __name__ == "__main__":
    print(json.dumps(refresh_otv_data(force=True), ensure_ascii=False, indent=2))
