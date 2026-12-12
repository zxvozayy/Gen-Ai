"""YİĞİTHAN — Ulaşım & Konaklama: teklif arar, birer uçuş ve otel seçer."""
import json
import os
from pathlib import Path

from backend.contracts import Feedback, Offer, TripRequest

DATA = Path(__file__).resolve().parents[2] / "data"
SNAPSHOT_DIR = DATA / "snapshots"
EXAMPLE = SNAPSHOT_DIR / "example.json"
COSTS = DATA / "daily_costs.json"
MAX_OPTIONS = 10   # LLM'e her türden en fazla bu kadar teklif gösterilir

# Şehir -> snapshot dosya adı (offers_<slug>.json)
CITY_SLUG = {
    "Roma": "roma", "Barselona": "barselona", "Belgrad": "belgrad",
    "Saraybosna": "saraybosna", "Budapeşte": "budapeste", "Tiflis": "tiflis",
}

SYSTEM_PROMPT = """Sen bir seyahat ajanının ulaşım ve konaklama seçicisisin.
Sana uçuş ve otel teklifleri listesi verilecek. Tam olarak bir uçuş ve bir otel seç.
YALNIZCA listedeki id'leri kullan. Fiyat ya da başka bir sayı yazma.
Cevabın şu JSON olsun: {"flight_id": "...", "hotel_id": "...", "reason": "kısa Türkçe gerekçe"}"""


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str]]:
    """(bulunan teklifler, seçilen id'ler) döner."""
    offers = load_offers(request)
    return offers, select(request, offers, feedback)


# ---------- Teklif kaynağı: mock | live -> cache -> snapshot ----------

def load_offers(request: TripRequest) -> list[Offer]:
    if os.environ.get("MODE", "mock") != "live":
        return _read_offers(EXAMPLE)
    try:
        from backend.tools import serpapi
        offers = serpapi.fetch_offers(request)   # önce önbellek, yoksa canlı API
        if {o.kind for o in offers} == {"flight", "hotel"}:
            return offers
    except Exception:
        pass   # yedek: snapshot
    return load_snapshot(request.destination)


def load_snapshot(city: str) -> list[Offer]:
    path = SNAPSHOT_DIR / f"offers_{CITY_SLUG.get(city, city)}.json"
    if not path.exists():
        raise RuntimeError(f"{city} için canlı veri alınamadı ve snapshot yok ({path.name})")
    offers = _read_offers(path)
    return [o.model_copy(update={"source": o.source.model_copy(update={"mode": "snapshot"})})
            for o in offers]


def _read_offers(path: Path) -> list[Offer]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [Offer(**item) for item in raw["offers"]]


# ---------- Seçim: LLM (yalnızca id) -> geçersizse kural ----------

def select(request: TripRequest, offers: list[Offer], feedback: Feedback | None) -> list[str]:
    flights = sorted((o for o in offers if o.kind == "flight"), key=lambda o: o.price)[:MAX_OPTIONS]
    hotels = sorted((o for o in offers if o.kind == "hotel"), key=lambda o: o.price)[:MAX_OPTIONS]
    if not flights or not hotels:
        raise RuntimeError("Uçuş ya da otel teklifi yok")
    rates = json.loads(COSTS.read_text(encoding="utf-8"))["rates_to_try"]
    limit = feedback.max_total_try if feedback else None

    if os.environ.get("MODE", "mock") == "live" and os.environ.get("LLM_MODEL"):
        chosen = _llm_select(request, flights, hotels, feedback, rates, limit)
        if chosen:
            return chosen
    return rule_select(flights, hotels, feedback, rates, limit)


def to_try(offer: Offer, rates: dict) -> float:
    return offer.price * rates[offer.currency]


def rule_select(flights, hotels, feedback, rates, limit) -> list[str]:
    """Kurala dayalı yedek seçim.

    İtiraz yoksa: en yüksek puanlı (eşitlikte ucuz) uçuş ve otel.
    İtiraz varsa: limit altındaki ikililerden puanı en yüksek olan; hiçbiri sığmıyorsa en ucuz ikili.
    """
    def score(o: Offer) -> float:
        return o.details.get("rating") or 0

    if feedback is None:
        best = [max(group, key=lambda o: (score(o), -o.price)) for group in (flights, hotels)]
        return [o.id for o in best]

    pairs = [(f, h) for f in flights for h in hotels]
    if limit is not None:
        fitting = [p for p in pairs if to_try(p[0], rates) + to_try(p[1], rates) <= limit]
    else:
        fitting = []
    if fitting:
        f, h = max(fitting, key=lambda p: (score(p[0]) + score(p[1]),
                                           -(to_try(p[0], rates) + to_try(p[1], rates))))
    else:
        f, h = min(pairs, key=lambda p: to_try(p[0], rates) + to_try(p[1], rates))
    return [f.id, h.id]


def _llm_select(request, flights, hotels, feedback, rates, limit) -> list[str] | None:
    """LLM'den id seçimi ister; geçersiz id, limit aşımı ya da hata -> None."""
    def brief(o: Offer) -> dict:
        return {"id": o.id, "title": o.title, "total_try": round(to_try(o, rates)),
                **{k: v for k, v in o.details.items() if v is not None}}

    user = {
        "trip": {"origin": request.origin, "destination": request.destination,
                 "nights": request.nights, "travelers": request.travelers,
                 "budget_try": request.budget_try, "interests": request.interests},
        "flights": [brief(o) for o in flights],
        "hotels": [brief(o) for o in hotels],
    }
    if feedback:
        user["auditor_instruction"] = feedback.instruction
        if limit is not None:
            user["max_flight_plus_hotel_try"] = limit
    try:
        from backend.llm import ask_json
        answer = ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))
        by_id = {o.id: o for o in flights + hotels}
        f, h = by_id.get(answer.get("flight_id")), by_id.get(answer.get("hotel_id"))
        if not f or not h or f.kind != "flight" or h.kind != "hotel":
            return None   # uydurma ya da yanlış türde id
        if limit is not None and to_try(f, rates) + to_try(h, rates) > limit:
            return None   # denetçinin sınırına uymadı
        return [f.id, h.id]
    except Exception:
        return None


# ---------- Adım 6: 6 şehir için snapshot al (SERPAPI_KEY gerekir, 12 arama harcar) ----------

def save_snapshots(origin: str = "ANK", days_ahead: int = 30, nights: int = 4) -> None:
    from datetime import date, timedelta

    from backend.tools import serpapi
    for city, slug in CITY_SLUG.items():
        request = TripRequest(origin=origin, destination=city, nights=nights,
                              start_date=date.today() + timedelta(days=days_ahead),
                              budget_try=0, interests=[])
        offers = serpapi.fetch_offers(request)
        path = SNAPSHOT_DIR / f"offers_{slug}.json"
        path.write_text(json.dumps(
            {"_not": f"SerpApi, {origin}->{city}, {request.start_date}, {nights} gece",
             "offers": [o.model_dump(mode="json") for o in offers]},
            ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{city}: {len(offers)} teklif -> {path.name}")


if __name__ == "__main__":
    # Kullanım: python -m backend.agents.travel   (.env içinde SERPAPI_KEY olmalı)
    from dotenv import load_dotenv
    load_dotenv()
    save_snapshots()
