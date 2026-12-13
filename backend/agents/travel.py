"""YİĞİTHAN — Ulaşım & Konaklama: teklif arar, birer uçuş ve otel seçer."""
import json
import os
import re
from datetime import datetime
from pathlib import Path
from statistics import median

from backend import cities
from backend.contracts import Feedback, Offer, TripRequest
from backend.text import fold
from backend.tools.route import distance_km

DATA = Path(__file__).resolve().parents[2] / "data"
SNAPSHOT_DIR = DATA / "offers"                 # kayıtlı uçuş/otel (canlı arama olmazsa)
EXAMPLE = DATA / "test_data" / "example.json"  # yalnızca MODE=mock (testler)
COSTS = DATA / "daily_costs.json"
MAX_OPTIONS = 10   # LLM'e her türden en fazla bu kadar teklif gösterilir
EXTRA_MINUTES = 300   # en kısa uçuştan bu kadardan fazla uzun aktarmalar elenir
CHEAP_OUTLIER = 0.3   # ortanca otel fiyatının bu oranından ucuzu büyük olasılıkla hatalı ilan

# Şehir -> snapshot dosya adı (offers_<slug>.json)
CITY_SLUG = {
    "Roma": "roma", "Barselona": "barselona", "Belgrad": "belgrad",
    "Saraybosna": "saraybosna", "Budapeşte": "budapeste", "Tiflis": "tiflis",
}
ORIGIN_NAMES = {"ANK": "Ankara", "IST": "İstanbul"}

SYSTEM_PROMPT = """Sen bir seyahat ajanının ulaşım ve konaklama seçicisisin.
Sana gezi bilgisi ve uçuş/otel teklifleri verilecek. Tam olarak bir uçuş ve bir otel seç.
- YALNIZCA listedeki id'leri kullan.
- "spending_style" nasıl harcayacağını söyler, ona uy. "user_wishes" kullanıcının isteğidir, mümkünse yerine getir.
- Gerekçede yalnızca verilen bilgiye dayan: "direkt" demek için stops 0, "merkezi" demek için km_to_center 2 ya da daha az olmalı.
- Fiyat yakınsa daha kısa süren ve gece yarısı varmayan uçuşu seç.
- Uçuş + otel toplamı (total_try) "flight_plus_hotel_budget_try" ya da "max_flight_plus_hotel_try" verildiyse onun altında kalsın; sığan seçenekler arasında puanı yüksek, aktarması az ve ilgi alanlarına uygun konumda olanı tercih et.
- "auditor_instruction" varsa bütçe denetçisinin talimatıdır, ona uy.
- Gerekçede fiyat, tutar ya da başka bir sayı yazma.
Cevabın şu JSON olsun: {"flight_id": "...", "hotel_id": "...", "reason": "kısa Türkçe gerekçe"}"""


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str]]:
    """(bulunan teklifler, seçilen id'ler) döner."""
    offers, selected, _ = plan(request, feedback)
    return offers, selected


def plan(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str], list[str]]:
    """(teklifler, seçilen id'ler, ajan akışına yazılacak notlar) döner. Orkestratör bunu çağırır."""
    notes: list[str] = []
    offers = load_offers(request, notes)
    pool = offers
    if feedback and feedback.near_lat is not None:   # aktivite ajanı daha merkezi otel istiyor
        near = hotels_near(offers, feedback.near_lat, feedback.near_lon, feedback.max_total_try)
        if near:
            pool = [o for o in offers if o.kind == "flight"] + near
        else:
            notes.append("Bütçeye sığan daha merkezi bir otel bulamadım.")
    wishes_direct = any(word in fold(request.wishes) for word in ("direk", "aktarmasiz"))
    if wishes_direct and not any(o.kind == "flight" and o.details.get("stops") == 0 for o in pool):
        notes.append("Bu tarih ve rotada direkt uçuş bulamadım; en kısa aktarmalıyı seçtim.")
    selected = select(request, sensible(pool, notes), feedback, notes)
    return add_return(request, offers, selected, notes), selected, notes


def flight_minutes(offer: Offer) -> float | None:
    if offer.details.get("duration_min"):
        return offer.details["duration_min"]
    try:   # kayıtlı veride süre yok: kalkış-varış farkı (yerel saatler, yaklaşık)
        start, end = (datetime.fromisoformat(offer.details[k]) for k in ("depart", "arrive"))
    except (KeyError, TypeError, ValueError):
        return None
    return (end - start).total_seconds() / 60


