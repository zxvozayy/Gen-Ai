"""Orkestratör: ajan çökerse akış çökmez, soru dışarı iletilir."""
import pytest

from backend.agents import activity, preference
from backend.contracts import NeedsInfo
from backend.graph import build_graph


def test_agent_crash_is_logged_not_raised(monkeypatch):
    def broken(request, feedback):
        raise ValueError("Overpass 502")
    monkeypatch.setattr(activity, "run", broken)
    result = build_graph().invoke({"text": "test", "log": []})
    assert result["errors"] == ["activity: Hata: ValueError: Overpass 502"]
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
    monkeypatch.setattr(preference, "run", lambda text: (request, ["Şehir belirtilmedi, Roma önerildi"]))
    result = build_graph().invoke({"text": "test", "log": []})
    assert any("Roma önerildi" in m.text for m in result["log"])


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
    assert "Daha ucuz uçuş ve otel bulunamadı" in result["log"][-1].text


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
    monkeypatch.setattr(activity, "run", lambda req, fb: mocked)
    result = build_graph().invoke({"text": "test", "log": []})
    warned = {m.agent for m in result["log"] if m.text.startswith("Uyarı: bu ajan henüz gerçek veri")}
    assert warned == {"activity", "travel"}                 # ikisi de example.json'dan (mode=mock)


def test_no_mock_warning_in_mock_mode():
    result = build_graph().invoke({"text": "test", "log": []})
    assert not any(m.text.startswith("Uyarı") for m in result["log"])
