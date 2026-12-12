"""MEHMET AKİF — Aktivite & Rota: mekan bulur, günlere dağıtır.

LLM yalnızca hangi mekanların gezileceğini (id) seçer. Günlere dağıtma, sıra, yürüme süresi ve
yağmur kontrolü koddadır. Mekanlar gerçek OpenStreetMap kayıtlarıdır (backend/tools/osm.py).
"""
import json
import math
import os
from pathlib import Path

from backend.contracts import DayPlan, Feedback, Place, TripRequest
from backend.tools.osm import CITIES as CITY_AREAS

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "data" / "snapshots"
EXAMPLE = SNAPSHOT_DIR / "example.json"   # yalnızca MODE=mock (testler)

PER_DAY = {"relaxed": 2, "normal": 3, "busy": 4}
MAX_CANDIDATES = 45                        # LLM'e gösterilen mekan sayısı
INDOOR = {"museum", "art", "food", "shopping", "nightlife"}
ALWAYS = ["history", "museum", "food"]     # ilgi söylenmese de aday listesinde olsun
RAINY = 60                                 # yağış olasılığı %
WALK_KMH, DETOUR = 4.5, 1.3                # kuş uçuşu mesafe -> yürüme tahmini
ONCE_A_DAY = {"food", "nightlife"}         # bir günde en fazla birer tane
SAME_SPOT_KM = 0.25                        # bu kadar yakın iki gezi yeri aynı komplekstir
FAR_MINUTES = 90

SYSTEM_PROMPT = """Sen bir seyahat planının aktivite seçicisisin.
Sana gezi bilgisi ve gerçek mekanların listesi verilecek (popüler olanlar önce). "count" kadar mekan seç.
- YALNIZCA listedeki id'leri kullan; mekan uydurma.
- İlgi alanlarına ağırlık ver, ama şehrin en bilinen yerlerini atlama.
- Çeşitlilik olsun: hepsi aynı kategoriden olmasın. Gün başına en az bir yeme içme yeri iyi olur.
- food ve nightlife kategorilerinden en fazla gün sayısı kadar seç.
- Gerekçede fiyat, saat ya da başka bir sayı yazma.
Cevabın şu JSON olsun: {"place_ids": ["..."], "reason": "kısa Türkçe gerekçe"}"""


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Place], list[DayPlan]]:
    places, days, _ = plan(request, feedback)
    return places, days


def plan(request: TripRequest, feedback: Feedback | None) -> tuple[list[Place], list[DayPlan], list[str]]:
    """(seçilen mekanlar, günlük program, ajan akışına notlar) döner. Orkestratör bunu çağırır."""
    if os.environ.get("MODE", "live") == "mock":
        return _mock(request)

    notes: list[str] = []
    day_count = request.nights + 1
    per_day = PER_DAY[request.pace]
    candidates = shortlist(load_places(request.destination), request.interests)
    wanted = min(day_count * per_day, len(candidates))

    chosen = select(request, candidates, wanted, notes)
    groups = group_by_distance(chosen, day_count, per_day)
    rain = forecast(request, day_count, notes)
    if rain:
        groups = shelter_rainy_days(groups, rain)

    days = []
    for number, group in enumerate(groups, start=1):
        minutes = walking_minutes(group)
        warnings = []
        if rain.get(number, 0) >= RAINY:
            warnings.append("Yağmur olasılığı yüksek; kapalı mekanlar öne alındı.")
        if minutes and minutes > FAR_MINUTES:
            warnings.append("Mekanlar arası uzak, toplu taşıma önerilir.")
        days.append(DayPlan(day=number, place_ids=[p.id for p in group],
                            walking_minutes=minutes, note=" ".join(warnings)))

    visited = {i for d in days for i in d.place_ids}
    return [p for p in chosen if p.id in visited], days, notes


# ---------- Mekanlar ----------