def sensible(offers: list[Offer], notes: list[str]) -> list[Offer]:
    """Ucuz ama mantıksız seçenekleri eler: çok uzun aktarma, gerçek olamayacak kadar ucuz otel."""
    flights = [o for o in offers if o.kind == "flight"]
    hotels = [o for o in offers if o.kind == "hotel"]
    times = {o.id: flight_minutes(o) for o in flights}
    known = [m for m in times.values() if m]
    if known:
        good = [o for o in flights if not times[o.id] or times[o.id] <= min(known) + EXTRA_MINUTES]
        if len(good) < len(flights):
            notes.append("Çok uzun aktarmalı uçuşları eledim.")
        flights = good
    if len(hotels) >= 5:
        floor = median(o.price for o in hotels) * CHEAP_OUTLIER
        good = [o for o in hotels if o.price >= floor]
        if len(good) < len(hotels):
            notes.append("Fiyatı gerçek olamayacak kadar düşük görünen konaklamaları eledim.")
        hotels = good
    return flights + hotels


def add_return(request: TripRequest, offers: list[Offer], selected: list[str], notes: list[str]) -> list[Offer]:
    """Seçilen uçuşa dönüş saatlerini ekler (yalnızca canlı/önbellek verisinde)."""
    chosen = next((o for o in offers if o.id in selected and o.kind == "flight"), None)
    if os.environ.get("MODE", "live") != "live" or not chosen or chosen.source.mode not in ("live", "cache"):
        return offers
    try:
        from backend.tools import serpapi
        full = serpapi.with_return(request, chosen)
    except Exception as error:
        notes.append(f"Dönüş uçuşu alınamadı ({type(error).__name__}); gidiş-dönüş fiyatı geçerli.")
        return offers
    back = full.details.get("return_depart")
    if back:
        notes.append(f"Dönüş uçuşu: {back[8:10]}.{back[5:7]} {back[11:16]} kalkış.")
    else:
        notes.append("Dönüş uçuşunun saati kaynakta bulunamadı.")
    return [full if o.id == chosen.id else o for o in offers]


def odd_hours(flight: Offer | None) -> list[str]:
    """Gece yarısı inen ya da sabaha karşı dönen uçuş için uyarı cümleleri."""
    def hour(key: str) -> tuple[int, str] | None:
        value = (flight.details.get(key) or "") if flight else ""
        return (int(value[11:13]), value[11:16]) if len(value) >= 16 else None

    warnings = []
    start, end = ((flight.details.get(k) or "")[:10] for k in ("depart", "arrive")) if flight else ("", "")
    if start and end > start:
        warnings.append("Gidiş uçuşu ertesi gün iniyor: ilk gece yolda geçiyor, otel giriş tarihini buna göre ayarla.")
    landing, back = hour("arrive"), hour("return_depart")
    if landing and (landing[0] >= 23 or landing[0] < 6):
        warnings.append(f"Gidiş uçuşu gece iniyor ({landing[1]}): şehre ulaşımı ve otele giriş saatini kontrol et.")
    if back and back[0] < 8:
        warnings.append(f"Dönüş uçuşu sabah erken ({back[1]}): gece havalimanına gitmen gerekecek.")
    return warnings


NEAR_KM = 2.5


def hotels_near(offers: list[Offer], lat: float, lon: float, limit: float | None) -> list[Offer]:
    """Noktaya NEAR_KM içinde ve (sınır verildiyse) en ucuz uçuşla birlikte sınıra sığan oteller."""
    rates = json.loads(COSTS.read_text(encoding="utf-8"))["rates_to_try"]
    flight = min((to_try(o, rates) for o in offers if o.kind == "flight"), default=0)
    found = []
    for o in offers:
        if o.kind != "hotel" or o.details.get("lat") is None:
            continue
        if distance_km(lat, lon, o.details["lat"], o.details["lon"]) > NEAR_KM:
            continue
        if limit is None or flight + to_try(o, rates) <= limit:
            found.append(o)
    return found


# ---------- Teklif kaynağı: mock | live -> cache -> snapshot ----------

def load_offers(request: TripRequest, notes: list[str] | None = None) -> list[Offer]:
    notes = [] if notes is None else notes
    if os.environ.get("MODE", "live") != "live":
        return _read_offers(EXAMPLE)
    try:
        from backend.tools import serpapi
        offers = serpapi.fetch_offers(request)   # önce önbellek, yoksa canlı API
        if {o.kind for o in offers} == {"flight", "hotel"}:
            return offers
        notes.append("Canlı aramada uçuş ya da otel bulunamadı; kayıtlı veri kullanıldı.")
    except Exception as error:   # sebebi sessizce yutma: akışta görünsün
        notes.append(f"Canlı fiyat alınamadı ({type(error).__name__}: {str(error)[:120]}); "
                     "kayıtlı veri kullanıldı.")
    return load_snapshot(request, notes)


