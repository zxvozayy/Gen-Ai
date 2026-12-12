"""Ulaşım & Konaklama ajanı testleri. İnternete çıkmaz."""
import json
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
                                       "return_arrive", "stops", "rating"}
    hotels = serpapi.parse_hotels(FAKE_HOTELS, 4, NOW, "cache")
    assert [h.price for h in hotels] == [400, 200]
    assert hotels[0].details["lat"] == 41.9
    assert set(hotels[0].details) == {"rating", "address", "checkin", "checkout", "lat", "lon"}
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
    with pytest.raises(RuntimeError, match="snapshot yok"):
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
    assert by_id["H1"].price == 240 and by_id["H1"].title.endswith("(2 gece)")   # 480 € / 4 gece × 2
    assert by_id["F1"].price == 440                                                # 220 € × 2 kişi
    text = " ".join(notes)
    assert "OSError: internet yok" in text and "ölçeklendi" in text
    assert "Ankara çıkışlı; İstanbul için canlı veri gerekir" in text
    assert "tarihleri kayıtlı veriye aittir" in text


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
    assert selected == ["F2", "H2"] and notes == ["Gerekçe: Merkezi ve uygun."]
    assert sent[0]["flight_plus_hotel_budget_try"] > 0          # bütçe − günlük harcama


@pytest.mark.parametrize("reason", ["Toplam 300 euro.", "", None])
def test_reason_with_numbers_or_empty_is_hidden(monkeypatch, reason):
    _live_llm(monkeypatch, {"flight_id": "F2", "hotel_id": "H2", "reason": reason})
    _, _, notes = travel.plan(request(), None)
    assert notes == []


def test_rule_fallback_is_noted(monkeypatch):
    _live_llm(monkeypatch, {"flight_id": "F9", "hotel_id": "H1"})
    _, _, notes = travel.plan(request(), None)
    assert notes == ["LLM seçimi kullanılamadı (listede olmayan ya da yanlış türde id); kurala göre seçildi."]


def test_reason_hidden_when_choice_exceeds_budget_guide(monkeypatch):
    _live_llm(monkeypatch, {"flight_id": "F1", "hotel_id": "H1", "reason": "Bütçeye uygun."})
    tight = request().model_copy(update={"budget_try": 20_000})   # günlük ~16.6k düşünce ~3.4k kalır
    _, selected, notes = travel.plan(tight, None)
    assert selected == ["F1", "H1"]                                 # ilk tur: denetçi karar verir
    assert notes == ["Seçilen uçuş ve otel, bütçeden günlük harcamalar düşülünce kalan tutarı aşıyor."]


# ---------- Dönüş uçuşu saatleri (seçilen uçuş için 1 ek arama) ----------

FAKE_FLIGHTS_WITH_TOKEN = {
    "best_flights": [
        {"flights": [{"departure_airport": {"id": "ESB", "time": "2027-03-12 07:00"},
                      "arrival_airport": {"id": "FCO", "time": "2027-03-12 09:30"},
                      "airline": "AJet"}], "price": 200, "departure_token": "TOKEN-1"},
    ],
}
FAKE_RETURNS = {
    "best_flights": [
        {"flights": [{"departure_airport": {"id": "FCO", "time": "2027-03-16 18:00"},
                      "arrival_airport": {"id": "ESB", "time": "2027-03-16 22:15"}}], "price": 260},
        {"flights": [{"departure_airport": {"id": "FCO", "time": "2027-03-16 13:10"},
                      "arrival_airport": {"id": "IST", "time": "2027-03-16 16:40"}},
                     {"departure_airport": {"id": "IST", "time": "2027-03-16 19:00"},
                      "arrival_airport": {"id": "ESB", "time": "2027-03-16 20:05"}}], "price": 200},
    ],
}


def _fake_search(monkeypatch, returns=FAKE_RETURNS):
    calls = []

    def search(params):
        calls.append(params)
        raw = returns if "departure_token" in params else FAKE_FLIGHTS_WITH_TOKEN
        return raw, NOW, "cache"
    monkeypatch.setattr(serpapi, "search", search)
    return calls


def test_return_legs_use_token_and_same_price_option(monkeypatch):
    calls = _fake_search(monkeypatch)
    flight = serpapi.parse_flights(FAKE_FLIGHTS_WITH_TOKEN, NOW, "cache")[0]
    filled = serpapi.fetch_return_legs(request(), flight)
    assert calls[-1]["departure_token"] == "TOKEN-1"
    # teklif fiyatıyla (200) aynı olan dönüş seçilir; son bacağın varışı alınır
    assert filled.details["return_depart"] == "2027-03-16 13:10"
    assert filled.details["return_arrive"] == "2027-03-16 20:05"
    assert filled.price == 200


def test_return_legs_mismatched_offer_is_refused(monkeypatch):
    _fake_search(monkeypatch)
    flight = serpapi.parse_flights(FAKE_FLIGHTS_WITH_TOKEN, NOW, "cache")[0]
    stale = flight.model_copy(update={"details": {**flight.details, "depart": "başka saat"}})
    with pytest.raises(RuntimeError, match="eşleşmiyor"):
        serpapi.fetch_return_legs(request(), stale)


def _live_offers(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    flights = serpapi.parse_flights(FAKE_FLIGHTS_WITH_TOKEN, NOW, "cache")
    hotels = serpapi.parse_hotels(FAKE_HOTELS, 4, NOW, "cache")
    monkeypatch.setattr(serpapi, "fetch_offers", lambda req: flights + hotels)


def test_plan_fills_return_times_of_selected_flight(monkeypatch):
    _live_offers(monkeypatch)
    _fake_search(monkeypatch)
    offers, selected, notes = travel.plan(request(), None)
    flight = next(o for o in offers if o.id == selected[0])
    assert flight.details["return_depart"] == "2027-03-16 13:10"
    assert not any("Dönüş" in n for n in notes)


def test_plan_notes_price_change_from_return_leg(monkeypatch):
    _live_offers(monkeypatch)
    _fake_search(monkeypatch, returns={"best_flights": FAKE_RETURNS["best_flights"][:1]})   # yalnız 260
    offers, selected, notes = travel.plan(request(), None)
    flight = next(o for o in offers if o.id == selected[0])
    assert flight.price == 260 and flight.details["return_arrive"] == "2027-03-16 22:15"
    assert "Dönüş uçuşuyla birlikte uçuş fiyatı güncellendi." in notes


def test_plan_keeps_going_when_return_fetch_fails(monkeypatch):
    _live_offers(monkeypatch)

    def broken(req, offer):
        raise OSError("internet yok")
    monkeypatch.setattr(serpapi, "fetch_return_legs", broken)
    offers, selected, notes = travel.plan(request(), None)
    assert len(selected) == 2
    assert next(o for o in offers if o.id == selected[0]).details["return_depart"] is None
    assert "Dönüş uçuşu saatleri alınamadı (OSError)." in notes


def test_mock_mode_never_fetches_return_legs(monkeypatch):
    def forbidden(req, offer):
        raise AssertionError("mock modda arama yapılmamalı")
    monkeypatch.setattr(serpapi, "fetch_return_legs", forbidden)
    offers, selected, notes = travel.plan(request(), None)
    assert len(selected) == 2


# ---------- Yedek SerpApi hesapları ----------

import io
import urllib.error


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
    assert "Tüm SerpApi hesapları kullanılamadı" in text and "run out of searches" in text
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
