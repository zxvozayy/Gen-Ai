"""MEHMET AKİF — Aktivite & Rota: mekan bulur, günlere dağıtır.

Akış: mekan kataloğu (OSM + Wikivoyage özeti) -> seçim (LLM, olmazsa kural) ->
yakınlığa göre günlere bölme -> yağmurlu güne kapalı mekan grubu (Open-Meteo) ->
gün içi en kısa sıra -> yürüme süresi -> günlük not (LLM, olmazsa kalıp).
LLM yalnızca `id` seçer ve not yazar; koordinat, ad, süre koddan gelir.
"""
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from itertools import permutations
from pathlib import Path

from backend.contracts import DayPlan, Feedback, Leg, Place, TripRequest
from backend import cities
from backend.tools import directions, hours, osm, route, serpapi, weather, wikivoyage

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "test_data" / "example.json"  # MODE=mock

PER_DAY = {"relaxed": 2, "normal": 3, "busy": 4}       # günde kaç mekan (restoran dahil)
SLOWER = {"busy": "normal", "normal": "relaxed", "relaxed": "relaxed"}
MAX_LLM_PLACES = 60                                     # LLM'e gösterilecek en fazla mekan
LONG_WALK_MINUTES = 60                                  # bunu aşan gün için toplu taşıma önerilir
LONG_LEG_MINUTES = 20       # bundan uzun yürüyüş için otobüs/metro aranır
TRANSIT_GAIN_MINUTES = 10   # toplu taşıma en az bu kadar kazandırıyorsa önerilir
MAX_ROUTE_SEARCHES = 6      # plan başına en fazla rota araması (SerpApi kotası)
# Ayrı gezilemeyen yerler: parça -> içinden girildiği yer. Wikidata bunu her zaman söylemiyor
# (Sistina Şapeli orada Apostolik Saray'ın parçası, oysa yalnızca Vatikan Müzeleri turuyla giriliyor).
SAME_VISIT = {"Q2943": "Q182955", "Q145093": "Q182955"}     # Sistina ve Apostolik Saray
SAME_DAY = [("Q182955", "Q12512")]       # yan yana büyük duraklar: Vatikan Müzeleri + San Pietro
NEXT_DOOR_KM = 0.6                       # bundan yakın iki durağın arasına yemek konmaz
# Restoran seçimi: zincir tarzı hızlı yemek önerilmez, şehrin mutfağı öne alınır (puan verisi yok).
FAST_FOOD = {"burger", "hot_dog", "sandwich", "chicken", "fast_food"}
LOCAL_FOOD = {"Roma": {"italian", "roman"}, "Barselona": {"spanish", "catalan", "tapas", "mediterranean"},
              "Belgrad": {"serbian", "balkan"}, "Saraybosna": {"bosnian", "balkan"},
              "Budapeşte": {"hungarian"}, "Tiflis": {"georgian"}}
NOT_LOCAL_KM = 0.7          # şehir mutfağı olmayan restoran bu kadar uzaktaymış gibi sayılır
CLOSED = Path(__file__).resolve().parents[2] / "data" / "closed_places.json"  # haritada görünmeyen kapalılar
FAMOUS = 10            # bu kadar dilde Wikipedia sayfası olan çarşı (Kapalıçarşı) herkese önerilebilir
MUST_SEE = 3           # şehrin en ünlü bu kadar yeri (Kolezyum, San Pietro) planda olur; üç mekana biri
# Kaba ziyaret süreleri (dakika): günleri dengelemek için; LLM değil kural belirler.
VISIT_MINUTES = {"museum": 120, "art": 60, "history": 60, "sight": 30, "nature": 60, "shopping": 60}
BIG_MUSEUM = 100       # bu kadar dilde sayfası olan müze (Louvre, Vatikan) yarım gün sürer
DAY_MINUTES = {"relaxed": 300, "normal": 420, "busy": 540}   # gezilecek yerlere ayrılan süre
SWAP_KM = 1.5          # süre için takas, günleri bundan fazla dağıtıyorsa yapılmaz
LLM_CACHE_DIR = osm.CACHE_DIR / "llm"                   # aynı soru Gemini'ye ikinci kez gitmez

# Tercih Analisti ilgi alanını Türkçe ya da İngilizce yazabilir: kelime kökü -> kategori.
# Kök kelime başında aranır ("din" -> "dinlenme" olmasın diye) ve osm.slug ile karşılaştırılır.
INTEREST_WORDS = {
    "museum": ["muze", "museum", "sergi", "exhibit"],
    "art": ["sanat", "art", "galeri", "galler"],
    "history": ["tarih", "histor", "mimar", "architect", "kultur", "cultur", "antik", "ancient",
                "dini", "relig", "cami", "mosque", "kilise", "church", "saray", "palace"],
    "food": ["yemek", "food", "gastro", "mutfak", "cuisine", "restoran", "restaurant",
             "lezzet", "yeme"],
    "nature": ["doga", "nature", "park", "plaj", "beach", "bahce", "garden", "yuruyus", "hiking"],
    "shopping": ["alisveris", "shopping", "carsi", "bazaar", "market", "pazar", "avm"],
    "nightlife": ["gece", "nightlife", "bar", "kulup", "club", "eglence"],
    "sight": ["manzara", "view", "simge", "landmark", "gezi", "sightseeing", "foto", "photo"],
}
CATEGORY_TR = {"museum": "museum", "art": "art gallery", "history": "historic site", "sight": "landmark",
               "nature": "nature", "food": "food", "shopping": "shopping", "nightlife": "nightlife"}

