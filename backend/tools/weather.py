"""MEHMET AKİF - Open-Meteo yağış tahmini (anahtarsız).

Tahmin yalnızca bugünden itibaren 16 gün için var; daha uzak tarihlerde hava kullanılmaz.
Yağmurlu gün: yağış en az RAIN_MM, ya da en az LIGHT_RAIN_MM ve olasılık en az RAIN_PROBABILITY.
"""
import json
import urllib.parse
from datetime import date, timedelta

from backend.tools.osm import CACHE_DIR, request_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_DAYS = 16
RAIN_MM = 5.0
LIGHT_RAIN_MM = 1.0
RAIN_PROBABILITY = 60


def is_rainy(precipitation_mm: float | None, probability: float | None) -> bool:
    mm, chance = precipitation_mm or 0, probability or 0
    return mm >= RAIN_MM or (mm >= LIGHT_RAIN_MM and chance >= RAIN_PROBABILITY)


def in_forecast_range(start: date, today: date | None = None) -> bool:
    today = today or date.today()
    return today <= start < today + timedelta(days=FORECAST_DAYS)


def rainy_days(lat: float, lon: float, start: date, day_count: int,
               today: date | None = None) -> set[int] | None:
    """Yağmurlu gün numaraları (1'den başlar). Tahmin aralığı dışında ya da hata olursa None."""
    today = today or date.today()
    if not in_forecast_range(start, today):
        return None
    try:
        daily = _forecast(round(lat, 3), round(lon, 3), today)
    except Exception:
        return None
    by_date = {d: i for i, d in enumerate(daily["time"])}
    rainy = set()
    for offset in range(day_count):
        i = by_date.get((start + timedelta(days=offset)).isoformat())
        if i is not None and is_rainy(daily["precipitation_sum"][i],
                                      daily["precipitation_probability_max"][i]):
            rainy.add(offset + 1)
    return rainy


def _forecast(lat: float, lon: float, today: date) -> dict:
    """Günlük tahmin; aynı gün aynı yer için önbellekten."""
    path = CACHE_DIR / f"weather_{lat}_{lon}_{today.isoformat()}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    params = {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": FORECAST_DAYS,
              "daily": "precipitation_sum,precipitation_probability_max"}
    daily = request_json(FORECAST_URL + "?" + urllib.parse.urlencode(params), timeout=30)["daily"]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(daily), encoding="utf-8")
    return daily
