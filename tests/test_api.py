"""POST /plan SSE akışı testleri (MODE=mock)."""
import json

from fastapi.testclient import TestClient

from backend.agents import preference
from backend.api import RESULT_KEYS, app
from backend.contracts import NeedsInfo

client = TestClient(app)


def read_events(response) -> list[tuple[str, dict]]:
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_plan_streams_messages_then_result():
    response = client.post("/plan", json={"text": "Ankara'dan 4 gece Roma, 40.000 TL"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = read_events(response)
    names = [name for name, _ in events]
    assert names[-1] == "result" and names.count("result") == 1
    assert "message" in names
    agents = {data["agent"] for name, data in events if name == "message"}
    assert agents == {"preference", "travel", "activity", "budget", "verifier", "advisor"}
    result = events[-1][1]
    assert set(result) == set(RESULT_KEYS) | {"destination_name"}
    assert result["destination_name"] == "Rome"
    assert result["selected_ids"] == ["F2", "H2"]
    assert result["report"]["within_budget"]


def test_missing_info_becomes_question(monkeypatch):
    def ask(text):
        raise NeedsInfo("Hangi şehre gitmek istiyorsunuz?")
    monkeypatch.setattr(preference, "run", ask)
    events = read_events(client.post("/plan", json={"text": "tatil"}))
    assert events[-1] == ("question", {"question": "Hangi şehre gitmek istiyorsunuz?"})
    assert "result" not in [name for name, _ in events]


def test_unexpected_error_becomes_error_event(monkeypatch):
    def boom(text):
        raise RuntimeError("bozuldu")
    monkeypatch.setattr(preference, "run", boom)
    response = client.post("/plan", json={"text": "test"})
    assert response.status_code == 200
    name, data = read_events(response)[-1]
    assert name == "error" and "bozuldu" in data["message"]


def test_cors_allows_frontend():
    response = client.options("/plan", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
