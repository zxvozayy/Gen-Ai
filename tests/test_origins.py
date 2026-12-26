"""Türkiye'nin her şehrinden kalkış ve karayoluyla geziler."""
from datetime import date, datetime

import pytest

from backend import cities
from backend.agents import budget, preference, travel, verifier
from backend.contracts import Feedback, NeedsInfo, Offer, Source, TripRequest
from backend.tools import directions, serpapi


def request(origin="ANK", destination="Göreme", wishes=""):
    return TripRequest(origin=origin, destination=destination, start_date=date(2027, 1, 15), nights=3,
                       budget_try=60_000, interests=["history"], wishes=wishes)


@pytest.mark.parametrize("text, value", [("izmir", "İzmir"), ("ANKARA", "ANK"), ("Istanbul", "IST"),
                                         ("Antakya", "Antakya"), ("alanya", "Alanya"), ("Gerede", "Gerede"), ("Berlin", None), ("", None)])
def test_any_turkish_city_can_be_the_start(text, value):
    assert cities.find_origin(text) == value


def test_near_home_trips_go_by_road_unless_the_user_says_otherwise():
    assert cities.by_road("ANK", "Göreme")
    assert not cities.by_road("İzmir", "Trabzon")                    # uzak: uçak
    assert not cities.by_road("ANK", "Roma")                         # yurt dışı
    assert not cities.by_road("ANK", "Göreme", "uçakla gitmek istiyorum")
    assert cities.by_road("İzmir", "Trabzon", "by bus please")


def _extraction(origin, text):
    return preference.Extraction(origin=origin, destination="Cappadocia", start_date=date(2027, 1, 15), nights=3,
                                 budget_try=30000, evidence={"origin": origin, "destination": "Cappadocia",
                                 "start_date": "15 January", "nights": "3 nights", "budget_try": "30,000"})


@pytest.mark.parametrize("origin, expected", [("Izmir", "İzmir"), ("Berlin", None)])
def test_preference_accepts_turkish_starts_only(monkeypatch, origin, expected):
    text = f"From {origin} to Cappadocia on 15 January, 3 nights, 30,000 TL"
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(preference, "_extract", lambda *a: _extraction(origin, text))
    if expected is None:
        with pytest.raises(NeedsInfo, match="start in Turkey"):
            preference.run(text, today=date(2026, 12, 18))
    else:
        assert preference.run(text, today=date(2026, 12, 18))[0].origin == expected


def test_road_trip_has_no_flight_and_no_invented_fare(monkeypatch):
    hotel = Offer(id="H1", kind="hotel", title="Cave Hotel (3 nights)", price=200, currency="EUR",
                  details={}, source=Source(provider="serpapi", fetched_at=datetime.now(), mode="cache"))
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setattr(directions, "transit", lambda a, b: {"drive_minutes": 190, "transit_minutes": 251,
                                                             "lines": ["Bus Kamil Koç"]})
    monkeypatch.setattr(serpapi, "fetch_hotels", lambda req: [hotel])
    monkeypatch.setattr(serpapi, "fetch_offers", lambda req: pytest.fail("uçuş aranmamalı"))

    offers, selected, notes = travel.plan(request(), None)
    assert selected == ["R1", "H1"] and offers[0].price == 0
    assert any("by road from Ankara" in n and "3 h 10 min" in n and "fare is not included" in n for n in notes)

    report, feedback = budget.run(request(), offers, selected)
    assert report.flights_try == 0 and report.within_budget and feedback is None
    check = verifier.run(request(), offers, selected)
    assert check.status == "unchecked" and "by road" in check.text


