"""Planlanabilen şehirler: data/cities.json (scripts/build_cities.py üretir).

Şehir adı olarak mekan dosyasındaki Türkçe ad kullanılır ("Londra"). 6 şehirlik çekirdek
(contracts.CITIES) için günlük harcama Numbeo verisidir ve kayıtlı uçuş/otel yedeği vardır;
diğer şehirlerde günlük harcama ülke fiyat düzeyinden tahmindir ve canlı arama gerekir.
"""
import json
from functools import lru_cache
from pathlib import Path

from backend.text import fold
from backend.tools import osm
from backend.tools.route import distance_km

DATA = Path(__file__).resolve().parents[1] / "data" / "cities.json"
ORIGINS_DATA = DATA.with_name("origins.json")
AIRPORTS = DATA.with_name("airports.json")
EXTRA = DATA.parent / "cache" / "cities_extra.json"
REGIONS = {"kapadokya": "Göreme", "cappadocia": "Göreme", "marrakesh": "Marakeş"}   # bölge adları, farklı yazımlar


@lru_cache(maxsize=1)
def all_cities() -> dict[str, dict]:
    found = json.loads(DATA.read_text(encoding="utf-8"))
    if EXTRA.exists():                     # sonradan sorulup eklenen varışlar
        found = {**json.loads(EXTRA.read_text(encoding="utf-8")), **found}
    return found


@lru_cache(maxsize=1)
def airports_list() -> list[dict]:
    return json.loads(AIRPORTS.read_text(encoding="utf-8"))


