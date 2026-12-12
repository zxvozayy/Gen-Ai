"""MEHMET AKİF — Dünya geneli mekan verisi: şehir -> koordinat -> Overpass (OSM) -> Wikidata.

Ajanın kullandığı sıra (`load_catalog`):
    önbellek (data/cache/osm_<slug>.json)
    -> hazır snapshot (data/snapshots/places_<slug>.json; "Viyana", "Vienna", "Wien" aynı dosyayı bulur)
    -> canlı indirme (Nominatim + Overpass + Wikidata; yarım dakika kadar sürer, önbelleğe yazılır)
Anıtlar değişmediği için bir kez indirilen veri tercih edilir; canlıya yalnızca yeni şehirde gidilir.

Snapshot üretmek (internet ister; 2 paralel indirme, kaldığı yerden devam eder):
    python -m backend.tools.osm --all            # öncelikli + turistik şehirler + tüm başkentler
    python -m backend.tools.osm Roma "New York"  # yalnızca bunlar
    python -m backend.tools.osm --all --refresh  # önbelleği yok say, yeniden indir

Popülerlik = mekanın Wikidata kaydının kaç Wikipedia diline bağlı olduğu (sitelink sayısı).
OSM'de türbe ve heykellerin wikidata'sı çoğu zaman içindeki kişiyi gösterir; kişi ve
koordinatsız (olay vb.) kayıtlar elenir. Restoranlarda wikidata neredeyse hiç yok; onlar için
kaydın eksiksizliği ve merkeze yakınlık. Latin alfabesi dışındaki adlar Türkçe/İngilizce gösterilir.
"""
import hashlib
import http.client
import json
import math
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from backend.tools.route import distance_km

DATA = Path(__file__).resolve().parents[2] / "data"
SNAPSHOT_DIR = DATA / "snapshots"
CACHE_DIR = DATA / "cache"
INDEX_NAME = "places_index.json"

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
USER_AGENT = "butcerota/0.1 (university project)"

