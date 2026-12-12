"""HASAN — Tercih Analisti: serbest metni TripRequest'e çevirir."""
from datetime import date

from backend.contracts import TripRequest


def run(text: str) -> TripRequest:
    # TODO(Hasan): llm.ask_json ile metinden doldur, eksik bilgi için soru sor.
    return TripRequest(
        origin="ANK",
        destination="Roma",
        start_date=date(2027, 3, 12),
        nights=4,
        budget_try=40000,
        interests=["museum", "food"],
    )