SELECT_PROMPT = """You are an experienced travel planner. You will be given a city's place list
(popularity: in how many languages the place has a Wikipedia page), a city summary, the user's interests,
their pace and exactly how many places are needed (count). When choosing:
- The most important criterion is the user's interests: if there are enough places, at least half of your choices should match the interests.
- Take the rest from the city's most famous must-see places.
- Keep variety: unless the user asks for it, do not choose too many of the same type (e.g. churches).
- Do not choose two records where one is part of the other (e.g. a palace and the museum inside it).
Use ONLY ids from the list, do not suggest places that are not in the list. Do not write numbers, times or prices.
Your answer must be this JSON: {"place_ids": ["..."], "reason": "short English reason"}"""

NOTES_PROMPT = """You are a travel planner. For each day write a short (at most two sentences),
friendly English note: describe the theme of the day and the places.
The places are given in visiting order; keep this order and write the names exactly.
Use only the given place names. Do not write any number, time, price or date.
If a short description of the place is given, use one fact from it to liven up the note;
do not write historical facts or superlative claims ("oldest", "biggest", "most famous") that are not in the description.
Do not carry years or numbers from the description into the note (the no-numbers rule applies).
If rain is expected, say so; if the places are far apart (long_distances_use_transit), suggest public transport.
For an empty day suggest rest or free time. If travel_day is "arrival" it is the arrival day (settling in,
a short tour), if "departure" it is the departure day (remind them to get to the airport on time).
Your answer must be this JSON: {"notes": {"1": "...", "2": "..."}}"""


FAR_HOTEL_KM = 3.0   # otel gezi merkezine bundan uzaksa ulaşım ajanına itiraz edilir


def review_hotel(places: list[Place], lat: float, lon: float) -> tuple[float, route.Point] | None:
    """Ulaşım ajanının seçtiği otel gezilecek yerlere uzaksa (km, merkez) döner."""
    sights = [p for p in places if p.category != "food"] or places
    if not sights:
        return None
    center = (sum(p.lat for p in sights) / len(sights), sum(p.lon for p in sights) / len(sights))
    km = route.distance_km(*center, lat, lon)
    return (km, center) if km > FAR_HOTEL_KM else None


def run(request: TripRequest, feedback: Feedback | None,
        hotel: route.Point | None = None, arrive: str | datetime | None = None,
        depart: str | datetime | None = None) -> tuple[list[Place], list[DayPlan]]:
    """arrive: gidiş uçuşunun inişi, depart: dönüş uçuşunun kalkışı (yerel saat; uçuş teklifinin
    details["arrive"] ve details["return_depart"] alanları, "2027-01-11 12:10"). Verilirse
    varış ve dönüş günü hafifler; verilmezse her gün tam gün sayılır."""
    mode = os.environ.get("MODE", "live")
    use_llm = mode == "live" and bool(os.environ.get("LLM_MODEL"))
    catalog = load_catalog(request.destination, mode)

    pace = request.pace
    if feedback and feedback.target == "activity":
        pace = SLOWER[pace]          # itiraz geldiyse programı hafiflet
    day_count = request.nights + 1
    categories = wanted_categories(request.interests)
    closed = json.loads(CLOSED.read_text(encoding="utf-8"))
    catalog = {**catalog, "places": [p for p in catalog["places"]          # kapalı olduğu bilinenler
                                     if len(hours.closed_weekdays(p.get("opening_hours"))) < 7
                                     and p.get("wikidata") not in closed]}
    present = {p.get("wikidata") for p in catalog["places"]}
    catalog["places"] = [p for p in catalog["places"]                      # ayrı gezilemeyen parça
                         if SAME_VISIT.get(p.get("wikidata")) not in present - {None}]

    sights = [p for p in catalog["places"] if p["category"] not in ("food", "nightlife")
              and (p["category"] != "shopping" or "shopping" in categories
                   or p.get("popularity", 0) >= FAMOUS)]
    foods = [p for p in catalog["places"] if p["category"] == "food"
             and not cuisines(p) & FAST_FOOD] if "food" in categories else []
    nights = [p for p in catalog["places"] if p["category"] == "nightlife"] if "nightlife" in categories else []
    if mode == "live" and catalog.get("center"):
        foods = _upscale("food", request, catalog, foods)
        nights = _upscale("nightlife", request, catalog, nights)
        catalog["places"] += [p for p in foods + nights if p["id"].startswith("gm-")]
    per_day = max(1, PER_DAY[pace] - bool(foods) - bool(nights))   # yemek ve gece için yer ayrılır
    factors = day_factors(day_count, request.start_date, arrive, depart)
    count = min(round(per_day * sum(factors)), len(sights))

    chosen_ids = None
    if use_llm:
        chosen_ids = llm_select(request, catalog, sights, count, feedback)
    if not chosen_ids:
        chosen_ids = rule_select(sights, categories, count)
    by_id = {p["id"]: p for p in catalog["places"]}
    chosen_ids = keep_famous(chosen_ids, sights, categories)
    if request.interests:
        chosen_ids = favour_interests(chosen_ids, sights, categories)
        chosen_ids = cover_each_interest(chosen_ids, sights, request.interests)
    chosen_ids = drop_parts(chosen_ids, sights, categories)

    groups = split_days([by_id[i] for i in chosen_ids], day_count, factors)
    groups = balance_durations(groups, DAY_MINUTES[pace])
    groups = keep_together(groups, SAME_DAY)
    rainy = set()
    if mode == "live" and catalog.get("center"):
        rainy = weather.rainy_days(catalog["center"]["lat"], catalog["center"]["lon"],
                                   request.start_date, day_count) or set()
    groups = assign_days(groups, rainy, request.start_date)
    groups = replace_closed(groups, sights, request.start_date)
    groups = [_order(group) for group in groups]
    if hotel:                        # her güne otele yakın uçtan başla
        groups = [_start_near(group, hotel) for group in groups]
    local = LOCAL_FOOD.get(request.destination, set()) | {"regional", "local"}
    groups = insert_meals(groups, foods, request.start_date, local)    # yemek rotanın ortasına, az sapmayla
    groups = add_meals(groups, nights, request.start_date)                        # gece mekanı günün sonuna

    table = route.foot_table([pt for g in groups for pt in _points(g)]) if mode == "live" else None
    days = [DayPlan(day=i + 1, place_ids=[p["id"] for p in group],
                    walking_minutes=route.walking_minutes(_points(group), table) if group else None)
            for i, group in enumerate(groups)]
    long_days = {d.day for d in days if (d.walking_minutes or 0) > LONG_WALK_MINUTES}
    travel_days = {i + 1: ("arrival" if i == 0 else "departure")
                   for i, f in enumerate(factors) if f < 1 and i in (0, day_count - 1)}
    notes = llm_notes(catalog, groups, rainy, long_days, travel_days) if use_llm else None
    for day, group in zip(days, groups):
        day.note = ((notes or {}).get(str(day.day))
                    or rule_note(group, day.day in rainy, day.walking_minutes,
                                 travel_days.get(day.day)))

    used = [p for group in groups for p in group]
    return [Place(**p) for p in used], days


