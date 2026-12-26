"""Aktivite & Rota ajanı. İnternete ve LLM'e gitmez: LLM ve hava taklit edilir,
gerçek veri olarak git'teki snapshot kullanılır."""
import json
from datetime import date, timedelta
import urllib.error
from itertools import combinations

import pytest

import backend.llm
from backend.agents import activity
from backend.contracts import Feedback, TripRequest
from backend.tools import hours, osm, places_filter, route, weather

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
    assert "within walking distance" in activity.rule_note(group, minutes=30)
    assert "public transport" in activity.rule_note(group, minutes=104)
    assert "Rain" in activity.rule_note(group, rainy=True, minutes=30)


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
    assert places_filter.display_name({"name": "Colosseo", "name:tr": "Kolezyum"},
                            {"label_en": "Colosseum"}) == "Colosseum"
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
    assert "I placed places for" in activity.interest_report(places, [interest])


def test_repository_file_wins_over_local_cache(monkeypatch, tmp_path):
    """Depodaki dosya ekipte herkeste aynı; eski yerel önbellek onu gölgelememeli."""
    monkeypatch.setattr(osm, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(osm, "CACHE_DIR", tmp_path / "cache")
    _write_snapshot(tmp_path, "places_viyana.json", "Viyana", "Q1741", [])
    osm.build_index()
    (tmp_path / "cache").mkdir()
    osm.cache_path("Viyana").write_text('{"bozuk": "eski önbellek"}', encoding="utf-8")
    assert osm.load_catalog("Viyana")["city"] == "Viyana"


def test_batch_download_keeps_existing_files(monkeypatch, tmp_path):
    from scripts import download_places
    monkeypatch.setattr(osm, "SNAPSHOT_DIR", tmp_path)
    _write_snapshot(tmp_path, "places_roma.json", "Roma", "Q220", [])
    before = (tmp_path / "places_roma.json").read_text(encoding="utf-8")

    def must_not_rewrite(*args, **kwargs):
        raise AssertionError("var olan dosya yeniden yazılmamalı")
    monkeypatch.setattr(download_places, "save_snapshot", must_not_rewrite)
    download_places.main(["Roma"])
    assert (tmp_path / "places_roma.json").read_text(encoding="utf-8") == before


def test_part_of_a_chosen_place_is_replaced():
    """Raffaello Odaları Vatikan Müzeleri'nin içinde: ikisi birlikte seçilirse parça çıkar."""
    def place(pid, qid, popularity, part_of=()):
        return {"id": pid, "name": pid, "category": "museum", "lat": 41.9, "lon": 12.45,
                "wikidata": qid, "popularity": popularity, "part_of": list(part_of)}
    pool = [place("vatikan", "Q182955", 90), place("raffaello", "Q249449", 60, ["Q182955"]),
            place("borghese", "Q2051", 50), place("sistina", "Q2943", 80, ["Q145093"])]
    kept = activity.drop_parts(["vatikan", "raffaello", "sistina"], pool, {"museum"})
    assert sorted(kept) == ["borghese", "sistina", "vatikan"]      # parça yerine sıradaki mekan
    assert activity.drop_parts(["raffaello", "borghese"], pool, {"museum"}) == ["raffaello", "borghese"]


def test_nightlife_shopping_and_art_are_classified():
    classify = places_filter.classify
    assert classify({"amenity": "bar"}) == "nightlife"
    assert classify({"amenity": "nightclub"}) == "nightlife"
    assert classify({"tourism": "gallery"}) == "art"
    assert classify({"amenity": "arts_centre"}) == "art"
    assert classify({"shop": "mall"}) == "shopping"
    assert classify({"amenity": "marketplace"}) == "shopping"                    # mahalle pazarı
    assert classify({"amenity": "marketplace", "wikidata": "Q668641"}) == "shopping"  # Mısır Çarşısı
    # Kapalıçarşı "tarihi bölge" etiketli; eskiden bu yüzden listeden düşüyordu
    assert classify({"amenity": "marketplace", "historic": "district", "tourism": "attraction",
                     "wikidata": "Q505954"}) == "shopping"
    assert classify({"historic": "district"}) is None


def test_extra_places_need_no_wikipedia_page_but_chains_are_dropped():
    def node(i, **tags):
        return {"type": "node", "id": i, "lat": 41.01, "lon": 28.97, "tags": tags}
    raw = {"geocode": {"lat": 41.0, "lon": 28.97, "display_name": "x", "wikidata": None},
           "fetched_at": "2026-12-13T00:00:00",
           "overpass": {"elements": []},
           "extras": {"elements": [node(1, name="Pera Bar", amenity="bar", website="x"),
                                   node(2, name="Zincir Bar", amenity="pub", brand="Zincir"),
                                   node(3, name="SALT", amenity="arts_centre"),
                                   node(4, name="Mahalle Pazarı", amenity="marketplace")]},
           "wikidata": {}}
    places = {p["name"]: p["category"] for p in places_filter.build_places(raw, "live")}
    assert places == {"Pera Bar": "nightlife", "SALT": "art", "Mahalle Pazarı": "shopping"}


def test_hand_made_city_file_keeps_its_places_when_upgraded(monkeypatch, tmp_path):
    from scripts import download_places
    monkeypatch.setattr(osm, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(osm, "CACHE_DIR", tmp_path / "cache")
    hand_made = {"city": "Roma", "places": [
        {"id": "osm-1", "name": "Kolezyum", "category": "history", "lat": 41.89, "lon": 12.49},
        {"id": "osm-9", "name": "Elle eklenen bar", "category": "nightlife", "lat": 41.9, "lon": 12.48}]}
    (tmp_path / "places_roma.json").write_text(json.dumps(hand_made), encoding="utf-8")
    monkeypatch.setattr(download_places, "upgrade_raw", lambda raw: False)
    monkeypatch.setattr(download_places, "_read", lambda path: (
        json.loads(path.read_text(encoding="utf-8")) if path.name.startswith("places_") else {}))
    fresh = {"places": [{"id": "osm-1", "part_of": ["Q1"], "opening_hours": "Mo-Su 09:00-19:00"}]}
    monkeypatch.setattr(download_places, "make_catalog", lambda raw, mode: fresh)
    (tmp_path / "cache").mkdir()
    osm.cache_path("Roma").write_text("{}", encoding="utf-8")

    assert "korundu" in download_places.upgrade_snapshot("Roma")
    after = json.loads((tmp_path / "places_roma.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in after["places"]] == ["Kolezyum", "Elle eklenen bar"]
    assert after["places"][0]["part_of"] == ["Q1"] and after["schema"] == download_places.SCHEMA
    assert download_places.upgrade_snapshot("Roma") == "güncel"
    # Sonraki bir sürümde de (schema artınca) elle üretilmiş sayılır, yeniden üretilmez
    monkeypatch.setattr(download_places, "SCHEMA", download_places.SCHEMA + 1)
    monkeypatch.setattr(download_places, "save_snapshot", lambda *a, **k: pytest.fail("yeniden üretildi"))
    assert "korundu" in download_places.upgrade_snapshot("Roma")


def test_opening_hours_reader():
    from backend.tools.hours import closed_weekdays
    assert closed_weekdays("Tu-Su 10:00-18:00") == {0}                     # pazartesi kapalı
    assert closed_weekdays("Mo off; Tu-Su 10:00-18:00") == {0}
    assert closed_weekdays("Sa,Su 10:30-18:00") == {0, 1, 2, 3, 4}
    assert closed_weekdays("Fr-Mo 10:00-16:00") == {1, 2, 3}                # hafta sonunu saran aralık
    assert closed_weekdays("closed") == set(range(7))                      # kalıcı olarak kapalı
    assert closed_weekdays("Mo-Su,PH 09:00-18:00") == set()
    assert closed_weekdays("Apr-Oct: Tu-Su 09:00-19:00") == set()          # mevsimlik: bilinmiyor
    assert closed_weekdays("sunrise-sunset") == closed_weekdays(None) == set()


def test_museum_is_not_planned_on_its_closed_day():
    """11 Ocak 2027 pazartesi: pazartesi kapalı müze o güne konmaz."""
    def place(pid, lat, spec=None, category="museum"):
        return {"id": pid, "name": pid, "category": category, "lat": lat, "lon": 12.48,
                "opening_hours": spec, "indoor": True}
    closed_monday = place("muze", 41.90, "Tu-Su 09:00-18:00")
    groups = [[closed_monday, place("a", 41.901)], [place("b", 41.95), place("c", 41.951)]]
    monday = date(2027, 1, 11)
    arranged = activity.assign_days(groups, set(), monday)
    assert closed_monday not in arranged[0]                          # grup salıya kaydı

    stuck = [[closed_monday, place("a", 41.901)]]                    # tek gün: başka yer konur
    spare = [place("acik", 41.902, "Mo-Su 10:00-18:00"), place("uzak", 42.5)]
    fixed = activity.replace_closed(stuck, spare + stuck[0], monday)
    assert [p["id"] for p in fixed[0]] == ["acik", "a"]


def test_permanently_closed_place_is_never_planned(live, monkeypatch):
    catalog = snapshot_catalog()
    first = max(catalog["places"], key=lambda p: p.get("popularity", 0))   # kural ilk onu seçerdi
    first["opening_hours"] = "closed"
    monkeypatch.setattr(activity, "load_catalog", lambda city, mode: catalog)
    live([RuntimeError("LLM kapalı"), RuntimeError("LLM kapalı")])
    places, _ = activity.run(make_request(nights=3), None)
    assert first["id"] not in {p.id for p in places}


def test_meal_goes_in_the_middle_with_least_detour():
    def p(pid, lat, lon, category="history"):
        return {"id": pid, "name": pid, "category": category, "lat": lat, "lon": lon}
    day = [p("a", 41.90, 12.40), p("b", 41.90, 12.50)]                # rota batıdan doğuya
    on_the_way = p("yolda", 41.901, 12.45, "food")
    near_centre_but_off = p("sapma", 41.93, 12.45, "food")          # merkeze yakın ama yoldan uzak
    [planned] = activity.insert_meals([day], [near_centre_but_off, on_the_way])
    assert [x["id"] for x in planned] == ["a", "yolda", "b"]


def test_real_walking_time_is_used_when_available():
    a, b = (41.0256, 28.9741), (41.0086, 28.9802)
    assert route.walking_minutes([a, b], {(a, b): 35.0}) == 35
    assert route.walking_minutes([a, b]) == route.walking_minutes([a, b], {})   # tablo yoksa tahmin
    assert route.foot_table([a, b]) is None                                     # testte internet yok


def test_famous_bazaar_is_offered_even_without_shopping_interest(live, monkeypatch):
    catalog = snapshot_catalog()
    bazaar = {"id": "osm-kapali", "name": "Kapalı Çarşı", "category": "shopping", "lat": 41.0107,
              "lon": 28.9681, "popularity": 999, "indoor": True,
              "source": catalog["places"][0]["source"]}
    mall = {**bazaar, "id": "osm-avm", "name": "Sıradan AVM", "popularity": 0}
    catalog["places"] += [bazaar, mall]
    monkeypatch.setattr(activity, "load_catalog", lambda city, mode: catalog)
    live([RuntimeError("LLM kapalı"), RuntimeError("LLM kapalı")])
    places, _ = activity.run(make_request(nights=2, interests=["tarih"]), None)
    ids = {p.id for p in places}
    assert "osm-kapali" in ids and "osm-avm" not in ids


def test_notes_get_real_descriptions_to_work_with(live):
    seen = []

    def notes(data):
        seen.append(data)
        return {"notes": {str(d["day"]): "Güzel bir gün." for d in data["days"]}}
    live([lambda data: {"place_ids": [p["id"] for p in data["places"][:data["count"]]]}, notes])
    places, _ = activity.run(make_request(nights=1), None)
    given = [p for d in seen[0]["days"] for p in d["places"]]
    described = {p["name"]: p.get("description") for p in snapshot_catalog()["places"]}
    assert all(p["description"] == described.get(p["name"]) for p in given)
    assert any(p["description"] for p in given)                      # örnek veride açıklama var


def test_two_half_day_museums_are_not_stacked_on_one_day():
    def p(pid, category, popularity, lat):
        return {"id": pid, "name": pid, "category": category, "popularity": popularity,
                "lat": lat, "lon": 12.45}
    louvre_like = [p("vatikan", "museum", 150, 41.900), p("louvre", "museum", 160, 41.901)]
    small = [p("cesme", "sight", 20, 41.902), p("meydan", "sight", 15, 41.903)]
    balanced = activity.balance_durations([louvre_like, small], activity.DAY_MINUTES["relaxed"])
    assert all(len(day) == 2 for day in balanced)                        # sayı değişmez
    assert [sum(x["category"] == "museum" for x in day) for day in balanced] == [1, 1]
    far = [p("cesme", "sight", 20, 42.5), p("meydan", "sight", 15, 42.501)]   # 60 km öte
    assert activity.balance_durations([louvre_like, far], 300) == [louvre_like, far]


def test_late_arrival_and_early_flight_home_shorten_first_and_last_day(live):
    live([RuntimeError("LLM kapalı"), RuntimeError("LLM kapalı")])
    request = make_request(nights=3, start_date=date(2027, 3, 12), pace="normal", interests=["tarih"])
    places, days = activity.run(request, None, arrive="2027-03-12 19:30", depart="2027-03-15 10:40")
    sizes = [len(d.place_ids) for d in days]
    assert sizes[0] == 0 and sizes[-1] == 0 and all(n == 3 for n in sizes[1:-1])
    assert "Arrival day" in days[0].note and "Departure day" in days[-1].note

    _, half = activity.run(request, None, arrive="2027-03-12 13:00", depart="2027-03-15 15:00")
    assert [len(d.place_ids) for d in half] in ([2, 3, 3, 1], [1, 3, 3, 2])  # yarım günler
    _, normal = activity.run(request, None)
    assert [len(d.place_ids) for d in normal] == [3, 3, 3, 3]                 # saat yoksa değişmez


def test_day_factors():
    start = date(2027, 1, 11)
    assert activity.day_factors(3, start) == [1, 1, 1]
    assert activity.day_factors(3, start, "2027-01-11 07:45", "2027-01-13 20:00") == [1, 1, 1]
    assert activity.day_factors(3, start, "2027-01-11 12:10", "2027-01-13 11:40") == [0.5, 1, 0]
    assert activity.day_factors(3, start, "bozuk", None) == [1, 1, 1]


def test_opening_hours_with_comma_between_rules():
    # Roma'daki bir restoran: pazartesi akşam, salı-cumartesi gün boyu açık, pazar kapalı
    assert hours.closed_weekdays("Mo 19:00-23:00,Tu-Sa 12:00-23:00") == {6}
    assert hours.closed_weekdays("Mo off, Tu-Su 09:00-17:00") == {0}
    assert hours.closed_weekdays("Mo,We 10:00-12:00,14:00-18:00") == {1, 3, 4, 5, 6}


def test_every_interest_gets_at_least_one_place():
    def p(pid, category, popularity):
        return {"id": pid, "name": pid, "category": category, "popularity": popularity}
    pool = [p(f"h{i}", "history", 100 - i) for i in range(6)] + [p("galeri", "art", 5)]
    chosen = [f"h{i}" for i in range(4)]
    covered = activity.cover_each_interest(chosen, pool, ["tarih", "sanat"])
    assert "galeri" in covered and len(covered) == 4 and "h0" in covered
    assert activity.cover_each_interest(chosen, pool, ["tarih"]) == chosen


def test_most_famous_places_are_kept():
    def p(pid, category, popularity):
        return {"id": pid, "name": pid, "category": category, "popularity": popularity}
    pool = [p("kolezyum", "history", 148), p("sanpietro", "history", 133)] + \
           [p(f"m{i}", "museum", 30 - i) for i in range(8)]
    chosen = [f"m{i}" for i in range(6)]                    # LLM yalnızca müze seçmiş
    kept = activity.keep_famous(chosen, pool, {"museum"})
    assert {"kolezyum", "sanpietro"} <= set(kept) and len(kept) == 6
    assert "m0" in kept                                     # en az popüler müzeler çıkar


def test_restaurant_is_not_planned_on_its_closed_day():
    def p(pid, lat, opening=None):
        return {"id": pid, "name": pid, "category": "food", "lat": lat, "lon": 2.17,
                "opening_hours": opening}
    day = [{"id": "a", "name": "a", "category": "history", "lat": 41.38, "lon": 2.17},
           {"id": "b", "name": "b", "category": "history", "lat": 41.39, "lon": 2.17}]
    closed_monday = p("leopoldo", 41.385, "Tu-Fr 13:30-15:30,20:30-23:00; Sa-Su 13:30-16:00")
    further = p("acik", 41.40)
    monday = date(2027, 1, 11)
    [planned] = activity.insert_meals([day], [closed_monday, further], monday)
    assert "leopoldo" not in [x["id"] for x in planned] and "acik" in [x["id"] for x in planned]
    [tuesday] = activity.insert_meals([day], [closed_monday, further], monday + timedelta(days=1))
    assert "leopoldo" in [x["id"] for x in tuesday]


def test_midday_return_flight_leaves_last_day_empty():
    start = date(2027, 1, 11)
    assert activity.day_factors(3, start, None, "2027-01-13 13:10")[-1] == 0
    assert activity.day_factors(3, start, None, "2027-01-13 16:00")[-1] == 0.5


@pytest.mark.parametrize("interests", [[], ["tarih", "yemek"], ["müze", "alışveriş"], ["sanat", "doğa"]])
@pytest.mark.parametrize("pace", ["relaxed", "normal", "busy"])
def test_rome_vatican_is_one_visit(monkeypatch, interests, pace):
    """Sistina ayrı durak olmaz; Vatikan Müzeleri ile San Pietro aynı güne düşer; hızlı yemek önerilmez."""
    catalog = activity.osm.load_catalog("Roma")
    monkeypatch.setattr(activity, "load_catalog", lambda city, mode: catalog)
    request = TripRequest(origin="IST", destination="Roma", start_date=date(2027, 1, 14), nights=4,
                          budget_try=80000, interests=interests, pace=pace)
    for arrive in ("2027-01-14 08:00", "2027-01-14 13:00"):
        places, days = activity.run(request, None, arrive=arrive, depart="2027-01-18 13:10")
        names = {p.id: p.name for p in places}
        by_day = [[names[i] for i in d.place_ids] for d in days]
        assert "Sistina Şapeli" not in names.values()
        assert "Fonzie - The Burger's House" not in names.values()
        assert by_day[-1] == []
        vatican = {n: i for i, day in enumerate(by_day) for n in day
                   if n in ("Vatikan Müzeleri", "San Pietro Bazilikası")}
        if len(set(vatican.values())) > 1:          # yalnızca günde tek mekan varken ayrılabilir
            assert max(len(day) for day in by_day) <= 2, by_day


def test_lunch_does_not_split_two_places_next_to_each_other():
    """San Pietro ile Vatikan Müzeleri yan yana: yemek aralarına girip aynı yolu iki kez yürütmez."""
    def place(name, lat, lon, category="history"):
        return {"id": name, "name": name, "category": category, "lat": lat, "lon": lon}

    group = [place("St. Peter's", 41.9022, 12.4537), place("Vatican Museums", 41.9065, 12.4536)]
    meal = place("Trattoria", 41.8890, 12.4700, "food")
    assert [p["name"] for p in activity.insert_meals([group], [meal])[0]] == \
        ["St. Peter's", "Vatican Museums", "Trattoria"]


def test_overpass_switches_to_next_server(monkeypatch):
    """Ana Overpass sunucusu 502 verirse sıradaki sunucu denenir."""
    asked = []

    def fake(url, data=None, headers=None, timeout=120):
        asked.append(url)
        if len(asked) == 1:
            raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, None)
        return {"elements": []}
    monkeypatch.setattr(osm, "request_json", fake)
    monkeypatch.setattr(osm.time, "sleep", lambda s: None)
    monkeypatch.setattr(osm, "_good_server", [0])
    assert osm._overpass("q", attempts=3, wait=0) == {"elements": []}
    assert asked[0] == osm.OVERPASS_URLS[0] and asked[1] == osm.OVERPASS_URLS[1]
    assert osm._good_server[0] == 1                                  # sonraki sorgu çalışan sunucudan başlar


def test_failed_download_is_not_retried_at_once(monkeypatch, tmp_path):
    """Ajan döngüsü aktiviteyi birkaç kez çalıştırır: indirilemeyen şehir her turda yeniden beklenmesin."""
    monkeypatch.setattr(osm, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm, "geocode", lambda city, *a, **k: {"lat": 1.0, "lon": 1.0, "wikidata": None})
    monkeypatch.setattr(osm, "_failed_downloads", {})
    calls = []

    def down(city, **kwargs):
        calls.append(city)
        raise urllib.error.URLError("sunucu kapalı")
    monkeypatch.setattr(osm, "fetch_raw", down)
    for _ in range(2):
        with pytest.raises(osm.PlaceDataError):
            osm.load_catalog("Yokkoy")
    assert calls == ["Yokkoy"]                                     # ikinci kez ağa gidilmedi
