"""YİĞİTHAN — Ulaşım & Konaklama: teklif arar, birer uçuş ve otel seçer."""
import json
import os
import re
from datetime import datetime
from pathlib import Path
from statistics import median

from backend import cities
from backend.contracts import Feedback, Offer, Source, TripRequest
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
TRANSPORT = ("flight", "road")   # gidiş-dönüş ulaşım seçenekleri
SCREEN_ONLY = ("logo", "image")   # yalnızca ekran için; yapay zekâya gönderilmez
FAR_AIRPORT_KM = 40             # havalimanı bundan uzaksa oraya gidiş ayrıca söylenir
# Kullanıcı isteğinde aranan kökler (Türkçe ve İngilizce, fold() sonrası yazımla)
DIRECT_WORDS = ("direk", "aktarmasiz", "direct", "nonstop", "non stop")
LUXURY_WORDS = ("luks", "luxur", "konforlu", "comfortable", "yildiz", "star hotel", "stars")

SYSTEM_PROMPT = """You are the flight and hotel selector of a travel agent.
You will be given trip information and flight/hotel offers. Choose exactly one flight and one hotel.
- Use ONLY ids from the list.
- "spending_style" tells you how to spend; follow it. "user_wishes" is the user's request; fulfil it if possible.
- In the reason, rely only on the given data: to say "direct" stops must be 0, to say "central" km_to_center must be 2 or less.
- If prices are close, choose the flight that is shorter and does not arrive at midnight.
- The flight + hotel total (total_try) must stay below "flight_plus_hotel_budget_try" or "max_flight_plus_hotel_try" if given; among the options that fit, prefer a high rating, few stops and a location that suits the interests.
- If "auditor_instruction" is present, it is the budget auditor's instruction; follow it.
- If the only transport offer is "By road", return its id as flight_id and do not talk about flights.
- Do not write prices, amounts or any other number in the reason.
Your answer must be this JSON: {"flight_id": "...", "hotel_id": "...", "reason": "short English reason"}"""


HOTEL_SHARE = 0.2     # büyük bütçede aranan en düşük gecelik fiyat: bütçenin bu payı / gece sayısı


def more_hotels(request: TripRequest, offers: list[Offer], notes: list[str]) -> list[Offer]:
    """Büyük bütçede üst sınıf otelleri listeye ekler; arama olmazsa eldekiyle devam eder."""
    if os.environ.get("MODE", "live") != "live" or not cities.lavish(request):
        return offers
    try:
        from backend.tools import serpapi
        rate = json.loads(COSTS.read_text(encoding="utf-8"))["rates_to_try"]["EUR"]
        night_eur = int(request.budget_try * HOTEL_SHARE / request.nights / rate)
        return offers + serpapi.premium_hotels(request, offers, night_eur)
    except Exception as error:
        notes.append(f"Could not search upscale stays ({type(error).__name__}).")
        return offers


def run(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str]]:
    """(bulunan teklifler, seçilen id'ler) döner."""
    offers, selected, _ = plan(request, feedback)
    return offers, selected


def plan(request: TripRequest, feedback: Feedback | None) -> tuple[list[Offer], list[str], list[str]]:
    """(teklifler, seçilen id'ler, ajan akışına yazılacak notlar) döner. Orkestratör bunu çağırır."""
    notes: list[str] = []
    offers = more_hotels(request, load_offers(request, notes), notes)
    pool = offers
    if feedback and feedback.near_lat is not None:   # aktivite ajanı daha merkezi otel istiyor
        near = hotels_near(offers, feedback.near_lat, feedback.near_lon, feedback.max_total_try)
        if near:
            pool = [o for o in offers if o.kind in TRANSPORT] + near
        else:
            notes.append("I could not find a more central hotel that fits the budget.")
    wishes_direct = any(word in fold(request.wishes) for word in DIRECT_WORDS)
    road = next((o for o in offers if o.kind == "road"), None)
    if road:
        notes.append(road_note(request, road))
    if wishes_direct and not road and not any(o.kind == "flight" and o.details.get("stops") == 0 for o in pool):
        notes.append("I could not find a direct flight for this date and route; I chose the shortest one with a stop.")
    selected = select(request, sensible(pool, notes), feedback, notes)
    if any(o.id in selected and o.details.get("cabin") == "business" for o in offers):
        notes.append("Your budget is large, so you fly business class.")
    offers = add_return(request, offers, selected, notes)
    if not road:
        for extra in transfers(request, next((o for o in offers if o.id in selected and o.kind == "flight"), None)):
            offers.append(extra)
            selected = [*selected, extra.id]
            notes.append(transfer_note(request, extra))
    return offers, selected, notes