def _upscale(category: str, request: TripRequest, catalog: dict, known: list[dict]) -> list[dict]:
    """Gece hayatı istendiyse ya da bütçe çok büyükse (restoran) haritadan puanı yüksek mekanlar;
    bulunamazsa ya da arama olmazsa rehberdekiler kalır."""
    rich = cities.lavish(request)
    wanted = category in wanted_categories(request.interests) if category == "nightlife" else rich
    if not wanted:
        return known
    query = "fine dining restaurant" if category == "food" else "night club"
    try:
        return serpapi.venues(category, query, catalog["center"]["lat"], catalog["center"]["lon"]) or known
    except Exception:
        return known


def venue_report(places: list[Place]) -> str:
    """Haritadan eklenen mekanları akışta söyler (yoksa boş)."""
    names = [p.name for p in places if p.id.startswith("gm-")]
    return f"I used top rated places from Google Maps: {', '.join(names)}." if names else ""


# ---------- Veri ----------

def plan_routes(days: list[DayPlan], places: list[Place], hotel: route.Point | None,
                hotel_name: str | None = None) -> tuple[list[DayPlan], str]:
    """Her gün için otel -> ilk mekan ve mekanlar arası yolları çıkarır, yürümek mi toplu taşıma mı
    karar verir. (günler, ajan akışına yazılacak cümle) döner. Toplu taşıma yalnızca uzun
    yürüyüşlerde aranır; arama yapılamazsa yürüme önerilir ve link verilir."""
    live = os.environ.get("MODE", "live") == "live"
    by_id = {p.id: p for p in places}
    stops = []                                    # gün başına [(ad, nokta), ...]
    for day in days:
        chain = [(by_id[i].name, (by_id[i].lat, by_id[i].lon)) for i in day.place_ids if i in by_id]
        if chain and hotel:
            chain.insert(0, (hotel_name or "Hotel", hotel))
        stops.append(chain)
    points = [point for chain in stops for _, point in chain]
    table = route.foot_table(points) if live else None
    pairs = [(a, b) for chain in stops for a, b in zip(chain, chain[1:])]
    minutes = {(a[1], b[1]): route.walking_minutes([a[1], b[1]], table) for a, b in pairs}

    long = sorted((k for k, m in minutes.items() if m > LONG_LEG_MINUTES), key=lambda k: -minutes[k])
    found, failed = {}, 0
    for key in long[:MAX_ROUTE_SEARCHES] if live else []:
        try:
            found[key] = directions.transit(*key)
        except Exception:
            failed += 1

    result, rides = [], []
    for day, chain in zip(days, stops):
        legs, walked = [], 0
        for (from_name, start), (to_name, end) in zip(chain, chain[1:]):
            walk = minutes[(start, end)]
            info = found.get((start, end), {})
            transit = info.get("transit_minutes")
            ride = bool(transit) and walk > LONG_LEG_MINUTES and transit <= walk - TRANSIT_GAIN_MINUTES
            legs.append(Leg(from_name=from_name, to_name=to_name, mode="transit" if ride else "walk",
                            walk_minutes=walk, transit_minutes=transit,
                            drive_minutes=info.get("drive_minutes"),
                            lines=info.get("lines", []) if ride else [],
                            maps_url=directions.maps_url(start, end, "transit" if ride else "walking")))
            walked += (info.get("transit_walk_minutes") or 0) if ride else walk
            if ride:
                rides.append(f"Day {day.day} {from_name} → {to_name}: {', '.join(legs[-1].lines)}")
        result.append(day.model_copy(update={"legs": legs,
                                             "walking_minutes": walked if chain else None}))

    if rides:
        text = f"I worked out the routes; I suggest public transport instead of walking in {len(rides)} place(s). " + " | ".join(rides)
    else:
        text = "I worked out the routes; no single leg needs public transport."
    if failed or len(long) > MAX_ROUTE_SEARCHES:
        text += " Line information could not be fetched for some long routes; check the map link."
    return result, text


