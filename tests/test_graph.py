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
