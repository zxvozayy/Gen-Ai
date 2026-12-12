"""HASAN — Doğrulama ajanı: seçilen fiyatı satıcıların fiyatıyla karşılaştırır, kontrol linkleri verir.

Kaynak SerpApi'nin satıcı seçenekleridir. Skyscanner gibi siteler otomatik taranmaz (kullanım
koşulları ve bot koruması); onlar için kullanıcıya hazır doldurulmuş link verilir.
"""
import os
from datetime import timedelta

from backend.contracts import Link, Offer, TripRequest, Verification

TOLERANCE = 0.05   # satıcı fiyatı bundan fazla farklıysa uyar
AIRPORT = {"Roma": "fco", "Barselona": "bcn", "Belgrad": "beg", "Saraybosna": "sjj",
           "Budapeşte": "bud", "Tiflis": "tbs"}


def skyscanner_url(request: TripRequest, flight: Offer) -> str:
    """Aynı rota ve tarihlerle hazır Skyscanner araması."""
    origin = "esb" if request.origin == "ANK" else "saw" if "SAW→" in flight.title else "ist"
    back = request.start_date + timedelta(days=request.nights)
    return (f"https://www.skyscanner.com.tr/transport/flights/{origin}/{AIRPORT[request.destination]}/"
            f"{request.start_date:%y%m%d}/{back:%y%m%d}/?adults={request.travelers}")


def run(request: TripRequest, offers: list[Offer], selected_ids: list[str]) -> Verification:
    chosen = {o.kind: o for o in offers if o.id in selected_ids}
    flight, hotel = chosen.get("flight"), chosen.get("hotel")
    if not flight:
        return Verification(status="unchecked", text="Doğrulanacak uçuş yok.")

    links = [Link(label="Skyscanner'da kontrol et", url=skyscanner_url(request, flight))]
    if hotel and hotel.source.url:
        links.append(Link(label="Otel sayfası", url=hotel.source.url))
    if os.environ.get("MODE", "live") != "live" or flight.source.mode not in ("live", "cache"):
        return Verification(status="unchecked", links=links,
                            text="Fiyat canlı veriden gelmediği için doğrulanmadı; linkten kontrol et.")

    from backend.tools import serpapi
    found = serpapi.seller_prices(request, flight)
    if found and found["url"]:
        links.insert(0, Link(label="Google Flights'ta aç", url=found["url"]))
    if not found or not found["sellers"]:
        return Verification(status="unchecked", links=links,
                            text="Satıcı fiyatı alınamadı; linkten kontrol et.")

    name, price = min(found["sellers"], key=lambda s: s[1])
    level = ""
    if found["typical"]:
        low, high = found["typical"]
        level = (" Bu rota için ucuz bir fiyat." if price < low else
                 " Bu rota için normalden pahalı." if price > high else " Bu rota için normal bir fiyat.")
    if abs(price - flight.price) <= flight.price * TOLERANCE:
        text = f"Uçuş fiyatı doğrulandı: {name} sitesinde {price:,.0f} EUR.{level}"
        return Verification(status="ok", text=text, links=links)
    text = (f"Dikkat: aramada {flight.price:,.0f} EUR görünen uçuş, satıcıda {price:,.0f} EUR ({name}).{level}")
    return Verification(status="differs", text=text, links=links)
