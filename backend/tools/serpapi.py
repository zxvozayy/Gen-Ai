"""YİĞİTHAN — SerpApi istemcisi (Google Flights, Google Hotels) ve Offer dönüştürücüleri.

Doküman: https://serpapi.com/google-flights-api , https://serpapi.com/google-hotels-api
Gerçek cevapla doğrulandı (ESB->Roma, 15-19 Ocak 2027, 12 Aralık 2026):
  - Uçuş `price` GİDİŞ-DÖNÜŞ toplamıdır (`type: "Round trip"`; departure_token ile alınan
    dönüş cevabında da aynı fiyat çıkıyor).
  - Uçuş `price` TÜM YOLCULAR içindir (1 yolcu 233 EUR, 2 yolcu 465 EUR).
  - İlk cevapta yalnızca gidiş bacakları var; dönüş saatleri için ek arama gerekir.
  - Otel `total_rate` TÜM GECELER içindir (gecelik 75 x 4 gece ~ toplam 302).
  - Otel `properties[]` içinde `address` yok; `gps_coordinates` ve `link` var.
    Kiralık evlerde (`type: "vacation rental"`) check_in_time ve overall_rating boş olabilir.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from backend import cities
from backend.contracts import Offer, Source, TripRequest
from backend.tools import cache
from backend.tools.route import distance_km

ENDPOINT = "https://serpapi.com/search"
CURRENCY = "EUR"


def flight_params(request: TripRequest) -> dict:
    return_date = request.start_date + timedelta(days=request.nights)
    return {
        "engine": "google_flights",
        "departure_id": cities.origin_airports(request.origin),
        "arrival_id": ",".join(cities.airports(request.destination)),
        "outbound_date": request.start_date.isoformat(),
        "return_date": return_date.isoformat(),
        "type": "1",            # gidiş-dönüş
        "travel_class": "3" if cities.lavish(request) else "1",   # 1 ekonomi, 3 business (büyük bütçe)
        "adults": str(request.travelers),
        "currency": CURRENCY,
        "hl": "en",
        "gl": "tr",
    }


def hotel_params(request: TripRequest) -> dict:
    check_out = request.start_date + timedelta(days=request.nights)
    return {
        "engine": "google_hotels",
        "q": cities.hotel_query(request.destination),
        "check_in_date": request.start_date.isoformat(),
        "check_out_date": check_out.isoformat(),
        "adults": str(request.travelers),
        "currency": CURRENCY,
        "hl": "en",
        "gl": "tr",
    }


# Yedek hesaplar: ilk anahtarın kotası dolunca (ya da anahtar geçersizse) sıradakine geçilir.
KEY_VARS = ["SERPAPI_KEY"] + [f"SERPAPI_KEY_{n}" for n in range(2, 11)]
# Doküman (serpapi.com/api-status-and-error-codes): 401 geçersiz anahtar, 403 hesap yetkisiz,
# 429 arama hakkı bitti ya da saatlik sınır. Bunlarda başka hesap işe yarar.
SWITCH_KEY_STATUSES = {401, 403, 429}


def api_keys() -> list[str]:
    """.env'de dolu olan SerpApi anahtarları, sırayla."""
    return [key for var in KEY_VARS if (key := os.environ.get(var, "").strip())]