def road_offer(request: TripRequest) -> Offer:
    """Karayoluyla gidiş-dönüş. Süre ve hat haritadan gelir; bilet fiyatı için gerçek bir kaynak yok, 0 yazılır."""
    start, end = cities.origin_entry(request.origin), cities.all_cities()[request.destination]
    a, b = (start["lat"], start["lon"]), (end["lat"], end["lon"])
    try:
        from backend.tools import directions
        found = directions.transit(a, b)
    except Exception:
        found = {}
    from backend.tools import directions
    url = directions.maps_url(a, b, "transit" if found.get("lines") else "driving")
    bus = cities.bus_link(cities.origin_label(request.origin), request.destination)
    title = f"By road {cities.origin_label(request.origin)} → {cities.label(request.destination)}"
    return Offer(id="R1", kind="road", title=title, price=0, currency="TRY",
                 details={"drive_minutes": found.get("drive_minutes"), "transit_minutes": found.get("transit_minutes"),
                          "lines": found.get("lines", []), "maps_url": url, "bus_url": bus},
                 source=Source(provider="serpapi", url=url, fetched_at=datetime.now(), mode="live"))


def _hours(minutes: int) -> str:
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


def road_note(request: TripRequest, road: Offer) -> str:
    times = [f"about {_hours(road.details[key])} by {word}" for key, word in
             (("drive_minutes", "car"), ("transit_minutes", "public transport")) if road.details.get(key)]
    text = (f"{cities.label(request.destination)} is reached by road from {cities.origin_label(request.origin)}"
            + (f": {' or '.join(times)} each way." if times else "."))
    return text + " The bus or car fare is not included."


def _transfer(offer_id: str, title: str, start: tuple, end: tuple, bus_url: str | None, why: str) -> Offer:
    from backend.tools import directions
    try:
        found = directions.transit(start, end)
    except Exception:
        found = {}
    url = directions.maps_url(start, end, "transit" if found.get("lines") else "driving")
    return Offer(id=offer_id, kind="transfer", title=title, price=0, currency="TRY",
                 details={"drive_minutes": found.get("drive_minutes"), "transit_minutes": found.get("transit_minutes"),
                          "transit_walk_minutes": found.get("transit_walk_minutes"),
                          "lines": found.get("lines", []), "maps_url": url, "bus_url": bus_url, "why": why},
                 source=Source(provider="serpapi", url=url, fetched_at=datetime.now(), mode="live"))


def transfers(request: TripRequest, flight: Offer | None) -> list[Offer]:
    """Havalimanı uzaktaysa (ya da uçuş başka havalimanından kalkıyorsa) oraya ve oradan gidiş."""
    found = re.search(r"\b([A-Z]{3})→([A-Z]{3})\b", flight.title) if flight else None
    if os.environ.get("MODE", "live") != "live" or not found or flight.source.mode == "snapshot":
        return []
    result = []
    start_code, end_code = found.groups()
    entry, target = cities.origin_entry(request.origin), cities.airport_point(start_code)
    other = start_code not in entry["airports"]
    if target and (other or entry["airport_km"] > FAR_AIRPORT_KM):
        here = cities.origin_label(request.origin)
        why = (f"no flight was found from the airport near {here}" if other else f"{here} has no airport of its own")
        bus = cities.bus_link(here, cities.nearest_province(target))
        result.append(_transfer("T1", f"{here} → {start_code} airport", (entry["lat"], entry["lon"]), target, bus, why))
    city, landing = cities.all_cities()[request.destination], cities.airport_point(end_code)
    if landing and distance_km(*landing, city["lat"], city["lon"]) > FAR_AIRPORT_KM:
        name = cities.label(request.destination)
        bus = cities.bus_link(cities.nearest_province(landing), name) if city.get("country") == "TR" else None
        why = (f"the airport is outside {name}" if end_code in cities.airports(request.destination)
               else f"no flight was found to the airport nearest {name}")
        result.append(_transfer("T2", f"{end_code} airport → {name}", landing, (city["lat"], city["lon"]), bus, why))
    return result


