"""Aktivite & Rota ajanı: gerçek mekan dosyalarıyla, internetsiz."""
from datetime import date, timedelta

import pytest

from backend import llm
from backend.agents import activity, preference
from backend.contracts import CITIES
from backend.tools import weather


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(weather, "rain_chance", lambda *a, **k: {})

    def answer_with(answer):
        def ask(system, user):
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(llm, "ask_json", ask)
    return answer_with


def trip(**changes):
    return preference._mock().model_copy(update=changes)


@pytest.mark.parametrize("city", CITIES)
def test_every_city_has_its_own_real_places(city):
    places = activity.load_places(city)
    _, lat, lon, _ = activity.CITY_AREAS[city]
    assert len(places) >= 30
    assert {p.source.provider for p in places} == {"osm"} and len({p.id for p in places}) == len(places)
    assert all(abs(p.lat - lat) < 0.2 and abs(p.lon - lon) < 0.2 for p in places)


@pytest.mark.parametrize("city", CITIES)
def test_plan_uses_only_places_of_that_city(live, city):
    live(RuntimeError("LLM yok"))
    places, days, notes = activity.plan(trip(destination=city), None)
    known = {p.id for p in activity.load_places(city)}
    used = [i for d in days for i in d.place_ids]
    assert len(days) == 5 and all(d.place_ids for d in days)
    assert set(used) <= known and len(used) == len(set(used))
    assert any("popülerliğe göre" in n for n in notes)


def test_invented_place_is_dropped_and_filled(live):
    real = activity.load_places("Roma")[0]
    live({"place_ids": ["osm-n0", real.id], "reason": "Güzel yerler."})
    places, days, notes = activity.plan(trip(), None)
    ids = [p.id for p in places]
    assert "osm-n0" not in ids and real.id in ids and len(ids) == 15   # 5 gün x 3
    assert "Gerekçe: Güzel yerler." in notes


def test_pace_changes_places_per_day(live):
    live(RuntimeError())
    _, days, _ = activity.plan(trip(pace="relaxed"), None)
    assert {len(d.place_ids) for d in days} == {2}


def test_rainy_day_gets_indoor_group():
    places = activity.load_places("Roma")
    outdoor = [p for p in places if p.category in ("history", "nature")][:2]
    indoor = [p for p in places if p.category == "museum"][:2]
    ordered = activity.shelter_rainy_days([outdoor, indoor], {1: 90, 2: 0})
    assert ordered == [indoor, outdoor]
    assert activity.shelter_rainy_days([outdoor, indoor], {1: 20, 2: 0}) == [outdoor, indoor]


def test_weather_is_skipped_outside_forecast_range():
    today = date(2026, 12, 12)
    assert weather.rain_chance(41.9, 12.5, today + timedelta(days=40), 5, today=today) == {}


def test_walking_time_and_grouping():
    places = activity.load_places("Roma")[:6]
    groups = activity.group_by_distance(places, 2, 3)
    assert [len(g) for g in groups] == [3, 3] and groups[0][0] == places[0]
    assert activity.walking_minutes(groups[0]) > 0 and activity.walking_minutes(places[:1]) is None


def test_same_building_is_not_listed_twice():
    names = [p.name for p in activity.shortlist(activity.load_places("Roma"), ["museum", "history"])]
    assert "Vatikan Müzeleri" in names or "Sistina Şapeli" in names
    sights = [p for p in activity.shortlist(activity.load_places("Roma"), ["museum", "history"])
              if p.category not in activity.ONCE_A_DAY]
    assert all(activity.distance_km(a, b) >= activity.SAME_SPOT_KM
               for i, a in enumerate(sights) for b in sights[i + 1:])


def test_at_most_one_meal_and_one_night_spot_per_day(live):
    places = activity.load_places("Tiflis")
    greedy = [p.id for p in places if p.category in activity.ONCE_A_DAY][:12]
    live({"place_ids": greedy, "reason": "Lezzet."})
    chosen, days, _ = activity.plan(trip(destination="Tiflis", nights=3, pace="relaxed",
                                         interests=["food"]), None)
    kind = {p.id: p.category for p in chosen}
    for day in days:
        kinds = [kind[i] for i in day.place_ids]
        assert kinds.count("food") <= 1 and kinds.count("nightlife") <= 1