def load_places(city: str) -> list[Place]:
    slug = CITY_AREAS[city][0]
    path = SNAPSHOT_DIR / f"places_{slug}.json"
    if not path.exists():
        raise RuntimeError(f"{city} için mekan verisi yok; `python -m backend.tools.osm {city}` çalıştırın")
    return [Place(**item) for item in json.loads(path.read_text(encoding="utf-8"))["places"]]


def shortlist(places: list[Place], interests: list[str]) -> list[Place]:
    """İlgi alanlarından bol, diğerlerinden az aday; dosyadaki popülerlik sırası korunur."""
    focus = set(interests) or set(ALWAYS)
    limits = {kind: 14 if kind in focus else 6 if kind in ALWAYS else 3 for kind in
              ("museum", "art", "history", "nature", "food", "nightlife", "shopping")}
    taken, counts = [], {}
    for place in places:
        if place.category not in ONCE_A_DAY and any(
                t.category not in ONCE_A_DAY and distance_km(t, place) < SAME_SPOT_KM for t in taken):
            continue   # ör. Vatikan Müzeleri alınmışken aynı binadaki Sistina ayrı mekan sayılmaz
        if counts.get(place.category, 0) < limits.get(place.category, 3):
            counts[place.category] = counts.get(place.category, 0) + 1
            taken.append(place)
    return taken[:MAX_CANDIDATES]


def rule_select(candidates: list[Place], interests: list[str], wanted: int) -> list[Place]:
    """LLM yoksa: ilgi alanı, tarih, yemek... sırayla her kategoriden en popüleri."""
    order = list(dict.fromkeys([*interests, *ALWAYS, "nature", "art", "shopping", "nightlife"]))
    queues = {kind: [p for p in candidates if p.category == kind] for kind in order}
    chosen = []
    while len(chosen) < wanted and any(queues.values()):
        for kind in order:
            if queues[kind] and len(chosen) < wanted:
                chosen.append(queues[kind].pop(0))
    return chosen


def select(request: TripRequest, candidates: list[Place], wanted: int, notes: list[str]) -> list[Place]:
    if not os.environ.get("LLM_MODEL"):
        notes.append("LLM ayarı yok; mekanlar popülerliğe göre seçildi.")
        return rule_select(candidates, request.interests, wanted)
    user = {
        "trip": {"destination": request.destination, "days": request.nights + 1,
                 "interests": request.interests, "pace": request.pace},
        "count": wanted,
        "places": [{"id": p.id, "name": p.name, "category": p.category} for p in candidates],
    }
    try:
        from backend.llm import ask_json
        answer = ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))
        by_id = {p.id: p for p in candidates}
        chosen = [by_id[i] for i in dict.fromkeys(answer["place_ids"]) if i in by_id][:wanted]
    except Exception as error:
        notes.append(f"LLM seçimi kullanılamadı ({type(error).__name__}: {str(error)[:80]}); "
                     "mekanlar popülerliğe göre seçildi.")
        chosen = rule_select(candidates, request.interests, wanted)
        return cap_daily_kinds(chosen, candidates, request, wanted)

    if len(chosen) < wanted:   # eksik ya da uydurma id: kalan yeri kural doldurur
        rest = [p for p in candidates if p not in chosen]
        chosen += rule_select(rest, request.interests, wanted - len(chosen))
    reason = answer.get("reason")
    if isinstance(reason, str) and reason.strip() and len(reason) <= 200 and not any(c.isdigit() for c in reason):
        notes.append(f"Gerekçe: {reason.strip()}")
    return cap_daily_kinds(chosen, candidates, request, wanted)


def cap_daily_kinds(chosen: list[Place], candidates: list[Place], request: TripRequest, wanted: int) -> list[Place]:
    """Yemek ve gece hayatı gün sayısını geçmesin; fazlanın yerini gezi yerleri alır."""
    limit, counts, kept = request.nights + 1, {}, []
    for place in chosen:
        counts[place.category] = counts.get(place.category, 0) + 1
        if place.category not in ONCE_A_DAY or counts[place.category] <= limit:
            kept.append(place)
    spare = [p for p in candidates if p not in chosen and p.category not in ONCE_A_DAY]
    return kept + spare[:max(0, wanted - len(kept))]


