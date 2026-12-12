"""FATMANUR — Bütçe Denetçisi: hesabı kod yapar, aşım varsa ilgili ajana itiraz eder."""
import json
from pathlib import Path

from backend.contracts import BudgetReport, Feedback, Offer, TripRequest

COSTS = Path(__file__).resolve().parents[2] / "data" / "daily_costs.json"


def run(
    request: TripRequest, offers: list[Offer], selected_ids: list[str]
) -> tuple[BudgetReport, Feedback | None]:
    config = json.loads(COSTS.read_text(encoding="utf-8"))
    rates = config["rates_to_try"]
    by_id = {o.id: o for o in offers}

    totals = {"flight": 0.0, "hotel": 0.0}
    problems = []
    for offer_id in selected_ids:
        offer = by_id.get(offer_id)
        if offer is None:  # uydurulmuş id
            problems.append(f"Bilinmeyen teklif: {offer_id}")
            continue
        totals[offer.kind] += offer.price * rates[offer.currency]
    for kind, value in totals.items():
        if value == 0:
            problems.append(f"Seçilmiş {kind} yok")

    city = config["cities"][request.destination]
    daily = city["per_person_per_day"] * rates[city["currency"]]
    daily *= (request.nights + 1) * request.travelers

    total = totals["flight"] + totals["hotel"] + daily
    over = total - request.budget_try
    if over > 0:
        problems.append(f"Bütçe {over:,.0f} TL aşıldı")

    report = BudgetReport(
        flights_try=round(totals["flight"], 2),
        hotel_try=round(totals["hotel"], 2),
        daily_try=round(daily, 2),
        total_try=round(total, 2),
        within_budget=not problems,
        problems=problems,
    )
    # TODO(Fatmanur): hedef ajanı ve talimatı LLM seçsin (hesap yine kodda kalsın).
    feedback = None
    if problems:
        feedback = Feedback(
            target="travel",
            instruction="Daha ucuz uçuş ve otel seç",
            max_total_try=round(request.budget_try - daily, 2),
        )
    return report, feedback