def transfer_note(request: TripRequest, transfer: Offer) -> str:
    details = transfer.details
    drive, lines, walk = (details.get(key) for key in ("drive_minutes", "lines", "transit_walk_minutes"))
    away = f", about {_hours(drive)} by car" if drive else ""
    if lines:
        walking = f" ({_hours(walk)} of it walking, a taxi for the last part is easier)" if (walk or 0) > 30 else ""
        ride = f"By public transport it takes about {_hours(details['transit_minutes'])}{walking}: {lines[0]}."
    else:
        ride = "I found no public transport line for this stretch."
    return (f"I added a transfer to the plan because {details['why']}: {transfer.title}{away}. {ride} "
            "The fare is not included.")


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
    flights = [o for o in offers if o.kind in TRANSPORT]
    hotels = [o for o in offers if o.kind == "hotel"]
    times = {o.id: flight_minutes(o) for o in flights}
    known = [m for m in times.values() if m]
    if known:
        good = [o for o in flights if not times[o.id] or times[o.id] <= min(known) + EXTRA_MINUTES]
        if len(good) < len(flights):
            notes.append("I removed flights with very long layovers.")
        flights = good
    if len(hotels) >= 5:
        floor = median(o.price for o in hotels) * CHEAP_OUTLIER
        good = [o for o in hotels if o.price >= floor]
        if len(good) < len(hotels):
            notes.append("I removed stays whose price looks too low to be real.")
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
        notes.append(f"Could not get the return flight ({type(error).__name__}); the round-trip price still applies.")
        return offers
    back = full.details.get("return_depart")
    if back:
        notes.append(f"Return flight departs {back[8:10]}.{back[5:7]} at {back[11:16]}.")
    else:
        notes.append("The return flight time was not found in the source.")
    return [full if o.id == chosen.id else o for o in offers]


def odd_hours(flight: Offer | None) -> list[str]:
    """Gece yarısı inen ya da sabaha karşı dönen uçuş için uyarı cümleleri."""
    def hour(key: str) -> tuple[int, str] | None:
        value = (flight.details.get(key) or "") if flight else ""
        return (int(value[11:13]), value[11:16]) if len(value) >= 16 else None

    warnings = []
    start, end = ((flight.details.get(k) or "")[:10] for k in ("depart", "arrive")) if flight else ("", "")
    if start and end > start:
        warnings.append("The outbound flight lands the next day: the first night is spent traveling, adjust the hotel check-in date.")
    landing, back = hour("arrive"), hour("return_depart")
    if landing and (landing[0] >= 23 or landing[0] < 6):
        warnings.append(f"The outbound flight lands at night ({landing[1]}): check transport to the city and hotel check-in time.")
    if back and back[0] < 8:
        warnings.append(f"The return flight is early in the morning ({back[1]}): you will need to go to the airport at night.")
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
    home_trip = cities.all_cities().get(request.destination, {}).get("country") == "TR"
    try:
        from backend.tools import serpapi
        road_km = cities.LAVISH_ROAD_KM if cities.lavish(request) else cities.ROAD_KM
        if cities.by_road(request.origin, request.destination, request.wishes, road_km):
            return [road_offer(request), *serpapi.fetch_hotels(request)]
        offers = serpapi.fetch_offers(request)   # önce önbellek, yoksa canlı API
        if home_trip and "flight" not in {o.kind for o in offers}:   # yurt içinde uçuş yoksa karayolu
            notes.append("I found no flight for this route, so you travel by road.")
            return [road_offer(request), *(o for o in offers if o.kind == "hotel")]
        if {o.kind for o in offers} == {"flight", "hotel"}:
            return offers
        notes.append("No flight or hotel found in the live search; recorded data was used.")
    except Exception as error:   # sebebi sessizce yutma: akışta görünsün
        notes.append(f"Live prices could not be fetched ({type(error).__name__}: {str(error)[:120]}); "
                     "recorded data was used.")
    return load_snapshot(request, notes)


