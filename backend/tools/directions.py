"""AKTİVİTE & ROTA ajanının aracı - iki nokta arasında toplu taşıma ve araba (SerpApi, Google Maps).

Doküman: https://serpapi.com/google-maps-directions-api
Gerçek cevapla doğrulandı (Roma, Kolezyum -> Vatikan, 13 Aralık 2026): `travel_mode=3` isteğinde
`directions[].trips[]` içinde hat adı ve biniş/iniş durağı, `durations[]` içinde araba ve yürüme
süresi de geliyor; yani bir ayak için tek arama yetiyor. Süreler saniye.
"""
from datetime import datetime, time, timedelta, timezone

from backend.tools import cache, serpapi

VEHICLES = {"metro": "Metro", "subway": "Metro", "tram": "Tram", "bus": "Bus",
            "rail": "Train", "train": "Train", "funicular": "Funicular", "ferry": "Ferry"}


def _minutes(seconds) -> int:
    return max(1, round(seconds / 60))


def _vehicle(icon: str) -> str:
    """Araç türü ikon dosyasının adından anlaşılır (ör. .../it-metro.svg)."""
    name = icon.rsplit("/", 1)[-1].lower()
    return next((tr for word, tr in VEHICLES.items() if word in name), "")


def parse(raw: dict) -> dict:
    """{"drive_minutes", "transit_minutes", "transit_walk_minutes", "lines"}; bulunamayan None/boş."""
    drive = next((d["duration"] for d in raw.get("durations") or []
                  if d.get("travel_mode") == "Driving"), None)
    found = {"drive_minutes": _minutes(drive) if drive else None,
             "transit_minutes": None, "transit_walk_minutes": None, "lines": []}
    rides = [d for d in raw.get("directions") or []
             if any(t.get("travel_mode") == "Transit" for t in d.get("trips") or [])]
    if not rides:
        return found
    best = min(rides, key=lambda d: d["duration"])
    for trip in best["trips"]:
        if trip.get("travel_mode") != "Transit":
            continue
        line = f"{_vehicle(trip.get('icon', ''))} {trip.get('title', '')}".strip()
        start, end = trip.get("start_stop", {}).get("name"), trip.get("end_stop", {}).get("name")
        found["lines"].append(f"{line} ({start} → {end})" if start and end else line)
    walked = sum(t.get("duration", 0) for t in best["trips"] if t.get("travel_mode") == "Walking")
    found["transit_minutes"] = _minutes(best["duration"])
    found["transit_walk_minutes"] = _minutes(walked) if walked else 0
    return found


ROUTE_AGE = timedelta(days=30)    # hatlar fiyatlar gibi sık değişmez


def transit(start: tuple[float, float], end: tuple[float, float]) -> dict:
    """Aynı yol ROUTE_AGE içinde sorulduysa kayıttan, yoksa canlı arama. Hata olursa istisna fırlatır."""
    key = {"start": f"{start[0]:.5f},{start[1]:.5f}", "end": f"{end[0]:.5f},{end[1]:.5f}", "lang": "en"}   # dil değişince eski kayıtlar kullanılmaz
    if saved := cache.get("rota", key, ROUTE_AGE):
        return saved[0]
    tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
    local_offset = round(start[1] / 15)          # boylamdan yaklaşık saat farkı
    daytime = datetime.combine(tomorrow, time(11, 0), tzinfo=timezone.utc) - timedelta(hours=local_offset)
    params = {
        "engine": "google_maps_directions",
        "start_coords": f"{start[0]:.5f},{start[1]:.5f}",
        "end_coords": f"{end[0]:.5f},{end[1]:.5f}",
        "travel_mode": "3",
        "time": f"depart_at:{int(daytime.timestamp())}",
        "distance_unit": "0",
        "hl": "en",
    }
    try:
        raw, _, _ = serpapi.search(params)
    except RuntimeError as error:
        if "any results" not in str(error):
            raise
        # toplu taşıma verisi yok (küçük ilçeler): en azından araç süresi alınır
        raw, _, _ = serpapi.search({**{k: v for k, v in params.items() if k != "time"}, "travel_mode": "0"})
    found = parse(raw)
    cache.put("rota", key, found)
    return found


def maps_url(start: tuple[float, float], end: tuple[float, float], mode: str) -> str:
    """Kullanıcının kontrol edeceği Google Maps linki. mode: "walking" ya da "transit"."""
    return ("https://www.google.com/maps/dir/?api=1"
            f"&origin={start[0]:.5f},{start[1]:.5f}&destination={end[0]:.5f},{end[1]:.5f}"
            f"&travelmode={mode}")
