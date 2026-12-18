"""Ulaşım & Konaklama ajanı testleri. İnternete çıkmaz."""
import io
import json
import urllib.error
from datetime import datetime

import pytest

from backend.agents import preference, travel
from backend.contracts import Feedback
from backend.tools import cache, serpapi

# Doküman örneğinin yapısını taklit eden KÜÇÜK sahte cevaplar (gerçek veri değil).
FAKE_FLIGHTS = {
    "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?x"},
    "best_flights": [{
        "flights": [
            {"departure_airport": {"id": "ESB", "time": "2027-03-12 07:00"},
             "arrival_airport": {"id": "IST", "time": "2027-03-12 08:10"}, "airline": "AJet"},
            {"departure_airport": {"id": "IST", "time": "2027-03-12 10:00"},
             "arrival_airport": {"id": "FCO", "time": "2027-03-12 12:00"}, "airline": "Turkish"},
        ],
        "price": 180,
    }],
    "other_flights": [
        {"flights": [{"departure_airport": {"id": "ESB", "time": "2027-03-12 09:00"},
                      "arrival_airport": {"id": "FCO", "time": "2027-03-12 11:30"},
                      "airline": "Pegasus"}], "price": 150},
        {"flights": [], "price": 99},   # bacak yok -> atlanır
    ],
}
FAKE_HOTELS = {
    "properties": [
        {"name": "Hotel A", "total_rate": {"extracted_lowest": 400}, "overall_rating": 4.5,
         "check_in_time": "3:00 PM", "check_out_time": "11:00 AM",
         "gps_coordinates": {"latitude": 41.9, "longitude": 12.5}},
        {"name": "Hotel B", "rate_per_night": {"extracted_lowest": 50}},   # toplam yok -> 50*4
        {"name": "Fiyatsız"},                                               # atlanır
    ],
}
NOW = datetime(2026, 12, 12)


def request():
    return preference._mock()   # Ankara -> Roma, 4 gece (MODE'dan bağımsız)


def test_mock_offers_have_source_and_one_of_each():
    offers, selected = travel.run(request(), None)
    assert all(o.source for o in offers)
    kinds = {o.id: o.kind for o in offers}
    assert sorted(kinds[i] for i in selected) == ["flight", "hotel"]


def test_feedback_changes_selection_and_respects_limit():
    req = request()
    _, first = travel.run(req, None)
    _, second = travel.run(req, Feedback(target="travel", instruction="ucuz",
                                         max_total_try=23_000))
    assert first != second
    assert second == ["F2", "H2"]   # 400 EUR = 22.164 TL, sığan tek ikili


def test_impossible_limit_gives_cheapest_pair():
    _, selected = travel.run(request(), Feedback(target="travel", instruction="ucuz",
                                                 max_total_try=1))
    assert selected == ["F2", "H2"]


def test_parse_flights_and_hotels():
    flights = serpapi.parse_flights(FAKE_FLIGHTS, NOW, "live")
    assert [f.id for f in flights] == ["F1", "F2"]
    assert flights[0].details["stops"] == 1
    assert flights[0].details["airline"] == "AJet, Turkish"
    assert flights[0].details["arrive"] == "2027-03-12 12:00"
    assert set(flights[0].details) == {"airline", "depart", "arrive", "return_depart",
                                       "return_arrive", "stops", "rating", "duration_min",
                                       "logo", "from_code", "to_code", "via"}
    hotels = serpapi.parse_hotels(FAKE_HOTELS, 4, NOW, "cache")
    assert [h.price for h in hotels] == [400, 200]
    assert hotels[0].details["lat"] == 41.9
    assert set(hotels[0].details) == {"rating", "address", "checkin", "checkout", "lat", "lon",
                                      "image", "reviews", "stars"}
    assert all(o.source.provider == "serpapi" and o.currency == "EUR" for o in flights + hotels)
    assert hotels[1].source.mode == "cache"


