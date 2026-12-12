"""Herkes push etmeden önce: python -m pytest"""
from backend.agents import budget, preference, travel
from backend.graph import MAX_RETRIES, build_graph


def test_budget_auditor_sends_travel_back_and_plan_fits():
    result = build_graph().invoke({"text": "test", "log": []})
    assert result["report"].within_budget
    assert result["retries"] == 1
    assert result["selected_ids"] == ["F2", "H2"]


def test_impossible_budget_is_reported_honestly(monkeypatch):
    cheap = preference.run("test")[0].model_copy(update={"budget_try": 1000})
    monkeypatch.setattr(preference, "run", lambda text: (cheap, []))
    result = build_graph().invoke({"text": "test", "log": []})
    assert not result["report"].within_budget
    assert result["retries"] == MAX_RETRIES


def test_invented_offer_id_is_caught():
    request, _ = preference.run("test")
    offers, _ = travel.run(request, None)
    report, feedback = budget.run(request, offers, ["YOK", "H2"])
    assert not report.within_budget and feedback is not None
    assert "Bilinmeyen teklif: YOK" in report.problems
