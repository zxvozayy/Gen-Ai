"""YİĞİTHAN — SerpApi istemcisi (Google Flights, Google Hotels) ve Offer dönüştürücüleri.

Doküman: https://serpapi.com/google-flights-api , https://serpapi.com/google-hotels-api
Dokümanda AÇIK OLMAYAN noktalar (adım 2'de gerçek cevapla doğrulanacak):
  - Uçuş: gidiş-dönüş aramasında ilk cevaptaki `price` toplam gidiş-dönüş fiyatı mı?
    (Doküman: dönüş uçuşları için `departure_token` ile ikinci istek gerekir.)
  - Uçuş: `price` tüm yolcular için mi, kişi başı mı?
  - Otel: `total_rate` tüm geceler için mi? (Doküman örneği bunu düşündürüyor.)
  - Otel: `address` alanı `properties[]` içinde var mı?
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from backend.contracts import Offer, Source, TripRequest
from backend.tools import cache

ENDPOINT = "https://serpapi.com/search"
CURRENCY = "EUR"

# Kalkış kodlarımız -> havalimanı IATA kodları (SerpApi virgülle çoklu kabul eder)
ORIGIN_AIRPORTS = {"ANK": "ESB", "IST": "IST,SAW"}
CITY_AIRPORTS = {
    "Roma": "FCO,CIA",
    "Barselona": "BCN",
    "Belgrad": "BEG",
    "Saraybosna": "SJJ",
    "Budapeşte": "BUD",
    "Tiflis": "TBS",
}
# Otel aramasında `q` için İngilizce şehir adı
CITY_QUERY = {
    "Roma": "Rome",
    "Barselona": "Barcelona",
    "Belgrad": "Belgrade",
    "Saraybosna": "Sarajevo",
    "Budapeşte": "Budapest",
    "Tiflis": "Tbilisi",
}


def flight_params(request: TripRequest) -> dict:
    return_date = request.start_date + timedelta(days=request.nights)
    return {
        "engine": "google_flights",
        "departure_id": ORIGIN_AIRPORTS[request.origin],
        "arrival_id": CITY_AIRPORTS[request.destination],
        "outbound_date": request.start_date.isoformat(),
        "return_date": return_date.isoformat(),
        "type": "1",            # gidiş-dönüş
        "travel_class": "1",    # ekonomi
        "adults": str(request.travelers),
        "currency": CURRENCY,
        "hl": "en",
        "gl": "tr",
    }


def hotel_params(request: TripRequest) -> dict:
    check_out = request.start_date + timedelta(days=request.nights)
    return {
        "engine": "google_hotels",
        "q": f"{CITY_QUERY[request.destination]} hotels",
        "check_in_date": request.start_date.isoformat(),
        "check_out_date": check_out.isoformat(),
        "adults": str(request.travelers),
        "currency": CURRENCY,
        "hl": "en",
        "gl": "tr",
    }


def search(params: dict, timeout: int = 30) -> tuple[dict, datetime, str]:
    """Önce önbellek, yoksa canlı API. (cevap, alınma zamanı, mode) döner.

    mode: "cache" ya da "live". Hata olursa istisna fırlatır; yedeği çağıran yapar.
    """
    cached = cache.get("serpapi", params)
    if cached:
        response, fetched_at = cached
        return response, fetched_at, "cache"

    key = os.environ.get("SERPAPI_KEY")
    if not key:
        raise RuntimeError("SERPAPI_KEY tanımlı değil")
    url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": key})
    req = urllib.request.Request(url, headers={"User-Agent": "butcerota/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        response = json.load(resp)
    if "error" in response:
        raise RuntimeError(f"SerpApi hatası: {response['error']}")
    fetched_at = cache.put("serpapi", params, response)
    return response, fetched_at, "live"


def _source(raw: dict, url_key: str, fetched_at: datetime, mode: str) -> Source:
    url = raw.get("search_metadata", {}).get(url_key)
    return Source(provider="serpapi", url=url, fetched_at=fetched_at, mode=mode)


def parse_flights(raw: dict, fetched_at: datetime, mode: str) -> list[Offer]:
    """best_flights + other_flights -> Offer listesi (id: F1, F2, ...)."""
    source = _source(raw, "google_flights_url", fetched_at, mode)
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
            title=f"{', '.join(airlines)} {route} ({'direkt' if stops == 0 else f'{stops} aktarma'})",
            price=float(price),   # TODO(adım 2): gidiş-dönüş toplamı ve tüm yolcular mı, doğrula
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
            },
            source=source,
        ))
    return offers


def parse_hotels(raw: dict, nights: int, fetched_at: datetime, mode: str) -> list[Offer]:
    """properties[] -> Offer listesi (id: H1, H2, ...). Fiyat tüm konaklama için toplam."""
    source = _source(raw, "google_hotels_url", fetched_at, mode)
    offers = []
    for item in raw.get("properties", []):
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
            title=f"{item.get('name', 'Otel')} ({nights} gece)",
            price=float(total),   # TODO(adım 2): total_rate tüm geceler için mi, doğrula
            currency=CURRENCY,
            details={
                "rating": item.get("overall_rating"),
                "address": item.get("address"),   # dokümanda yok; gerçek cevapta kontrol et
                "checkin": item.get("check_in_time"),
                "checkout": item.get("check_out_time"),
                "lat": gps.get("latitude"),
                "lon": gps.get("longitude"),
            },
            source=Source(**{**source.model_dump(), "url": item.get("link") or source.url}),
        ))
    return offers


def fetch_offers(request: TripRequest) -> list[Offer]:
    """Canlı (ya da önbellekten) uçuş + otel teklifleri. Hata olursa istisna fırlatır."""
    raw_f, at_f, mode_f = search(flight_params(request))
    raw_h, at_h, mode_h = search(hotel_params(request))
    return parse_flights(raw_f, at_f, mode_f) + parse_hotels(raw_h, request.nights, at_h, mode_h)