def test_cache_prevents_second_api_call(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setenv("SERPAPI_KEY", "test-anahtar")
    calls = []

    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return json.dumps(FAKE_HOTELS).encode()

    def fake_urlopen(req, timeout):
        calls.append(req.full_url)
        return FakeResponse()

    monkeypatch.setattr(serpapi.urllib.request, "urlopen", fake_urlopen)
    params = serpapi.hotel_params(request())
    _, _, mode1 = serpapi.search(params)
    _, _, mode2 = serpapi.search(params)
    assert (mode1, mode2, len(calls)) == ("live", "cache", 1)
    saved = next(tmp_path.iterdir()).read_text(encoding="utf-8")
    assert "test-anahtar" not in saved and "test-anahtar" not in next(tmp_path.iterdir()).name


def test_live_falls_back_to_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setattr(travel, "SNAPSHOT_DIR", tmp_path)
    (tmp_path / "offers_roma.json").write_text(travel.EXAMPLE.read_text(encoding="utf-8"),
                                               encoding="utf-8")

    def offline(req):
        raise OSError("internet yok")
    monkeypatch.setattr(serpapi, "fetch_offers", offline)
    offers, selected = travel.run(request(), None)
    assert offers and all(o.source.mode == "snapshot" for o in offers)
    assert len(selected) == 2


def test_live_without_snapshot_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(travel, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(serpapi, "fetch_offers", lambda req: [])
    with pytest.raises(RuntimeError, match="no recorded backup data"):
        travel.run(request(), None)


@pytest.mark.parametrize("answer, expected", [
    ({"flight_id": "F2", "hotel_id": "H1", "reason": "x"}, ["F2", "H1"]),   # geçerli
    ({"flight_id": "F9", "hotel_id": "H1"}, ["F1", "H1"]),                  # uydurma -> kural
    ({"flight_id": "H1", "hotel_id": "F1"}, ["F1", "H1"]),                  # yanlış tür -> kural
])
def test_llm_selection_is_validated(monkeypatch, answer, expected):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: travel._read_offers(travel.EXAMPLE))
    import backend.llm
    monkeypatch.setattr(backend.llm, "ask_json", lambda system, user: answer)
    _, selected = travel.run(request(), None)
    assert selected == expected


def test_llm_choice_over_limit_is_rejected(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: travel._read_offers(travel.EXAMPLE))
    import backend.llm
    monkeypatch.setattr(backend.llm, "ask_json",
                        lambda s, u: {"flight_id": "F1", "hotel_id": "H1"})
    _, selected = travel.run(request(), Feedback(target="travel", instruction="ucuz",
                                                 max_total_try=23_000))
    assert selected == ["F2", "H2"]


# ---------- Hasan: kayıtlı veri ölçekleme, notlar, gerekçe ----------

def _snapshot_with_meta(tmp_path, monkeypatch):
    raw = json.loads(travel.EXAMPLE.read_text(encoding="utf-8"))
    raw["_meta"] = {"origin": "ANK", "start_date": "2027-01-11", "nights": 4, "travelers": 1}
    (tmp_path / "offers_roma.json").write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(travel, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    def offline(req):
        raise OSError("internet yok")
    monkeypatch.setattr(serpapi, "fetch_offers", offline)


def test_snapshot_is_scaled_and_mismatch_is_noted(tmp_path, monkeypatch):
    _snapshot_with_meta(tmp_path, monkeypatch)
    req = request().model_copy(update={"origin": "IST", "nights": 2, "travelers": 2})
    offers, _, notes = travel.plan(req, None)
    by_id = {o.id: o for o in offers}
    assert by_id["H1"].price == 240 and by_id["H1"].title.endswith("(2 nights)")   # 480 € / 4 gece × 2
    assert by_id["F1"].price == 440                                                # 220 € × 2 kişi
    text = " ".join(notes)
    assert "OSError: internet yok" in text and "scaled" in text
    assert "Flights depart from Ankara; live data is needed for Istanbul" in text
    assert "dates belong to the recorded data" in text


def _live_llm(monkeypatch, answer):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: travel._read_offers(travel.EXAMPLE))
    sent = []
    import backend.llm
    def ask(system, user):
        sent.append(json.loads(user))
        return answer
    monkeypatch.setattr(backend.llm, "ask_json", ask)
    return sent


def test_llm_reason_is_noted_and_budget_guide_is_sent(monkeypatch):
    sent = _live_llm(monkeypatch, {"flight_id": "F2", "hotel_id": "H2", "reason": "Merkezi ve uygun."})
    _, selected, notes = travel.plan(request(), None)
    assert selected == ["F2", "H2"] and notes == ["Reason: Merkezi ve uygun."]
    assert sent[0]["flight_plus_hotel_budget_try"] > 0          # bütçe − günlük harcama


@pytest.mark.parametrize("reason", ["Toplam 300 euro.", "", None])
def test_reason_with_numbers_or_empty_is_hidden(monkeypatch, reason):
    _live_llm(monkeypatch, {"flight_id": "F2", "hotel_id": "H2", "reason": reason})
    _, _, notes = travel.plan(request(), None)
    assert notes == []


def test_rule_fallback_is_noted(monkeypatch):
    _live_llm(monkeypatch, {"flight_id": "F9", "hotel_id": "H1"})
    _, _, notes = travel.plan(request(), None)
    assert notes == ["The LLM selection could not be used (an id that is not in the list or has the wrong type); chose by rule."]


def test_reason_hidden_when_choice_exceeds_budget_guide(monkeypatch):
    _live_llm(monkeypatch, {"flight_id": "F1", "hotel_id": "H1", "reason": "Bütçeye uygun."})
    tight = request().model_copy(update={"budget_try": 20_000})   # günlük ~16.6k düşünce ~3.4k kalır
    _, selected, notes = travel.plan(tight, None)
    assert selected == ["F1", "H1"]                                 # ilk tur: denetçi karar verir
    assert notes == ["The chosen flight and hotel exceed what is left of the budget after daily spending."]


# ---------- Mantıksız tekliflerin elenmesi ve dönüş uçuşu ----------

def _offer(offer_id, kind, price, **details):
    base = travel._read_offers(travel.EXAMPLE)[0]
    return base.model_copy(update={"id": offer_id, "kind": kind, "price": price, "details": details})


def test_very_long_layover_and_fake_cheap_hotel_are_dropped():
    offers = [_offer("F1", "flight", 250, duration_min=1085), _offer("F2", "flight", 300, duration_min=385)]
    offers += [_offer(f"H{i}", "hotel", price) for i, price in enumerate([45, 300, 320, 340, 360], start=1)]
    notes = []
    ids = {o.id for o in travel.sensible(offers, notes)}
    assert "F1" not in ids and "F2" in ids and "H1" not in ids and "H2" in ids
    assert len(notes) == 2


def test_flat_that_is_too_small_is_skipped():
    raw = {"search_parameters": {"adults": "4"}, "properties": [
        {"name": "Küçük daire", "essential_info": ["Sleeps 2"], "total_rate": {"extracted_lowest": 100}},
        {"name": "Büyük daire", "essential_info": ["Sleeps 5"], "total_rate": {"extracted_lowest": 200}}]}
    assert [o.title for o in serpapi.parse_hotels(raw, 3, NOW, "live")] == ["Büyük daire (3 nights)"]


def test_return_flight_is_added_with_its_price(monkeypatch):
    out = {"best_flights": [{"departure_token": "T", "price": 180, "flights": [
        {"departure_airport": {"id": "ESB", "time": "2027-03-12 07:00"}, "arrival_airport": {"id": "FCO"}}]}]}
    back = {"best_flights": [
        {"price": 180, "total_duration": 1200, "flights": [
            {"departure_airport": {"time": "2027-03-16 05:00"}, "arrival_airport": {"time": "2027-03-17 01:00"}}]},
        {"price": 200, "total_duration": 300, "flights": [
            {"departure_airport": {"time": "2027-03-16 14:00"}, "arrival_airport": {"time": "2027-03-16 19:00"}}]}]}
    monkeypatch.setattr(serpapi, "search", lambda params: (back if "departure_token" in params else out, NOW, "live"))
    offer = _offer("F1", "flight", 180.0, depart="2027-03-12 07:00")
    full = serpapi.with_return(request(), offer)
    assert full.details["return_depart"] == "2027-03-16 14:00" and full.price == 200


def test_old_cache_is_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    cache.put("serpapi", {"q": 1}, {"ok": True})
    assert cache.get("serpapi", {"q": 1})
    monkeypatch.setattr(cache, "MAX_AGE", -cache.MAX_AGE)
    assert cache.get("serpapi", {"q": 1}) is None


def test_bigger_budget_sees_better_options():
    offers = [_offer(f"F{i}", "flight", 100 + 40 * i, stops=0 if i > 11 else 1, duration_min=300) for i in range(15)]
    offers += [_offer(f"H{i}", "hotel", 100 + 100 * i, rating=3.0 + i / 10) for i in range(15)]
    rates = {"EUR": 1.0}
    tight, rich = travel.candidates(offers, 350, rates), travel.candidates(offers, 5000, rates)
    assert max(o.price for o in tight[1]) <= 300                       # dar bütçe: ucuz oteller
    assert "H14" in [o.id for o in rich[1]] and "F14" in [o.id for o in rich[0]]
    req = request().model_copy(update={"budget_try": 200_000})
    assert travel.spending_style(req, *rich, 5000, rates).startswith("Budget is generous")
    assert travel.spending_style(req, *tight, 250, rates).startswith("Budget is tight")


def test_empty_flight_answer_is_retried_with_one_airport(monkeypatch):
    asked = []
    def search(params):
        asked.append(params["arrival_id"])
        if "," in params["arrival_id"]:
            raise RuntimeError("SerpApi hatası: Google Flights hasn't returned any results for this query.")
        return FAKE_FLIGHTS, NOW, "live"
    monkeypatch.setattr(serpapi, "search", search)
    *_, used = serpapi.flight_search(request())
    assert asked == ["FCO,CIA", "FCO"] and used["arrival_id"] == "FCO"


def test_false_direct_or_central_claim_is_caught():
    flight = _offer("F1", "flight", 100, stops=1)
    far = _offer("H1", "hotel", 100, lat=41.99, lon=12.60)
    req = request()
    assert not travel.true_claims("Direkt uçuş seçildi.", req, [flight, far])
    assert not travel.true_claims("Merkezi konumda bir otel.", req, [flight, far])
    assert travel.true_claims("Uygun fiyatlı bir seçim.", req, [flight, far])


# ---------- Yedek SerpApi hesapları ----------


def _keys(monkeypatch, *keys):
    for var in serpapi.KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    for var, key in zip(serpapi.KEY_VARS, keys):
        monkeypatch.setenv(var, key)


def _fake_api(monkeypatch, answers: dict):
    """answers: anahtar -> HTTP kodu (int) ya da JSON cevap (dict). Kullanılan anahtarları döner."""
    used = []

    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def urlopen(req, timeout):
        key = req.full_url.split("api_key=")[1]
        used.append(key)
        answer = answers[key]
        if isinstance(answer, int):
            body = json.dumps({"error": "Your account has run out of searches."}).encode()
            raise urllib.error.HTTPError(req.full_url, answer, "hata", {}, io.BytesIO(body))
        return Response(json.dumps(answer).encode())

    monkeypatch.setattr(serpapi.urllib.request, "urlopen", urlopen)
    return used


@pytest.fixture
def no_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)