def load_snapshot(request: TripRequest, notes: list[str] | None = None) -> list[Offer]:
    """Kayıtlı teklifler. Fiyatlar istenen gece/kişi sayısına ölçeklenir; uyuşmazlıklar nota yazılır."""
    city = request.destination
    path = SNAPSHOT_DIR / f"offers_{CITY_SLUG.get(city, city)}.json"
    if not path.exists():
        raise RuntimeError(f"Could not get flight and hotel results for {cities.label(city)} right now; this city has no recorded backup data")
    raw = json.loads(path.read_text(encoding="utf-8"))
    meta = raw.get("_meta") or {}
    nights_factor = request.nights / meta["nights"] if meta.get("nights") else 1
    travelers_factor = request.travelers / meta["travelers"] if meta.get("travelers") else 1

    offers = []
    for offer in (Offer(**item) for item in raw["offers"]):
        update = {"source": offer.source.model_copy(update={"mode": "snapshot"})}
        if offer.kind == "hotel" and nights_factor != 1:   # otel fiyatı tüm geceler için toplam
            update["price"] = round(offer.price * nights_factor, 2)
            update["title"] = re.sub(r"\(\d+ (?:gece|nights?)\)", f"({request.nights} nights)", offer.title)
        if offer.kind == "flight" and travelers_factor != 1:   # uçuş fiyatı tüm yolcular için toplam
            update["price"] = round(offer.price * travelers_factor, 2)
        offers.append(offer.model_copy(update=update))

    if meta and notes is not None:
        origin = meta.get("origin")
        text = (f"Recorded data: departing from {cities.origin_label(origin)}, {meta.get('start_date')}, "
                f"{meta.get('nights')} nights, {meta.get('travelers')} traveler(s).")
        if nights_factor != 1 or travelers_factor != 1:
            text += " Prices were scaled to the requested nights and travelers and are estimates."
        if origin and origin != request.origin:
            text += (f" Flights depart from {cities.origin_label(origin)}; "
                     f"live data is needed for {cities.origin_label(request.origin)}.")
        if meta.get("start_date") and meta["start_date"] != request.start_date.isoformat():
            text += " Flight dates belong to the recorded data."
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
        raise RuntimeError("No flight or hotel offer")

    if cities.lavish(request) and limit is None:
        # büyük bütçe: puanı yüksek konaklamaların en pahalısı (kalan paraya sığan)
        good = [o for o in offers if o.kind == "hotel" and (o.details.get("rating") or 0) >= 4.5
                and (o.details.get("reviews") or 0) >= 20
                and (money is None or to_try(flights[0], rates) + to_try(o, rates) <= money)]
        if good:
            stay = max(good, key=lambda o: o.price)
            # ilk gün boş kalmasın: gece uçuşu değil, öğleden sonra ineni; sonra az aktarma ve kısa süre
            flight = min(flights, key=lambda o: (len(odd_hours(o)), (o.details.get("arrive") or "")[11:] > "16:00",
                                                 o.details.get("stops") or 0, flight_minutes(o) or 1e9))
            notes.append(f"Your budget is large, so I picked the most expensive highly rated stay: {stay.title}.")
            return [flight.id, stay.id]

    if os.environ.get("MODE", "live") == "live" and os.environ.get("LLM_MODEL"):
        guide = None if feedback else flight_hotel_budget(request, config)
        style = spending_style(request, flights, hotels, money, rates)
        chosen, reason, problem = _llm_select(request, flights, hotels, feedback, rates, limit, guide, style)
        if chosen:
            chosen = cheaper_twin(request, chosen, flights, notes)
            total = sum(to_try(o, rates) for o in offers if o.id in chosen)
            if guide is not None and total > guide:
                # LLM'in "bütçeye uygun" gibi gerekçesi yanlış olur; doğrusunu kod yazar.
                notes.append("The chosen flight and hotel exceed what is left of the budget after daily spending.")
            elif reason and true_claims(reason, request, [o for o in offers if o.id in chosen]):
                notes.append(f"Reason: {reason}")
            return chosen
        notes.append(f"The LLM selection could not be used ({problem}); chose by rule.")
    return rule_select(flights, hotels, feedback, rates, limit)


