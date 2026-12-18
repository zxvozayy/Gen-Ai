"""Planlanabilen şehirler: data/cities.json (scripts/build_cities.py üretir).

Şehir adı olarak mekan dosyasındaki Türkçe ad kullanılır ("Londra"). 6 şehirlik çekirdek
(contracts.CITIES) için günlük harcama Numbeo verisidir ve kayıtlı uçuş/otel yedeği vardır;
diğer şehirlerde günlük harcama ülke fiyat düzeyinden tahmindir ve canlı arama gerekir.
"""
import json
from functools import lru_cache
from pathlib import Path

from backend.tools import osm

DATA = Path(__file__).resolve().parents[1] / "data" / "cities.json"
REGIONS = {"kapadokya": "Göreme", "cappadocia": "Göreme", "marrakesh": "Marakeş"}   # bölge adları, farklı yazımlar


@lru_cache(maxsize=1)
def all_cities() -> dict[str, dict]:
    return json.loads(DATA.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    """Türkçe ve İngilizce adın sade yazımı -> şehir adı."""
    names = {osm.slug(entry["en"]): city for city, entry in all_cities().items()}
    names.update({osm.slug(city): city for city in all_cities()})
    return names


def find(name: str | None) -> str | None:
    """"london", "LONDRA", "Wien" gibi yazımları listedeki ada çevirir; yoksa None."""
    if not name or not name.strip():
        return None
    found = _names().get(osm.slug(name)) or REGIONS.get(osm.slug(name))
    if found:
        return found
    snapshot = osm.find_snapshot(name)                 # yerel ad, takma ad
    if not snapshot:
        return None
    city = json.loads(snapshot.read_text(encoding="utf-8"))["city"]
    return city if city in all_cities() else None


def label(city: str) -> str:
    """Kullanıcıya gösterilen İngilizce ad ("Roma" -> "Rome"). İçeride anahtar yine Türkçe addır."""
    return all_cities().get(city, {}).get("en", city)


def center(city: str) -> tuple[float, float]:
    return all_cities()[city]["lat"], all_cities()[city]["lon"]


def airports(city: str) -> list[str]:
    return all_cities()[city]["airports"]


def hotel_query(city: str) -> str:
    """Otel araması metni. Aynı adlı şehirler karışmasın diye çekirdek dışında ülke de yazılır."""
    entry = all_cities()[city]
    country = entry.get("country_en") if "daily_eur" in entry else None
    return f"{entry['en']}, {country} hotels" if country else f"{entry['en']} hotels"


def estimated_costs(city: str) -> bool:
    return "daily_eur" in all_cities().get(city, {})


def daily_cost(city: str, config: dict) -> tuple[float, str] | None:
    """Kişi başı günlük harcama (tutar, para birimi). config: data/daily_costs.json."""
    if known := config.get("cities", {}).get(city):
        return known["per_person_per_day"], known["currency"]
    if estimated_costs(city):
        return all_cities()[city]["daily_eur"], "EUR"
    return None
