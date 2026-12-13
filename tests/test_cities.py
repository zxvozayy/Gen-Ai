"""Şehir listesi: her kayıt planlanabilir durumda mı?"""
import json
from datetime import date

from backend import cities
from backend.agents import activity, budget, travel, verifier
from backend.contracts import CITIES, Offer, Source, TripRequest
from backend.tools import osm, serpapi


def test_every_city_has_places_airport_and_daily_cost():
    config = json.loads(travel.COSTS.read_text(encoding="utf-8"))
    assert len(cities.all_cities()) > 250
    for city, entry in cities.all_cities().items():
        assert osm.find_snapshot(city), city
        assert entry["airports"] and all(len(code) == 3 for code in entry["airports"]), city
        amount, currency = cities.daily_cost(city, config)
        assert amount > 0 and currency in config["rates_to_try"], city


def test_core_cities_keep_their_verified_values():
    for city in CITIES:
        assert not cities.estimated_costs(city)
    assert cities.airports("Roma") == ["FCO", "CIA"] and cities.hotel_query("Roma") == "Rome hotels"


def test_names_are_found_in_both_languages():
    assert cities.find("london") == cities.find("LONDRA") == "Londra"
    assert cities.find("Kapadokya") == "Göreme"
    assert cities.find("Atlantis") is None and cities.find(None) is None


def test_new_city_flows_through_search_budget_and_links(monkeypatch):
    request = TripRequest(origin="IST", destination="Londra", start_date=date(2027, 1, 10), nights=3,
                          budget_try=200000, interests=[])
    assert serpapi.flight_params(request)["arrival_id"].startswith("LHR")
    assert serpapi.hotel_params(request)["q"].startswith("London, ")
    source = Source(provider="test", fetched_at="2026-12-13T10:00:00", mode="mock")
    offers = [Offer(id="F1", kind="flight", title="IST→LHR", price=200, currency="EUR", source=source),
              Offer(id="H1", kind="hotel", title="Otel", price=400, currency="EUR", source=source)]
    monkeypatch.setenv("MODE", "mock")
    report, _ = budget.run(request, offers, ["F1", "H1"])
    assert report.daily_try > 0 and report.within_budget
    assert "/lhr/" in verifier.skyscanner_url(request, offers[0])


def test_long_flight_that_lands_next_day_frees_the_first_day():
    assert activity.day_factors(4, date(2027, 1, 10), "2027-01-11 18:00", None)[:2] == [0, 0]
