"""Türkçe metin karşılaştırma yardımcıları (bütün ajanlar aynı kuralı kullanır)."""
import re

_TO_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def fold(text: str) -> str:
    """Büyük/küçük harf, Türkçe karakter ve noktalama farkını siler.

    "İSTANBUL'DAN", "istanbul'dan" ve "Istanbul dan" aynı sonucu verir.
    """
    lower = text.replace("İ", "i").replace("I", "i").lower().translate(_TO_ASCII)
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", lower).split())
