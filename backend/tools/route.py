"""MEHMET AKİF — Gün içi sıralama ve yürüme süresi.

Yürüme süresi gerçek yaya rotasından gelir (FOSSGIS OSRM, OpenStreetMap verisi; plan başına tek
istek, saniyede en fazla bir istek). Servis cevap vermezse kuş uçuşu mesafeden tahmin edilir:
mesafe x sokak payı / yürüme hızı. Kullanım koşulları: https://routing.openstreetmap.de/about.html
"""
import hashlib
import json
import math
import os
import threading
import time
import urllib.request
from itertools import permutations
from pathlib import Path

WALK_KMH = 4.5      # ortalama yürüme hızı
DETOUR = 1.3        # sokaklar düz çizgi değil: kuş uçuşu mesafeye eklenen pay
EXACT_LIMIT = 7     # bu kadar mekana kadar tüm sıralamalar denenir (7! = 5040)

Point = tuple[float, float]   # (enlem, boylam)

FOOT_TABLE_URL = "https://routing.openstreetmap.de/routed-foot/table/v1/driving/"
USER_AGENT = "budgetroute/0.1 (universite ders projesi)"
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cache"
_lock = threading.Lock()
_last_request = [0.0]


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Kuş uçuşu mesafe (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def path_km(points: list[Point]) -> float:
    """Verilen sırayla gezilince toplam kuş uçuşu mesafe."""
    return sum(distance_km(*a, *b) for a, b in zip(points, points[1:]))


def best_order(points: list[Point]) -> list[int]:
    """Toplam yürüyüşü en kısa yapan sıra (başlangıç ve bitiş serbest)."""
    n = len(points)
    if n <= 2:
        return list(range(n))
    if n <= EXACT_LIMIT:
        return list(min(permutations(range(n)),
                        key=lambda order: path_km([points[i] for i in order])))
    # Çok mekan varsa: her noktadan başlayarak en yakın komşu, en kısası
    best = None
    for start in range(n):
        order, left = [start], set(range(n)) - {start}
        while left:
            last = points[order[-1]]
            order.append(min(left, key=lambda i: distance_km(*last, *points[i])))
            left.discard(order[-1])
        if best is None or path_km([points[i] for i in order]) < path_km([points[i] for i in best]):
            best = order
    return best


def walking_minutes(points: list[Point], table: dict | None = None) -> int:
    """Sıralı noktalar arasında toplam yürüme süresi (dakika). `table` (foot_table) varsa
    gerçek yaya rotası, yoksa ya da bir ayak eksikse kuş uçuşu tahmini kullanılır."""
    total = 0.0
    for a, b in zip(points, points[1:]):
        real = (table or {}).get((a, b))
        total += real if real is not None else distance_km(*a, *b) * DETOUR / WALK_KMH * 60
    return round(total)


def foot_table(points: list[Point], timeout: int = 10) -> dict | None:
    """Noktalar arası gerçek yürüme süreleri: {(a, b): dakika}. Tek istekle bütün tablo gelir;
    sonuç önbelleğe yazılır. İnternet ya da servis yoksa None (çağıran kuş uçuşuna döner).
    Testler internete çıkmaz."""
    points = list(dict.fromkeys(points))
    if len(points) < 2 or "PYTEST_CURRENT_TEST" in os.environ:
        return None
    coords = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in points)
    path = CACHE_DIR / f"foot_{hashlib.sha256(coords.encode()).hexdigest()[:20]}.json"
    try:
        if path.exists():
            minutes = json.loads(path.read_text(encoding="utf-8"))
        else:
            request = urllib.request.Request(FOOT_TABLE_URL + coords + "?annotations=duration",
                                             headers={"User-Agent": USER_AGENT})
            with _lock:                                   # saniyede en fazla bir istek
                time.sleep(max(0.0, 1.1 - (time.time() - _last_request[0])))
                _last_request[0] = time.time()
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    data = json.load(response)
            if data.get("code") != "Ok":
                return None
            minutes = [[None if s is None else round(s / 60, 1) for s in row]
                       for row in data["durations"]]
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(minutes), encoding="utf-8")
    except Exception:
        return None
    return {(a, b): minutes[i][j] for i, a in enumerate(points) for j, b in enumerate(points)
            if i != j and minutes[i][j] is not None}
