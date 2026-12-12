"""HASAN — OpenAI uyumlu herhangi bir servise (Gemini, Groq...) istek atar."""
import json
import os
import time
import urllib.error
import urllib.request

RETRY_STATUSES = {429, 500, 502, 503}
DEFAULT_WAIT_SECONDS = 5


def _post(body: dict, timeout: int) -> dict:
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        if not os.environ.get(name):
            raise RuntimeError(f"{name} tanımlı değil (.env dosyasına bakın)")
    request = urllib.request.Request(
        os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['LLM_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "butcerota/0.1",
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
    """LLM'den JSON cevap alır. Kota/sunucu hatası ya da zaman aşımında bir kez tekrar dener."""
    body = {
        "model": os.environ.get("LLM_MODEL"),
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    for attempt in (1, 2):
        try:
            data = _post(body, timeout)
            break
        except urllib.error.HTTPError as error:
            if attempt == 2 or error.code not in RETRY_STATUSES:
                detail = error.read().decode(errors="replace")[:300]
                raise RuntimeError(f"LLM isteği başarısız ({error.code}): {detail}") from error
            wait = error.headers.get("Retry-After", "")
            time.sleep(float(wait) if wait.isdigit() else DEFAULT_WAIT_SECONDS)
        except (TimeoutError, urllib.error.URLError) as error:  # sunucu cevap vermedi
            if attempt == 2:
                raise RuntimeError(f"LLM cevap vermedi: {error}") from error
    return _parse(data["choices"][0]["message"]["content"])
