"""MEHMET AKİF — Aktivite & Rota: mekan bulur, günlere dağıtır."""
import json
from pathlib import Path

from backend.contracts import DayPlan, Feedback, Place, TripRequest

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "example.json"


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Place], list[DayPlan]]:
    # TODO(Mehmet Akif): Overpass snapshot + Wikivoyage + rota + hava; sıralamayı LLM yapsın.
    raw = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    places = [Place(**item) for item in raw["places"]]

    day_count = request.nights + 1
    days = [
        DayPlan(day=i + 1, place_ids=[p.id for p in places[i::day_count]])
        for i in range(day_count)
    ]
    return places, days
