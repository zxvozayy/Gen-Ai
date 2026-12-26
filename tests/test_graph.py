"""Orkestratör: ajan çökerse akış çökmez, soru dışarı iletilir."""
import pytest

from backend.agents import activity, preference
from backend.contracts import NeedsInfo, Offer, Source
from backend.graph import _flight_times, build_graph
from backend.tools import osm


def test_agent_crash_is_logged_not_raised(monkeypatch):
    def broken(request, feedback, hotel=None, **flight_times):
        raise ValueError("Overpass 502")
    monkeypatch.setattr(activity, "run", broken)
    result = build_graph().invoke({"text": "test", "log": []})
    assert result["errors"] == ["activity: Error: ValueError: Overpass 502"]
    assert "report" not in result                     # yarım plan denetlenmedi
    assert any(m.agent == "activity" and "Overpass" in m.text for m in result["log"])


def test_preference_crash_stops_flow(monkeypatch):
    def broken(text):
        raise RuntimeError("LLM_API_KEY tanımlı değil")
    monkeypatch.setattr(preference, "run", broken)
    result = build_graph().invoke({"text": "test", "log": []})
    assert len(result["errors"]) == 1 and "offers" not in result


def test_question_reaches_caller(monkeypatch):
    def ask(text):
        raise NeedsInfo("Bütçen ne kadar?")
    monkeypatch.setattr(preference, "run", ask)
    with pytest.raises(NeedsInfo, match="Bütçen"):
        build_graph().invoke({"text": "test", "log": []})


def test_notes_go_to_log(monkeypatch):
    request, _ = preference.run("test")
    monkeypatch.setattr(preference, "run", lambda text: (request, ["No city was given, Roma was suggested"]))
    result = build_graph().invoke({"text": "test", "log": []})
    assert any("Roma was suggested" in m.text for m in result["log"])


def test_loop_stops_when_travel_repeats_rejected_choice(monkeypatch):
    from backend.agents import travel
    request, _ = preference.run("test")
    monkeypatch.setattr(preference, "run", lambda text: (request.model_copy(update={"budget_try": 1000}), []))
    offers, _ = travel.run(request, None)
    calls = []
    def same_choice(req, feedback):
        calls.append(feedback)
        return offers, ["F2", "H2"], []
    monkeypatch.setattr(travel, "plan", same_choice)
    result = build_graph().invoke({"text": "test", "log": []})
    assert len(calls) == 2                      # ilk tur + tek itiraz; aynı seçim gelince durdu
    assert result["retries"] == 1 and not result["report"].within_budget
    assert any("No cheaper flight and hotel found" in m.text for m in result["log"] if m.agent == "budget")


def test_travel_notes_and_titles_go_to_log(monkeypatch):
    from backend.agents import travel
    request, _ = preference.run("test")
    offers, _ = travel.run(request, None)
    monkeypatch.setattr(travel, "plan", lambda req, fb: (offers, ["F2", "H2"], ["Gerekçe: merkezi konum."]))
    result = build_graph().invoke({"text": "test", "log": []})
    texts = [m.text for m in result["log"] if m.agent == "travel"]
    assert any("Örnek aktarmalı uçuş" in t for t in texts)
    assert "Gerekçe: merkezi konum." in texts


def test_repeated_travel_note_is_logged_once(monkeypatch):
    from backend.agents import travel
    request, _ = preference.run("test")
    monkeypatch.setattr(preference, "run", lambda text: (request.model_copy(update={"budget_try": 1000}), []))
    offers, _ = travel.run(request, None)
    picks = iter([["F1", "H1"], ["F2", "H2"], ["F2", "H2"]])
    monkeypatch.setattr(travel, "plan", lambda req, fb: (offers, next(picks), ["Kayıtlı veri kullanıldı."]))
    result = build_graph().invoke({"text": "test", "log": []})
    assert [m.text for m in result["log"]].count("Kayıtlı veri kullanıldı.") == 1


def test_mock_data_in_live_mode_is_flagged(monkeypatch):
    request, _ = preference.run("test")                     # conftest: MODE=mock
    monkeypatch.setattr(preference, "run", lambda text: (request, []))
    monkeypatch.setenv("MODE", "live")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    from backend.agents import budget, travel
    monkeypatch.setattr(budget, "_eur_try", lambda fallback: fallback)
    offers = travel._read_offers(travel.EXAMPLE)
    monkeypatch.setattr(travel, "plan", lambda req, fb: (offers, ["F2", "H2"], []))
    monkeypatch.setenv("MODE", "mock")
    mocked = activity.run(request, None)                    # example.json
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(activity, "run", lambda req, fb, hotel=None, **flight_times: mocked)
    result = build_graph().invoke({"text": "test", "log": []})
    warned = {m.agent for m in result["log"] if m.text.startswith("Warning: this agent does not use real data yet")}
    assert warned == {"activity", "travel"}                 # ikisi de example.json'dan (mode=mock)