def test_quota_exhausted_switches_to_next_account(monkeypatch, no_cache):
    _keys(monkeypatch, "anahtar1", "anahtar2", "anahtar3")
    used = _fake_api(monkeypatch, {"anahtar1": 429, "anahtar2": FAKE_HOTELS, "anahtar3": FAKE_HOTELS})
    raw, _, mode = serpapi.search(serpapi.hotel_params(request()))
    assert used == ["anahtar1", "anahtar2"] and mode == "live" and raw == FAKE_HOTELS


def test_invalid_key_is_skipped_and_empty_vars_ignored(monkeypatch, no_cache):
    _keys(monkeypatch, "anahtar1", "", "anahtar3")
    used = _fake_api(monkeypatch, {"anahtar1": 401, "anahtar3": FAKE_HOTELS})
    serpapi.search(serpapi.hotel_params(request()))
    assert used == ["anahtar1", "anahtar3"]


def test_all_accounts_exhausted_error_hides_keys(monkeypatch, no_cache):
    _keys(monkeypatch, "gizli1", "gizli2")
    _fake_api(monkeypatch, {"gizli1": 429, "gizli2": 429})
    with pytest.raises(RuntimeError) as error:
        serpapi.search(serpapi.hotel_params(request()))
    text = str(error.value)
    assert "All SerpApi accounts are unavailable" in text and "run out of searches" in text
    assert "gizli" not in text


