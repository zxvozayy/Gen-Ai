"""HASAN - OpenAI uyumlu herhangi bir servise (Gemini, Groq...) istek atar."""
import json
import os
import time
import urllib.error
import urllib.request

RETRY_STATUSES = {429, 500, 502, 503}
DEFAULT_WAIT_SECONDS = 5
# Ücretsiz katmanda kota model başına sayılır: biri dolunca sıradaki denenir.
GEMINI_FALLBACKS = ["gemini-3.1-flash-lite", "gemini-3-flash-preview"]
_used_up: set[str] = set()   # günlük kotası dolan modeller (program açık kaldıkça denenmez)


def _models() -> list[str]:
    main = os.environ.get("LLM_MODEL")
    if "googleapis" not in os.environ.get("LLM_BASE_URL", ""):
        return [main]
    models = [main] + [m for m in GEMINI_FALLBACKS if m != main]
    return [m for m in models if m not in _used_up] or models


def _post(body: dict, timeout: int) -> dict:
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        if not os.environ.get(name):
            raise RuntimeError(f"{name} is not set (see the .env file)")
    request = urllib.request.Request(
        os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['LLM_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "budgetroute/0.1",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _parse(content: str) -> dict:
    """Bazı modeller JSON'u ```json ... ``` içine koyar; temizleyip çözer."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return json.loads(text)


def ask_json(system: str, user: str, timeout: int = 30) -> dict:
    """LLM'den JSON cevap alır. Kota/sunucu hatası, zaman aşımı ya da okunamayan cevapta tekrar dener."""
    body = {
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    models = _models()
    for index, model in enumerate(models):
        try:
            return _ask({**body, "model": model}, timeout)
        except (QuotaError, SlowError, BadAnswer):
            if index == len(models) - 1:
                raise


def _ask(body: dict, timeout: int) -> dict:
    """Cevap JSON nesnesi değilse aynı modelden bir kez daha ister."""
    for attempt in (1, 2):
        reply = _send(body, timeout)
        try:
            answer = _parse(reply["choices"][0]["message"]["content"])
            if isinstance(answer, dict):
                return answer
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass
    raise BadAnswer("The AI service returned an unreadable answer")


class QuotaError(RuntimeError):
    """429: bu modelin ücretsiz kotası şimdilik doldu."""


class BadAnswer(RuntimeError):
    """Model iki denemede de okunabilir JSON vermedi."""


class SlowError(RuntimeError):
    """Model iki denemede de cevap vermedi."""


def _send(body: dict, timeout: int) -> dict:
    """Tek modele istek; sunucu hatası ya da zaman aşımında bir kez tekrar dener."""
    for attempt in (1, 2):
        try:
            return _post(body, timeout)
        except urllib.error.HTTPError as error:
            full = error.read().decode(errors="replace")
            detail = full[:300]
            if error.code == 429 and "PerDay" in full:
                _used_up.add(body["model"])
            if error.code == 429 and len(_models()) > 0 and "googleapis" in os.environ.get("LLM_BASE_URL", ""):
                raise QuotaError(f"LLM quota exhausted ({body['model']})") from error
            if attempt == 2 and error.code in RETRY_STATUSES and error.code != 429:
                raise SlowError(f"LLM server is busy ({error.code})") from error   # sıradaki model denenir
            if attempt == 2 or error.code not in RETRY_STATUSES:
                raise RuntimeError(f"LLM request failed ({error.code}): {detail}") from error
            wait = error.headers.get("Retry-After", "")
            time.sleep(float(wait) if wait.isdigit() else DEFAULT_WAIT_SECONDS)
        except (TimeoutError, urllib.error.URLError) as error:  # sunucu cevap vermedi
            if attempt == 2:
                raise SlowError(f"LLM cevap vermedi: {error}") from error