def test_no_mock_warning_in_mock_mode():
    result = build_graph().invoke({"text": "test", "log": []})
    assert not any(m.text.startswith("Warning") for m in result["log"])


# ---------- ajanlar arası iletişim ----------

def _offers_with_hotels():
    """example.json + koordinatlı iki otel: biri Roma merkezinde, biri çok uzakta."""
    from backend.agents import travel
    offers = travel._read_offers(travel.EXAMPLE)
    spots = {"H1": (41.75, 12.60), "H2": (41.9000, 12.4800)}      # H1 uzak, H2 merkez
    return [o.model_copy(update={"details": {**o.details, "lat": spots[o.id][0], "lon": spots[o.id][1]}})
            if o.id in spots else o for o in offers]


def test_agents_talk_to_each_other_in_order():
    result = build_graph().invoke({"text": "test", "log": []})
    route = [(m.agent, m.to) for m in result["log"]]
    for step in [("preference", "travel"), ("travel", "activity"), ("activity", "budget"),
                 ("budget", "travel"), ("travel", "budget"), ("budget", "activity"), ("activity", "advisor"), ("verifier", "advisor"), ("advisor", None)]:
        assert step in route
    assert result["log"][-1].agent == "advisor" and result["recommendation"].within_budget


def test_activity_objects_to_far_hotel_and_travel_moves_it(monkeypatch):
    from backend.agents import travel
    request, _ = preference.run("test")
    monkeypatch.setattr(preference, "run", lambda text: (request.model_copy(update={"budget_try": 100_000}), []))
    offers = _offers_with_hotels()
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: offers)
    result = build_graph().invoke({"text": "test", "log": []})
    log = result["log"]
    complaint = next(m for m in log if (m.agent, m.to) == ("activity", "travel"))
    assert "central hotel" in complaint.text
    assert any((m.agent, m.to) == ("travel", "activity") and "changed the selection" in m.text for m in log)
    assert "H2" in result["selected_ids"] and "H1" not in result["selected_ids"]
    assert not any("The hotel is far from the places to visit" in c for c in result["recommendation"].cautions)


def test_unsolved_objection_reaches_recommendation(monkeypatch):
    from backend.agents import travel
    request, _ = preference.run("test")
    monkeypatch.setattr(preference, "run", lambda text: (request.model_copy(update={"budget_try": 100_000}), []))
    far_only = [o for o in _offers_with_hotels() if o.id != "H2"]
    monkeypatch.setattr(travel, "load_offers", lambda req, notes=None: far_only)
    result = build_graph().invoke({"text": "test", "log": []})
    assert sum((m.agent, m.to) == ("activity", "travel") for m in result["log"]) == 1   # bir kez itiraz
    assert any("more central" in m.text.lower() for m in result["log"] if m.agent == "travel")
    assert any("The hotel is far from the places to visit" in c for c in result["recommendation"].cautions)


def test_activity_gets_selected_flight_times():
    flight = Offer(id="F1", kind="flight", title="Uçuş", price=100, currency="EUR",
                   source=Source(mode="mock", provider="test", fetched_at="2026-12-13T10:00:00"),
                   details={"arrive": "2027-01-10 19:00", "return_depart": "2027-01-14 08:00"})
    state = {"offers": [flight], "selected_ids": ["F1"]}
    assert _flight_times(state) == {"arrive": "2027-01-10 19:00", "depart": "2027-01-14 08:00"}
    assert _flight_times({}) == {"arrive": None, "depart": None}


def test_missing_place_data_keeps_flight_hotel_and_budget(monkeypatch):
    """Harita sunucuları cevap vermezse hata ekranı yerine program olmadan plan döner (mekan uydurulmaz)."""
    def no_places(request, feedback, hotel=None, **flight_times):
        raise osm.PlaceDataError("Place data for Bolu could not be downloaded right now: Overpass: HTTP Error 502")
    monkeypatch.setattr(activity, "run", no_places)
    result = build_graph().invoke({"text": "test", "log": []})
    assert not result.get("errors")
    assert result["places"] == [] and result["days"] == []
    assert result["report"].total_try > 0 and result.get("recommendation")
    said = [m for m in result["log"] if m.agent == "activity"]
    assert any("map servers did not answer" in m.text and m.to == "budget" for m in said)
    assert "Overpass" not in " ".join(m.text for m in said)           # teknik hata kullanıcıya gitmez
    assert any("no day-by-day itinerary" in c for c in result["recommendation"].cautions)
