"""OpenAI uyumlu herhangi bir servise (Gemini, Groq...) istek atar."""
import json
import os
import urllib.request


def ask_json(system: str, user: str, timeout: int = 60) -> dict:
    """LLM'den JSON cevap alır. LLM_BASE_URL, LLM_API_KEY, LLM_MODEL gerekir."""
    body = {
        "model": os.environ["LLM_MODEL"],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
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
        content = json.load(response)["choices"][0]["message"]["content"]
    return json.loads(content)