def _request_with_fallback_keys(params: dict, timeout: int) -> dict:
    """Anahtarları sırayla dener. Hata mesajlarına anahtar yazılmaz."""
    keys = api_keys()
    if not keys:
        raise RuntimeError("SERPAPI_KEY is not set")
    problems = []
    for number, key in enumerate(keys, start=1):
        url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": key})
        req = urllib.request.Request(url, headers={"User-Agent": "budgetroute/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                response = json.load(resp)
        except urllib.error.HTTPError as error:
            if error.code not in SWITCH_KEY_STATUSES:
                raise RuntimeError(f"SerpApi HTTP {error.code}") from None
            problems.append(f"account {number}: HTTP {error.code} {_error_text(error)}".strip())
            continue   # sıradaki hesaba geç
        if "error" in response:   # ör. "sonuç yok": başka hesap da aynı cevabı alır
            raise RuntimeError(f"SerpApi error: {response['error']}")
        return response
    raise RuntimeError("All SerpApi accounts are unavailable (" + "; ".join(problems) + ")")


def _error_text(error: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(error.read()).get("error", ""))[:100]
    except Exception:
        return ""


def search(params: dict, timeout: int = 30) -> tuple[dict, datetime, str]:
    """Önce önbellek, yoksa canlı API. (cevap, alınma zamanı, mode) döner.

    mode: "cache" ya da "live". Hata olursa istisna fırlatır; yedeği çağıran yapar.
    """
    cached = cache.get("serpapi", params)
    if cached:
        response, fetched_at = cached
        return response, fetched_at, "cache"

    response = _request_with_fallback_keys(params, timeout)
    fetched_at = cache.put("serpapi", params, response)
    return response, fetched_at, "live"


def _source(raw: dict, url_key: str, fetched_at: datetime, mode: str) -> Source:
    url = raw.get("search_metadata", {}).get(url_key)
    return Source(provider="serpapi", url=url, fetched_at=fetched_at, mode=mode)


def parse_flights(raw: dict, fetched_at: datetime, mode: str) -> list[Offer]:
    """best_flights + other_flights -> Offer listesi (id: F1, F2, ...)."""
    source = _source(raw, "google_flights_url", fetched_at, mode)
    business = str((raw.get("search_parameters") or {}).get("travel_class")) == "3"
    offers = []
    for item in raw.get("best_flights", []) + raw.get("other_flights", []):
        legs = item.get("flights") or []
        price = item.get("price")
        if not legs or price is None:
            continue
        airlines = list(dict.fromkeys(leg.get("airline", "?") for leg in legs))
        stops = len(legs) - 1
        first, last = legs[0], legs[-1]
        route = f"{first['departure_airport']['id']}→{last['arrival_airport']['id']}"
        offers.append(Offer(
            id=f"F{len(offers) + 1}",
            kind="flight",
            title=f"{', '.join(airlines)} {route} ({'direct' if stops == 0 else f'{stops} stop' + ('s' if stops > 1 else '')})",
            price=float(price),   # gidiş-dönüş, tüm yolcular (doğrulandı)
            currency=CURRENCY,
            details={
                "airline": ", ".join(airlines),
                "depart": first["departure_airport"].get("time"),
                "arrive": last["arrival_airport"].get("time"),
                # Dönüş saatleri için departure_token ile ikinci istek gerekir (ek arama hakkı).
                "return_depart": None,
                "return_arrive": None,
                "stops": stops,
                "rating": None,   # Google Flights uçuş puanı vermiyor
                "duration_min": item.get("total_duration"),
                **_route(legs, item),
                **({"cabin": "business"} if business else {}),
            },
            source=source,
        ))
    return offers


def _route(legs: list[dict], item: dict) -> dict:
    """Arayüzün uçuş kartı için: havayolu logosu, kalkış/varış kodu, aktarma yapılan havalimanları."""
    return {"logo": item.get("airline_logo") or legs[0].get("airline_logo"),
            "from_code": legs[0]["departure_airport"].get("id"),
            "to_code": legs[-1]["arrival_airport"].get("id"),
            "via": [leg["arrival_airport"].get("id") for leg in legs[:-1]]}


def _clean(text: str | None) -> str | None:
    """"3:00\u202fPM" gibi saatlerdeki özel boşluğu normal boşluğa çevirir."""
    return text.replace("\u202f", " ") if text else text


def parse_hotels(raw: dict, nights: int, fetched_at: datetime, mode: str) -> list[Offer]:
    """properties[] -> Offer listesi (id: H1, H2, ...). Fiyat tüm konaklama için toplam."""
    source = _source(raw, "google_hotels_url", fetched_at, mode)
    offers = []
    adults = int((raw.get("search_parameters") or {}).get("adults") or 1)
    for item in raw.get("properties", []):
        sleeps = next((int(i.split()[1]) for i in item.get("essential_info") or []
                       if i.startswith("Sleeps ") and i.split()[1].isdigit()), None)
        if sleeps is not None and sleeps < adults:   # bu daireye yolcular sığmıyor
            continue
        total = (item.get("total_rate") or {}).get("extracted_lowest")
        if total is None:
            nightly = (item.get("rate_per_night") or {}).get("extracted_lowest")
            if nightly is None:
                continue
            total = nightly * nights
        gps = item.get("gps_coordinates") or {}
        offers.append(Offer(
            id=f"H{len(offers) + 1}",
            kind="hotel",
            title=f"{item.get('name', 'Hotel')} ({nights} nights)",
            price=float(total),   # tüm geceler (doğrulandı)
            currency=CURRENCY,
            details={
                "rating": item.get("overall_rating"),
                "address": item.get("address"),   # SerpApi şu an vermiyor -> None
                "checkin": _clean(item.get("check_in_time")),
                "checkout": _clean(item.get("check_out_time")),
                "lat": gps.get("latitude"),
                "lon": gps.get("longitude"),
                "image": (item.get("images") or [{}])[0].get("thumbnail"),
                "reviews": item.get("reviews"),
                "stars": item.get("extracted_hotel_class"),
            },
            source=Source(**{**source.model_dump(), "url": item.get("link") or source.url}),
        ))
    return offers


def flight_search(request: TripRequest) -> tuple[dict, datetime, str, dict]:
    """(cevap, zaman, mode, kullanılan parametreler). Boş cevapta sorguyu başka biçimde tekrar sorar.

    Google Flights iki havalimanlı sorgularda ("FCO,CIA") bazı tarihlerde hiç sonuç vermiyor.
    """
    params = flight_params(request)
    single = {**params, "departure_id": params["departure_id"].split(",")[0],
              "arrival_id": params["arrival_id"].split(",")[0]}
    attempts = [params, single, {**params, "deep_search": "true"}]
    hub = cities.hub_airports(request.origin)
    if hub != params["departure_id"]:          # küçük havalimanından uçuş yoksa en yakın büyüğü
        attempts.append({**params, "departure_id": hub})
    other = cities.nearby_airports(request.destination)
    if other:                                  # varışa uçuş yoksa (Pattaya/UTP) yakındaki büyük havalimanı (BKK)
        for start in dict.fromkeys([params["departure_id"], hub]):
            attempts += [{**params, "departure_id": start, "arrival_id": code}
                         for code in dict.fromkeys([other, other.split(",")[0]])]
    if params["travel_class"] != "1":          # business yoksa ekonomi
        attempts += [{**attempt, "travel_class": "1"} for attempt in attempts]
    # Daha önce sonuç veren sorgu önce denensin: dönüş ve satıcı aramaları boş sorguları tekrarlamasın.
    attempts.sort(key=lambda a: (a["travel_class"] != params["travel_class"], cache.get("serpapi", a) is None))
    error = None
    for attempt in attempts:
        try:
            return (*search(attempt), attempt)
        except RuntimeError as failed:
            if "any results" not in str(failed):
                raise
            error = failed
    raise error


def with_return(request: TripRequest, offer: Offer) -> Offer:
    """Seçilen gidiş uçuşunun dönüşünü getirir (1 arama). Fiyat, seçilen gidiş + dönüş toplamıdır."""
    raw, _, _, params = flight_search(request)
    token = next((item.get("departure_token")
                  for item in raw.get("best_flights", []) + raw.get("other_flights", [])
                  if item.get("flights") and item.get("price") == offer.price
                  and item["flights"][0]["departure_airport"].get("time") == offer.details.get("depart")), None)
    if not token:
        return offer
    back, _, _ = search({**params, "departure_token": token})
    options = [i for i in back.get("best_flights", []) + back.get("other_flights", [])
               if i.get("flights") and i.get("price") is not None]
    if not options:
        return offer
    shortest = min(i.get("total_duration") or 0 for i in options)
    best = min((i for i in options if (i.get("total_duration") or 0) <= shortest + 300),
               key=lambda i: (i["price"], i.get("total_duration") or 0))
    legs = best["flights"]
    back_route = _route(legs, best)
    details = {**offer.details,
               "return_depart": legs[0]["departure_airport"].get("time"),
               "return_arrive": legs[-1]["arrival_airport"].get("time"),
               "return_from": back_route["from_code"], "return_to": back_route["to_code"],
               "return_via": back_route["via"], "return_duration_min": best.get("total_duration")}
    return offer.model_copy(update={"price": float(best["price"]), "details": details})


def seller_prices(request: TripRequest, offer: Offer) -> dict | None:
    """Seçilen gidiş-dönüş uçuşunu satan firmaların fiyatları (en fazla 1 yeni arama; gidiş/dönüş önbellekten).

    {"sellers": [(ad, fiyat)], "typical": (alt, üst) | None, "url": Google Flights linki}
    """
    raw, _, _, params = flight_search(request)
    token = next((i.get("departure_token") for i in raw.get("best_flights", []) + raw.get("other_flights", [])
                  if i.get("flights") and i["flights"][0]["departure_airport"].get("time") == offer.details.get("depart")),
                 None)
    if not token:
        return None
    back, _, _ = search({**params, "departure_token": token})
    booking = next((i.get("booking_token") for i in back.get("best_flights", []) + back.get("other_flights", [])
                    if i.get("flights") and i.get("price") == offer.price
                    and i["flights"][0]["departure_airport"].get("time") == offer.details.get("return_depart")), None)
    if not booking:
        return None
    result, _, _ = search({**params, "booking_token": booking})
    sellers = [(o["together"].get("book_with"), float(o["together"]["price"]))
               for o in result.get("booking_options", [])
               if o.get("together", {}).get("price") is not None]
    typical = result.get("price_insights", {}).get("typical_price_range")
    return {"sellers": sellers, "typical": tuple(typical) if typical else None,
            "url": result.get("search_metadata", {}).get("google_flights_url")}


def fetch_hotels(request: TripRequest) -> list[Offer]:
    """Yalnızca otel teklifleri (karayoluyla gidilen gezi)."""
    raw, fetched_at, mode = search(hotel_params(request))
    return parse_hotels(raw, request.nights, fetched_at, mode)


def premium_hotels(request: TripRequest, known: list[Offer], night_eur: int) -> list[Offer]:
    """Büyük bütçe: önce bütçeye yakışan gecelik fiyatın üstü (villalar da gelir), yoksa 5, sonra 4-5 yıldız."""
    names = {o.title for o in known}
    start = max((int(o.id[1:]) for o in known if o.kind == "hotel"), default=0)
    new = []
    for upscale in ({"min_price": str(night_eur)},                                          # gecelik EUR
                    {"hotel_class": "5", "min_price": "300"}, {"hotel_class": "4,5"}):
        try:
            raw, fetched_at, mode = search({**hotel_params(request), **upscale})
        except RuntimeError as error:
            if "any results" not in str(error):
                raise
            continue
        new = [o for o in parse_hotels(raw, request.nights, fetched_at, mode) if o.title not in names]
        if new:
            break
    return [o.model_copy(update={"id": f"H{start + i}"}) for i, o in enumerate(new, 1)]


# Google Maps mekan araması: yalnızca gece mekanı ve restoran; yetişkin eğlencesi türü yerler alınmaz.
VENUE_TYPES = {"nightlife": (r"\b(?:night club|dance club|disco|bar|pub)\b", 4.0, 20),
               "food": (r"restaurant|steak house", 4.4, 100)}
NOT_VENUES = ("adult", "strip", "go-go", "go go", "a-go", "agogo", "gentlemen", "sex", "massage", "host")


def venues(category: str, query: str, lat: float, lon: float) -> list[dict]:
    """Haritadaki puanı yüksek mekanlar (1 arama), şehir rehberindeki mekan biçiminde."""
    raw, fetched_at, mode = search({"engine": "google_maps", "type": "search", "q": query,
                                    "ll": f"@{lat:.4f},{lon:.4f},13z", "hl": "en"})
    types, min_rating, min_reviews = VENUE_TYPES[category]
    found = []
    for item in raw.get("local_results", []):
        gps = item.get("gps_coordinates") or {}
        kinds = " ".join([item.get("title", ""), item.get("type") or "", *(item.get("types") or [])]).lower()
        if (not gps or not re.search(types, (item.get("type") or "").lower()) or any(w in kinds for w in NOT_VENUES)
                or (item.get("rating") or 0) < min_rating or (item.get("reviews") or 0) < min_reviews):
            continue
        url = ("https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(item["title"])
               + f"&query_place_id={item.get('place_id', '')}")
        found.append({"id": f"gm-{item.get('data_id') or item.get('place_id')}", "name": item["title"],
                      "category": category, "lat": gps["latitude"], "lon": gps["longitude"],
                      "rating": item["rating"], "reviews": item["reviews"],
                      "source": {"provider": "serpapi", "url": url, "fetched_at": fetched_at, "mode": mode}})
    km = {p["id"]: distance_km(lat, lon, p["lat"], p["lon"]) for p in found}
    near = [p for p in found if km[p["id"]] <= 5]          # önce yürünebilir çevre, azsa 12 km
    pool = near if len(near) >= 3 else [p for p in found if km[p["id"]] <= 12]
    return sorted(pool, key=lambda p: (p["rating"], p["reviews"]), reverse=True)[:8]


def fetch_offers(request: TripRequest) -> list[Offer]:
    """Canlı (ya da önbellekten) uçuş + otel teklifleri. Hata olursa istisna fırlatır."""
    raw_f, at_f, mode_f, _ = flight_search(request)
    raw_h, at_h, mode_h = search(hotel_params(request))
    return parse_flights(raw_f, at_f, mode_f) + parse_hotels(raw_h, request.nights, at_h, mode_h)
