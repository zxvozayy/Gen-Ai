"""YİĞİTHAN — HTTP API: POST /plan, ajan akışını SSE (text/event-stream) olarak yayınlar.

Çalıştırma: python -m backend.api   (ya da: uvicorn backend.api:app --reload --port 8000)
"""
import json
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend import cities
from backend.contracts import NeedsInfo, TripRequest
from backend.graph import build_graph

load_dotenv()   # mevcut ortam değişkenlerini ezmez (testlerdeki MODE=mock korunur)

app = FastAPI(title="BudgetRoute")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

RESULT_KEYS = ["request", "offers", "selected_ids", "places", "days", "report", "recommendation"]


class PlanRequest(BaseModel):
    text: str
    previous: TripRequest | None = None   # önceki planın isteği: "bütçe 80 bin olsun" gibi değişiklikler için


def _event(name: str, data) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _dump(value):
    """Pydantic modellerini (liste içindekiler dahil) JSON uyumlu hale getirir."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(v) for v in value]
    return value


def plan_events(text: str, previous: TripRequest | None = None):
    """Grafiği adım adım çalıştırır; her yeni log satırını `message` olarak yollar."""
    sent = 0
    state = {}
    try:
        for state in build_graph().stream({"text": text, "log": [], **({"previous": previous} if previous else {})}, stream_mode="values"):
            log = state.get("log", [])
            for message in log[sent:]:
                yield _event("message", _dump(message))
            sent = len(log)
        if state.get("errors"):   # ajan hataları fırlatılmaz, state'te toplanır
            yield _event("error", {"message": "; ".join(state["errors"])})
        else:
            result = {key: _dump(state.get(key)) for key in RESULT_KEYS}
            if request := state.get("request"):   # arayüz şehrin İngilizce adını yazar
                result["destination_name"] = cities.label(request.destination)
            yield _event("result", result)
    except NeedsInfo as exc:
        yield _event("question", {"question": exc.question})
    except Exception as exc:   # sunucu çökmesin, arayüz hatayı görsün
        yield _event("error", {"message": f"{type(exc).__name__}: {exc}"})


@app.post("/plan")
def plan(body: PlanRequest):
    return StreamingResponse(plan_events(body.text, body.previous), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    import uvicorn
    # reload: backend kodu değişince sunucu kendisi yeniden başlar, elle kapatıp açmak gerekmez.
    # (.env değişirse yine bir kez kapatıp açmak gerekir.)
    uvicorn.run("backend.api:app", host="127.0.0.1", port=8000, reload=True, reload_dirs=[os.path.dirname(__file__)])