# ---------- Rota ----------

def distance_km(a: Place, b: Place) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    d_lat, d_lon = lat2 - lat1, math.radians(b.lon - a.lon)
    h = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def group_by_distance(places: list[Place], day_count: int, per_day: int) -> list[list[Place]]:
    """Gezi yerlerini yakınlığa göre günlere böler; sonra her güne en yakın tek yemek ve tek gece mekanını ekler."""
    sights = [p for p in places if p.category not in ONCE_A_DAY]
    meals = [p for p in places if p.category == "food"][:day_count]
    nights = [p for p in places if p.category == "nightlife"][:day_count]

    # Her güne kaç gezi yeri: toplam dengeli olsun diye sırayla en boş güne bir yer
    size = [(d < len(meals)) + (d >= day_count - len(nights)) for d in range(day_count)]
    quota = [0] * day_count
    for _ in sights:
        day = min(range(day_count), key=lambda d: (size[d] >= per_day, size[d], d))
        size[day] += 1
        quota[day] += 1

    groups, left = [], list(sights)
    for count in quota:
        group = [left.pop(0)] if left and count else []
        while group and len(group) < count and left:
            nearest = min(left, key=lambda p: distance_km(group[-1], p))
            left.remove(nearest)
            group.append(nearest)
        groups.append(group)

    for extras, days in ((meals, range(day_count)), (nights, reversed(range(day_count)))):
        for day in list(days)[:len(extras)]:
            here = groups[day]
            pick = min(extras, key=lambda p: distance_km(here[-1], p)) if here else extras[0]
            extras.remove(pick)
            here.append(pick)
    return groups


def walking_minutes(group: list[Place]) -> int | None:
    if len(group) < 2:
        return None
    km = sum(distance_km(a, b) for a, b in zip(group, group[1:])) * DETOUR
    return round(km / WALK_KMH * 60)


# ---------- Hava ----------

def forecast(request: TripRequest, day_count: int, notes: list[str]) -> dict[int, int]:
    from backend.tools import weather
    _, lat, lon, _ = CITY_AREAS[request.destination]
    try:
        rain = weather.rain_chance(lat, lon, request.start_date, day_count)
    except Exception:
        notes.append("Hava tahmini alınamadı.")
        return {}
    if not rain:
        notes.append("Gezi tarihi hava tahmini aralığının dışında; program havaya göre düzenlenmedi.")
    elif max(rain.values()) < RAINY:
        notes.append("Hava tahminine bakıldı: belirgin yağış beklenmiyor.")
    else:
        notes.append("Hava tahminine bakıldı: yağışlı günlere kapalı mekanlar kondu.")
    return rain


def shelter_rainy_days(groups: list[list[Place]], rain: dict[int, int]) -> list[list[Place]]:
    """En çok kapalı mekanı olan grupları en yağışlı günlere koyar."""
    indoor = sorted(groups, key=lambda g: -sum(p.category in INDOOR for p in g))
    days = sorted(range(len(groups)), key=lambda i: -rain.get(i + 1, 0))
    if max(rain.values()) < RAINY:
        return groups
    ordered: list[list[Place]] = [[] for _ in groups]
    for day, group in zip(days, indoor):
        ordered[day] = group
    return ordered


# ---------- Testler için ----------

def _mock(request: TripRequest) -> tuple[list[Place], list[DayPlan], list[str]]:
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    places = [Place(**item) for item in raw["places"]]
    day_count = request.nights + 1
    days = [DayPlan(day=i + 1, place_ids=[p.id for p in places[i::day_count]]) for i in range(day_count)]
    return places, days, []
