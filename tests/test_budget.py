"""Bütçe Denetçisi testleri (mock: internet ve LLM yok)."""
import io
import json
from datetime import date, datetime

import pytest

from backend.agents import budget
from backend.contracts import CITIES, Offer, Source, TripRequest

CONFIG = json.loads(budget.COSTS.read_text(encoding="utf-8"))


def _request(city="Roma", budget_try=100_000):
    return TripRequest(origin="ANK", destination=city, start_date=date(2027, 3, 1),
                       nights=4, budget_try=budget_try, interests=[])


def _offer(offer_id, kind, price):
    source = Source(provider="mock", fetched_at=datetime(2026, 12, 12), mode="mock")
    return Offer(id=offer_id, kind=kind, title=offer_id, price=price, currency="EUR", source=source)


OFFERS = [_offer("F1", "flight", 200), _offer("H1", "hotel", 400)]


@pytest.mark.parametrize("city", CITIES)
def test_every_city_has_sourced_daily_cost(city):
    entry = CONFIG["cities"][city]
    items = entry["items"]
    total = (items["cheap_meal"] + items["dinner_for_two"] / 2 + items["coffee"]
             + 2 * items["water"] + 2 * items["ticket"])
    assert abs(entry["per_person_per_day"] - total) <= 0.51   # tam euroya yuvarlama
    assert entry["source"].startswith("https://") and date.fromisoformat(entry["date"])
    report, _ = budget.run(_request(city), OFFERS, ["F1", "H1"])
    assert report.daily_try > 0 and report.within_budget


def test_over_budget_is_caught():
    report, feedback = budget.run(_request(budget_try=1000), OFFERS, ["F1", "H1"])
    assert not report.within_budget
    assert feedback.target == "travel"
    assert feedback.max_total_try == round(1000 - report.daily_try, 2)


def test_invented_id_is_caught():
    report, feedback = budget.run(_request(), OFFERS, ["F1", "H1", "F999"])
    assert "Bilinmeyen teklif: F999" in report.problems
    assert not report.within_budget and feedback is not None


@pytest.mark.parametrize("selected, missing", [(["F1"], "hotel"), (["H1"], "flight")])
def test_missing_offer_is_caught(selected, missing):
    report, feedback = budget.run(_request(), OFFERS, selected)
    assert f"Seçilmiş {missing} yok" in report.problems
    assert not report.within_budget and feedback is not None


@pytest.fixture
def live(monkeypatch, tmp_path):
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(budget, "RATE_CACHE", tmp_path / "eur_try.json")

    def respond(body=None, error=None):
        def fake(*args, **kwargs):
            if error:
                raise error
            return io.BytesIO(body)
        monkeypatch.setattr(budget.urllib.request, "urlopen", fake)
    return respond


def _flight_try():
    return budget.run(_request(), OFFERS, ["F1", "H1"])[0].flights_try


def test_live_rate_is_used_and_cached(live):
    live(b'{"date": "2026-12-12", "base": "EUR", "quote": "TRY", "rate": 50.0}')
    assert _flight_try() == 200 * 50.0
    live(error=OSError("internet yok"))
    assert _flight_try() == 200 * 50.0   # kaydedilen kur


def test_live_rate_falls_back_to_file(live):
    live(error=OSError("internet yok"))
    assert _flight_try() == pytest.approx(200 * CONFIG["rates_to_try"]["EUR"])


def _objection():
    return budget.run(_request(budget_try=1000), OFFERS, ["F1", "H1"])[1].instruction


def test_llm_writes_objection(live, monkeypatch):
    live(error=OSError("internet yok"))
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(budget, "ask_json", lambda s, u: {"instruction": "Daha sade bir otel bul."})
    assert _objection() == "Daha sade bir otel bul."


@pytest.mark.parametrize("answer", [{}, {"instruction": ""}, {"instruction": "500 TL altı otel seç"},
                                    {"instruction": None}])
def test_bad_llm_answer_uses_default(live, monkeypatch, answer):
    live(error=OSError("internet yok"))
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(budget, "ask_json", lambda s, u: answer)
    assert _objection() == budget.DEFAULT_INSTRUCTION
