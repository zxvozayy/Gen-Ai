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
from pathlib import Path

from backend.contracts import DayPlan, Feedback, Place, TripRequest
from backend.tools import osm, route, weather, wikivoyage

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "test_data" / "example.json"  # MODE=mock

PER_DAY = {"relaxed": 2, "normal": 3, "busy": 4}       # günde kaç mekan (restoran dahil)
SLOWER = {"busy": "normal", "normal": "relaxed", "relaxed": "relaxed"}
MAX_LLM_PLACES = 60                                     # LLM'e gösterilecek en fazla mekan
LONG_WALK_MINUTES = 60                                  # bunu aşan gün için toplu taşıma önerilir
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
CATEGORY_TR = {"museum": "müze", "art": "sanat galerisi", "history": "tarihi yer", "sight": "simge yapı",
               "nature": "doğa", "food": "yemek", "shopping": "alışveriş", "nightlife": "gece hayatı"}

SELECT_PROMPT = """Sen deneyimli bir seyahat planlayıcısısın. Sana bir şehrin mekan listesi
(popularity: mekanın kaç dilde Wikipedia sayfası olduğu), şehir özeti, kullanıcının ilgi alanları,
temposu ve tam olarak kaç mekan gerektiği (count) verilecek. Seçerken:
- En önemli ölçüt kullanıcının ilgi alanları: yeterli mekan varsa seçimlerin en az yarısı ilgi alanına uysun.
- Kalanını şehrin mutlaka görülmesi gereken en ünlü yerlerinden al.
- Çeşitlilik olsun: kullanıcı özellikle istemiyorsa aynı türden (ör. kilise) çok fazla seçme.
- Birbirinin parçası olan iki kaydı (ör. bir saray ve içindeki müze) birlikte seçme.
YALNIZCA listedeki id'leri kullan, listede olmayan mekan önerme. Sayı, saat ya da fiyat yazma.
Cevabın şu JSON olsun: {"place_ids": ["..."], "reason": "kısa Türkçe gerekçe"}"""

NOTES_PROMPT = """Sen bir seyahat planlayıcısısın. Her gün için kısa (en fazla iki cümle),
samimi bir Türkçe not yaz: o günün temasını ve mekanları anlat.
Mekanlar ziyaret sırasıyla verildi; bu sırayı koru ve adları aynen yaz.
Yalnızca verilen mekan adlarını kullan. Hiç rakam, saat, fiyat ya da tarih yazma.
Sana verilmeyen tarihî bilgi ya da üstünlük iddiası ("en eski", "en büyük", "en ünlü") yazma.
Yağmur bekleniyorsa bunu söyle; mekanlar uzaksa (long_distances_use_transit) toplu taşıma öner.
Boş gün için dinlenme ya da serbest zaman öner.
Cevabın şu JSON olsun: {"notes": {"1": "...", "2": "..."}}"""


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
        hotel: route.Point | None = None) -> tuple[list[Place], list[DayPlan]]:
    mode = os.environ.get("MODE", "live")
    use_llm = mode == "live" and bool(os.environ.get("LLM_MODEL"))
    catalog = load_catalog(request.destination, mode)

    pace = request.pace
    if feedback and feedback.target == "activity":
        pace = SLOWER[pace]          # itiraz geldiyse programı hafiflet
    day_count = request.nights + 1
    categories = wanted_categories(request.interests)

    sights = [p for p in catalog["places"] if p["category"] not in ("food", "nightlife")
              and (p["category"] != "shopping" or "shopping" in categories)]
    foods = [p for p in catalog["places"] if p["category"] == "food"] if "food" in categories else []
    nights = [p for p in catalog["places"] if p["category"] == "nightlife"] if "nightlife" in categories else []
    per_day = max(1, PER_DAY[pace] - bool(foods) - bool(nights))   # yemek ve gece için yer ayrılır
    count = min(per_day * day_count, len(sights))

    chosen_ids = None
    if use_llm:
        chosen_ids = llm_select(request, catalog, sights, count, feedback)
    if not chosen_ids:
        chosen_ids = rule_select(sights, categories, count)
    by_id = {p["id"]: p for p in catalog["places"]}
    if request.interests:
        chosen_ids = favour_interests(chosen_ids, sights, categories)

    groups = split_days([by_id[i] for i in chosen_ids], day_count)
    rainy = set()
    if mode == "live" and catalog.get("center"):
        rainy = weather.rainy_days(catalog["center"]["lat"], catalog["center"]["lon"],
                                   request.start_date, day_count) or set()
    groups = arrange_for_rain(groups, rainy)
    groups = [_order(group) for group in add_meals(groups, foods)]
    if hotel:                        # her güne otele yakın uçtan başla
        groups = [_start_near(group, hotel) for group in groups]
    groups = [_meal_in_middle(group) for group in groups]     # gün restoranla başlamasın
    groups = add_meals(groups, nights)                        # gece mekanı günün sonuna

    days = [DayPlan(day=i + 1, place_ids=[p["id"] for p in group],
                    walking_minutes=route.walking_minutes(_points(group)) if group else None)
            for i, group in enumerate(groups)]
    long_days = {d.day for d in days if (d.walking_minutes or 0) > LONG_WALK_MINUTES}
    notes = llm_notes(catalog, groups, rainy, long_days) if use_llm else None
    for day, group in zip(days, groups):
        day.note = ((notes or {}).get(str(day.day))
                    or rule_note(group, day.day in rainy, day.walking_minutes))

    used = [p for group in groups for p in group]
    return [Place(**p) for p in used], days