def load_snapshot(request: TripRequest, notes: list[str] | None = None) -> list[Offer]:
    """Kayıtlı teklifler. Fiyatlar istenen gece/kişi sayısına ölçeklenir; uyuşmazlıklar nota yazılır."""
    city = request.destination
    path = SNAPSHOT_DIR / f"offers_{CITY_SLUG.get(city, city)}.json"
    if not path.exists():
        raise RuntimeError(f"{city} için şu an uçuş ve otel sonucu alınamadı; bu şehrin kayıtlı yedek verisi yok")
    raw = json.loads(path.read_text(encoding="utf-8"))
    meta = raw.get("_meta") or {}
    nights_factor = request.nights / meta["nights"] if meta.get("nights") else 1
    travelers_factor = request.travelers / meta["travelers"] if meta.get("travelers") else 1

    offers = []
    for offer in (Offer(**item) for item in raw["offers"]):
        update = {"source": offer.source.model_copy(update={"mode": "snapshot"})}
        if offer.kind == "hotel" and nights_factor != 1:   # otel fiyatı tüm geceler için toplam
            update["price"] = round(offer.price * nights_factor, 2)
            update["title"] = re.sub(r"\(\d+ gece\)", f"({request.nights} gece)", offer.title)
        if offer.kind == "flight" and travelers_factor != 1:   # uçuş fiyatı tüm yolcular için toplam
            update["price"] = round(offer.price * travelers_factor, 2)
        offers.append(offer.model_copy(update=update))

    if meta and notes is not None:
        origin = meta.get("origin")
        text = (f"Kayıtlı veri: {ORIGIN_NAMES.get(origin, origin)} çıkışlı, {meta.get('start_date')}, "
                f"{meta.get('nights')} gece, {meta.get('travelers')} kişi.")
        if nights_factor != 1 or travelers_factor != 1:
            text += " Fiyatlar istenen gece ve kişi sayısına göre ölçeklendi, tahminidir."
        if origin and origin != request.origin:
            text += (f" Uçuşlar {ORIGIN_NAMES.get(origin, origin)} çıkışlı; "
                     f"{ORIGIN_NAMES.get(request.origin, request.origin)} için canlı veri gerekir.")
        if meta.get("start_date") and meta["start_date"] != request.start_date.isoformat():
            text += " Uçuş tarihleri kayıtlı veriye aittir."
        notes.append(text)
    return offers


def _read_offers(path: Path) -> list[Offer]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [Offer(**item) for item in raw["offers"]]


# ---------- Seçim: LLM (yalnızca id) -> geçersizse kural ----------

def select(request: TripRequest, offers: list[Offer], feedback: Feedback | None,
           notes: list[str] | None = None) -> list[str]:
    notes = [] if notes is None else notes
    config = json.loads(COSTS.read_text(encoding="utf-8"))
    rates = config["rates_to_try"]
    limit = feedback.max_total_try if feedback else None
    money = limit if limit is not None else flight_hotel_budget(request, config)
    flights, hotels = candidates(offers, money, rates)
    if not flights or not hotels:
        raise RuntimeError("Uçuş ya da otel teklifi yok")

    if os.environ.get("MODE", "live") == "live" and os.environ.get("LLM_MODEL"):
        guide = None if feedback else flight_hotel_budget(request, config)
        style = spending_style(request, flights, hotels, money, rates)
        chosen, reason, problem = _llm_select(request, flights, hotels, feedback, rates, limit, guide, style)
        if chosen:
            total = sum(to_try(o, rates) for o in offers if o.id in chosen)
            if guide is not None and total > guide:
                # LLM'in "bütçeye uygun" gibi gerekçesi yanlış olur; doğrusunu kod yazar.
                notes.append("Seçilen uçuş ve otel, bütçeden günlük harcamalar düşülünce kalan tutarı aşıyor.")
            elif reason and true_claims(reason, request, [o for o in offers if o.id in chosen]):
                notes.append(f"Gerekçe: {reason}")
            return chosen
        notes.append(f"LLM seçimi kullanılamadı ({problem}); kurala göre seçildi.")
    return rule_select(flights, hotels, feedback, rates, limit)


def true_claims(text: str, request: TripRequest, chosen: list[Offer]) -> bool:
    """LLM'in "direkt uçuş" ve "merkezi otel" iddiaları verilerle tutuyor mu?"""
    lower = text.lower()
    for offer in chosen:
        if offer.kind == "flight" and re.search(r"\bdirekt\b", lower) and offer.details.get("stops") != 0:
            return False
        if offer.kind == "hotel" and "merkez" in lower and "uzak" not in lower:
            km = center_km(request.destination, offer)
            if km is not None and km > 2.5:   # konum bilinmiyorsa çürütülemez
                return False
    return True


def center_km(city: str, offer: Offer) -> float | None:
    """Otelin şehir merkezine kuş uçuşu uzaklığı."""
    if offer.kind != "hotel" or offer.details.get("lat") is None or city not in cities.all_cities():
        return None
    lat, lon = cities.center(city)
    return round(distance_km(lat, lon, offer.details["lat"], offer.details["lon"]), 1)


