"""MEHMET AKİF - Gezilecek yer verisi: ajanın `load_catalog` ile kullandığı kısım.

Sıra: önbellek (data/cache/) -> hazır dosya (data/places/) -> canlı indirme
(Nominatim: şehrin koordinatı, Overpass: OpenStreetMap kayıtları, Wikidata: popülerlik ve Türkçe ad).
Süzme kuralları `places_filter.py` içinde; toplu indirme `scripts/download_places.py`.
"""
import hashlib
import http.client
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from backend.tools.places_filter import _fold, _qid, make_catalog
from backend.tools.route import distance_km

DATA = Path(__file__).resolve().parents[2] / "data"
SNAPSHOT_DIR = DATA / "places"
CACHE_DIR = DATA / "cache"
INDEX_NAME = "places_index.json"

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Ana sunucu 502/504 verirse sırayla yedekler denenir (herkese açık Overpass sunucuları sık meşgul olur).
OVERPASS_URLS = [OVERPASS_URL, "https://overpass.private.coffee/api/interpreter",
                 "https://overpass.kumi.systems/api/interpreter"]
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
USER_AGENT = "budgetroute/0.1 (university project)"

SIGHT_KM = 8        # gezilecek yerler: merkezden bu kadar km'lik kare (Dubai, Tokyo gibi yayvan şehirler)
FOOD_KM = 3         # restoranlar: daha dar kare (cevap küçük kalsın)
PLACE_NODE_KM = 30  # idari sınır yerine bu kadar yakındaki şehir merkezi noktası tercih edilir
# Şehir değil: "İtalya" ülke, "Çanakkale" araması ili döndürebilir (il merkezi kırsalda kalır)
NOT_A_CITY = {"country", "continent", "state", "province", "region", "state_district"}
MIN_PLACES = 5      # bundan az mekanı olan şehir için snapshot yazılmaz (yanlış yer bulunmuştur)

class PlaceDataError(RuntimeError):
    """Şehrin mekan verisi ne dosyada ne önbellekte, indirme de olmadı. Plan çökmez: program atlanır."""


RETRY_AFTER = 120   # saniye: indirilemeyen şehir bu süre içinde yeniden denenmez (ajan döngüsü her turda sormasın)
_failed_downloads: dict[str, float] = {}
_good_server = [0]   # OVERPASS_URLS içinde en son cevap veren sunucunun sırası
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]

def slug(city: str) -> str:
    """'İstanbul' -> 'istanbul', 'São Paulo' -> 'sao-paulo'. Latin olmayan ad -> kısa özet."""
    text = re.sub(r"[^a-z0-9]+", "-", _fold(city)).strip("-")
    return text or "city-" + hashlib.sha1(city.encode("utf-8")).hexdigest()[:8]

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
        raise LookupError(f"No city named '{query}' was found")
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

def extras_query(lat: float, lon: float) -> str:
    """Gece hayatı, alışveriş ve sanat: çoğunun Wikipedia sayfası olmadığından ayrı sorgu."""
    wide, near = _bbox(lat, lon, SIGHT_KM), _bbox(lat, lon, FOOD_KM)
    return f"""[out:json][timeout:300];
(
  nwr["amenity"~"^(bar|pub|nightclub|biergarten)$"]["name"][!"brand"]{near};
  nwr["shop"~"^(mall|department_store)$"]["name"]{wide};
  nwr["amenity"="marketplace"]["name"]{wide};
  nwr["tourism"="gallery"]["name"]{wide};
  nwr["amenity"="arts_centre"]["name"]{wide};
);
out center tags;"""


def fetch_extras(lat: float, lon: float, attempts: int, wait: int, timeout: int = 330) -> dict:
    return _overpass(extras_query(lat, lon), attempts, wait, timeout)


def fetch_overpass(lat: float, lon: float, attempts: int, wait: int, timeout: int = 330) -> dict:
    return _overpass(overpass_query(lat, lon), attempts, wait, timeout)


def _overpass(query: str, attempts: int, wait: int, timeout: int = 330) -> dict:
    body = urllib.parse.urlencode({"data": query}).encode()
    tried = [0]

    def fetch():
        number = (_good_server[0] + tried[0]) % len(OVERPASS_URLS)   # son çalışan sunucudan başla, olmazsa sıradaki
        tried[0] += 1
        data = request_json(OVERPASS_URLS[number], data=body, timeout=timeout)
        remark = data.get("remark") or ""
        if "error" in remark.lower():          # 200 dönüp yarım sonuç verebiliyor
            raise RuntimeError(remark)
        _good_server[0] = number               # sonraki sorgular bu sunucuyla başlasın
        return data

    return _with_retry(fetch, "Overpass", attempts, wait)

