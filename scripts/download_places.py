"""MEHMET AKİF - Gezilecek yer dosyalarını toplu indirir (internet ister, kaldığı yerden devam eder).

    python -m scripts.download_places --all            # öncelikli + turistik şehirler + tüm başkentler
    python -m scripts.download_places Roma "New York"  # yalnızca bunlar
    python -m scripts.download_places --all --refresh  # önbelleği yok say, yeniden indir

Dosyası (data/places/places_<şehir>.json) olan şehir yeniden indirilmez; eski sürümdeyse önbellekten
yükseltilir (elle üretilmiş dosyanın mekanları korunur). Baştan üretmek için --refresh.
"""
import json
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from backend.tools.osm import (
    CACHE_DIR, MIN_PLACES, SNAPSHOT_DIR, WIKIDATA_SPARQL_URL, _read, _save_cache, _with_retry,
    build_index, cache_path, fetch_raw, fetch_wikidata, request_json, slug, snapshot_path,
    upgrade_raw,
)
from backend.tools.places_filter import EXTRA_CATEGORIES, make_catalog

SCHEMA = 3   # 2: gece hayatı/alışveriş/sanat, part_of, opening_hours; 3: çarşılar alışveriş
NEW_FIELDS = ("part_of", "opening_hours")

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
        if upgrade_raw(raw):                        # eski önbellek: eksik sorgular tamamlanır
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
    snapshot["schema"] = SCHEMA
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    return path


def is_hand_made(snapshot: dict) -> bool:
    """Bu betikle değil elle üretilmiş dosya (ör. Hasan'ın 6 ekip şehri): yeniden yazılmaz.
    İlk yükseltmede "hand_made" işareti konur; sonraki sürümlerde de böyle tanınır."""
    return snapshot.get("hand_made") or ("schema" not in snapshot and any(
        p["category"] in EXTRA_CATEGORIES for p in snapshot["places"]))


def upgrade_snapshot(city: str) -> str:
    """Var olan dosyayı yeni sürüme getirir. Elle üretilmiş dosyanın mekanlarına dokunmaz,
    yalnızca aynı OSM kaydının yeni alanlarını (part_of, opening_hours) ekler."""
    path = snapshot_path(city)
    current = _read(path)
    if current.get("schema", 1) >= SCHEMA:
        return "güncel"
    if not cache_path(city).exists():
        return "önbellek yok, yükseltilemedi"
    if not is_hand_made(current):
        save_snapshot(city)
        return "yeni kategorilerle yeniden üretildi"
    raw = _read(cache_path(city))
    if upgrade_raw(raw):
        _save_cache(city, raw)
    fresh = {p["id"]: p for p in make_catalog(raw, "snapshot")["places"]}
    for place in current["places"]:
        for field in NEW_FIELDS:
            if field in fresh.get(place["id"], {}):
                place[field] = fresh[place["id"]][field]
    current["schema"] = SCHEMA
    current["hand_made"] = True
    path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
    return "elle üretilmiş: mekanlar korundu, yeni alanlar eklendi"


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
        if snapshot_path(city).exists() and not refresh:
            try:
                return f"= {city}: {upgrade_snapshot(city)}"
            except Exception as error:
                return f"!! {city}: yükseltilemedi ({str(error)[:120]})"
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
