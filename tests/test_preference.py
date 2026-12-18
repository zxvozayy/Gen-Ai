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
    with pytest.raises(NeedsInfo, match="budget"):
        preference.run(TEXT, TODAY)


def test_missing_fields_are_asked_together(monkeypatch):
    empty = {"evidence": {}, "interests": []}
    fake_llm(monkeypatch, empty)
    with pytest.raises(NeedsInfo) as info:
        preference.run("Bir yere gitmek istiyorum", TODAY)
    for part in ("where you will depart", "when you want to go", "how many nights", "your total budget"):
        assert part in info.value.question


def test_city_outside_the_list_is_asked(monkeypatch):
    nowhere = {**GOOD, "destination": "Atlantis", "evidence": {**GOOD["evidence"], "destination": "Atlantis"}}
    fake_llm(monkeypatch, nowhere)
    with pytest.raises(NeedsInfo, match="Atlantis"):
        preference.run(TEXT.replace("Roma'ya", "Atlantis"), TODAY)


def test_any_listed_city_is_accepted(monkeypatch):
    london = {**GOOD, "destination": "London", "evidence": {**GOOD["evidence"], "destination": "London"}}
    fake_llm(monkeypatch, london)
    request, _ = preference.run(TEXT.replace("Roma'ya", "London"), TODAY)
    assert request.destination == "Londra"


def test_city_is_suggested_when_missing(monkeypatch):
    open_city = {**GOOD, "destination": None, "suggested_destination": "Budapeşte",
                 "suggestion_reason": "Müzeleri çok ve uygun fiyatlı."}
    fake_llm(monkeypatch, open_city)
    request, notes = preference.run(TEXT.replace(" Roma'ya", ""), TODAY)
    assert request.destination == "Budapeşte"
    assert any("Budapest was suggested" in n for n in notes)


def test_date_more_than_a_year_ahead_is_asked(monkeypatch):
    far = {**GOOD, "start_date": "2028-03-05"}
    fake_llm(monkeypatch, far)
    with pytest.raises(NeedsInfo, match="date|when"):
        preference.run(TEXT, TODAY)


def test_bad_schema_is_retried_once(monkeypatch):
    calls = fake_llm(monkeypatch, {**GOOD, "nights": "dört"}, GOOD)
    request, _ = preference.run(TEXT, TODAY)
    assert request.nights == 4 and len(calls) == 2
    assert "did not match the schema" in calls[1]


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
    with pytest.raises(NeedsInfo, match="date|when"):
        preference.run(TEXT.replace("martta", "15 Nisan 2026"), TODAY)


def test_off_topic_message_is_refused_clearly(monkeypatch):
    fake_llm(monkeypatch, {"is_travel_request": False, "evidence": {}})
    with pytest.raises(NeedsInfo, match="can only plan trips"):
        preference.run("bana menemen tarifi ver", TODAY)


def test_full_quota_switches_to_next_model(monkeypatch):
    import io, urllib.error
    from backend import llm as real
    monkeypatch.setenv("LLM_BASE_URL", "https://x.googleapis.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    used = []
    def post(body, timeout):
        used.append(body["model"])
        if len(used) == 1:
            raise urllib.error.HTTPError("u", 429, "quota", {}, io.BytesIO(b"{}"))
        return {"choices": [{"message": {"content": '{"ok": 1}'}}]}
    monkeypatch.setattr(real, "_post", post)
    assert real.ask_json("s", "u") == {"ok": 1}
    assert used == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def _previous():
    return preference._mock().model_copy(update={"travelers": 2, "interests": ["museum"]})


def test_follow_up_changes_only_what_is_said(monkeypatch):
    calls = fake_llm(monkeypatch, {"budget_try": 80000, "budget_currency": "TRY", "travelers": None,
                                   "interests": [], "evidence": {"budget_try": "80 bin"}})
    request, notes = preference.run("bütçe 80 bin olsun", TODAY, _previous())
    assert request.budget_try == 80000
    assert (request.destination, request.nights, request.travelers, request.interests) == ("Roma", 4, 2, ["museum"])
    assert "The user's previous plan" in calls[0] and any("only budget changed" in n for n in notes)


def test_complete_new_message_ignores_the_old_plan(monkeypatch):
    fake_llm(monkeypatch, GOOD)
    request, _ = preference.run(TEXT, TODAY, _previous())
    assert request.travelers == 1 and request.interests == ["museum"] and request.start_date == date(2027, 3, 5)


def test_busy_model_switches_to_next(monkeypatch):
    import io, urllib.error
    from backend import llm as real
    monkeypatch.setenv("LLM_BASE_URL", "https://x.googleapis.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(real.time, "sleep", lambda s: None)
    used = []
    def post(body, timeout):
        used.append(body["model"])
        if body["model"] == "gemini-3.5-flash-lite":
            raise urllib.error.HTTPError("u", 503, "busy", {}, io.BytesIO(b"{}"))
        return {"choices": [{"message": {"content": '{"ok": 1}'}}]}
    monkeypatch.setattr(real, "_post", post)
    assert real.ask_json("s", "u") == {"ok": 1} and used[-1] == "gemini-3.1-flash-lite"


def test_model_with_daily_quota_used_up_is_skipped(monkeypatch):
    import io, urllib.error
    from backend import llm as real
    monkeypatch.setenv("LLM_BASE_URL", "https://x.googleapis.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    monkeypatch.setattr(real, "_used_up", set())
    used = []
    def post(body, timeout):
        used.append(body["model"])
        if body["model"] == "gemini-3.5-flash-lite":
            raise urllib.error.HTTPError("u", 429, "quota", {}, io.BytesIO(b'{"quotaId": "RequestsPerDay-Free"}'))
        return {"choices": [{"message": {"content": '{"ok": 1}'}}]}
    monkeypatch.setattr(real, "_post", post)
    real.ask_json("s", "u")
    real.ask_json("s", "u")
    assert used == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.1-flash-lite"]


@pytest.mark.parametrize("text, expected", [
    ("From Ankara on 11 January, 4 nights", (11, 1)), ("January 11th from Istanbul", (11, 1)),
    ("ISTANBUL'DAN 20 SUBAT 3 GECE", (20, 2)), ("martin 5inde 5 gece", (5, 3)), ("15 Ocakta üç gece", (15, 1)),
    ("11-15 ocak arası", (11, 1)), ("in January 4 nights", None), ("ocak ayında 4 gece", None),
])
def test_written_day_is_read_by_code(text, expected):
    assert preference._written_day(text) == expected


def test_model_cannot_replace_the_written_day(monkeypatch):
    """Model "11 January" için ayın ilk cumasını (1 Ocak) döndürürse kod cümledeki günü kullanır."""
    text = "From Ankara on 11 January, 4 nights in Rome, 60,000 TL"
    wrong = preference.Extraction(origin="ANK", destination="Rome", start_date=date(2027, 1, 1), nights=4,
                                  budget_try=60000, evidence={"origin": "Ankara", "destination": "Rome",
                                  "start_date": "11 January", "nights": "4 nights", "budget_try": "60,000 TL"})
    monkeypatch.setenv("MODE", "live")
    monkeypatch.setattr(preference, "_extract", lambda *a: wrong)
    request, _ = preference.run(text, today=date(2026, 12, 18))
    assert request.start_date == date(2027, 1, 11)
