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
    monkeypatch.setattr(travel, "load_offers", lambda req: travel._read_offers(travel.EXAMPLE))
    import backend.llm
    monkeypatch.setattr(backend.llm, "ask_json", lambda system, user: answer)
    _, selected = travel.run(request(), None)
    assert selected == expected


def test_llm_choice_over_limit_is_rejected(monkeypatch):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(travel, "load_offers", lambda req: travel._read_offers(travel.EXAMPLE))
    import backend.llm
    monkeypatch.setattr(backend.llm, "ask_json",
                        lambda s, u: {"flight_id": "F1", "hotel_id": "H1"})
    _, selected = travel.run(request(), Feedback(target="travel", instruction="ucuz",
                                                 max_total_try=23_000))
    assert selected == ["F2", "H2"]