# Önce inecekler (ölçümdeki şehirler)
PRIORITY_CITIES = [
    "Roma", "Paris", "Londra", "Barselona", "Amsterdam", "Berlin", "Prag", "Viyana",
    "Budapeşte", "Atina", "Belgrad", "Saraybosna", "Tiflis", "Dubai", "Tokyo", "New York",
    "İstanbul", "Antalya", "Lizbon",
]
# Başkent olmayan popüler şehirler: (gösterilecek ad, Nominatim sorgusu)
TOURIST_CITIES = [
    ("İzmir", "İzmir, Türkiye"), ("Bursa", "Bursa, Türkiye"), ("Konya", "Konya, Türkiye"),
    ("Trabzon", "Trabzon, Türkiye"), ("Gaziantep", "Gaziantep, Türkiye"),
    ("Şanlıurfa", "Şanlıurfa, Türkiye"), ("Mardin", "Mardin, Türkiye"), ("Göreme", "Göreme, Nevşehir"),
    ("Edirne", "Edirne, Türkiye"), ("Eskişehir", "Eskişehir, Türkiye"), ("Bodrum", "Bodrum, Muğla"),
    ("Fethiye", "Fethiye, Muğla"), ("Çanakkale", "Çanakkale, Türkiye"),
    ("Safranbolu", "Safranbolu, Karabük"), ("Selçuk", "Selçuk, İzmir"),
    ("Sevilla", "Sevilla, España"), ("Granada", "Granada, España"), ("Valensiya", "Valencia, España"),
    ("Milano", "Milano, Italia"), ("Floransa", "Firenze, Italia"), ("Venedik", "Venezia, Italia"),
    ("Napoli", "Napoli, Italia"), ("Münih", "München, Deutschland"), ("Hamburg", "Hamburg, Deutschland"),
    ("Köln", "Köln, Deutschland"), ("Nice", "Nice, France"), ("Lyon", "Lyon, France"),
    ("Marsilya", "Marseille, France"), ("Edinburgh", "Edinburgh, Scotland"), ("Porto", "Porto, Portugal"),
    ("Krakow", "Kraków, Polska"), ("Salzburg", "Salzburg, Österreich"), ("Zürih", "Zürich, Schweiz"),
    ("Cenevre", "Genève, Suisse"), ("St. Petersburg", "Saint Petersburg, Russia"),
    ("Selanik", "Thessaloniki, Greece"), ("Dubrovnik", "Dubrovnik, Hrvatska"), ("Split", "Split, Hrvatska"),
    ("Brugge", "Brugge, België"), ("Rotterdam", "Rotterdam, Nederland"), ("Batum", "Batumi, Georgia"),
    ("Dubai", "Dubai, United Arab Emirates"), ("İsfahan", "Isfahan, Iran"), ("Şiraz", "Shiraz, Iran"),
    ("Marakeş", "Marrakech, Morocco"), ("Fes", "Fès, Morocco"), ("Luksor", "Luxor, Egypt"),
    ("İskenderiye", "Alexandria, Egypt"), ("Cape Town", "Cape Town, South Africa"),
    ("Zanzibar", "Stone Town, Zanzibar"), ("Mumbai", "Mumbai, India"), ("Agra", "Agra, India"),
    ("Jaipur", "Jaipur, India"), ("Şanghay", "Shanghai, China"), ("Hong Kong", "Hong Kong"),
    ("Kyoto", "Kyoto, Japan"), ("Osaka", "Osaka, Japan"), ("Chiang Mai", "Chiang Mai, Thailand"),
    ("Phuket", "Phuket, Thailand"), ("Ubud", "Ubud, Bali"), ("Ho Chi Minh", "Ho Chi Minh City, Vietnam"),
    ("Hoi An", "Hoi An, Vietnam"), ("Siem Reap", "Siem Reap, Cambodia"), ("Busan", "Busan, South Korea"),
    ("Semerkant", "Samarkand, Uzbekistan"), ("Buhara", "Bukhara, Uzbekistan"),
    ("Almatı", "Almaty, Kazakhstan"), ("New York", "New York City, USA"),
    ("Los Angeles", "Los Angeles, USA"), ("San Francisco", "San Francisco, USA"),
    ("Las Vegas", "Las Vegas, USA"), ("Miami", "Miami, USA"), ("Chicago", "Chicago, USA"),
    ("Boston", "Boston, USA"), ("New Orleans", "New Orleans, USA"), ("Toronto", "Toronto, Canada"),
    ("Montreal", "Montréal, Canada"), ("Vancouver", "Vancouver, Canada"),
    ("Rio de Janeiro", "Rio de Janeiro, Brazil"), ("São Paulo", "São Paulo, Brazil"),
    ("Cusco", "Cusco, Peru"), ("Cancún", "Cancún, Mexico"), ("Cartagena", "Cartagena, Colombia"),
    ("Sidney", "Sydney, Australia"), ("Melbourne", "Melbourne, Australia"),
    ("Auckland", "Auckland, New Zealand"), ("İstanbul", "İstanbul, Türkiye"),
    ("Antalya", "Antalya, Türkiye"), ("Barselona", "Barcelona, España"),
]

SIGHT_KM = 8        # gezilecek yerler: merkezden bu kadar km'lik kare (Dubai, Tokyo gibi yayvan şehirler)
FOOD_KM = 3         # restoranlar: daha dar kare (cevap küçük kalsın)
MUSEUM_LIMIT = 10   # şehir başına en fazla müze
SIGHT_LIMIT = 30    # müze dahil gezilecek yer toplamı
FOOD_LIMIT = 10     # restoran
PLACE_NODE_KM = 30  # idari sınır yerine bu kadar yakındaki şehir merkezi noktası tercih edilir
# Şehir değil: "İtalya" ülke, "Çanakkale" araması ili döndürebilir (il merkezi kırsalda kalır)
NOT_A_CITY = {"country", "continent", "state", "province", "region", "state_district"}
MIN_PLACES = 5      # bundan az mekanı olan şehir için snapshot yazılmaz (yanlış yer bulunmuştur)
WIKIDATA_MATCH_KM = 15  # Wikidata koordinatı OSM kaydından bundan uzaksa etiket başka şeyi gösteriyor

ACCOMMODATION = {"hotel", "hostel", "guest_house", "apartment", "motel",
                 "camp_site", "caravan_site", "chalet"}
# Tek bir noktası olmayan ya da gezilecek yer sayılmayan tarihi kayıtlar
SKIP_HISTORIC = {"district", "citywalls", "boundary_stone", "milestone"}
# Plaket ve kaldırım taşının wikidata'sı anılan şeyi gösterir; kendisi gezilecek yer değil
SKIP_MEMORIAL = {"plaque", "blue_plaque", "stolperstein"}
INDOOR_HISTORIC = {"building", "cistern", "palace", "mosque", "church", "monastery",
                   "tomb", "mausoleum", "manor", "synagogue", "bath"}
