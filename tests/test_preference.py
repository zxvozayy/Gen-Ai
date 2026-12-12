"""Tercih Analisti: gerçek LLM yerine sahte cevaplarla."""
from datetime import date

import pytest

from backend import llm
from backend.agents import preference
from backend.contracts import NeedsInfo

TODAY = date(2026, 12, 12)
TEXT = "Ankara'dan martta 4 gece Roma'ya gitmek istiyorum, 40 bin TL bütçem var, müze severim"
GOOD = {
    "origin": "ANK", "destination": "Roma", "start_date": "2027-03-05", "nights": 4,
    "travelers": 1, "budget_try": 40000, "budget_currency": "TRY",
    "interests": ["museum", "spa"], "pace": None,
    "evidence": {"origin": "Ankara'dan", "destination": "Roma'ya", "start_date": "martta",
                 "nights": "4 gece", "budget_try": "40 bin TL"},
    "assumptions": ["Mart ayının ilk cuması alındı."],
}


@pytest.fixture(autouse=True)
def live(monkeypatch):
    monkeypatch.setenv("MODE", "live")


def fake_llm(monkeypatch, *answers):
    calls = []
    def ask(system, user):
        calls.append(user)
        return answers[len(calls) - 1]
    monkeypatch.setattr(llm, "ask_json", ask)
    return calls


def test_full_message_becomes_request(monkeypatch):
    fake_llm(monkeypatch, GOOD)
    request, notes = preference.run(TEXT, TODAY)
    assert (request.origin, request.destination, request.nights) == ("ANK", "Roma", 4)
    assert request.start_date == date(2027, 3, 5) and request.budget_try == 40000
    assert request.interests == ["museum"]          # listede olmayan "spa" atıldı
    assert request.pace == "normal" and request.travelers == 1
    assert "Mart ayının ilk cuması alındı." in notes


def test_invented_budget_is_rejected(monkeypatch):
    invented = {**GOOD, "evidence": {**GOOD["evidence"], "budget_try": "50 bin TL"}}
    fake_llm(monkeypatch, invented)
    with pytest.raises(NeedsInfo, match="bütçen"):
        preference.run(TEXT, TODAY)


def test_missing_fields_are_asked_together(monkeypatch):
    empty = {"evidence": {}, "interests": []}
    fake_llm(monkeypatch, empty)
    with pytest.raises(NeedsInfo) as info:
        preference.run("Bir yere gitmek istiyorum", TODAY)
    for part in ("nereden", "ne zaman", "kaç gece", "bütçen"):
        assert part in info.value.question


def test_unsupported_city_is_asked(monkeypatch):
    paris = {**GOOD, "destination": "Paris", "evidence": {**GOOD["evidence"], "destination": "Paris"}}
    fake_llm(monkeypatch, paris)
    with pytest.raises(NeedsInfo, match="Barselona"):
        preference.run(TEXT.replace("Roma'ya", "Paris"), TODAY)


def test_city_is_suggested_when_missing(monkeypatch):
    open_city = {**GOOD, "destination": None, "suggested_destination": "Budapeşte",
                 "suggestion_reason": "Müzeleri çok ve uygun fiyatlı."}
    fake_llm(monkeypatch, open_city)
    request, notes = preference.run(TEXT.replace(" Roma'ya", ""), TODAY)
    assert request.destination == "Budapeşte"
    assert any("Budapeşte önerildi" in n for n in notes)


def test_date_more_than_a_year_ahead_is_asked(monkeypatch):
    far = {**GOOD, "start_date": "2028-03-05"}
    fake_llm(monkeypatch, far)
    with pytest.raises(NeedsInfo, match="tarih"):
        preference.run(TEXT, TODAY)


def test_bad_schema_is_retried_once(monkeypatch):
    calls = fake_llm(monkeypatch, {**GOOD, "nights": "dört"}, GOOD)
    request, _ = preference.run(TEXT, TODAY)
    assert request.nights == 4 and len(calls) == 2
    assert "şemaya uymadı" in calls[1]


def test_turkish_letters_in_quote(monkeypatch):
    ist = {**GOOD, "origin": "IST", "evidence": {**GOOD["evidence"], "origin": "istanbul'dan"}}
    fake_llm(monkeypatch, ist)
    request, _ = preference.run(TEXT.replace("Ankara'dan", "İSTANBUL'dan"), TODAY)
    assert request.origin == "IST"


def test_city_name_as_origin_is_mapped(monkeypatch):
    named = {**GOOD, "origin": "Ankara"}
    fake_llm(monkeypatch, named)
    request, _ = preference.run(TEXT, TODAY)
    assert request.origin == "ANK"


def test_llm_timeout_is_retried(monkeypatch):
    from backend import llm as real
    monkeypatch.setenv("LLM_BASE_URL", "http://x"); monkeypatch.setenv("LLM_API_KEY", "k"); monkeypatch.setenv("LLM_MODEL", "m")
    answers = [TimeoutError("read timed out"), {"choices": [{"message": {"content": '{"ok": 1}'}}]}]
    def post(body, timeout):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(real, "_post", post)
    assert real.ask_json("s", "u") == {"ok": 1}


def test_past_year_without_written_year_moves_forward(monkeypatch):
    wrong_year = {**GOOD, "start_date": "2026-04-15", "evidence": {**GOOD["evidence"], "start_date": "15 Nisan"}}
    fake_llm(monkeypatch, wrong_year)
    request, notes = preference.run(TEXT.replace("martta", "15 Nisan"), TODAY)
    assert request.start_date == date(2027, 4, 15)
    assert any("2027-04-15" in n for n in notes)


def test_written_past_year_is_not_moved(monkeypatch):
    written = {**GOOD, "start_date": "2026-04-15", "evidence": {**GOOD["evidence"], "start_date": "15 Nisan 2026"}}
    fake_llm(monkeypatch, written)
    with pytest.raises(NeedsInfo, match="tarih"):
        preference.run(TEXT.replace("martta", "15 Nisan 2026"), TODAY)


def test_off_topic_message_is_refused_clearly(monkeypatch):
    fake_llm(monkeypatch, {"is_travel_request": False, "evidence": {}})
    with pytest.raises(NeedsInfo, match="yalnızca seyahat"):
        preference.run("bana menemen tarifi ver", TODAY)
