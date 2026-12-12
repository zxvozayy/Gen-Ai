"""Aktivite & Rota ajanı. İnternete ve LLM'e gitmez: LLM ve hava taklit edilir,
gerçek veri olarak git'teki snapshot kullanılır."""
import json
from datetime import date
import urllib.error
from itertools import combinations

import pytest

import backend.llm
from backend.agents import activity
from backend.contracts import Feedback, TripRequest
from backend.tools import osm, places_filter, route, weather

CITY = "İstanbul"


def snapshot_catalog() -> dict:
    return json.loads(osm.snapshot_path(CITY).read_text(encoding="utf-8"))


def make_request(**changes) -> TripRequest:
    """Sabit test isteği; Tercih Analisti'ne bağlı değil (onun arayüzü değişebilir)."""
    base = TripRequest(origin="ANK", destination=CITY, start_date=date(2027, 3, 12), nights=4,
                       budget_try=40000, interests=["museum", "food"])
    return base.model_copy(update=changes)


@pytest.fixture
def live(monkeypatch, tmp_path):
    """Canlı mod, ama katalog snapshot'tan, hava kuru, LLM taklit ve önbelleği geçici klasörde."""
    monkeypatch.setattr(activity, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setattr(activity, "load_catalog", lambda city, mode: snapshot_catalog())
    monkeypatch.setattr(weather, "rainy_days", lambda *args, **kwargs: set())

    def fake_llm(answers):
        replies = iter(answers)

        def ask_json(system, user):
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply(json.loads(user)) if callable(reply) else reply
        monkeypatch.setattr(backend.llm, "ask_json", ask_json)
    return fake_llm


def check_plan(request, places, days):
    ids = [p.id for p in places]
    assert len(days) == request.nights + 1
    assert [d.day for d in days] == list(range(1, len(days) + 1))
    assert len(ids) == len(set(ids))
    planned = [pid for d in days for pid in d.place_ids]
    assert sorted(planned) == sorted(ids), "her mekan tam bir kez, yalnızca dönen listeden"
    for day in days:
        assert not activity.has_digit(day.note), day.note


# ---------- mock mod ----------

def test_mock_plan_uses_example_places():
    request = make_request(destination="Roma")
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    assert {p.id for p in places} <= {"P1", "P2", "P3", "P4", "P5"}


# ---------- seçim ve rota (snapshot verisiyle) ----------

@pytest.mark.parametrize("pace, per_day", [("relaxed", 2), ("normal", 3), ("busy", 4)])
def test_pace_sets_places_per_day(live, pace, per_day):
    live([Exception("LLM kapalı"), Exception("LLM kapalı")])
    request = make_request(pace=pace, nights=3, interests=["müze", "tarih"])
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    assert all(len(d.place_ids) == per_day for d in days)


def test_same_day_places_are_close(live):
    live([Exception("LLM kapalı"), Exception("LLM kapalı")])
    request = make_request(pace="busy", nights=4, interests=["tarih", "müze"])
    places, days = activity.run(request, None)
    by_id = {p.id: p for p in places}

    def spread(groups):
        """Gün içindeki en uzak iki mekan arası mesafelerin toplamı."""
        return sum(max((route.distance_km(a.lat, a.lon, b.lat, b.lon)
                        for a, b in combinations(group, 2)), default=0) for group in groups)

    ours = [[by_id[i] for i in d.place_ids] for d in days]
    # Kıyas: iskeletteki eski yöntem, popülerlik sırasını günlere sırayla dağıtmak
    sights = [p for p in snapshot_catalog()["places"] if p["category"] != "food"]
    ranked = activity.rule_select(sights, {"history", "museum"}, 4 * len(days))
    naive = [[by_id[i] for i in ranked[d::len(days)]] for d in range(len(days))]
    assert spread(ours) < spread(naive) * 0.6
    for day in days:
        assert day.walking_minutes is not None and day.walking_minutes >= 0


def test_food_interest_adds_one_restaurant_per_day(live):
    live([Exception("LLM kapalı"), Exception("LLM kapalı")])
    request = make_request(pace="normal", nights=2, interests=["yemek", "tarih"])
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    kinds = {p.id: p.category for p in places}
    for day in days:
        assert [kinds[i] for i in day.place_ids].count("food") == 1


def test_invented_llm_ids_are_rejected(live):
    catalog = snapshot_catalog()
    real = [p["id"] for p in catalog["places"] if p["category"] != "food"]
    live([{"place_ids": ["osm-YOK", real[0], real[0], 12345, real[1]]},
          {"notes": {"1": "Tarihi yarımadada güzel bir gün."}}])
    request = make_request(pace="normal", nights=1, interests=["tarih"])
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    ids = {p.id for p in places}
    assert "osm-YOK" not in ids
    assert {real[0], real[1]} <= ids
    assert len(ids) == 6          # eksik kalan seçimi kural tamamladı
    assert days[0].note == "Tarihi yarımadada güzel bir gün."


def test_same_question_is_answered_from_cache(live, monkeypatch):
    calls = []

    def counting_llm(system, user):
        calls.append(system)
        data = json.loads(user)
        if "count" in data:
            return {"place_ids": [p["id"] for p in data["places"][:data["count"]]]}
        return {"notes": {str(d["day"]): "Güzel bir gün." for d in data["days"]}}
    monkeypatch.setattr(backend.llm, "ask_json", counting_llm)
    request = make_request(nights=2)
    first = activity.run(request, None)
    second = activity.run(request, None)
    assert len(calls) == 2                      # ikinci soru Gemini'ye gitmedi
    assert first == second


def test_llm_error_is_not_cached(live, monkeypatch):
    def broken(system, user):
        raise RuntimeError("kota doldu")
    monkeypatch.setattr(backend.llm, "ask_json", broken)
    activity.run(make_request(nights=1), None)
    saved = list(activity.LLM_CACHE_DIR.glob("*.json")) if activity.LLM_CACHE_DIR.exists() else []
    assert saved == []


def test_llm_error_falls_back_to_rules(live):
    live([Exception("kota doldu"), Exception("kota doldu")])
    request = make_request(nights=2)
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    assert places and all(d.note for d in days)


def test_note_with_numbers_is_replaced(live):
    live([lambda user: {"place_ids": [p["id"] for p in user["places"][:user["count"]]]},
          {"notes": {"1": "Saat 10'da Ayasofya, giriş 25 euro.", "2": "Rakamsız güzel bir not."}}])
    request = make_request(nights=1)
    places, days = activity.run(request, None)
    check_plan(request, places, days)
    assert "Saat" not in days[0].note
    assert days[1].note == "Rakamsız güzel bir not."


def test_auditor_feedback_slows_the_pace(live):
    live([Exception("LLM kapalı")] * 4)
    request = make_request(pace="busy", nights=2, interests=["tarih"])
    _, normal_days = activity.run(request, None)
    feedback = Feedback(target="activity", instruction="Programı hafiflet")
    _, slower_days = activity.run(request, feedback)
    assert sum(len(d.place_ids) for d in slower_days) < sum(len(d.place_ids) for d in normal_days)


def test_rainy_day_gets_the_indoor_group():
    outdoor = [{"id": "a", "indoor": False}, {"id": "b", "indoor": False}]
    indoor = [{"id": "c", "indoor": True}, {"id": "d", "indoor": True}]
    mixed = [{"id": "e", "indoor": True}, {"id": "f", "indoor": False}]
    groups = activity.arrange_for_rain([outdoor, mixed, indoor, []], rainy={1})
    assert groups == [indoor, outdoor, mixed, []]
    assert activity.arrange_for_rain([outdoor, indoor], rainy=set()) == [outdoor, indoor]


def test_interest_words_map_to_categories():
    assert activity.wanted_categories(["Müzeler", "yemek"]) == {"museum", "food"}
    assert activity.wanted_categories(["Tarih ve mimari"]) == {"history"}
    assert activity.wanted_categories(["doğa yürüyüşü"]) == {"nature"}
    everything = {"museum", "history", "sight", "nature"}       # tanınmayan ilgi alanı
    assert activity.wanted_categories(["dinlenme"]) == everything   # "dini" kökü eşleşmez
    assert activity.wanted_categories(["gece hayatı"]) == {"nightlife"}
    assert activity.wanted_categories(["alışveriş"]) == {"shopping"}


# ---------- araçlar ----------

def test_slug_handles_turkish_and_accents():
    assert osm.slug("İstanbul") == "istanbul"
    assert osm.slug("Şanlıurfa") == "sanliurfa"
    assert osm.slug("Budapeşte") == "budapeste"
    assert osm.slug("São Paulo") == "sao-paulo"


def test_build_places_keeps_only_real_named_places():
    def node(i, **tags):
        return {"type": "node", "id": i, "lat": 41.0, "lon": 29.0, "tags": tags}
    raw = {"city": "X", "fetched_at": "2026-12-12T00:00:00",
           "geocode": {"lat": 41.0, "lon": 29.0, "wikidata": None, "display_name": "X"},
           "overpass": {"elements": [
               node(1, name="Müze", tourism="museum", wikidata="Q1"),
               node(2, name="Müze kopyası", tourism="attraction", wikidata="Q1"),  # aynı Q -> tek
               node(3, name="Padişah Türbesi", historic="tomb", wikidata="Q2"),     # kişi
               node(4, name="Olay yeri", tourism="attraction", wikidata="Q3"),      # koordinatsız
               node(5, tourism="museum", wikidata="Q4"),                             # adsız
               node(6, name="Otel", tourism="hotel", historic="building", wikidata="Q5"),
               node(7, name="Lokanta", amenity="restaurant", cuisine="turkish"),
               node(8, name="Anma plaketi", historic="memorial", memorial="plaque", wikidata="Q1"),
               node(9, name="Srem", historic="yes", wikidata="Q6"),                  # uzaktaki bölge
           ]},
           "wikidata": {"Q1": {"popularity": 50, "description": None, "is_place": True},
                        "Q2": {"popularity": 90, "description": None, "is_place": False},
                        "Q3": {"popularity": 40, "description": None, "is_place": False},
                        "Q4": {"popularity": 10, "description": None, "is_place": True},
                        "Q5": {"popularity": 5, "description": None, "is_place": True},
                        "Q6": {"popularity": 80, "description": None, "is_place": True,
                               "lat": 45.1, "lon": 19.6}}}
    places = places_filter.build_places(raw, "live")
    assert [(p["id"], p["category"]) for p in places] == [("osm-1", "museum"), ("osm-7", "food")]
    assert places[0]["source"]["url"] == "https://www.openstreetmap.org/node/1"
    assert places[0]["source"]["mode"] == "live"


def test_near_duplicates_are_dropped():
    def place(name, lat, lon, popularity):
        return {"name": name, "lat": lat, "lon": lon, "popularity": popularity}
    places = [
        place("Museu de Arte, Arquitetura e Tecnologia (MAAT)", 38.6957, -9.1932, 40),
        place("Museu Nacional do Azulejo", 38.7247, -9.1135, 35),
        place("MAAT - A Fábrica da Eletricidade", 38.6960, -9.1940, 20),    # ~80 m, "maat" ortak
        place("Museu Nacional de Arte Antiga", 38.7046, -9.1617, 30),      # "nacional" ortak ama uzak
    ]
    kept = [p["name"] for p in places_filter._drop_near_duplicates(places)]
    assert kept == ["Museu de Arte, Arquitetura e Tecnologia (MAAT)", "Museu Nacional do Azulejo",
                    "Museu Nacional de Arte Antiga"]


def test_long_walk_note_suggests_transit():
    group = [{"name": "A", "category": "history"}, {"name": "B", "category": "museum"}]
    assert "yürüme mesafesinde" in activity.rule_note(group, minutes=30)
    assert "toplu taşıma" in activity.rule_note(group, minutes=104)
    assert "Yağmur" in activity.rule_note(group, rainy=True, minutes=30)


def test_offline_falls_back_to_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(osm, "CACHE_DIR", tmp_path)            # önbellek boş

    def offline(city, **kwargs):
        raise urllib.error.URLError("internet yok")
    monkeypatch.setattr(osm, "fetch_raw", offline)
    catalog = osm.load_catalog(CITY)
    assert catalog["places"]
    assert all(p["source"]["mode"] == "snapshot" for p in catalog["places"])


def test_weather_rules():
    from datetime import date
    today = date(2026, 12, 12)
    assert weather.in_forecast_range(date(2026, 12, 20), today)
    assert not weather.in_forecast_range(date(2027, 3, 12), today)
    assert weather.rainy_days(41.0, 29.0, date(2027, 3, 12), 5, today) is None   # ağa gitmez
    assert weather.is_rainy(24.0, 100) and weather.is_rainy(1.5, 70)
    assert not weather.is_rainy(0.9, 63) and not weather.is_rainy(3.8, 8)


def test_route_order_and_minutes():
    points = [(41.0, 29.0), (41.02, 29.0), (41.01, 29.0)]
    assert route.best_order(points) in ([0, 2, 1], [1, 2, 0])
    assert route.walking_minutes([(41.0, 29.0)]) == 0
    one_km = route.walking_minutes([(41.0, 29.0), (41.009, 29.0)])
    assert 15 <= one_km <= 19        # ~1 km x 1,3 / 4,5 km/sa


# ---------- dünya geneli ----------

def test_names_work_in_any_script():
    assert places_filter._norm_name("თბილისის სამება") == "თბილისის სამება"       # Gürcüce boş kalmaz
    assert places_filter._norm_name("Ακρόπολη") != places_filter._norm_name("Παρθενώνας")
    assert osm.slug("東京").startswith("city-") and osm.slug("東京") != osm.slug("大阪")
    assert places_filter.display_name({"name": "Ακρόπολη"}, {"label_tr": "Akropolis"}) == "Akropolis"
    assert places_filter.display_name({"name": "Colosseo", "name:tr": "Kolezyum"}, {}) == "Kolezyum"
    assert places_filter.display_name({"name": "ბარათაშვილის ხიდი", "name:en": "Baratashvili Bridge"},
                            {}) == "Baratashvili Bridge"
    assert places_filter.display_name({"name": "Pantheon"}, {}) == "Pantheon"


def _write_snapshot(folder, file_name, city, qid, aliases):
    data = {"city": city, "city_wikidata": qid, "aliases": aliases, "center": {"lat": 48.2, "lon": 16.37},
            "places": json.loads(activity.SNAPSHOT.read_text(encoding="utf-8"))["places"]}
    (folder / file_name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_snapshot_found_by_alias_and_wikidata_id(monkeypatch, tmp_path):
    monkeypatch.setattr(osm, "SNAPSHOT_DIR", tmp_path)
    _write_snapshot(tmp_path, "places_viyana.json", "Viyana", "Q1741", ["Vienna", "Wien"])
    osm.build_index()
    assert osm.find_snapshot("Wien").name == "places_viyana.json"
    assert osm.find_snapshot("VIENNA").name == "places_viyana.json"
    assert osm.find_snapshot(qid="Q1741").name == "places_viyana.json"
    assert osm.find_snapshot("Atlantis") is None


def test_unknown_spelling_reaches_snapshot_through_geocoding(monkeypatch, tmp_path):
    monkeypatch.setattr(osm, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(osm, "CACHE_DIR", tmp_path / "cache")
    _write_snapshot(tmp_path, "places_viyana.json", "Viyana", "Q1741", ["Vienna"])
    osm.build_index()
    monkeypatch.setattr(osm, "geocode", lambda city: {"name": "Wien", "display_name": "Wien",
                                                      "lat": 48.2, "lon": 16.37, "wikidata": "Q1741"})

    def must_not_download(*args, **kwargs):
        raise AssertionError("hazır veri varken indirme yapılmamalı")
    monkeypatch.setattr(osm, "fetch_raw", must_not_download)
    assert osm.load_catalog("Vindobona")["city"] == "Viyana"


def test_geocode_prefers_city_centre_and_rejects_shops(monkeypatch):
    def result(category, lat, lon, qid=None):
        return {"category": category, "lat": str(lat), "lon": str(lon), "name": "Dubai",
                "display_name": "Dubai", "extratags": {"wikidata": qid} if qid else None}
    monkeypatch.setattr(osm, "_nominatim", lambda query: [
        result("boundary", 25.07, 55.19, "Q612"), result("place", 25.26, 55.29, "Q612")])
    place = osm.geocode("Dubai")
    assert (place["lat"], place["wikidata"]) == (25.26, "Q612")

    province = result("boundary", 40.05, 26.93) | {"addresstype": "province"}
    monkeypatch.setattr(osm, "_nominatim", lambda query: [province, result("place", 40.15, 26.41)])
    assert osm.geocode("Çanakkale")["lat"] == 40.15                  # il değil, şehir

    monkeypatch.setattr(osm, "_nominatim", lambda query: [result("amenity", 52.49, 13.37)])
    with pytest.raises(LookupError):
        osm.geocode("Kapadokya")
    assert osm.geocode("X", fallback=(1.0, 2.0))["lat"] == 1.0     # başkent: Wikidata koordinatı


def test_meal_is_never_first_in_the_day():
    group = [{"category": "food"}, {"category": "museum"}, {"category": "history"}]
    assert [p["category"] for p in activity._meal_in_middle(group)] == ["museum", "food", "history"]


@pytest.mark.parametrize("interest, category", [("nature", "nature"), ("shopping", "shopping"),
                                                ("nightlife", "nightlife"), ("art", "art")])
def test_interest_changes_the_plan(monkeypatch, interest, category):
    from backend.agents import preference
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setattr(activity.weather, "rainy_days", lambda *a, **k: set())
    request = preference._mock().model_copy(update={"interests": [interest]})
    places, days = activity.run(request, None)
    assert sum(p.category == category for p in places) >= 3
    assert "mekan koydum" in activity.interest_report(places, [interest])