CATEGORY_RANK = {"museum": 0, "history": 1, "sight": 2, "nature": 3}
# Yalnızca bunları sunan yer öğün yemeği için uygun değil
NOT_A_MEAL = {"coffee_shop", "cake", "ice_cream", "tea", "sandwich", "bubble_tea",
              "donut", "dessert", "juice", "crepe", "waffle", "breakfast"}

_TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g"})
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]


def _fold(text: str) -> str:
    """Küçük harf, Türkçe harfler ve aksanlar sadeleşir; her alfabe korunur."""
    text = unicodedata.normalize("NFKD", text.translate(_TR).casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def slug(city: str) -> str:
    """'İstanbul' -> 'istanbul', 'São Paulo' -> 'sao-paulo'. Latin olmayan ad -> kısa özet."""
    text = re.sub(r"[^a-z0-9]+", "-", _fold(city)).strip("-")
    return text or "city-" + hashlib.sha1(city.encode("utf-8")).hexdigest()[:8]


def _norm_name(name: str) -> str:
    """Ad karşılaştırması için: 'Musée du Louvre' -> 'musee du louvre'; Gürcüce, Arapça da çalışır."""
    return re.sub(r"[\W_]+", " ", _fold(name)).strip()


def is_latin(text: str) -> bool:
    return all("LATIN" in unicodedata.name(ch, "") for ch in text if ch.isalpha())


def snapshot_path(city: str) -> Path:
    return SNAPSHOT_DIR / f"places_{slug(city)}.json"


def cache_path(city: str) -> Path:
    return CACHE_DIR / f"osm_{slug(city)}.json"


# ---------- Ağ ----------

def request_json(url: str, data: bytes | None = None, headers: dict | None = None,
                 timeout: int = 120):
    request = urllib.request.Request(url, data=data,
                                     headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _with_retry(fetch, what: str, attempts: int, wait: int):
    """Sunucu dolu ya da zaman aşımı olursa giderek uzayan aralarla tekrar dener."""
    for attempt in range(1, attempts + 1):
        try:
            return fetch()
        except (OSError, http.client.HTTPException, json.JSONDecodeError, RuntimeError) as error:
            # OSError: bağlantı/zaman aşımı/HTTP hataları; HTTPException: yarım kalan cevap
            if attempt == attempts:
                raise RuntimeError(f"{what}: {error}") from error
            time.sleep(wait * attempt)


def _nominatim(query: str) -> list[dict]:
    """Nominatim kuralı: saniyede en fazla bir istek (paralel indirmede de)."""
    params = {"q": query, "format": "jsonv2", "limit": 5, "extratags": 1, "accept-language": "tr"}
    url = NOMINATIM_URL + "?" + urllib.parse.urlencode(params)
    with _nominatim_lock:
        time.sleep(max(0.0, 1.1 - (time.time() - _nominatim_last[0])))
        try:
            return _with_retry(lambda: request_json(url, timeout=30), "Nominatim", attempts=2, wait=2)
        finally:
            _nominatim_last[0] = time.time()


def geocode(query: str, expect_qid: str | None = None,
            fallback: tuple[float, float] | None = None) -> dict:
    """Şehri merkez koordinata çevirir. Yalnızca yerleşim/idari sınır kabul edilir ('Kapadokya'
    gibi bir aramada aynı adlı dükkan dönebiliyor). İdari sınırın ağırlık merkezi kıyıya
    düşebildiği için (Dubai) yakındaki şehir merkezi noktası tercih edilir."""
    try:
        found = _nominatim(query)
    except RuntimeError:
        if not fallback:
            raise
        found = []                              # Nominatim'e ulaşılamadı: Wikidata koordinatı
    results = [r for r in found if r.get("category") in ("boundary", "place")
               and r.get("addresstype") not in NOT_A_CITY]

    def qid(r):
        return (r.get("extratags") or {}).get("wikidata")
    if expect_qid and any(qid(r) == expect_qid for r in results):
        results = [r for r in results if qid(r) == expect_qid] + results
    if not results:
        if fallback:
            return {"name": query.split(",")[0], "display_name": query, "lat": fallback[0],
                    "lon": fallback[1], "wikidata": expect_qid}
        raise LookupError(f"'{query}' adlı bir şehir bulunamadı")
    top = results[0]
    best = top
    for r in results:
        if r.get("category") == "place" and distance_km(
                float(top["lat"]), float(top["lon"]), float(r["lat"]), float(r["lon"])) <= PLACE_NODE_KM:
            best = r
            break
    if fallback and distance_km(float(best["lat"]), float(best["lon"]), *fallback) > PLACE_NODE_KM:
        best = {**best, "lat": fallback[0], "lon": fallback[1]}     # Nominatim başka yeri buldu
    return {"name": top.get("name") or query.split(",")[0], "display_name": top["display_name"],
            "lat": float(best["lat"]), "lon": float(best["lon"]), "wikidata": qid(top) or expect_qid}


def _bbox(lat: float, lon: float, km: float) -> str:
    dlat = km / 111.32
    dlon = km / (111.32 * math.cos(math.radians(lat)))
    return f"({lat - dlat:.5f},{lon - dlon:.5f},{lat + dlat:.5f},{lon + dlon:.5f})"


def overpass_query(lat: float, lon: float) -> str:
    # Kare (bbox) süzgeci daire (around) süzgecinden çok daha hızlı: İstanbul'da 100 sn -> 26 sn.
    sights, food = _bbox(lat, lon, SIGHT_KM), _bbox(lat, lon, FOOD_KM)
    return f"""[out:json][timeout:300];
(
  nwr["tourism"~"^(museum|attraction|viewpoint)$"]["wikidata"]["name"]{sights};
  nwr["historic"]["wikidata"]["name"]{sights};
  nwr["amenity"~"^(place_of_worship|marketplace)$"]["wikidata"]["name"]{sights};
  nwr["leisure"~"^(park|garden)$"]["wikidata"]["name"]{sights};
  nwr["natural"~"^(beach|valley|cave_entrance)$"]["wikidata"]["name"]{sights};
  nwr["amenity"="restaurant"]["name"]["cuisine"][!"brand"]{food};
);
out center tags;"""


def fetch_overpass(lat: float, lon: float, attempts: int, wait: int) -> dict:
    body = urllib.parse.urlencode({"data": overpass_query(lat, lon)}).encode()

    def fetch():
        data = request_json(OVERPASS_URL, data=body, timeout=330)
        remark = data.get("remark") or ""
        if "error" in remark.lower():          # 200 dönüp yarım sonuç verebiliyor
            raise RuntimeError(remark)
        return data

    return _with_retry(fetch, "Overpass", attempts, wait)


def fetch_wikidata(qids: list[str], attempts: int = 2, wait: int = 5) -> dict[str, dict]:
    """Q-id -> {"popularity", "description" (Türkçe), "label_tr", "label_en", "lat", "lon",
    "is_place"}.

    is_place: kayıt bir insan ya da olay değil ve koordinatı var. OSM'de türbenin wikidata'sı
    padişahı, bir anıtınki kuşatmayı gösterebiliyor; onların ünü mekana sayılmaz. Olay: belli
    bir tarihi (P585) ya da başlangıç tarihi (P580) olan kayıt."""
    info = {}
    qids = sorted(set(qids))
    for start in range(0, len(qids), 800):     # çok büyük şehirde sorgu bölünür
        values = " ".join(f"wd:{q}" for q in qids[start:start + 800])
        query = """SELECT ?item ?links ?desc ?labelTr ?labelEn ?human ?event ?coord WHERE {
  VALUES ?item { %s }
  ?item wikibase:sitelinks ?links .
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "tr") }
  OPTIONAL { ?item rdfs:label ?labelTr . FILTER(LANG(?labelTr) = "tr") }
  OPTIONAL { ?item rdfs:label ?labelEn . FILTER(LANG(?labelEn) = "en") }
  OPTIONAL { ?item wdt:P625 ?coord }
  BIND(EXISTS { ?item wdt:P31 wd:Q5 } AS ?human)
  BIND((EXISTS { ?item wdt:P585 ?when } || EXISTS { ?item wdt:P580 ?began }) AS ?event)
}""" % values
        body = urllib.parse.urlencode({"query": query}).encode()
        data = _with_retry(
            lambda: request_json(WIKIDATA_SPARQL_URL, data=body, timeout=120,
                                 headers={"Accept": "application/sparql-results+json"}),
            "Wikidata", attempts, wait)
        for row in data["results"]["bindings"]:
            qid = row["item"]["value"].rsplit("/", 1)[-1]
            if qid in info:                     # birden çok koordinat: ilk satır yeter
                continue
            point = re.findall(r"-?\d+\.?\d*", row.get("coord", {}).get("value", ""))
            lon, lat = (float(point[0]), float(point[1])) if len(point) >= 2 else (None, None)
            info[qid] = {"popularity": int(row["links"]["value"]),
                         "lat": lat, "lon": lon,
                         "description": row.get("desc", {}).get("value"),
                         "label_tr": row.get("labelTr", {}).get("value"),
                         "label_en": row.get("labelEn", {}).get("value"),
                         "is_place": (row["human"]["value"] == "false"
                                      and row["event"]["value"] == "false" and lat is not None)}
    return info


def fetch_raw(city: str, query: str | None = None, place: dict | None = None,
              expect_qid: str | None = None, fallback: tuple[float, float] | None = None,
              attempts: int = 2, wait: int = 5) -> dict:
    """Canlı indirme: Nominatim + Overpass + Wikidata. Ajan kısa, toplu indirme uzun bekler."""
    started = time.time()
    place = place or geocode(query or city, expect_qid, fallback)
    overpass = fetch_overpass(place["lat"], place["lon"], attempts, wait)
    qids = [q for q in (_qid(e.get("tags", {})) for e in overpass["elements"]) if q]
    wikidata = fetch_wikidata(qids, attempts, wait)
    return {"city": city, "geocode": place,
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "seconds": round(time.time() - started, 1),
            "overpass": overpass, "wikidata": wikidata}


def _save_cache(city: str, raw: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(city).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


# ---------- Süzgeç ----------

def _qid(tags: dict) -> str | None:
    value = tags.get("wikidata", "").strip()
    return value if re.fullmatch(r"Q\d+", value) else None


def classify(tags: dict) -> str | None:
    """OSM etiketlerinden kategori: museum, history, sight, nature, food ya da None (alma)."""
    if tags.get("amenity") == "restaurant":
        return "food"
    if tags.get("tourism") in ACCOMMODATION or "place" in tags:
        return None
    if tags.get("tourism") == "museum":
        return "museum"
    if "historic" in tags or tags.get("amenity") == "place_of_worship":
        if tags.get("historic") in SKIP_HISTORIC or tags.get("memorial") in SKIP_MEMORIAL:
            return None
        return "history"
    if tags.get("leisure") in ("park", "garden") or "natural" in tags:
        return "nature"
    if tags.get("tourism") in ("attraction", "viewpoint") or tags.get("amenity") == "marketplace":
        return "sight"
    return None


def is_indoor(tags: dict, category: str) -> bool:
    """Yağmurlu günde gidilebilir mi (kaba kural)."""
    return (category in ("museum", "food")
            or tags.get("amenity") in ("place_of_worship", "marketplace")
            or tags.get("indoor") == "yes"
            or tags.get("historic") in INDOOR_HISTORIC)


def display_name(tags: dict, meta: dict) -> str:
    """Türkçe ad varsa o; yoksa Latin alfabesindeki yerel ad; o da değilse İngilizce ad."""
    local = tags.get("name", "").strip()
    for candidate in (tags.get("name:tr"), meta.get("label_tr")):
        if candidate and candidate.strip() and is_latin(candidate):
            return candidate.strip()
    if is_latin(local):
        return local
    for candidate in (tags.get("name:en"), meta.get("label_en")):
        if candidate and candidate.strip() and is_latin(candidate):
            return candidate.strip()
    return local


def _food_score(tags: dict) -> int:
    """Restoranda popülerlik verisi yok; bilgisi eksiksiz kayıt daha güvenilir."""
    score = sum(1 for key in ("website", "opening_hours") if key in tags)
    score += 1 if ("phone" in tags or "contact:phone" in tags) else 0
    score += 3 if (_qid(tags) or "wikipedia" in tags) else 0
    cuisines = {c.strip() for c in tags.get("cuisine", "").split(";") if c.strip()}
    if cuisines <= NOT_A_MEAL or len(cuisines) > 4:     # kafe ya da her şeyi yazan kayıt
        score -= 3
    return score


def build_places(raw: dict, mode: str) -> list[dict]:
    """Ham cevaptan en fazla MUSEUM/SIGHT/FOOD_LIMIT kadar mekan (Place alanları + ekler)."""
    c_lat, c_lon = raw["geocode"]["lat"], raw["geocode"]["lon"]
    wikidata = raw["wikidata"]

    candidates = []
    for element in raw["overpass"]["elements"]:
        tags = element.get("tags", {})
        local = tags.get("name", "").strip()
        lat = element.get("lat", element.get("center", {}).get("lat"))
        lon = element.get("lon", element.get("center", {}).get("lon"))
        category = classify(tags)
        if not local or lat is None or lon is None or category is None:
            continue
        qid = _qid(tags)
        meta = wikidata.get(qid, {}) if qid else {}
        if category != "food" and (meta.get("popularity", 0) < 1 or not meta.get("is_place")):
            continue        # Wikipedia'da sayfası yok ya da kayıt bir kişi/olay
        if meta.get("lat") is not None and distance_km(lat, lon, meta["lat"], meta["lon"]) \
                > WIKIDATA_MATCH_KM:
            continue        # wikidata etiketi başka bir yeri (bölge, ülke) gösteriyor
        candidates.append({
            "id": f"osm-{element['id']}",
            "name": display_name(tags, meta),
            "category": category,
            "lat": lat,
            "lon": lon,
            "source": {"provider": "osm",
                       "url": f"https://www.openstreetmap.org/{element['type']}/{element['id']}",
                       "fetched_at": raw["fetched_at"], "mode": mode},
            # Place modeli aşağıdakileri yok sayar; seçimde ve LLM bağlamında kullanılır.
            "local_name": local,
            "wikidata": qid,
            "popularity": meta.get("popularity", 0),
            "description": meta.get("description"),
            "indoor": is_indoor(tags, category),
            "cuisine": tags.get("cuisine") if category == "food" else None,
            "_score": _food_score(tags),
            "_km": distance_km(c_lat, c_lon, lat, lon),
            "_tags": len(tags),
        })

    sights = _dedupe([c for c in candidates if c["category"] != "food"],
                     key=lambda c: c["wikidata"],
                     better=lambda c: (-CATEGORY_RANK[c["category"]], c["_tags"]))
    sights = _dedupe(sights, key=lambda c: _norm_name(c["local_name"]),
                     better=lambda c: (c["popularity"], c["_tags"]))
    sights.sort(key=lambda c: -c["popularity"])
    sights = _drop_near_duplicates(sights)
    museums = [c for c in sights if c["category"] == "museum"][:MUSEUM_LIMIT]
    others = [c for c in sights if c["category"] != "museum"]
    chosen = museums + others[:SIGHT_LIMIT - len(museums)]

    foods = _dedupe([c for c in candidates if c["category"] == "food"],
                    key=lambda c: _norm_name(c["local_name"]),   # şube tekrarı: en yakını kalsın
                    better=lambda c: -c["_km"])
    foods.sort(key=lambda c: (-c["_score"], c["_km"]))
    chosen += foods[:FOOD_LIMIT]

    # Aynı OSM numarası node ve way'de olabilir; id benzersiz kalsın.
    chosen = _dedupe(chosen, key=lambda c: c["id"], better=lambda c: c["popularity"])
    chosen.sort(key=lambda c: (c["category"] == "food", -c["popularity"], c["_km"]))
    for place in chosen:
        for key in ("_score", "_km", "_tags"):
            place.pop(key)
    return chosen


def _drop_near_duplicates(places: list[dict], within_km: float = 0.2) -> list[dict]:
    """Aynı yerin farklı kayıtlarını eler: birbirine çok yakın ve adında ayırt edici ortak kelime
    olan iki kayıttan popüler olan kalır ("MAAT" ile "Museu ... (MAAT)" gibi). Şehirde ikiden
    fazla adda geçen kelime ("museu", "camii") ayırt edici sayılmaz; dilden bağımsız çalışır.
    `places` popülerliğe göre azalan sırada gelmeli."""
    words = [set(w for w in _norm_name(p.get("local_name") or p["name"]).split() if len(w) >= 4)
             for p in places]
    counts: dict[str, int] = {}
    for ws in words:
        for w in ws:
            counts[w] = counts.get(w, 0) + 1
    kept: list[int] = []
    for i, place in enumerate(places):
        distinct = {w for w in words[i] if counts[w] <= 2}
        if not any(distinct & words[j]
                   and distance_km(place["lat"], place["lon"], places[j]["lat"], places[j]["lon"])
                   <= within_km for j in kept):
            kept.append(i)
    return [places[i] for i in kept]


def _dedupe(items: list[dict], key, better) -> list[dict]:
    """Aynı anahtarlı kayıtlardan `better` değeri en büyük olanı tutar; anahtarı boş olanlar kalır."""
    best: dict = {}
    loose = []
    for item in items:
        k = key(item)
        if not k:
            loose.append(item)
        elif k not in best or better(item) > better(best[k]):
            best[k] = item
    return list(best.values()) + loose


def make_catalog(raw: dict, mode: str) -> dict:
    geo = raw["geocode"]
    return {"city": raw["city"], "display_name": geo["display_name"],
            "center": {"lat": geo["lat"], "lon": geo["lon"]}, "city_wikidata": geo["wikidata"],
            "fetched_at": raw["fetched_at"], "places": build_places(raw, mode)}


# ---------- Hazır snapshot'lar ve ad dizini ----------

def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def find_snapshot(city: str | None = None, qid: str | None = None) -> Path | None:
    """Şehrin hazır snapshot'ı: dosya adıyla, ad dizinindeki takma adlarla ya da Wikidata id'siyle."""
    if city and snapshot_path(city).exists():
        return snapshot_path(city)
    index_path = SNAPSHOT_DIR / INDEX_NAME
    if not index_path.exists():
        return None
    index = _read(index_path)
    name = (index["aliases"].get(slug(city)) if city else None) or index["qids"].get(qid or "")
    return SNAPSHOT_DIR / name if name and (SNAPSHOT_DIR / name).exists() else None


def build_index() -> Path:
    """Takma ad (Türkçe, İngilizce, yerel) ve Wikidata id'si -> snapshot dosyası."""
    aliases, qids = {}, {}
    for path in sorted(SNAPSHOT_DIR.glob("places_*.json")):
        if path.name == INDEX_NAME:
            continue
        data = _read(path)
        for name in [data["city"], *data.get("aliases", [])]:
            aliases.setdefault(slug(name), path.name)
        if data.get("city_wikidata"):
            qids.setdefault(data["city_wikidata"], path.name)
    index_path = SNAPSHOT_DIR / INDEX_NAME
    index_path.write_text(json.dumps({"aliases": aliases, "qids": qids}, ensure_ascii=False,
                                     indent=0, sort_keys=True), encoding="utf-8")
    return index_path


# ---------- Ajanın kullandığı giriş ----------

def load_catalog(city: str) -> dict:
    """Önbellek -> hazır snapshot -> canlı. Hiçbiri yoksa RuntimeError (mekan uydurulmaz)."""
    if cache_path(city).exists():
        return make_catalog(_read(cache_path(city)), "cache")
    found = find_snapshot(city)
    if found:
        return _read(found)
    place = geocode(city)                       # LookupError: böyle bir şehir yok
    found = find_snapshot(qid=place["wikidata"])  # "Wien" yazıldıysa Viyana snapshot'ı
    if found:
        return _read(found)
    try:
        raw = fetch_raw(city, place=place)
    except Exception as error:
        raise RuntimeError(f"{city} için mekan verisi şu an indirilemedi: {error}") from error
    _save_cache(city, raw)
    return make_catalog(raw, "live")


# ---------- Toplu indirme ----------

def capital_cities() -> list[dict]:
    """Wikidata'dan bütün egemen devletlerin bugünkü başkentleri (önbelleğe alınır)."""
    path = CACHE_DIR / "capitals.json"
    if path.exists():
        return _read(path)
    query = """SELECT ?capital ?capitalTr ?capitalEn ?countryEn ?coord WHERE {
  ?country wdt:P31 wd:Q3624078 ; p:P36 ?statement .
  ?statement ps:P36 ?capital .
  FILTER NOT EXISTS { ?statement pq:P582 ?ended }
  FILTER NOT EXISTS { ?country wdt:P576 ?dissolved }
  ?capital wdt:P625 ?coord .
  OPTIONAL { ?capital rdfs:label ?capitalTr . FILTER(LANG(?capitalTr) = "tr") }
  OPTIONAL { ?capital rdfs:label ?capitalEn . FILTER(LANG(?capitalEn) = "en") }
  OPTIONAL { ?country rdfs:label ?countryEn . FILTER(LANG(?countryEn) = "en") }
}"""
    body = urllib.parse.urlencode({"query": query}).encode()
    data = _with_retry(lambda: request_json(WIKIDATA_SPARQL_URL, data=body, timeout=120,
                                            headers={"Accept": "application/sparql-results+json"}),
                       "Wikidata", attempts=3, wait=10)
    capitals: dict[str, dict] = {}
    for row in data["results"]["bindings"]:
        qid = row["capital"]["value"].rsplit("/", 1)[-1]
        english = row.get("capitalEn", {}).get("value")
        if qid in capitals or not english:
            continue
        lon, lat = map(float, re.findall(r"-?\d+\.?\d*", row["coord"]["value"])[:2])
        country = row.get("countryEn", {}).get("value", "")
        capitals[qid] = {"name": row.get("capitalTr", {}).get("value") or english,
                         "query": f"{english}, {country}".strip(", "),
                         "qid": qid, "fallback": [lat, lon], "aliases": [english]}
    result = sorted(capitals.values(), key=lambda c: c["name"])
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def save_snapshot(city: str, query: str | None = None, expect_qid: str | None = None,
                  fallback: tuple[float, float] | None = None, aliases: list[str] | None = None,
                  refresh: bool = False) -> Path:
    if cache_path(city).exists() and not refresh:
        raw = _read(cache_path(city))
        if any("lat" not in v for v in raw["wikidata"].values()):   # eski biçimli önbellek
            raw["wikidata"] = fetch_wikidata(list(raw["wikidata"]), attempts=4, wait=15)
            _save_cache(city, raw)
    else:
        raw = fetch_raw(city, query, expect_qid=expect_qid, fallback=fallback, attempts=6, wait=20)
        _save_cache(city, raw)
    path = snapshot_path(city)
    previous = _read(path) if path.exists() else {}
    snapshot = make_catalog(raw, "snapshot")
    if len(snapshot["places"]) < MIN_PLACES:
        cache_path(city).unlink(missing_ok=True)    # bir dahaki sefere yeniden indirilsin
        raise RuntimeError(f"yalnızca {len(snapshot['places'])} mekan bulundu "
                           f"({raw['geocode']['display_name']}); şehir yanlış bulunmuş olabilir")
    city_qid = snapshot["city_wikidata"]
    labels = fetch_wikidata([city_qid]).get(city_qid, {}) if city_qid else {}
    names = {city, raw["geocode"]["name"], (query or city).split(",")[0],
             labels.get("label_tr"), labels.get("label_en"), *(aliases or [])}
    snapshot["aliases"] = sorted(n for n in names if n and n != city)
    from backend.tools import wikivoyage     # döngüsel import olmasın diye burada
    snapshot["summary"] = previous.get("summary") or wikivoyage.city_summary(city_qid, city)
    snapshot["license"] = ("© OpenStreetMap katkıcıları (ODbL); popülerlik, açıklama ve adlar: "
                           "Wikidata (CC0); özet: Wikivoyage (CC BY-SA)")
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    return path


def _batch_entries(include_all: bool, names: list[str]) -> list[dict]:
    if not include_all:
        return [{"name": n, "query": n} for n in names]
    tourist = dict(TOURIST_CITIES)
    entries = [{"name": n, "query": tourist.get(n, n)} for n in PRIORITY_CITIES]
    entries += [{"name": n, "query": q} for n, q in TOURIST_CITIES]
    entries += capital_cities()
    unique: dict[str, dict] = {}
    for entry in entries:                       # aynı şehir iki listede: ilki kalır, takma adlar birleşir
        key = slug(entry["name"])
        if key in unique:
            unique[key].setdefault("qid", entry.get("qid"))
            unique[key].setdefault("fallback", entry.get("fallback"))
            unique[key]["aliases"] = unique[key].get("aliases", []) + entry.get("aliases", [])
        else:
            unique[key] = dict(entry)
    return list(unique.values())


def main(argv: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    refresh = "--refresh" in argv
    names = [a for a in argv if not a.startswith("--")]
    entries = _batch_entries("--all" in argv or not names, names)
    print(f"{len(entries)} şehir; 2 paralel indirme", flush=True)

    def work(entry: dict) -> str:
        city = entry["name"]
        cached = cache_path(city).exists() and not refresh
        try:
            path = save_snapshot(city, entry.get("query"), entry.get("qid"),
                                 tuple(entry["fallback"]) if entry.get("fallback") else None,
                                 entry.get("aliases"), refresh)
        except Exception as error:
            return f"!! {city}: atlandı ({str(error)[:120]})"
        places = _read(path)["places"]
        sights = sum(1 for p in places if p["category"] != "food")
        top = ", ".join(p["name"] for p in places[:4])
        return f"{'·' if cached else '+'} {city}: {sights} gezilecek yer, {len(places) - sights} restoran | {top}"

    done = 0
    with ThreadPoolExecutor(max_workers=2) as pool:     # Overpass IP başına 2 eşzamanlı istek verir
        for line in pool.map(work, entries):
            done += 1
            print(f"[{done}/{len(entries)}] {line}", flush=True)
    print(f"Ad dizini: {build_index()}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
