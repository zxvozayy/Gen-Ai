"""Şehir listesini üretir: data/cities.json (bir kez çalıştırılır).

    python -m scripts.build_cities

Her mekan dosyası (data/places/places_*.json) için:
  - İngilizce ad ve ülke: Wikidata (CC0)
  - Havalimanı: OurAirports (kamu malı), şehir merkezine en yakın tarifeli havalimanı
  - Günlük harcama: Numbeo verisi olan 6 şehirde data/daily_costs.json; diğerlerinde TAHMİN.
    Tahmin, Dünya Bankası'nın ülke fiyat düzeyiyle (PA.NUS.PRVT.PP / PA.NUS.FCRF) 6 şehirden
    ölçeklenir ve MIN_EUR-MAX_EUR arasında tutulur (kuru bozuk ülkelerde uç değer çıkmasın).
"""
import csv
import io
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from statistics import mean, median

from backend.tools.route import distance_km

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "cities.json"
USER_AGENT = "budgetroute/0.1 (universite ders projesi)"
AIRPORTS_URL = "https://davidmegginson.github.io/ourairports-data/airports.csv"
# Fiyat düzeyi = tüketimde satın alma gücü paritesi / döviz kuru (en son yayımlanan yıl)
BANK_URL = "https://api.worldbank.org/v2/country/all/indicator/{}?format=json&date=2018:2026&per_page=4000"
PARITY, EXCHANGE = "PA.NUS.PRVT.PP", "PA.NUS.FCRF"
SPARQL_URL = "https://query.wikidata.org/sparql"
NEAR_KM, FAR_KM = 65, 200
MIN_EUR, MAX_EUR = 20, 150

# Ekibin 6 şehri: elle doğrulanmış havalimanı kodları ve arama adları (değiştirilmez).
CORE = {"Roma": ("Rome", "IT", ["FCO", "CIA"]), "Barselona": ("Barcelona", "ES", ["BCN"]),
        "Belgrad": ("Belgrade", "RS", ["BEG"]), "Saraybosna": ("Sarajevo", "BA", ["SJJ"]),
        "Budapeşte": ("Budapest", "HU", ["BUD"]), "Tiflis": ("Tbilisi", "GE", ["TBS"])}


def download(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=180) as response:
        return response.read()


def city_names(qids: list[str]) -> dict[str, dict]:
    """Q-id -> {"en", "country" (ISO 2 harf), "country_en"}."""
    query = """SELECT ?city ?cityLabel ?code ?countryLabel WHERE {
  VALUES ?city { %s }
  OPTIONAL { ?city wdt:P17 ?country . ?country wdt:P297 ?code . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}""" % " ".join(f"wd:{q}" for q in qids)
    raw = download(SPARQL_URL, data=urllib.parse.urlencode({"query": query}).encode(),
                   headers={"Accept": "application/sparql-results+json"})
    found = {}
    for row in json.loads(raw)["results"]["bindings"]:
        qid = row["city"]["value"].rsplit("/", 1)[-1]
        found.setdefault(qid, {"en": row["cityLabel"]["value"],
                               "country": row.get("code", {}).get("value"),
                               "country_en": row.get("countryLabel", {}).get("value")})
    return found


def scheduled_airports() -> list[dict]:
    text = download(AIRPORTS_URL).decode("utf-8")
    return [{"iata": row["iata_code"], "country": row["iso_country"], "large": row["type"] == "large_airport",
             "lat": float(row["latitude_deg"]), "lon": float(row["longitude_deg"])}
            for row in csv.DictReader(io.StringIO(text))
            if row["scheduled_service"] == "yes" and row["iata_code"]
            and row["type"] in ("large_airport", "medium_airport")]


def nearest_airports(lat: float, lon: float, country: str | None, airports: list[dict]) -> list[str]:
    """Önce NEAR_KM içindeki büyük havalimanları (en fazla 3), yoksa en yakın tarifeli olan.
    Aynı ülkede seçenek varsa sınırın ya da denizin öbür yanındakiler alınmaz."""
    by_distance = sorted(((distance_km(lat, lon, a["lat"], a["lon"]), a) for a in airports),
                         key=lambda pair: pair[0])
    near = [(km, a) for km, a in by_distance if km <= FAR_KM]
    near = [(km, a) for km, a in near if a["country"] == country] or near
    large = [a["iata"] for km, a in near if km <= NEAR_KM and a["large"]]
    if large:
        return large[:3]
    return [near[0][1]["iata"]] if near else []


def price_levels() -> dict[str, float]:
    """Ülke (ISO 2 harf) -> fiyat düzeyi oranı (ABD = 1)."""
    def indicator(code: str) -> dict[tuple[str, str], float]:
        rows = json.loads(download(BANK_URL.format(code)))[1]
        return {(row["country"]["id"], row["date"]): row["value"] for row in rows if row["value"]}

    parity, exchange = indicator(PARITY), indicator(EXCHANGE)
    levels = {}
    for country, year in sorted(parity.keys() & exchange.keys(), key=lambda key: key[1]):
        levels[country] = parity[(country, year)] / exchange[(country, year)]   # en son ortak yıl kalır
    return levels


def main() -> None:
    costs = json.loads((DATA / "daily_costs.json").read_text(encoding="utf-8"))
    rates = costs["rates_to_try"]
    snapshots = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((DATA / "places").glob("places_*.json"))
                 if p.name != "places_index.json"]
    names = city_names([s["city_wikidata"] for s in snapshots if s.get("city_wikidata")])
    airports, levels = scheduled_airports(), price_levels()

    # 6 şehirden: fiyat düzeyi 1 olan bir ülkede günlük harcama kaç avro olurdu
    base = mean(costs["cities"][city]["per_person_per_day"] * rates[costs["cities"][city]["currency"]]
                / rates["EUR"] / levels[country] for city, (_, country, _) in CORE.items())
    fallback = median(c["per_person_per_day"] for c in costs["cities"].values())

    cities, skipped = {}, []
    for snapshot in snapshots:
        city, center = snapshot["city"], snapshot["center"]
        info = names.get(snapshot.get("city_wikidata"), {})
        if city in CORE:
            en, country, codes = CORE[city]
        else:
            en, country = info.get("en") or city, info.get("country")
            if re.fullmatch(r"Q\d+", en):              # İngilizce adı olmayan kayıt
                en = city
            codes = nearest_airports(center["lat"], center["lon"], country, airports)
        if not codes:
            skipped.append(city)
            continue
        entry = {"en": en, "country": country, "country_en": info.get("country_en"),
                 "lat": center["lat"], "lon": center["lon"], "airports": codes}
        if city not in CORE:                        # 6 şehrin harcaması daily_costs.json'da
            level = levels.get(country)
            entry["daily_eur"] = min(MAX_EUR, max(MIN_EUR, round(base * level))) if level else fallback
        cities[city] = entry
    OUT.write_text(json.dumps(cities, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(f"{len(cities)} şehir yazıldı; havalimanı bulunamayan {len(skipped)}: {', '.join(skipped)}")


if __name__ == "__main__":
    main()
