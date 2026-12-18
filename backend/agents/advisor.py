"""HASAN — Öneri ajanı: diğer ajanların sonuçlarını ve konuşmalarını dinler, son öneriyi verir.

Rakamlar ve uyarılar kodda üretilir; LLM yalnızca başlık ve gerekçeleri (rakamsız) yazar.
"""
import json
import os

from backend import cities, llm
from backend.agents import travel
from backend.contracts import (
    AgentMessage, BudgetReport, DayPlan, Offer, Place, Recommendation, TripRequest, Verification,
)

LONG_WALK_MINUTES = 60

SYSTEM_PROMPT = """You are the chief advisor of a travel team. The other agents (preference, travel, activity, budget) did their work
and talked to each other. Read their conversation and results and write the final recommendation for the user, in English.
- headline: one clear sentence with the decision (is this plan recommended, and why).
- reasons: at most three short reasons; relate them to the flight/hotel, the itinerary and the interests.
- If the budget is exceeded, do not recommend the plan as it is; say so clearly.
- Use only the given information. Do not write any number, price, date or time.
- Saying "direct" about the flight is correct only if flight_stops is zero, and saying "central" about the hotel only if hotel_km_to_center is two or less.
Your answer must be this JSON: {"headline": "...", "reasons": ["..."]}"""


def _clean(text) -> str | None:
    """LLM metni: boş, çok uzun ya da rakamlı ise kullanılmaz."""
    if not isinstance(text, str) or not text.strip() or len(text) > 250 or any(c.isdigit() for c in text):
        return None
    return text.strip()


def cautions_for(offers: list[Offer], selected_ids: list[str], places: list[Place],
                 days: list[DayPlan], report: BudgetReport, open_issues: list[str]) -> list[str]:
    cautions = list(open_issues)
    if not report.within_budget:
        cautions.append("The plan exceeds the budget; increase the budget, shorten the stay or pick another city.")
    chosen = [o for o in offers if o.id in selected_ids]
    if any(o.kind == "road" for o in chosen):
        cautions.append("The bus or car fare is not included in the total.")
    if any(o.source.mode == "snapshot" for o in chosen):
        cautions.append("Flight and hotel prices come from recorded data; check the current price before buying.")
    if any(x.source.mode == "mock" for x in [*chosen, *places]):
        cautions.append("This plan contains sample data; do not treat it as real prices.")
    if any((d.walking_minutes or 0) > LONG_WALK_MINUTES for d in days):
        cautions.append("Some days add up to more than an hour of walking; take a bus or taxi for part of it.")
    return cautions


def too_expensive(request: TripRequest, offers: list[Offer], selected_ids: list[str],
                  report: BudgetReport) -> tuple[str, list[str]]:
    """Bütçe yetmiyorsa karar ve gerekçe koddan yazılır: en ucuz plan kaç TL, ne kadar eksik, ne yapılabilir."""
    chosen = [o for o in offers if o.id in selected_ids]
    candidates = travel.sensible(offers, [])
    cheapest = {}
    for kind, total in (("flight", report.flights_try), ("hotel", report.hotel_try)):
        picked = next((o for o in chosen if o.kind == kind), None)
        if not picked or not picked.price:
            continue
        rate = total / picked.price   # denetçinin kullandığı kur
        cheapest[kind] = min(total, min(o.price for o in candidates if o.kind == kind) * rate)
    minimum = sum(cheapest.values()) + report.daily_try
    budget = request.budget_try
    headline = (f"{budget:,.0f} TL is not enough for this trip, so I do not recommend it. "
                f"The cheapest plan I found costs about {minimum:,.0f} TL.")
    parts = [f"cheapest {name} about {cheapest[kind]:,.0f} TL" for kind, name in
             (("flight", "flight"), ("hotel", "stay")) if kind in cheapest]
    parts.append(f"daily spending about {report.daily_try:,.0f} TL")
    listed = ", ".join(parts)
    reasons = [listed[0].upper() + listed[1:] + ".", f"You need at least {max(0, minimum - budget):,.0f} TL more."]
    enough = -(-minimum // 1000) * 1000
    if cheapest.get("flight", 0) + report.daily_try > budget:
        reasons.append("The flight and daily spending alone are above your budget, so a cheaper hotel will not be "
                       f"enough. Write “make the budget {enough:,.0f}” or choose a closer city.")
    else:
        reasons.append(f"Write “make the budget {enough:,.0f}”, stay fewer nights or choose a cheaper city.")
    return headline, reasons


def run(request: TripRequest, offers: list[Offer], selected_ids: list[str], places: list[Place],
        days: list[DayPlan], report: BudgetReport, log: list[AgentMessage],
        open_issues: list[str] | None = None, check: Verification | None = None) -> Recommendation:
    chosen = [o for o in offers if o.id in selected_ids]
    if report.within_budget:
        headline = f"The {cities.label(request.destination)} plan fits your budget; I recommend it as it is."
    reasons = [o.title for o in chosen]
    if not report.within_budget:   # rakamlı karar: yapay zekâya bırakılmaz
        headline, reasons = too_expensive(request, offers, selected_ids, report)

    if report.within_budget and os.environ.get("MODE", "live") == "live" and os.environ.get("LLM_MODEL"):
        user = {
            "trip": {"destination": cities.label(request.destination), "interests": request.interests, "pace": request.pace},
            "within_budget": report.within_budget,
            "problems": report.problems,
            "selected": [o.title for o in chosen],
            "flight_stops": next((o.details.get("stops") for o in chosen if o.kind == "flight"), None),
            "hotel_km_to_center": next((travel.center_km(request.destination, o)
                                        for o in chosen if o.kind == "hotel"), None),
            "places": [p.name for p in places],
            "conversation": [f"{m.agent} -> {m.to or 'everyone'}: {m.text}" for m in log],
        }
        try:
            answer = llm.ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))
            def honest(text):   # "direkt"/"merkezi" yanlışsa cümle atılır
                return text if text and travel.true_claims(text, request, chosen) else None
            headline = honest(_clean(answer.get("headline"))) or headline
            written = [r for r in map(honest, map(_clean, answer.get("reasons") or [])) if r]
            reasons = written[:3] or reasons
        except Exception:
            pass   # kurala dayalı metin kalır

    issues = list(open_issues or [])
    if check and check.status == "differs":
        issues.append(check.text)
    return Recommendation(
        headline=headline,
        reasons=reasons,
        cautions=cautions_for(offers, selected_ids, places, days, report, issues),
        price_check=check.text if check else "",
        links=check.links if check else [],
        within_budget=report.within_budget,
        total_try=report.total_try,
        remaining_try=round(request.budget_try - report.total_try, 2),
    )
