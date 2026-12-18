"""Yol tarifi, uçuş saati uyarısı, hava notu ve bilinen kapalı yerler."""
import json
from datetime import date, timedelta

from backend.agents import activity, travel
from backend.contracts import DayPlan, Offer, Place, Source, TripRequest
from backend.tools import directions

SOURCE = Source(provider="test", fetched_at="2026-12-13T10:00:00", mode="mock")
HOTEL = (41.8986, 12.4769)


def place(number: int, lat: float, lon: float) -> Place:
    return Place(id=f"P{number}", name=f"Yer {number}", category="sight", lat=lat, lon=lon, source=SOURCE)


def request(start: date) -> TripRequest:
    return TripRequest(origin="IST", destination="Roma", start_date=start, nights=2,
                       budget_try=80000, interests=[])


def test_long_leg_gets_transit_short_leg_stays_walk(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(activity.route, "foot_table", lambda points: None)
    searched = []

    def fake(start, end):
        searched.append((start, end))
        return {"drive_minutes": 12, "transit_minutes": 20, "transit_walk_minutes": 6,
                "lines": ["Metro A (Termini → Ottaviano)"]}
    monkeypatch.setattr(directions, "transit", fake)
    places = [place(1, 41.8990, 12.4770), place(2, 41.9300, 12.4770)]   # otele yakın, sonra uzak
    days, text = activity.plan_routes([DayPlan(day=1, place_ids=["P1", "P2"])], places, HOTEL, "Otel X")

    near, far = days[0].legs
    assert near.mode == "walk" and near.from_name == "Otel X" and not near.lines
    assert far.mode == "transit" and far.drive_minutes == 12 and "travelmode=transit" in far.maps_url
    assert len(searched) == 1                                  # kısa yol için kota harcanmaz
    assert days[0].walking_minutes == near.walk_minutes + 6
    assert "Metro A" in text


def test_search_failure_keeps_walking_and_says_so(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(activity.route, "foot_table", lambda points: None)

    def broken(start, end):
        raise RuntimeError("kota doldu")
    monkeypatch.setattr(directions, "transit", broken)
    places = [place(1, 41.93, 12.47)]
    days, text = activity.plan_routes([DayPlan(day=1, place_ids=["P1"]), DayPlan(day=2, place_ids=[])],
                                      places, HOTEL)
    assert days[0].legs[0].mode == "walk" and days[1].legs == [] and days[1].walking_minutes is None
    assert "Line information could not be fetched" in text


def test_transit_answer_is_parsed():
    raw = {"durations": [{"travel_mode": "Driving", "duration": 1398}],
           "directions": [{"duration": 2875, "trips": [
               {"travel_mode": "Walking", "duration": 523},
               {"travel_mode": "Transit", "title": "A Battistini", "duration": 542,
                "icon": "https://maps.gstatic.com/mapfiles/transit/iw2/svg/it-metro.svg",
                "start_stop": {"name": "Termini"}, "end_stop": {"name": "Ottaviano"}}]}]}
    assert directions.parse(raw) == {"drive_minutes": 23, "transit_minutes": 48, "transit_walk_minutes": 9,
                                     "lines": ["Metro A Battistini (Termini → Ottaviano)"]}


def test_odd_flight_hours_are_warned():
    def flight(**details):
        return Offer(id="F1", kind="flight", title="Uçuş", price=1, currency="EUR", source=SOURCE, details=details)
    assert travel.odd_hours(flight(arrive="2027-01-10 14:00", return_depart="2027-01-14 13:00")) == []
    night = travel.odd_hours(flight(arrive="2027-01-10 23:40", return_depart="2027-01-14 05:00"))
    assert len(night) == 2 and "05:00" in night[1]
    assert travel.odd_hours(None) == []
    next_day = travel.odd_hours(flight(depart="2027-03-06 17:00", arrive="2027-03-07 11:55"))
    assert len(next_day) == 1 and "next day" in next_day[0]


def test_weather_outside_forecast_range_is_admitted():
    text, missing = activity.weather_report(request(date.today() + timedelta(days=40)), 41.9, 12.5)
    assert missing and "16 days" in text


def test_known_closed_place_is_never_planned(monkeypatch):
    closed_id = next(iter(json.loads(activity.CLOSED.read_text(encoding="utf-8"))))
    closed = {"id": "P1", "name": "Kapalı Müze", "category": "museum", "lat": 41.9, "lon": 12.47,
              "wikidata": closed_id, "popularity": 500, "source": SOURCE.model_dump(mode="json")}
    open_ = {**closed, "id": "P2", "name": "Açık Müze", "wikidata": "Q1", "popularity": 1}
    monkeypatch.setattr(activity, "load_catalog", lambda city, mode: {"city": city, "places": [closed, open_]})
    places, _ = activity.run(request(date(2027, 1, 10)), None)
    assert [p.name for p in places] == ["Açık Müze"]


def test_same_route_is_searched_only_once(monkeypatch, tmp_path):
    monkeypatch.setattr(directions.cache, "CACHE_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(directions.serpapi, "search",
                        lambda params: (calls.append(params) or {"directions": []}, None, "live"))
    first = directions.transit((41.9, 12.4), (41.8, 12.5))
    assert directions.transit((41.9, 12.4), (41.8, 12.5)) == first and len(calls) == 1
