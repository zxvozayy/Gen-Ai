"""OpenStreetMap (Overpass) + Wikidata: şehirlerin gerçek mekanlarını bir kez indirip kaydeder.

    python -m backend.tools.osm            # 6 şehir -> data/snapshots/places_<şehir>.json

Veri © OpenStreetMap katkıcıları (ODbL). Popülerlik: Wikidata'daki Wikipedia dili sayısı.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "data" / "snapshots"
CACHE_DIR = SNAPSHOT_DIR.parent / "cache"
AGENT = "butcerota-student-project/0.1"
SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

# Şehir -> (dosya adı, enlem, boylam, yarıçap metre)
CITIES = {
    "Roma": ("roma", 41.8986, 12.4769, 4500),
    "Barselona": ("barselona", 41.3870, 2.1700, 5000),
    "Belgrad": ("belgrad", 44.8170, 20.4570, 5000),
    "Saraybosna": ("saraybosna", 43.8590, 18.4300, 4000),
    "Budapeşte": ("budapeste", 47.4980, 19.0500, 4500),
    "Tiflis": ("tiflis", 41.6940, 44.8010, 5000),
}
# Her kategoriden en fazla kaç mekan saklanır
KEEP = {"museum": 14, "art": 8, "history": 22, "nature": 10, "food": 16, "nightlife": 8, "shopping": 6}


def build_query(lat: float, lon: float, radius: int) -> str:
    area = f"(around:{radius},{lat},{lon})"
    sights = [
        '["tourism"~"^(museum|gallery|attraction|viewpoint)$"]',
        '["historic"]',
        '["amenity"~"^(place_of_worship|marketplace)$"]',
        '["leisure"~"^(park|garden)$"]',
        '["shop"="mall"]',
    ]
    parts = [f'nwr{f}["wikidata"]["name"]{area};' for f in sights]
    parts.append(f'nwr["amenity"~"^(restaurant|cafe|bar|pub|nightclub)$"]["name"]["website"]{area};')
    return f"[out:json][timeout:90];({''.join(parts)});out center tags 1500;"


def category(tags: dict) -> str | None:
    if "boundary" in tags or "place" in tags:   # bölge/mahalle adı, gezilecek tek bir yer değil
        return None
    tourism, amenity = tags.get("tourism"), tags.get("amenity")
    if tourism == "museum":
        return "art" if tags.get("museum") == "art" else "museum"
    if tourism == "gallery":
        return "art"
    if amenity in ("restaurant", "cafe"):
        return "food"
    if amenity in ("bar", "pub", "nightclub"):
        return "nightlife"
    if amenity == "marketplace" or tags.get("shop") == "mall":
        return "shopping"
    if tags.get("leisure") in ("park", "garden") or tourism == "viewpoint":
        return "nature"
    if tags.get("historic") in ("memorial", "plaque", "boundary_stone", "milestone", "wayside_cross"):
        return None
    if tags.get("historic") or tourism == "attraction" or amenity == "place_of_worship":
        return "history"
    return None


def _request(url: str, data: bytes | None = None, timeout: int = 120) -> dict:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _request_patiently(url: str) -> dict:
    """429 gelirse sunucunun istediği kadar bekleyip tekrar dener."""
    for attempt in range(6):
        try:
            return _request(url)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 503) or attempt == 5:
                raise
            wait = error.headers.get("Retry-After", "")
            time.sleep(min(int(wait) if wait.isdigit() else 20 * (attempt + 1), 120))


def overpass(query: str) -> list[dict]:
    """Sunucu doluysa bekleyip başka sunucudan dener."""
    body = urllib.parse.urlencode({"data": query}).encode()
    last = None
    for attempt in range(9):
        server = SERVERS[attempt % len(SERVERS)]
        try:
            return _request(server, body)["elements"]
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
            last = error
            print(f"  {server.split('/')[2]}: {str(error)[:60]} -> tekrar denenecek", file=sys.stderr)
            time.sleep(5 + 5 * attempt)
    raise RuntimeError(f"Overpass'tan veri alınamadı: {last}")


def wikidata(ids: list[str]) -> dict[str, tuple[int, str | None, bool]]:
    """id -> (kaç dilde Wikipedia sayfası var, Türkçe adı, kayıt bir insan mı)."""
    info = {}
    for start in range(0, len(ids), 50):
        params = {"action": "wbgetentities", "ids": "|".join(ids[start:start + 50]),
                  "props": "sitelinks|labels|claims", "languages": "tr", "format": "json"}
        data = _request_patiently("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(params))
        for key, entity in data.get("entities", {}).items():
            label = entity.get("labels", {}).get("tr", {}).get("value")
            types = [c.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id")
                     for c in entity.get("claims", {}).get("P31", [])]
            info[key] = (len(entity.get("sitelinks", {})), label, "Q5" in types)
        time.sleep(1.5)
    return info


def build_places(elements: list[dict], popularity: dict, fetched_at: str) -> list[dict]:
    """Ham OSM kayıtlarını sözleşmedeki Place biçimine çevirir, kategori başına en popülerleri bırakır."""
    found = []
    for item in elements:
        tags = item.get("tags", {})
        kind = category(tags)
        lat = item.get("lat") or item.get("center", {}).get("lat")
        lon = item.get("lon") or item.get("center", {}).get("lon")
        if not kind or lat is None:
            continue
        qid = tags.get("wikidata", "").split(";")[0]
        links, turkish, human = popularity.get(qid, (0, None, False))
        if human:   # mezar/anıt kaydı kişinin kendisine bağlı: adı ve popülerliği yanıltır
            continue
        name = turkish or tags.get("name:tr") or tags.get("name:en") or tags.get("int_name") or tags["name"]
        if not any("a" <= c.lower() <= "z" for c in name):   # yalnızca Gürcü/Kiril adı olan okunamaz
            continue
        if name[:1].islower():
            name = name[:1].upper() + name[1:]
        found.append((links, len(tags), qid, {
            "id": f"osm-{item['type'][0]}{item['id']}",
            "name": name,
            "category": kind,
            "lat": lat,
            "lon": lon,
            "source": {"provider": "osm", "url": f"https://www.openstreetmap.org/{item['type']}/{item['id']}",
                       "fetched_at": fetched_at, "mode": "snapshot"},
        }))

    found.sort(key=lambda f: (-f[0], -f[1]))   # önce popüler, sonra ayrıntılı kayıt
    places, counts, seen = [], {}, set()
    for links, _, qid, place in found:
        kind = place["category"]
        key = (qid or place["name"].lower(),)
        if key in seen or counts.get(kind, 0) >= KEEP[kind]:
            continue
        seen.add(key)
        counts[kind] = counts.get(kind, 0) + 1
        places.append(place)
    return places


def fetch_city(city: str) -> list[dict]:
    slug, lat, lon, radius = CITIES[city]
    raw = CACHE_DIR / f"overpass_{slug}.json"   # ham cevap: aynı sorgu ikinci kez gitmesin
    if raw.exists():
        elements = json.loads(raw.read_text(encoding="utf-8"))
    else:
        elements = overpass(build_query(lat, lon, radius))
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        raw.write_text(json.dumps(elements, ensure_ascii=False), encoding="utf-8")
    ids = sorted({e["tags"]["wikidata"].split(";")[0] for e in elements
                  if e.get("tags", {}).get("wikidata", "").startswith("Q")})
    return build_places(elements, wikidata(ids), datetime.now().isoformat(timespec="seconds"))


def main(cities: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    for city in cities:
        places = fetch_city(city)
        path = SNAPSHOT_DIR / f"places_{CITIES[city][0]}.json"
        path.write_text(json.dumps({"_not": "© OpenStreetMap katkıcıları (ODbL), popülerlik: Wikidata",
                                    "places": places}, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8", newline="\n")
        counts = {}
        for p in places:
            counts[p["category"]] = counts.get(p["category"], 0) + 1
        print(f"{city}: {len(places)} mekan {counts}")
        print("   ", ", ".join(p["name"] for p in places[:6]), flush=True)
        time.sleep(3)


if __name__ == "__main__":
    main(sys.argv[1:] or list(CITIES))
