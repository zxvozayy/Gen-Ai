"""YİĞİTHAN — Basit dosya önbelleği: aynı sorgu ikinci kez API'ye gitmesin."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cache"
MAX_AGE = timedelta(hours=24)   # fiyatlar değişir: eski cevap yeniden sorgulanır

# Anahtara asla girmeyecek parametreler (gizli bilgi).
_SECRET_KEYS = {"api_key"}


def make_key(provider: str, params: dict) -> str:
    """Sorgu parametrelerinden kararlı bir dosya adı üretir."""
    clean = {k: v for k, v in sorted(params.items()) if k not in _SECRET_KEYS}
    digest = hashlib.sha256(json.dumps(clean, sort_keys=True, default=str).encode()).hexdigest()
    return f"{provider}_{digest[:16]}"


def get(provider: str, params: dict, max_age: timedelta | None = None) -> tuple[dict, datetime] | None:
    """Önbellekte varsa (cevap, alınma zamanı), yoksa None."""
    path = CACHE_DIR / f"{make_key(provider, params)}.json"
    if not path.exists():
        return None
    stored = json.loads(path.read_text(encoding="utf-8"))
    fetched_at = datetime.fromisoformat(stored["fetched_at"])
    if datetime.now() - fetched_at > (max_age or MAX_AGE):
        return None
    return stored["response"], fetched_at


def put(provider: str, params: dict, response: dict) -> datetime:
    """Cevabı kaydeder, alınma zamanını döner."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now()
    clean = {k: v for k, v in params.items() if k not in _SECRET_KEYS}
    path = CACHE_DIR / f"{make_key(provider, params)}.json"
    path.write_text(
        json.dumps({"fetched_at": fetched_at.isoformat(), "params": clean, "response": response},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return fetched_at