def test_no_results_does_not_try_other_accounts(monkeypatch, no_cache):
    _keys(monkeypatch, "anahtar1", "anahtar2")
    no_results = {"error": "Google Flights hasn't returned any results for this query."}
    used = _fake_api(monkeypatch, {"anahtar1": no_results, "anahtar2": FAKE_FLIGHTS})
    with pytest.raises(RuntimeError, match="hasn't returned any results"):
        serpapi.search(serpapi.flight_params(request()))
    assert used == ["anahtar1"]


def test_server_error_does_not_try_other_accounts(monkeypatch, no_cache):
    _keys(monkeypatch, "anahtar1", "anahtar2")
    used = _fake_api(monkeypatch, {"anahtar1": 503, "anahtar2": FAKE_HOTELS})
    with pytest.raises(RuntimeError, match="HTTP 503"):
        serpapi.search(serpapi.hotel_params(request()))
    assert used == ["anahtar1"]


@pytest.mark.parametrize("wish", ["direct flight", "nonstop please", "direkt uçuş", "aktarmasız olsun"])
def test_missing_direct_flight_is_said_in_both_languages(monkeypatch, wish):
    """İngilizce istek de Türkçe istek gibi "direkt uçuş yok" notunu çıkarmalı."""
    offers = [o.model_copy(update={"details": {**o.details, "stops": 1}}) if o.kind == "flight" else o
              for o in travel.load_snapshot(request())]
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: offers)
    _, _, notes = travel.plan(request().model_copy(update={"wishes": wish}), None)
    assert any("could not find a direct flight" in note for note in notes)


def _flight(offer_id, price, stops, minutes, airline="AJet"):
    base = next(o for o in travel.load_snapshot(request()) if o.kind == "flight")
    details = {**base.details, "stops": stops, "duration_min": minutes, "airline": airline,
               "depart": "2027-01-11 08:00", "arrive": "2027-01-11 12:00", "return_depart": None}
    return base.model_copy(update={"id": offer_id, "price": price, "details": details})


def test_cheaper_flight_that_is_as_good_wins():
    flights = [_flight("F1", 600, 1, 500, "Turkish Airlines"), _flight("F2", 300, 1, 400, "Pegasus"),
               _flight("F3", 200, 2, 300)]                     # daha ucuz ama daha çok aktarmalı
    notes = []
    assert travel.cheaper_twin(request(), ["F1", "H1"], flights, notes) == ["F2", "H1"] and notes
    thy = request().model_copy(update={"wishes": "THY ile gitmek istiyorum"})
    assert travel.cheaper_twin(thy, ["F1", "H1"], flights, []) == ["F1", "H1"]
