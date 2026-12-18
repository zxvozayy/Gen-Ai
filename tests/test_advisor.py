"""Öneri ajanı: rakam ve uyarılar koddan, metin LLM'den."""
from backend import llm
from backend.agents import advisor, preference, travel
from backend.contracts import BudgetReport


def _inputs(within=True):
    request, _ = preference.run("test")
    offers = travel._read_offers(travel.EXAMPLE)
    report = BudgetReport(flights_try=1, hotel_try=1, daily_try=1, total_try=50_000 if not within else 30_000,
                          within_budget=within, problems=[] if within else ["aşım"])
    return request, offers, ["F2", "H2"], [], [], report, []


def test_over_budget_is_not_recommended():
    result = advisor.run(*_inputs(within=False))
    assert "do not recommend" in result.headline and result.remaining_try == -10_000
    assert any("exceeds the budget" in c for c in result.cautions)


def test_llm_text_with_numbers_is_rejected(monkeypatch):
    inputs = _inputs()                      # mock modda hazırlanır
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(llm, "ask_json",
                        lambda s, u: {"headline": "Toplam 500 euro tutar.", "reasons": ["Merkezi konum.", "3 müze var."]})
    result = advisor.run(*inputs)
    assert "fits your budget" in result.headline and result.reasons == ["Merkezi konum."]


def test_llm_failure_keeps_rule_text(monkeypatch):
    inputs = _inputs()                      # mock modda hazırlanır
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setenv("LLM_MODEL", "test")
    def broken(s, u):
        raise RuntimeError("kota")
    monkeypatch.setattr(llm, "ask_json", broken)
    assert advisor.run(*inputs).reasons