# ---------- Veri ----------

def load_catalog(city: str | None, mode: str) -> dict:
    """mock: example.json; live: osm.load_catalog (önbellek -> canlı -> snapshot)."""
    if mode != "live":
        raw = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        return {"city": city, "summary": None, "places": raw["places"]}
    if not city:
        raise ValueError("Aktivite ajanı için şehir (destination) gerekli")
    catalog = osm.load_catalog(city)
    if not catalog.get("summary"):
        catalog["summary"] = wikivoyage.city_summary(catalog.get("city_wikidata"), city)
    return catalog


def wanted_categories(interests: list[str]) -> set[str]:
    """İlgi alanı kelimelerini kategorilere çevirir; hiçbiri tanınmazsa yemek dışı hepsi."""
    found = set()
    for interest in interests:
        words = osm.slug(interest).split("-")
        for category, stems in INTEREST_WORDS.items():
            if any(w.startswith(stem) for w in words for stem in stems):
                found.add(category)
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
        "city": catalog.get("city"),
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


def interest_report(places: list[Place], interests: list[str]) -> str:
    """Ajanın akışta söylediği cümle: hangi ilgi için kaç mekan koyduğu, neyi bulamadığı."""
    found, missing = [], []
    for interest in interests:
        wanted = wanted_categories([interest])
        count = sum(p.category in wanted for p in places)
        name = CATEGORY_TR.get(interest, interest)
        (found if count else missing).append(f"{name} için {count} mekan" if count else name)
    text = ", ".join(found) + " koydum." if found else ""
    if missing:
        text += f" {', '.join(missing)} için bu şehirde verim yok."
    text = text.strip()
    return text[:1].upper() + text[1:]


# ---------- Günlere bölme ve sıralama ----------

def _points(places: list[dict]) -> list[route.Point]:
    return [(p["lat"], p["lon"]) for p in places]


def _centroid(places: list[dict]) -> route.Point:
    return (sum(p["lat"] for p in places) / len(places),
            sum(p["lon"] for p in places) / len(places))


def split_days(places: list[dict], day_count: int) -> list[list[dict]]:
    """Mekanları birbirine yakın gruplara böler. Önce en kenardaki mekan bir gün açar,
    ona en yakın olanlar o güne eklenir. Mekan azsa son günler boş kalır (dönüş günü)."""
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


def add_meals(groups: list[list[dict]], foods: list[dict]) -> list[list[dict]]:
    """Her dolu güne, o günün mekanlarına en yakın (henüz kullanılmamış) restoranı ekler."""
    left = list(foods)
    result = []
    for group in groups:
        if group and left:
            center = _centroid(group)
            meal = min(left, key=lambda p: route.distance_km(*center, p["lat"], p["lon"]))
            left.remove(meal)
            group = group + [meal]
        result.append(group)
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


def rule_note(group: list[dict], rainy: bool = False, minutes: int | None = None) -> str:
    """LLM yokken kalıp not. Rakam içermez (rakamlı mekan adı nota yazılmaz)."""
    rain = " Yağmur bekleniyor; kapalı mekanlar bu güne alındı." if rainy else ""
    if not group:
        return "Serbest gün: dinlenmek ya da kendi keşfin için boş bırakıldı." + rain
    kinds = []
    for place in group:
        word = CATEGORY_TR.get(place["category"], place["category"])
        if word not in kinds:
            kinds.append(word)
    named = next((p["name"] for p in group if p["category"] != "food" and not has_digit(p["name"])),
                 None)
    start = f"{named} çevresi" if named else "Günün rotası"
    near = ""
    if len(group) > 1:
        near = (" Mekanlar arası mesafe uzun; toplu taşıma daha rahat olur."
                if (minutes or 0) > LONG_WALK_MINUTES else " Mekanlar birbirine yürüme mesafesinde.")
    return f"{start}: {', '.join(kinds)}.{near}{rain}"


def llm_notes(catalog: dict, groups: list[list[dict]], rainy: set[int],
              long_days: set[int]) -> dict[str, str] | None:
    """LLM'in yazdığı notlar; rakam içeren ya da bozuk not atılır (yerine kalıp gelir)."""
    user = {"city": catalog.get("city"),
            "days": [{"day": i + 1, "rain_expected": i + 1 in rainy,
                      "long_distances_use_transit": i + 1 in long_days,
                      "places": [{"name": p["name"], "category": p["category"]} for p in group]}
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
