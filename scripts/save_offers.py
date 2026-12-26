"""YİĞİTHAN - 6 şehrin uçuş/otel teklifini kaydeder (yedek veri). SERPAPI_KEY gerekir, 12 arama harcar.

    python -m scripts.save_offers
"""
import json
from datetime import date, timedelta
from pathlib import Path

from dotenv import load_dotenv

from backend.agents.travel import CITY_SLUG, SNAPSHOT_DIR
from backend.contracts import TripRequest
from backend.tools import serpapi


def save_snapshots(origin: str = "ANK", days_ahead: int = 30, nights: int = 4) -> None:
    for city, slug in CITY_SLUG.items():
        request = TripRequest(origin=origin, destination=city, nights=nights,
                              start_date=date.today() + timedelta(days=days_ahead),
                              budget_try=0, interests=[])
        offers = serpapi.fetch_offers(request)
        path = SNAPSHOT_DIR / f"offers_{slug}.json"
        path.write_text(json.dumps(
            {"_not": f"SerpApi, {origin}->{city}, {request.start_date}, {nights} gece",
             "_meta": {"origin": origin, "start_date": request.start_date.isoformat(),
                       "nights": nights, "travelers": request.travelers},
             "offers": [o.model_dump(mode="json") for o in offers]},
            ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{city}: {len(offers)} teklif -> {path.name}")


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    save_snapshots()