def flight_hotel_budget(request: TripRequest, config: dict) -> float | None:
    """Bütçeden günlük harcama düşülünce uçuş + otele kalan yaklaşık tutar (LLM'e yol göstermek için).

    Kesin hesap Bütçe Denetçisi'nde; burada dosyadaki kurla kaba bir tahmin yeterli.
    """
    cost = cities.daily_cost(request.destination, config)
    if not cost:
        return None
    daily = cost[0] * config["rates_to_try"][cost[1]]
    left = request.budget_try - daily * (request.nights + 1) * request.travelers
    return round(left, 2) if left > 0 else None


def candidates(offers: list[Offer], money: float | None, rates: dict) -> tuple[list[Offer], list[Offer]]:
    """Bütçeye göre aday listesi: para yetiyorsa iyi seçenekler de görünür, her zaman en ucuzlar da."""
    flights = sorted((o for o in offers if o.kind == "flight"), key=lambda o: o.price)
    hotels = sorted((o for o in offers if o.kind == "hotel"), key=lambda o: o.price)
    if not flights or not hotels or money is None:
        return flights[:MAX_OPTIONS], hotels[:MAX_OPTIONS]

    def shortlist(group, other_min, rank):
        within = [o for o in group if to_try(o, rates) + other_min <= money]
        best = sorted(within, key=rank)[:MAX_OPTIONS - 3]
        return best + [o for o in group[:3] if o not in best]

    return (shortlist(flights, to_try(hotels[0], rates),
                      lambda o: (o.details.get("stops") or 0, flight_minutes(o) or 1e9, o.price)),
            shortlist(hotels, to_try(flights[0], rates),
                      lambda o: (-(o.details.get("rating") or 0), -o.price)))


def spending_style(request: TripRequest, flights: list[Offer], hotels: list[Offer],
                   money: float | None, rates: dict) -> str:
    """LLM'e nasıl harcayacağını söyler; aynı şehirde farklı bütçe farklı plan vermeli."""
    wishes = fold(request.wishes)
    if money is None:
        return "Bütçe dar: en uygun fiyatlı seçenekleri tercih et."
    cheapest = to_try(min(flights, key=lambda o: o.price), rates) + to_try(min(hotels, key=lambda o: o.price), rates)
    if any(w in wishes for w in ("luks", "luxury", "konforlu", "yildiz")) or money >= 2.5 * cheapest:
        return ("Bütçe bol: en ucuzu SEÇME. Para yettiği sürece en yüksek puanlı, merkezi ve kaliteli (daha pahalı) "
                "oteli ve direkt ya da en kısa uçuşu seç.")
    if money >= 1.4 * cheapest:
        return "Bütçe orta: fiyatı makul, puanı yüksek ve merkezi oteli, kısa uçuşu seç; en ucuza mecbur değilsin."
    return "Bütçe dar: en uygun fiyatlı seçenekleri tercih et."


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

def _llm_select(request, flights, hotels, feedback, rates, limit, guide=None, style=""):
    """LLM'den id seçimi ister. (id'ler, gerekçe, sorun) döner; geçersizse id'ler None."""
    def brief(o: Offer) -> dict:
        data = {"id": o.id, "title": o.title, "total_try": round(to_try(o, rates)),
                **{k: v for k, v in o.details.items() if v is not None}}
        km = center_km(request.destination, o)
        if km is not None:
            data["km_to_center"] = km
        return data

    user = {
        "trip": {"origin": request.origin, "destination": request.destination,
                 "nights": request.nights, "travelers": request.travelers,
                 "budget_try": request.budget_try, "interests": request.interests,
                 "user_wishes": request.wishes},
        "spending_style": style,
        "flights": [brief(o) for o in flights],
        "hotels": [brief(o) for o in hotels],
    }
    if guide is not None:
        user["flight_plus_hotel_budget_try"] = guide
    if feedback:
        user["auditor_instruction"] = feedback.instruction
        if limit is not None:
            user["max_flight_plus_hotel_try"] = limit
    try:
        from backend.llm import ask_json
        answer = ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))
    except Exception:
        return None, None, "yapay zekâ servisi cevap vermedi"
    by_id = {o.id: o for o in flights + hotels}
    f, h = by_id.get(answer.get("flight_id")), by_id.get(answer.get("hotel_id"))
    if not f or not h or f.kind != "flight" or h.kind != "hotel":
        return None, None, "listede olmayan ya da yanlış türde id"
    if limit is not None and to_try(f, rates) + to_try(h, rates) > limit:
        return None, None, "denetçinin sınırını aştı"
    reason = answer.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 200 \
            or any(c.isdigit() for c in reason):   # LLM sayı üretmez
        reason = None
    return [f.id, h.id], reason and reason.strip(), None
