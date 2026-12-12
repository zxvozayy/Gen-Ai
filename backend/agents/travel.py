"""YİĞİTHAN — Ulaşım & Konaklama: teklif arar, birer uçuş ve otel seçer."""
import json
from pathlib import Path

from backend.contracts import Feedback, Offer, TripRequest

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "snapshots" / "example.json"


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str]]:
    """(bulunan teklifler, seçilen id'ler) döner."""
    # TODO(Yiğithan): snapshot yerine SerpApi + önbellek; seçimi LLM yapsın (yalnızca id).
    raw = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    offers = [Offer(**item) for item in raw["offers"]]

    selected = []
    for kind in ("flight", "hotel"):
        options = [o for o in offers if o.kind == kind]
        if feedback:  # denetçi itiraz etti: en ucuza geç
            choice = min(options, key=lambda o: o.price)
        else:         # ilk tur: en yüksek puanlı
            choice = max(options, key=lambda o: o.details.get("rating", 0))
        selected.append(choice.id)
    return offers, selected
