import pytest

from backend import llm


def _replies(monkeypatch, *contents):
    """LLM yerine sırayla bu metinleri döndürür."""
    queue = list(contents)
    monkeypatch.setenv("LLM_BASE_URL", "http://ornek")
    monkeypatch.setenv("LLM_MODEL", "model")
    monkeypatch.setattr(llm, "_send", lambda body, timeout: {"choices": [{"message": {"content": queue.pop(0)}}]})


def test_broken_answer_is_asked_again(monkeypatch):
    _replies(monkeypatch, '{"a": 1,\n  }', '{"a": 1}')
    assert llm.ask_json("s", "u") == {"a": 1}


def test_two_broken_answers_give_a_clear_error(monkeypatch):
    _replies(monkeypatch, "olmadı", "[1]")
    with pytest.raises(llm.BadAnswer, match="unreadable"):
        llm.ask_json("s", "u")
