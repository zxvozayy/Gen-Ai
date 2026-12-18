"""HASAN — Doğrulama ajanı: seçilen fiyatı satıcıların fiyatıyla karşılaştırır, kontrol linkleri verir.

Kaynak SerpApi'nin satıcı seçenekleridir. Skyscanner gibi siteler otomatik taranmaz (kullanım
koşulları ve bot koruması); onlar için kullanıcıya hazır doldurulmuş link verilir.
"""
import os
from datetime import timedelta

from backend import cities
from backend.contracts import Link, Offer, TripRequest, Verification

TOLERANCE = 0.05   # satıcı fiyatı bundan fazla farklıysa uyar


def skyscanner_url(request: TripRequest, flight: Offer) -> str:
    """Aynı rota ve tarihlerle hazır Skyscanner araması."""
    origin = "esb" if request.origin == "ANK" else "saw" if "SAW→" in flight.title else "ist"
    back = request.start_date + timedelta(days=request.nights)
    return (f"https://www.skyscanner.com.tr/transport/flights/{origin}/{cities.airports(request.destination)[0].lower()}/"
            f"{request.start_date:%y%m%d}/{back:%y%m%d}/?adults={request.travelers}")


def run(request: TripRequest, offers: list[Offer], selected_ids: list[str]) -> Verification:
    chosen = {o.kind: o for o in offers if o.id in selected_ids}
    flight, hotel = chosen.get("flight"), chosen.get("hotel")
    if not flight:
        return Verification(status="unchecked", text="There is no flight to verify.")

    links = [Link(label="Check on Skyscanner", url=skyscanner_url(request, flight))]
    if hotel and hotel.source.url:
        links.append(Link(label="Hotel page", url=hotel.source.url))
    if os.environ.get("MODE", "live") != "live" or flight.source.mode not in ("live", "cache"):
        return Verification(status="unchecked", links=links,
                            text="The price did not come from live data, so it was not verified; check it with the link.")

    from backend.tools import serpapi
    found = serpapi.seller_prices(request, flight)
    if found and found["url"]:
        links.insert(0, Link(label="Open on Google Flights", url=found["url"]))
    if not found or not found["sellers"]:
        return Verification(status="unchecked", links=links,
                            text="Seller price could not be fetched; check it with the link.")

    name, price = min(found["sellers"], key=lambda s: s[1])
    level = ""
    if found["typical"]:
        low, high = found["typical"]
        level = (" A cheap price for this route." if price < low else
                 " More expensive than usual for this route." if price > high else " A normal price for this route.")
    if abs(price - flight.price) <= flight.price * TOLERANCE:
        text = f"Flight price verified: {price:,.0f} EUR on the {name} site.{level}"
        return Verification(status="ok", text=text, links=links)
    text = (f"Warning: the flight shown at {flight.price:,.0f} EUR in the search is {price:,.0f} EUR at the seller ({name}).{level}")
    return Verification(status="differs", text=text, links=links)
