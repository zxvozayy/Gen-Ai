"""FATMANUR - Bütçe Denetçisi: hesabı kod yapar, aşım varsa ilgili ajana itiraz eder."""
import json
import os
import urllib.request
from pathlib import Path

from backend import cities
from backend.contracts import BudgetReport, Feedback, Offer, TripRequest
from backend.llm import ask_json

DATA = Path(__file__).resolve().parents[2] / "data"
COSTS = DATA / "daily_costs.json"
RATE_CACHE = DATA / "cache" / "eur_try.json"
RATE_URL = "https://api.frankfurter.dev/v2/rate/EUR/TRY"


def _eur_try(fallback: float) -> float:
    """live modda güncel kur; hata olursa son kaydedilen, o da yoksa dosyadaki kur."""
    if os.environ.get("MODE", "live") != "live":
        return fallback
    try:
        request = urllib.request.Request(RATE_URL, headers={"User-Agent": "budgetroute/0.1"})
        with urllib.request.urlopen(request, timeout=10) as response:
            rate = float(json.load(response)["rate"])
        RATE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        RATE_CACHE.write_text(json.dumps({"rate": rate}), encoding="utf-8")
        return rate
    except (OSError, ValueError, KeyError, TypeError):
        try:
            return float(json.loads(RATE_CACHE.read_text(encoding="utf-8"))["rate"])
        except (OSError, ValueError, KeyError, TypeError):
            return fallback


DEFAULT_INSTRUCTION = "Choose a cheaper flight and hotel"

SYSTEM_PROMPT = """You are the budget auditor of a travel plan. The plan was rejected.
Write, in one short English sentence, what the travel and accommodation agent should do.
Do not write numbers, prices or amounts.
Your answer must be this JSON: {"instruction": "..."}"""


def _instruction(request: TripRequest, offers: list[Offer], selected_ids: list[str],
                 problems: list[str]) -> str:
    """live modda itiraz cümlesini LLM yazar; hata ya da geçersiz cevapta sabit cümle."""
    if os.environ.get("MODE", "live") != "live" or not os.environ.get("LLM_MODEL"):
        return DEFAULT_INSTRUCTION
    user = {
        "destination": request.destination,
        "interests": request.interests,
        "problems": problems,
        "selected": [o.title for o in offers if o.id in selected_ids],
    }
    try:
        text = ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))["instruction"].strip()
    except Exception:
        return DEFAULT_INSTRUCTION
    if not text or len(text) > 200 or any(c.isdigit() for c in text):  # LLM sayı üretmez
        return DEFAULT_INSTRUCTION
    return text


def run(
    request: TripRequest, offers: list[Offer], selected_ids: list[str]
) -> tuple[BudgetReport, Feedback | None]:
    config = json.loads(COSTS.read_text(encoding="utf-8"))
    rates = dict(config["rates_to_try"])
    rates["EUR"] = _eur_try(rates["EUR"])
    by_id = {o.id: o for o in offers}

    totals = {"flight": 0.0, "road": 0.0, "transfer": 0.0, "hotel": 0.0}
    problems = []
    for offer_id in selected_ids:
        offer = by_id.get(offer_id)
        if offer is None:  # uydurulmuş id
            problems.append(f"Unknown offer: {offer_id}")
            continue
        totals[offer.kind] += offer.price * rates[offer.currency]
    road = any(by_id[i].kind == "road" for i in selected_ids if i in by_id)
    for kind, value in totals.items():
        if value == 0 and kind not in ("road", "transfer") and not (road and kind == "flight"):
            problems.append(f"No {kind} selected")

    amount, currency = cities.daily_cost(request.destination, config)
    daily = amount * rates[currency]
    daily *= cities.daily_factor(request) * (request.nights + 1) * request.travelers

    total = totals["flight"] + totals["hotel"] + daily
    over = total - request.budget_try
    if over > 0:
        problems.append(f"Budget exceeded by {over:,.0f} TL")

    report = BudgetReport(
        flights_try=round(totals["flight"], 2),
        hotel_try=round(totals["hotel"], 2),
        daily_try=round(daily, 2),
        daily_luxury=cities.lavish(request),
        total_try=round(total, 2),
        within_budget=not problems,
        problems=problems,
    )
    # Hedef ve üst sınır kodda; aktivite ücretleri hesaba girmediği için hedef travel.
    feedback = None
    if problems:
        feedback = Feedback(
            target="travel",
            instruction=_instruction(request, offers, selected_ids, problems),
            max_total_try=round(request.budget_try - daily, 2),
        )
    return report, feedback
