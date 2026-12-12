"""MEHMET AKİF — Gün içi sıralama ve yürüme süresi.

Süre şimdilik kuş uçuşu mesafeden tahmin edilir: mesafe x sokak payı / yürüme hızı.
"""
import math
from itertools import permutations

WALK_KMH = 4.5      # ortalama yürüme hızı
DETOUR = 1.3        # sokaklar düz çizgi değil: kuş uçuşu mesafeye eklenen pay
EXACT_LIMIT = 7     # bu kadar mekana kadar tüm sıralamalar denenir (7! = 5040)

Point = tuple[float, float]   # (enlem, boylam)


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


def walking_minutes(points: list[Point]) -> int:
    """Sıralı noktalar arasında tahmini toplam yürüme süresi (dakika)."""
    return round(path_km(points) * DETOUR / WALK_KMH * 60)