def discover(name: str) -> str | None:
    """Listede olmayan bir varışı haritada bulur, en yakın havalimanıyla listeye ekler; yoksa None."""
    try:
        place = osm.geocode(name)
    except Exception:
        return None
    lat, lon = place["lat"], place["lon"]
    near = sorted(((distance_km(lat, lon, a["lat"], a["lon"]), a) for a in airports_list()), key=lambda x: x[0])
    if not near:
        return None
    country = near[0][1]["country"]
    large = [a["iata"] for km, a in near if km <= 65 and a["large"] and a["country"] == country][:3]
    known = [c for c in all_cities().values() if c.get("country") == country]
    costs = sorted(c["daily_eur"] for c in all_cities().values() if "daily_eur" in c)
    title = name.strip()
    title = title.title() if title.islower() or title.isupper() else title
    entry = {"en": title, "country": country, "lat": lat, "lon": lon, "airports": large or [near[0][1]["iata"]],
             "country_en": next((c["country_en"] for c in known if c.get("country_en")), None),
             "daily_eur": next((c["daily_eur"] for c in known if "daily_eur" in c), costs[len(costs) // 2])}
    extra = json.loads(EXTRA.read_text(encoding="utf-8")) if EXTRA.exists() else {}
    EXTRA.parent.mkdir(parents=True, exist_ok=True)
    EXTRA.write_text(json.dumps({**extra, title: entry}, ensure_ascii=False), encoding="utf-8")
    all_cities.cache_clear()
    _names.cache_clear()
    return title


@lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    """Türkçe ve İngilizce adın sade yazımı -> şehir adı."""
    names = {osm.slug(entry["en"]): city for city, entry in all_cities().items()}
    names.update({osm.slug(city): city for city in all_cities()})
    return names


def find(name: str | None) -> str | None:
    """"london", "LONDRA", "Wien" gibi yazımları listedeki ada çevirir; yoksa None."""
    if not name or not name.strip():
        return None
    found = _names().get(osm.slug(name)) or REGIONS.get(osm.slug(name))
    if found:
        return found
    snapshot = osm.find_snapshot(name)                 # yerel ad, takma ad
    if not snapshot:
        return None
    city = json.loads(snapshot.read_text(encoding="utf-8"))["city"]
    return city if city in all_cities() else None


# ---------- Kalkış: Türkiye'nin her şehri (data/origins.json, scripts/build_origins.py) ----------

# Ankara ve İstanbul eski kodlarıyla anılır (kayıtlı veri ve testler bunları kullanır)
CODES = {"ANK": "Ankara", "IST": "İstanbul"}
ROAD_KM = 400          # yurt içinde bundan yakın gezi karayoluyla planlanır (kuş uçuşu)


@lru_cache(maxsize=1)
def origins() -> dict[str, dict]:
    return json.loads(ORIGINS_DATA.read_text(encoding="utf-8"))


def find_origin(name: str | None) -> str | None:
    """"izmir", "Antakya", "Ankara" -> kalkış değeri ("ANK", "IST" ya da şehir adı); Türkiye'de yoksa None."""
    if not name or not name.strip():
        return None
    wanted = osm.slug(name)
    for city, entry in origins().items():
        if wanted in [osm.slug(city), *(osm.slug(a) for a in entry["aliases"])]:
            return next((code for code, full in CODES.items() if full == city), city)
    return None


def origin_entry(origin: str) -> dict:
    return origins()[CODES.get(origin, origin)]


def origin_label(origin: str) -> str:
    """Kullanıcıya gösterilen ad: "IST" -> "Istanbul", "İzmir" -> "Izmir"."""
    return CODES.get(origin, origin).replace("İ", "I")


def origin_airports(origin: str) -> str:
    return ",".join(origin_entry(origin)["airports"])


HUBS = ["Ankara", "İstanbul", "İzmir", "Antalya"]   # yurt dışına çok uçuşu olan havalimanları


def hub_airports(origin: str) -> str:
    """Kendi havalimanından uçuş çıkmazsa denenecek en yakın büyük havalimanı."""
    start = origin_entry(origin)
    hub = min(HUBS, key=lambda h: distance_km(start["lat"], start["lon"],
                                              origins()[h]["airport_lat"], origins()[h]["airport_lon"]))
    return ",".join(origins()[hub]["airports"])


def nearby_airports(city: str) -> str:
    """Varışın kendi havalimanına uçuş yoksa denenecek, 250 km içindeki en yakın iki büyük havalimanı."""
    lat, lon = center(city)
    near = sorted((distance_km(lat, lon, a["lat"], a["lon"]), a["iata"]) for a in airports_list()
                  if a["large"] and a["iata"] not in airports(city))
    return ",".join(code for km, code in near[:2] if km <= 250)


def airport_point(code: str) -> tuple[float, float] | None:
    return next(((a["lat"], a["lon"]) for a in airports_list() if a["iata"] == code), None)


def nearest_province(point: tuple[float, float]) -> str:
    """Bir havalimanının bulunduğu il (bilet araması için)."""
    provinces = {name: e for name, e in origins().items() if "province" not in e}
    return min(provinces, key=lambda n: distance_km(*point, provinces[n]["lat"], provinces[n]["lon"]))


def bus_link(start: str, end: str) -> str:
    """Güzergâhın otobüs bileti araması (yalnızca link; site otomatik taranmaz)."""
    return f"https://www.enuygun.com/otobus-bileti/{osm.slug(start)}-{osm.slug(end)}/"


LAVISH_PER_DAY_TRY = 25_000   # kişi başı günlük bütçe bunu geçerse en iyi seçenekler aranır
LUXURY_DAILY = 5              # o zaman günlük harcama tahmini ortalamanın bu katı
LAVISH_ROAD_KM = 300          # büyük bütçede bundan uzağa (Antalya) uçulur


def lavish(request) -> bool:
    return request.budget_try / ((request.nights + 1) * request.travelers) >= LAVISH_PER_DAY_TRY


def daily_factor(request) -> int:
    return LUXURY_DAILY if lavish(request) else 1


def by_road(origin: str, destination: str, wishes: str = "", road_km: float = ROAD_KM) -> bool:
    """Yurt içinde yakın gezi karayoluyla gidilir; kullanıcı uçak ya da otobüs/araba derse o geçerli."""
    entry = all_cities()[destination]
    if entry.get("country") != "TR":
        return False
    words = fold(wishes).split()
    if any(w.startswith(("flight", "plane", "fly", "ucak", "ucus")) for w in words):
        return False
    if any(w.startswith(("bus", "car", "road", "drive", "otobus", "araba", "karayolu")) for w in words):
        return True
    start = origin_entry(origin)
    return distance_km(start["lat"], start["lon"], entry["lat"], entry["lon"]) < road_km


def label(city: str) -> str:
    """Kullanıcıya gösterilen İngilizce ad ("Roma" -> "Rome"). İçeride anahtar yine Türkçe addır."""
    return all_cities().get(city, {}).get("en", city)


def center(city: str) -> tuple[float, float]:
    return all_cities()[city]["lat"], all_cities()[city]["lon"]


def airports(city: str) -> list[str]:
    return all_cities()[city]["airports"]


def hotel_query(city: str) -> str:
    """Otel araması metni. Aynı adlı şehirler karışmasın diye çekirdek dışında ülke de yazılır."""
    entry = all_cities()[city]
    country = entry.get("country_en") if "daily_eur" in entry else None
    return f"{entry['en']}, {country} hotels" if country else f"{entry['en']} hotels"


def estimated_costs(city: str) -> bool:
    return "daily_eur" in all_cities().get(city, {})


def daily_cost(city: str, config: dict) -> tuple[float, str] | None:
    """Kişi başı günlük harcama (tutar, para birimi). config: data/daily_costs.json."""
    if known := config.get("cities", {}).get(city):
        return known["per_person_per_day"], known["currency"]
    if estimated_costs(city):
        return all_cities()[city]["daily_eur"], "EUR"
    return None