def weather_report(request: TripRequest, lat: float, lon: float) -> tuple[str, bool]:
    """(ajanın söylediği cümle, hava hesaba katılamadı mı) döner."""
    if not weather.in_forecast_range(request.start_date):
        return ("The weather was not taken into account: the forecast is only available less than 16 days before departure. "
                "Ask for the plan again when the date gets closer."), True
    rainy = weather.rainy_days(lat, lon, request.start_date, request.nights + 1)
    if rainy is None:
        return "The weather was not taken into account: the forecast service could not be reached.", True
    if not rainy:
        return "I checked the weather forecast: no rainy days expected.", False
    listed = ", ".join(str(d) for d in sorted(rainy))
    return f"I checked the weather forecast: rain is expected on day {listed}; I put indoor places on those days first.", False


def load_catalog(city: str | None, mode: str) -> dict:
    """mock: example.json; live: osm.load_catalog (önbellek -> canlı -> snapshot)."""
    if mode != "live":
        raw = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        return {"city": city, "summary": None, "places": raw["places"]}
    if not city:
        raise ValueError("The activity agent needs a city (destination)")
    catalog = osm.load_catalog(city)
    if not catalog.get("summary"):
        catalog["summary"] = wikivoyage.city_summary(catalog.get("city_wikidata"), city)
    return catalog


def interest_categories(interest: str) -> set[str]:
    """Tek bir ilgi alanının kategorileri; tanınmazsa boş küme."""
    words = osm.slug(interest).split("-")
    return {category for category, stems in INTEREST_WORDS.items()
            if any(w.startswith(stem) for w in words for stem in stems)}


def wanted_categories(interests: list[str]) -> set[str]:
    """İlgi alanı kelimelerini kategorilere çevirir; hiçbiri tanınmazsa yemek dışı hepsi."""
    found = set().union(*(interest_categories(i) for i in interests)) if interests else set()
    return found or {"museum", "history", "sight", "nature"}


# ---------- LLM (önbellekli) ----------

def ask_llm(system: str, user: dict) -> dict:
    """Gemini'ye sorar. Model, talimat ve girdi birebir aynıysa önceki cevap önbellekten gelir:
    ücretsiz kota korunur, demo ve ölçüm tekrarlanabilir olur. Yalnızca başarılı cevap saklanır.
    Önbelleği sıfırlamak için data/cache/llm/ klasörünü silmek yeter."""
    from backend.llm import ask_json
    text = json.dumps(user, ensure_ascii=False, sort_keys=True)
    key = hashlib.sha256(f"{os.environ.get('LLM_MODEL')}\n{system}\n{text}".encode()).hexdigest()
    path = LLM_CACHE_DIR / f"{key[:24]}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    answer = ask_json(system, text)
    if isinstance(answer, dict):
        LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    return answer


# ---------- Seçim ----------

def rule_select(pool: list[dict], categories: set[str], count: int) -> list[str]:
    """LLM yokken: ilgi alanına uyan mekanın popülerliği üç kat sayılır."""
    def score(place: dict) -> float:
        weight = 3 if place["category"] in categories else 1
        return weight * place.get("popularity", 0)
    ranked = sorted(pool, key=score, reverse=True)      # sıralama kararlı: eşitlikte sıra korunur
    return [p["id"] for p in ranked[:count]]


