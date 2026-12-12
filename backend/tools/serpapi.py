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
import urllib.error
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


# Yedek hesaplar: ilk anahtarın kotası dolunca (ya da anahtar geçersizse) sıradakine geçilir.
KEY_VARS = ["SERPAPI_KEY", "SERPAPI_KEY_2", "SERPAPI_KEY_3"]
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
        raise RuntimeError("SERPAPI_KEY tanımlı değil")
    problems = []
    for number, key in enumerate(keys, start=1):
        url = ENDPOINT + "?" + urllib.parse.urlencode({**params, "api_key": key})
        req = urllib.request.Request(url, headers={"User-Agent": "butcerota/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                response = json.load(resp)
        except urllib.error.HTTPError as error:
            if error.code not in SWITCH_KEY_STATUSES:
                raise RuntimeError(f"SerpApi HTTP {error.code}") from None
            problems.append(f"hesap {number}: HTTP {error.code} {_error_text(error)}".strip())
            continue   # sıradaki hesaba geç
        if "error" in response:   # ör. "sonuç yok": başka hesap da aynı cevabı alır
            raise RuntimeError(f"SerpApi hatası: {response['error']}")
        return response
    raise RuntimeError("Tüm SerpApi hesapları kullanılamadı (" + "; ".join(problems) + ")")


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
            },
            source=source,
        ))
    return offers


def _clean(text: str | None) -> str | None:
    """"3:00\u202fPM" gibi saatlerdeki özel boşluğu normal boşluğa çevirir."""
    return text.replace("\u202f", " ") if text else text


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
            price=float(total),   # tüm geceler (doğrulandı)
            currency=CURRENCY,
            details={
                "rating": item.get("overall_rating"),
                "address": item.get("address"),   # SerpApi şu an vermiyor -> None
                "checkin": _clean(item.get("check_in_time")),
                "checkout": _clean(item.get("check_out_time")),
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