def cheaper_twin(request: TripRequest, chosen: list[str], flights: list[Offer], notes: list[str]) -> list[str]:
    """Seçilen uçuştan daha ucuz olup aktarması, süresi ve saatleri daha kötü olmayan uçuş varsa onu alır.
    Kullanıcı bir havayolu istediyse karışmaz."""
    picked = next((o for o in flights if o.id in chosen), None)
    wishes = fold(request.wishes)
    airlines = {fold(part) for o in flights for part in (o.details.get("airline") or "").split(",") if part.strip()}
    if not picked or not flight_minutes(picked) or any(name in wishes for name in airlines | {"thy"}):
        return chosen
    better = [o for o in flights
              if o.price < picked.price and (o.details.get("stops") or 0) <= (picked.details.get("stops") or 0)
              and (flight_minutes(o) or 1e9) <= flight_minutes(picked) and len(odd_hours(o)) <= len(odd_hours(picked))]
    if not better:
        return chosen
    best = min(better, key=lambda o: o.price)
    notes.append("I switched to a cheaper flight that is just as good: no more stops and not longer.")
    return [best.id if i == picked.id else i for i in chosen]


def true_claims(text: str, request: TripRequest, chosen: list[Offer]) -> bool:
    """LLM'in "direkt uçuş" ve "merkezi otel" iddiaları verilerle tutuyor mu?"""
    lower = text.lower()
    for offer in chosen:
        if offer.kind == "road" and re.search(r"\b(?:flight|plane|fly)\w*", lower):
            return False
        if offer.kind == "flight" and re.search(r"\b(?:direct|direkt)\b", lower) and offer.details.get("stops") != 0:
            return False
        if offer.kind == "hotel" and ("central" in lower or "center" in lower or "merkez" in lower) and not re.search(r"\bfar\b", lower) and "uzak" not in lower:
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
    left = request.budget_try - daily * cities.daily_factor(request) * (request.nights + 1) * request.travelers
    return round(left, 2) if left > 0 else None


def candidates(offers: list[Offer], money: float | None, rates: dict) -> tuple[list[Offer], list[Offer]]:
    """Bütçeye göre aday listesi: para yetiyorsa iyi seçenekler de görünür, her zaman en ucuzlar da."""
    flights = sorted((o for o in offers if o.kind in TRANSPORT), key=lambda o: o.price)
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
        return "Budget is tight: prefer the best-priced options."
    cheapest = to_try(min(flights, key=lambda o: o.price), rates) + to_try(min(hotels, key=lambda o: o.price), rates)
    if any(w in wishes for w in LUXURY_WORDS) or money >= 2.5 * cheapest:
        return ("Budget is generous: do NOT pick the cheapest. As long as the money lasts, pick the highest-rated, central, "
                "good-quality (more expensive) hotel and a direct or the shortest flight.")
    if money >= 1.4 * cheapest:
        return "Budget is medium: pick a reasonably priced, highly rated, central hotel and a short flight; you do not have to take the cheapest."
    return "Budget is tight: prefer the best-priced options."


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
                **{k: v for k, v in o.details.items() if v is not None and k not in SCREEN_ONLY}}
        km = center_km(request.destination, o)
        if km is not None:
            data["km_to_center"] = km
        return data

    user = {
        "trip": {"origin": cities.origin_label(request.origin), "destination": cities.label(request.destination),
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
        return None, None, "the AI service did not respond"
    by_id = {o.id: o for o in flights + hotels}
    f, h = by_id.get(answer.get("flight_id")), by_id.get(answer.get("hotel_id"))
    if not f or not h or f.kind not in TRANSPORT or h.kind != "hotel":
        return None, None, "an id that is not in the list or has the wrong type"
    if limit is not None and to_try(f, rates) + to_try(h, rates) > limit:
        return None, None, "it exceeded the auditor's limit"
    reason = answer.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 200 \
            or any(c.isdigit() for c in reason):   # LLM sayı üretmez
        reason = None
    return [f.id, h.id], reason and reason.strip(), None