def fetch_wikidata(qids: list[str], attempts: int = 2, wait: int = 5) -> dict[str, dict]:
    """Q-id -> {"popularity", "description" (İngilizce), "label_tr", "label_en", "lat", "lon",
    "is_place", "part_of"}.

    part_of: kaydın parçası olduğu ya da içinde bulunduğu yerler (P361, P276). "Raffaello
    Odaları" Vatikan Müzeleri'nin içindedir; ikisi aynı plana ayrı ayrı girmesin.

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
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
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
                                      and row["event"]["value"] == "false" and lat is not None),
                         "part_of": []}
        parts_query = """SELECT ?item ?part WHERE {
  VALUES ?item { %s }
  ?item wdt:P361|wdt:P276 ?part .
}""" % values
        parts_body = urllib.parse.urlencode({"query": parts_query}).encode()
        parts = _with_retry(
            lambda: request_json(WIKIDATA_SPARQL_URL, data=parts_body, timeout=120,
                                 headers={"Accept": "application/sparql-results+json"}),
            "Wikidata", attempts, wait)
        for row in parts["results"]["bindings"]:
            qid = row["item"]["value"].rsplit("/", 1)[-1]
            part = row["part"]["value"].rsplit("/", 1)[-1]
            if qid in info and part.startswith("Q") and part not in info[qid]["part_of"]:
                info[qid]["part_of"].append(part)
    return info

def fetch_raw(city: str, query: str | None = None, place: dict | None = None,
              expect_qid: str | None = None, fallback: tuple[float, float] | None = None,
              attempts: int = 2, wait: int = 5, timeout: int = 330) -> dict:
    """Canlı indirme: Nominatim + Overpass + Wikidata. Ajan kısa, toplu indirme uzun bekler."""
    started = time.time()
    place = place or geocode(query or city, expect_qid, fallback)
    overpass = fetch_overpass(place["lat"], place["lon"], attempts, wait, timeout)
    extras = fetch_extras(place["lat"], place["lon"], attempts, wait, timeout)
    elements = overpass["elements"] + extras["elements"]
    qids = [q for q in (_qid(e.get("tags", {})) for e in elements) if q]
    wikidata = fetch_wikidata(qids, attempts, wait)
    return {"city": city, "geocode": place,
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "seconds": round(time.time() - started, 1),
            "overpass": overpass, "extras": extras, "wikidata": wikidata}


def upgrade_raw(raw: dict, attempts: int = 4, wait: int = 15) -> bool:
    """Eski önbelleğe eksik parçaları ekler (gece hayatı/alışveriş/sanat sorgusu, Wikidata'nın
    part_of alanı). Bir şey eklendiyse True; Overpass ana sorgusu yeniden çalışmaz."""
    changed = False
    if "extras" not in raw:
        geo = raw["geocode"]
        raw["extras"] = fetch_extras(geo["lat"], geo["lon"], attempts, wait)
        changed = True
    elements = raw["overpass"]["elements"] + raw["extras"]["elements"]
    qids = {q for q in (_qid(e.get("tags", {})) for e in elements) if q}
    stale = [q for q in qids if q not in raw["wikidata"] or "part_of" not in raw["wikidata"][q]]
    if stale:
        raw["wikidata"].update(fetch_wikidata(stale, attempts, wait))
        changed = True
    return changed

def _save_cache(city: str, raw: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(city).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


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
    """Hazır snapshot -> önbellek -> canlı. Hiçbiri yoksa RuntimeError (mekan uydurulmaz).

    Snapshot önce: depodaki dosya ekipte herkeste aynıdır; yerel önbellek eski olabilir."""
    found = find_snapshot(city)
    if found:
        return _read(found)
    if cache_path(city).exists():
        return make_catalog(_read(cache_path(city)), "cache")
    place = geocode(city)                       # LookupError: böyle bir şehir yok
    found = find_snapshot(qid=place["wikidata"])  # "Wien" yazıldıysa Viyana snapshot'ı
    if found:
        return _read(found)
    if time.time() - _failed_downloads.get(city, 0) < RETRY_AFTER:   # az önce denendi, olmadı: bekletme
        raise PlaceDataError(f"Place data for {city} could not be downloaded right now: map servers are busy")
    try:
        raw = fetch_raw(city, place=place, attempts=3, wait=3, timeout=40)   # 3 deneme = 3 sunucu
    except Exception as error:
        _failed_downloads[city] = time.time()
        raise PlaceDataError(f"Place data for {city} could not be downloaded right now: {error}") from error
    _save_cache(city, raw)
    return make_catalog(raw, "live")