def test_small_airport_without_flights_falls_back_to_the_nearest_big_one(monkeypatch):
    """Bolu'nun yakınındaki Zonguldak'tan yurt dışı uçuşu yok: Ankara'dan aranır ve söylenir."""
    assert cities.hub_airports("Bolu") == "ESB"
    asked = []

    def search(params, timeout=30):
        asked.append(params["departure_id"])
        if params["departure_id"] != "ESB":
            raise RuntimeError("Google Flights hasn't returned any results for this query.")
        return {}, datetime.now(), "live"

    monkeypatch.setattr(serpapi.cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(serpapi, "search", search)
    params = serpapi.flight_search(request("Bolu", "Budapeşte"))[3]
    assert params["departure_id"] == "ESB" and asked[0] == "ONQ"

    flight = Offer(id="F1", kind="flight", title="Pegasus ESB→BUD (1 stop)", price=200, currency="EUR",
                   details={}, source=Source(provider="serpapi", fetched_at=datetime.now(), mode="live"))
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(directions, "transit", lambda a, b: {"drive_minutes": 120})
    extra = travel.transfers(request("Bolu", "Budapeşte"), flight)
    assert [o.id for o in extra] == ["T1"] and extra[0].price == 0 and extra[0].title == "Bolu → ESB airport"
    assert extra[0].details["bus_url"].endswith("/otobus-bileti/bolu-ankara/")
    note = travel.transfer_note(request("Bolu", "Budapeşte"), extra[0])
    assert "no flight was found" in note and "2 h 00 min" in note and "not included" in note
    # havalimanlı şehirden kalkışta aktarma kartı yok
    assert travel.transfers(request("ANK", "Budapeşte"), flight) == []


def test_destination_airport_without_flights_falls_back_to_a_nearby_big_one(monkeypatch):
    """Pattaya'nın en yakın havalimanına (UTP) uçuş yok: Bangkok'a uçulur ve oradan gidiş eklenir."""
    monkeypatch.setattr(cities.osm, "geocode", lambda name: {"lat": 12.937, "lon": 100.887})
    assert discover("Pattaya") == "Pattaya" and cities.airports("Pattaya") == ["UTP"]
    assert cities.nearby_airports("Pattaya").split(",")[0] == "BKK"

    def search(params, timeout=30):
        if "UTP" in params["arrival_id"]:
            raise RuntimeError("Google Flights hasn't returned any results for this query.")
        return {}, datetime.now(), "live"

    monkeypatch.setattr(serpapi.cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(serpapi, "search", search)
    assert serpapi.flight_search(request("ANK", "Pattaya"))[3]["arrival_id"].startswith("BKK")

    flight = Offer(id="F1", kind="flight", title="Qatar ESB→BKK (1 stop)", price=700, currency="EUR",
                   details={}, source=Source(provider="serpapi", fetched_at=datetime.now(), mode="live"))
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(directions, "transit", lambda a, b: {"drive_minutes": 100, "transit_minutes": 268,
                                                             "transit_walk_minutes": 118, "lines": ["Bus RRC"]})
    extra = travel.transfers(request("ANK", "Pattaya"), flight)
    assert [o.id for o in extra] == ["T2"] and "no flight was found" in extra[0].details["why"]
    note = travel.transfer_note(request("ANK", "Pattaya"), extra[0])
    assert "Bus RRC" in note and "4 h 28 min" in note and "walking" in note


def test_no_public_transport_data_still_gives_the_drive_time(monkeypatch):
    """Gerede gibi ilçelerde toplu taşıma sorgusu boş döner: araçla süre ayrıca sorulur."""
    def search(params, timeout=30):
        if params["travel_mode"] == "3":
            raise RuntimeError("SerpApi error: Google hasn't returned any results for this query.")
        return {"durations": [{"travel_mode": "Driving", "duration": 6512}]}, datetime.now(), "live"

    monkeypatch.setattr(serpapi, "search", search)
    monkeypatch.setattr(directions.cache, "get", lambda *a, **k: None)
    monkeypatch.setattr(directions.cache, "put", lambda *a, **k: datetime.now())
    assert directions.transit((40.8, 32.2), (40.1, 33.0))["drive_minutes"] == 109


discover = cities.discover   # testlerin geri kalanında kapalı; gerçeği burada denenir


def test_unlisted_destination_is_added_with_its_nearest_airport(monkeypatch):
    monkeypatch.setattr(cities.osm, "geocode", lambda name: {"lat": 47.562, "lon": 13.649})
    assert discover("hallstatt") == "Hallstatt"
    entry = cities.all_cities()["Hallstatt"]
    assert entry["airports"] == ["SZG"] and entry["country"] == "AT" and entry["daily_eur"] > 0
    assert cities.find("Hallstatt") == "Hallstatt" and not cities.by_road("ANK", "Hallstatt")


def test_district_list_has_clean_names():
    assert not [name for name in cities.origins() if "(" in name or "lçe" in name]
    assert cities.find_origin("Cesme") == "Çeşme" and len(cities.origins()) > 1000


def test_very_large_budget_gets_the_upscale_stay():
    offer = lambda i, price, rating, reviews: Offer(id=i, kind="hotel" if i[0] == "H" else "flight", title=i,
                                                    price=price, currency="EUR", source=Source(
        provider="serpapi", fetched_at=datetime.now(), mode="live"), details={"rating": rating, "reviews": reviews})
    offers = [offer("F1", 100, None, None), offer("H1", 200, 4.9, 900), offer("H2", 2000, 4.7, 200), offer("H3", 3000, 5.0, 3)]
    rich = request("ANK", "Roma").model_copy(update={"budget_try": 1_000_000})
    assert cities.lavish(rich) and not cities.lavish(request("ANK", "Roma"))
    assert not cities.by_road("ANK", "Antalya", "", cities.LAVISH_ROAD_KM) and cities.by_road("ANK", "Antalya")
    assert cities.by_road("ANK", "Antalya", "by bus", cities.LAVISH_ROAD_KM)
    assert serpapi.flight_params(rich)["travel_class"] == "3"
    assert travel.select(rich, offers, None) == ["F1", "H2"]          # pahalı ve gerçekten beğenilen
    late, early = (offers[0].model_copy(update={"id": i, "details": {"arrive": f"2027-01-15 {t}", "duration_min": d}})
                   for i, t, d in (("F1", "21:35", 200), ("F9", "10:30", 240)))
    assert travel.select(rich, [late, early, *offers[1:]], None) == ["F9", "H2"]


def test_venues_keep_only_well_rated_nearby_places(monkeypatch):
    def item(name, kind, rating=4.6, reviews=300, lat=38.643):
        return {"title": name, "type": kind, "rating": rating, "reviews": reviews, "data_id": name,
                "gps_coordinates": {"latitude": lat, "longitude": 34.829}}
    results = [item("Reyna Club", "Bar"), item("Depe", "Night club"), item("Far", "Night club", lat=39.5),
               item("Low", "Pub", rating=3.1), item("Lady Strip", "Night club"), item("Cafe", "Coffee shop"),
               item("Grill", "Barbecue restaurant")]
    monkeypatch.setattr(serpapi, "search", lambda p, timeout=30: ({"local_results": results}, datetime.now(), "live"))
    assert {v["name"] for v in serpapi.venues("nightlife", "night club", 38.643, 34.829)} == {"Reyna Club", "Depe"}


def test_budget_that_is_too_small_ends_with_the_cheapest_plan():
    offer = lambda i, price, rating: Offer(id=i, kind="hotel" if i[0] == "H" else "flight", title=i, price=price,
                                           currency="EUR", details={"rating": rating},
                                           source=Source(provider="serpapi", fetched_at=datetime.now(), mode="live"))
    offers = [offer("F1", 300, None), offer("F2", 90, None), offer("H1", 900, 5.0), offer("H2", 120, 3.9)]
    poor = request("ANK", "Roma").model_copy(update={"budget_try": 5_000})
    rejected = Feedback(target="travel", instruction="cheaper", max_total_try=-1000)   # denetçinin itirazı
    assert travel.select(poor, offers, rejected) == ["F2", "H2"]


def test_upscale_search_runs_only_for_very_large_budgets(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    asked = []
    monkeypatch.setattr(serpapi, "premium_hotels", lambda req, offers, night_eur: asked.append(night_eur) or [])
    travel.more_hotels(request().model_copy(update={"budget_try": 10_000}), [], [])
    assert asked == []                                  # kısıtlı bütçede lüks arama yok, hak harcanmaz
    travel.more_hotels(request().model_copy(update={"budget_try": 1_000_000}), [], [])
    assert asked and asked[0] > 500                     # büyük bütçede gecelik eşik yüksek
