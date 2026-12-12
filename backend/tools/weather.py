"""Open-Meteo günlük yağış olasılığı (anahtar gerekmez, yalnızca yakın günler için)."""
import json
import urllib.parse
import urllib.request
from datetime import date, timedelta

FORECAST_DAYS = 16   # Open-Meteo'nun tahmin ufku


def rain_chance(lat: float, lon: float, start: date, days: int, today: date | None = None) -> dict[int, int]:
    """{gezi günü (1'den): yağış olasılığı %}. Tahmin ufku dışındaki günler yer almaz."""
    today = today or date.today()
    last = today + timedelta(days=FORECAST_DAYS - 1)
    end = min(start + timedelta(days=days - 1), last)
    if start > last or end < today:
        return {}
    params = {"latitude": lat, "longitude": lon, "daily": "precipitation_probability_max",
              "start_date": max(start, today).isoformat(), "end_date": end.isoformat(), "timezone": "auto"}
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": "butcerota/0.1"})
    with urllib.request.urlopen(request, timeout=10) as response:
        daily = json.load(response)["daily"]
    return {(date.fromisoformat(day) - start).days + 1: chance
            for day, chance in zip(daily["time"], daily["precipitation_probability_max"])
            if chance is not None}