def llm_select(request: TripRequest, catalog: dict, pool: list[dict], count: int,
               feedback: Feedback | None) -> list[str] | None:
    """LLM `count` id seçer. Listede olmayan id atılır; eksik kalırsa kural tamamlar."""
    categories = wanted_categories(request.interests)
    ranked = sorted(pool, key=lambda p: -p.get("popularity", 0))
    focus = [p for p in ranked if p["category"] in categories][:MAX_LLM_PLACES // 2] if request.interests else []
    shown = (focus + [p for p in ranked if p not in focus])[:MAX_LLM_PLACES]
    user = {
        "city": cities.label(catalog.get("city")),
        "city_summary": (catalog.get("summary") or {}).get("text"),
        "interests": request.interests,
        "pace": request.pace,
        "count": count,
        "places": [{"id": p["id"], "name": p["name"], "category": p["category"],
                    "description": p.get("description"), "popularity": p.get("popularity", 0)}
                   for p in shown],
    }
    if feedback and feedback.target == "activity":
        user["auditor_instruction"] = feedback.instruction
    try:
        answer = ask_llm(SELECT_PROMPT, user)
        ids = answer.get("place_ids", [])
    except Exception:
        return None
    valid = {p["id"] for p in pool}
    chosen = []
    for place_id in ids if isinstance(ids, list) else []:
        if isinstance(place_id, str) and place_id in valid and place_id not in chosen:
            chosen.append(place_id)                     # uydurma ve tekrar eden id atılır
    if not chosen:
        return None
    if len(chosen) < count:
        rest = [p for p in pool if p["id"] not in chosen]
        chosen += rule_select(rest, wanted_categories(request.interests), count - len(chosen))
    return chosen[:count]


def favour_interests(chosen_ids: list[str], pool: list[dict], categories: set[str]) -> list[str]:
    """Seçimin en az yarısı ilgi alanından olsun; eksikse en az popüler ilgisiz yerlerle değiştirir."""
    by_id = {p["id"]: p for p in pool}
    fits = [i for i in chosen_ids if by_id[i]["category"] in categories]
    spare = sorted((p for p in pool if p["category"] in categories and p["id"] not in chosen_ids),
                   key=lambda p: -p.get("popularity", 0))
    missing = min((len(chosen_ids) + 1) // 2 - len(fits), len(spare))
    if missing <= 0:
        return chosen_ids
    others = sorted((i for i in chosen_ids if i not in fits), key=lambda i: by_id[i].get("popularity", 0))
    dropped = set(others[:missing])
    return [i for i in chosen_ids if i not in dropped] + [p["id"] for p in spare[:missing]]


def keep_famous(chosen_ids: list[str], pool: list[dict], categories: set[str]) -> list[str]:
    """Şehrin en ünlü birkaç yeri (Wikipedia dil sayısı) seçimde yoksa ekler: Roma'ya giden müze
    meraklısı da San Pietro'yu görmek ister. Yerine ilgi alanı dışındaki, yoksa en az popüler
    mekan çıkar. Üç mekana bir ünlü yer düşer (MUST_SEE'ye kadar)."""
    by_id = {p["id"]: p for p in pool}
    famous = sorted(pool, key=lambda p: -p.get("popularity", 0))[:min(MUST_SEE, len(chosen_ids) // 3)]
    famous_ids = {p["id"] for p in famous}
    chosen = list(chosen_ids)
    for place in famous:
        if place["id"] in chosen:
            continue
        others = [i for i in chosen if i not in famous_ids]
        if not others:
            break
        victim = min(others, key=lambda i: (by_id[i]["category"] in categories,
                                            by_id[i].get("popularity", 0)))
        chosen[chosen.index(victim)] = place["id"]
    return chosen


def cover_each_interest(chosen_ids: list[str], pool: list[dict], interests: list[str]) -> list[str]:
    """"tarih, sanat" isteyene en az bir sanat mekanı: karşılanmayan her ilgi alanı için en ünlü
    uygun mekanı, başka bir ilgiyi açıkta bırakmayan en az popüler mekanın yerine koyar.
    Yemek ve gece hayatı ayrıca eklendiği için burada sayılmaz."""
    by_id = {p["id"]: p for p in pool}
    wanted = [interest_categories(i) - {"food", "nightlife"} for i in interests]
    wanted = [w for w in wanted if w]
    chosen = list(chosen_ids)
    for cats in wanted:
        if any(by_id[i]["category"] in cats for i in chosen):
            continue
        spare = sorted((p for p in pool if p["category"] in cats and p["id"] not in chosen),
                       key=lambda p: -p.get("popularity", 0))
        if not spare:
            continue

        def needed(place_id: str) -> bool:      # çıkarılırsa başka bir ilgi açıkta kalır mı
            rest = [by_id[i]["category"] for i in chosen if i != place_id]
            return any(by_id[place_id]["category"] in w and not any(c in w for c in rest)
                       for w in wanted)
        removable = [i for i in chosen if not needed(i)]
        if not removable:
            continue
        victim = min(removable, key=lambda i: by_id[i].get("popularity", 0))
        chosen[chosen.index(victim)] = spare[0]["id"]
    return chosen


def drop_parts(chosen_ids: list[str], pool: list[dict], categories: set[str]) -> list[str]:
    """Bütünü de seçilmiş bir parçayı çıkarır (Raffaello Odaları, Vatikan Müzeleri'nin içinde),
    yerine kuralla sıradaki mekanı koyar. Bilgi Wikidata'dan gelir (part_of)."""
    by_id = {p["id"]: p for p in pool}
    chosen = list(chosen_ids)
    banned: set[str] = set()
    for _ in range(5):                                   # yeni gelen de bir parça olabilir
        qids = {by_id[i].get("wikidata") for i in chosen if by_id[i].get("wikidata")}
        parts = [i for i in chosen if set(by_id[i].get("part_of") or []) & (qids - {by_id[i].get("wikidata")})]
        if not parts:
            break
        banned |= set(parts)
        chosen = [i for i in chosen if i not in banned]
        rest = [p for p in pool if p["id"] not in chosen and p["id"] not in banned]
        chosen += rule_select(rest, categories, len(chosen_ids) - len(chosen))
    return chosen


def interest_report(places: list[Place], interests: list[str]) -> str:
    """Ajanın akışta söylediği cümle: hangi ilgi için kaç mekan koyduğu, neyi bulamadığı."""
    found, missing = [], []
    for interest in interests:
        wanted = wanted_categories([interest])
        count = sum(p.category in wanted for p in places)
        name = CATEGORY_TR.get(interest, interest)
        (found if count else missing).append(f"{name} ({count})" if count else name)
    text = "I placed places for " + ", ".join(found) + "." if found else ""
    if missing:
        text += f" There is no data for {', '.join(missing)} in this city."
    text = text.strip()
    return text[:1].upper() + text[1:]


# ---------- Günlere bölme ve sıralama ----------

def _points(places: list[dict]) -> list[route.Point]:
    return [(p["lat"], p["lon"]) for p in places]


def _centroid(places: list[dict]) -> route.Point:
    return (sum(p["lat"] for p in places) / len(places),
            sum(p["lon"] for p in places) / len(places))


def _parse_time(value: str | datetime | None) -> datetime | None:
    if isinstance(value, datetime) or value is None:
        return value
    try:
        return datetime.strptime(value.strip()[:16], "%Y-%m-%d %H:%M")
    except (ValueError, AttributeError):
        return None


def day_factors(day_count: int, start: date, arrive=None, depart=None) -> list[float]:
    """Her günün ne kadarı gezilebilir: 1 tam gün, 0.5 yarım, 0 boş.
    Akşam (17:00 sonrası) inilen ilk gün boş, öğleden sonra inilen yarım; 14:00'e kadar
    kalkan dönüş uçuşunun günü boş, 18:00'e kadar kalkanınki yarım (havalimanında iki saat önce olunur)."""
    factors = [1.0] * day_count
    landing, leaving = _parse_time(arrive), _parse_time(depart)
    late = (landing.date() - start).days if landing else -1     # uzun uçuş ertesi gün iner
    if 0 <= late < day_count:
        factors[:late] = [0.0] * late
        hour = landing.hour + landing.minute / 60
        factors[late] = 0.0 if hour >= 17 else 0.5 if hour >= 12 else 1.0
    if leaving and leaving.date() == start + timedelta(days=day_count - 1):
        hour = leaving.hour + leaving.minute / 60
        factors[-1] = min(factors[-1], 0.0 if hour <= 14 else 0.5 if hour <= 18 else 1.0)
    return factors if sum(factors) > 0 else [1.0] * day_count


def _sizes(count: int, factors: list[float]) -> list[int]:
    """`count` mekanı günlere ağırlıkla dağıtır (en büyük kalan yöntemi); boş gün boş kalır."""
    total = sum(factors)
    ideal = [count * f / total for f in factors]
    sizes = [int(x) for x in ideal]
    order = sorted(range(len(factors)), key=lambda i: (-(ideal[i] - sizes[i]), -factors[i], i))
    for i in order[:count - sum(sizes)]:
        sizes[i] += 1
    return sizes


def split_days(places: list[dict], day_count: int,
               factors: list[float] | None = None) -> list[list[dict]]:
    """Mekanları birbirine yakın gruplara böler. Önce en kenardaki mekan bir gün açar,
    ona en yakın olanlar o güne eklenir. Mekan azsa son günler boş kalır (dönüş günü).
    `factors` (day_factors) varsa yarım ve boş günlere ona göre daha az mekan düşer."""
    if factors:
        sizes = _sizes(len(places), factors)
    else:
        base, extra = divmod(len(places), day_count)
        sizes = [base + (1 if i < extra else 0) for i in range(day_count)]
    left = list(places)
    groups = []
    for size in sizes:
        if size == 0:
            groups.append([])
            continue
        center = _centroid(left)
        seed = max(left, key=lambda p: route.distance_km(*center, p["lat"], p["lon"]))
        group = [seed]
        left.remove(seed)
        while len(group) < size:
            g_center = _centroid(group)
            nearest = min(left, key=lambda p: route.distance_km(*g_center, p["lat"], p["lon"]))
            group.append(nearest)
            left.remove(nearest)
        groups.append(group)
    return _improve_by_swaps(groups)


def _spread(group: list[dict]) -> float:
    """Grubun mekanlarının merkezlerine uzaklıkları toplamı (küçükse grup toplu)."""
    if not group:
        return 0.0
    center = _centroid(group)
    return sum(route.distance_km(*center, p["lat"], p["lon"]) for p in group)


def _improve_by_swaps(groups: list[list[dict]], rounds: int = 20) -> list[list[dict]]:
    """İki farklı günün birer mekanını takas etmek iki günü de toplu yapıyorsa takas et.
    Gün başına mekan sayısı değişmez; iyileşme kalmayınca durur."""
    groups = [list(g) for g in groups]
    for _ in range(rounds):
        improved = False
        for gi, gj in ((i, j) for i in range(len(groups)) for j in range(i + 1, len(groups))):
            for a in range(len(groups[gi])):
                for b in range(len(groups[gj])):
                    before = _spread(groups[gi]) + _spread(groups[gj])
                    groups[gi][a], groups[gj][b] = groups[gj][b], groups[gi][a]
                    if _spread(groups[gi]) + _spread(groups[gj]) < before - 1e-9:
                        improved = True
                    else:
                        groups[gi][a], groups[gj][b] = groups[gj][b], groups[gi][a]
        if not improved:
            break
    return groups


def visit_minutes(place: dict) -> int:
    if place["category"] == "museum" and place.get("popularity", 0) >= BIG_MUSEUM:
        return 180
    return VISIT_MINUTES.get(place["category"], 60)


def balance_durations(groups: list[list[dict]], budget: int, rounds: int = 10) -> list[list[dict]]:
    """Süresi tempoya göre fazla olan günden bir mekanı başka günün mekanıyla takas eder
    (Vatikan Müzeleri ile Louvre aynı güne yığılmasın). Gün başına mekan sayısı değişmez;
    takas mekanları toplamda SWAP_KM'den fazla dağıtıyorsa yapılmaz."""
    groups = [list(g) for g in groups]

    def load(group: list[dict]) -> int:
        return sum(visit_minutes(p) for p in group)

    for _ in range(rounds):
        heavy = max(range(len(groups)), key=lambda i: load(groups[i]))
        if load(groups[heavy]) <= budget:
            break
        best = None
        for other in range(len(groups)):
            if other == heavy:
                continue
            for a in range(len(groups[heavy])):
                for b in range(len(groups[other])):
                    x, y = groups[heavy][a], groups[other][b]
                    if visit_minutes(x) <= visit_minutes(y):
                        continue
                    new_heavy = groups[heavy][:a] + [y] + groups[heavy][a + 1:]
                    new_other = groups[other][:b] + [x] + groups[other][b + 1:]
                    peak = max(load(new_heavy), load(new_other))
                    spread = (_spread(new_heavy) + _spread(new_other)
                              - _spread(groups[heavy]) - _spread(groups[other]))
                    if peak < load(groups[heavy]) and spread <= SWAP_KM and \
                            (best is None or (peak, spread) < best[0]):
                        best = ((peak, spread), other, new_heavy, new_other)
        if best is None:
            break
        _, other, groups[heavy], groups[other] = best
    return groups


def keep_together(groups: list[list[dict]], pairs: list[tuple[str, str]]) -> list[list[dict]]:
    """Çiftin iki mekanı ayrı günlere düştüyse birini diğerinin gününe alır; karşılığında o günün
    en uzak mekanı öbür güne geçer (gün başına mekan sayısı değişmez). Günde tek mekan varsa olmaz."""
    groups = [list(g) for g in groups]
    where = {p.get("wikidata"): i for i, group in enumerate(groups) for p in group}
    for first, second in pairs:
        i, j = where.get(first), where.get(second)
        if i is None or j is None or i == j:
            continue
        if len(groups[i]) < 2:                       # dolu olan güne taşı
            i, j, first, second = j, i, second, first
        if len(groups[i]) < 2:
            continue
        anchor = next(p for p in groups[i] if p.get("wikidata") == first)
        mate = next(p for p in groups[j] if p.get("wikidata") == second)
        out = max((p for p in groups[i] if p is not anchor),
                  key=lambda p: route.distance_km(anchor["lat"], anchor["lon"], p["lat"], p["lon"]))
        groups[i][groups[i].index(out)] = mate
        groups[j][groups[j].index(mate)] = out
    return groups


def arrange_for_rain(groups: list[list[dict]], rainy: set[int]) -> list[list[dict]]:
    """Yağmurlu günlere kapalı mekan oranı en yüksek grupları verir. Gruplar bölünmez,
    yalnızca günleri değişir; böylece aynı günün mekanları yine birbirine yakın kalır."""
    filled = [i for i, group in enumerate(groups) if group]
    wet = [i for i in filled if i + 1 in rainy]
    if not wet or len(wet) == len(filled):
        return groups

    def indoor_share(i: int) -> float:
        return sum(1 for p in groups[i] if p.get("indoor")) / len(groups[i])

    by_indoor = sorted(filled, key=indoor_share, reverse=True)
    to_wet = by_indoor[:len(wet)]
    to_dry = [i for i in filled if i not in to_wet]          # eski sırasıyla
    result = list(groups)
    for day, source in zip(wet, to_wet):
        result[day] = groups[source]
    for day, source in zip([i for i in filled if i not in wet], to_dry):
        result[day] = groups[source]
    return result


def _closed_on(place: dict, day: date) -> bool:
    return day.weekday() in hours.closed_weekdays(place.get("opening_hours"))


def assign_days(groups: list[list[dict]], rainy: set[int], start: date) -> list[list[dict]]:
    """Gün gruplarını tarihlere dağıtır: kapalı olduğu güne düşen mekan ve yağmurlu güne düşen
    açık hava mekanı en az olsun. Gruplar bölünmez; eşitlikte eski sıra korunur."""
    filled = [i for i, group in enumerate(groups) if group]
    if len(filled) < 2 or len(filled) > 7:              # 7'den fazlası için arama pahalı
        return arrange_for_rain(groups, rainy)

    def cost(group: list[dict], day_index: int) -> float:
        when = start + timedelta(days=day_index)
        closed = sum(_closed_on(p, when) for p in group)
        wet = (day_index + 1 in rainy) * sum(not p.get("indoor") for p in group) / len(group)
        return 10 * closed + wet

    # Yalnızca aynı büyüklükteki gruplar yer değiştirir: yarım varış/dönüş günü yarım kalır.
    orders = [o for o in permutations(filled)
              if all(len(groups[g]) == len(groups[d]) for g, d in zip(o, filled))]
    best = min(orders,
               key=lambda order: (sum(cost(groups[g], d) for g, d in zip(order, filled)),
                                  [abs(g - d) for g, d in zip(order, filled)]))
    result = list(groups)
    for group_index, day_index in zip(best, filled):
        result[day_index] = groups[group_index]
    return result


def replace_closed(groups: list[list[dict]], pool: list[dict], start: date) -> list[list[dict]]:
    """Kapalı olduğu güne düşen mekanı, o gün açık, kullanılmamış ve gruba en yakın mekanla
    değiştirir (aynı türden olan önce). Uygun yer yoksa mekan kalır."""
    used = {p["id"] for group in groups for p in group}
    result = []
    for day_index, group in enumerate(groups):
        when = start + timedelta(days=day_index)
        group = list(group)
        for i, place in enumerate(group):
            if not _closed_on(place, when):
                continue
            others = [p for p in group if p is not place] or group
            center = _centroid(others)
            spare = [p for p in pool if p["id"] not in used and not _closed_on(p, when)]
            if not spare:
                continue
            new = min(spare, key=lambda p: (p["category"] != place["category"],
                                             route.distance_km(*center, p["lat"], p["lon"])))
            used.add(new["id"])
            group[i] = new
        result.append(group)
    return result


def _open_on(places: list[dict], start: date | None, index: int) -> list[dict]:
    """O gün kapalı olmayanlar (start yoksa hepsi)."""
    if start is None:
        return places
    return [p for p in places if not _closed_on(p, start + timedelta(days=index))]


def add_meals(groups: list[list[dict]], foods: list[dict],
              start: date | None = None) -> list[list[dict]]:
    """Her dolu güne, o günün mekanlarına en yakın, o gün açık (henüz kullanılmamış) mekanı ekler."""
    left = list(foods)
    result = []
    for index, group in enumerate(groups):
        open_ = _open_on(left, start, index)
        if group and open_:
            center = _centroid(group)
            meal = min(open_, key=lambda p: route.distance_km(*center, p["lat"], p["lon"]))
            left.remove(meal)
            group = group + [meal]
        result.append(group)
    return result


def cuisines(place: dict) -> set[str]:
    """OSM `cuisine` etiketi: "italian;pizza" -> {"italian", "pizza"}."""
    return {c.strip() for c in (place.get("cuisine") or "").split(";") if c.strip()}


def insert_meals(groups: list[list[dict]], foods: list[dict], start: date | None = None,
                 local: set[str] | None = None) -> list[list[dict]]:
    """Sıralanmış her güne, rotanın ortasına konduğunda en az yol uzatan (henüz kullanılmamış)
    restoranı koyar: gün restoranla başlamaz, öğle yemeği için rotadan sapılmaz."""
    left = list(foods)
    result = []
    for index, group in enumerate(groups):
        open_ = _open_on(left, start, index)          # o gün kapalı restoran konmaz
        if not group or not open_:
            result.append(group)
            continue
        middle = (len(group) + 1) // 2
        while middle < len(group) and route.distance_km(   # yan yana iki durak bölünmez, yemek sonraya
                group[middle - 1]["lat"], group[middle - 1]["lon"],
                group[middle]["lat"], group[middle]["lon"]) < NEXT_DOOR_KM:
            middle += 1
        before, after = group[middle - 1], (group[middle] if middle < len(group) else None)

        def detour(meal: dict) -> float:
            extra = route.distance_km(before["lat"], before["lon"], meal["lat"], meal["lon"])
            if after:
                extra += (route.distance_km(meal["lat"], meal["lon"], after["lat"], after["lon"])
                          - route.distance_km(before["lat"], before["lon"], after["lat"], after["lon"]))
            return extra + (NOT_LOCAL_KM if local and not cuisines(meal) & local else 0)
        meal = min(open_, key=detour)
        left.remove(meal)
        result.append(group[:middle] + [meal] + group[middle:])
    return result


def _start_near(group: list[dict], hotel: route.Point) -> list[dict]:
    if len(group) < 2:
        return group
    first, last = (route.distance_km(*hotel, p["lat"], p["lon"]) for p in (group[0], group[-1]))
    return group[::-1] if last < first else group


def _meal_in_middle(group: list[dict]) -> list[dict]:
    meals = [p for p in group if p["category"] == "food"]
    others = [p for p in group if p["category"] != "food"]
    middle = (len(others) + 1) // 2
    return others[:middle] + meals + others[middle:]


def _order(group: list[dict]) -> list[dict]:
    return [group[i] for i in route.best_order(_points(group))]


# ---------- Notlar ----------

def has_digit(text: str) -> bool:
    return bool(re.search(r"\d", text))


def rule_note(group: list[dict], rainy: bool = False, minutes: int | None = None,
              travel: str | None = None) -> str:
    """LLM yokken kalıp not. Rakam içermez (rakamlı mekan adı nota yazılmaz).
    travel: "arrival" (varış günü) ya da "departure" (dönüş günü) ise program kısadır."""
    rain = " Rain is expected; indoor places were moved to this day." if rainy else ""
    if not group:
        if travel == "arrival":
            return "Arrival day: the schedule is left empty so you can settle in and rest." + rain
        if travel == "departure":
            return "Departure day: the schedule is left empty so you can get to the airport on time." + rain
        return "Free day: left empty for resting or your own exploring." + rain
    kinds = []
    for place in group:
        word = CATEGORY_TR.get(place["category"], place["category"])
        if word not in kinds:
            kinds.append(word)
    named = next((p["name"] for p in group if p["category"] != "food" and not has_digit(p["name"])),
                 None)
    start = f"Around {named}" if named else "Route of the day"
    near = ""
    if len(group) > 1:
        near = (" There is a lot of walking on this day; public transport or a taxi helps."
                if (minutes or 0) > LONG_WALK_MINUTES else " The places are within walking distance of each other.")
    short = {"arrival": " The program is kept short because it is the arrival day.",
             "departure": " Only a morning program because it is the departure day."}.get(travel, "")
    return f"{start}: {', '.join(kinds)}.{near}{short}{rain}"


def llm_notes(catalog: dict, groups: list[list[dict]], rainy: set[int],
              long_days: set[int], travel_days: dict[int, str] | None = None) -> dict[str, str] | None:
    """LLM'in yazdığı notlar; rakam içeren ya da bozuk not atılır (yerine kalıp gelir)."""
    user = {"city": cities.label(catalog.get("city")),
            "days": [{"day": i + 1, "rain_expected": i + 1 in rainy,
                      "travel_day": (travel_days or {}).get(i + 1),
                      "long_distances_use_transit": i + 1 in long_days,
                      "places": [{"name": p["name"], "category": CATEGORY_TR.get(p["category"], p["category"]),
                                  "description": p.get("description")} for p in group]}
                     for i, group in enumerate(groups)]}
    try:
        answer = ask_llm(NOTES_PROMPT, user)
        notes = answer.get("notes", {})
    except Exception:
        return None
    if not isinstance(notes, dict):
        return None
    return {str(k): v.strip() for k, v in notes.items()
            if isinstance(v, str) and v.strip() and not has_digit(v) and len(v) <= 400}
