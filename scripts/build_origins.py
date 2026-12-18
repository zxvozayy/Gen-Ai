"""Kalkış yapılabilen Türkiye şehirlerini üretir: data/origins.json (bir kez çalıştırılır).

    python -m scripts.build_origins

81 il merkezi, ilçeler (Wikidata) ve data/cities.json içindeki Türkiye'deki turistik yerler. Her biri için
en yakın tarifeli havalimanı (OurAirports); Ankara ve İstanbul ANK / IST koduyla ayrıca tanımlıdır.
"""
import json
import re
import urllib.parse

from backend.tools.route import distance_km
from scripts.build_cities import DATA, SPARQL_URL, download, nearest_airports, scheduled_airports

OUT = DATA / "origins.json"
AIRPORTS_OUT = DATA / "airports.json"   # dünyadaki tarifeli havalimanları (listede olmayan varışlar için)
QUERY = """SELECT ?provinceLabel ?capitalLabel ?coord WHERE {
  ?province wdt:P31 wd:Q48336 ; wdt:P36 ?capital .
  ?capital wdt:P625 ?coord .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "tr". }
}"""


def provinces() -> dict[str, dict]:
    """İl adı -> {"lat", "lon", "aliases": [il merkezinin adı]}."""
    raw = download(SPARQL_URL, data=urllib.parse.urlencode({"query": QUERY}).encode(),
                   headers={"Accept": "application/sparql-results+json"})
    found = {}
    for row in json.loads(raw)["results"]["bindings"]:
        name = row["provinceLabel"]["value"].removesuffix(" ili").removesuffix(" (il)")
        lon, lat = (float(x) for x in row["coord"]["value"][6:-1].split())
        capital = row["capitalLabel"]["value"]
        found.setdefault(name, {"lat": lat, "lon": lon, "aliases": [] if capital == name else [capital]})
    return found


DISTRICTS = """SELECT ?districtLabel ?provinceLabel ?coord WHERE {
  ?district wdt:P31 wd:Q1147395 ; wdt:P131 ?province ; wdt:P625 ?coord .
  ?province wdt:P31 wd:Q48336 .
  SERVICE wikibase:label { bd:serviceParam wikibase:language "tr". }
}"""


def add_districts(places: dict[str, dict]) -> None:
    """İlçeler. Adı benzersizse tek başına ("Alanya"), her durumda "İlçe İl" yazımıyla da bulunur."""
    raw = download(SPARQL_URL, data=urllib.parse.urlencode({"query": DISTRICTS}).encode(),
                   headers={"Accept": "application/sparql-results+json"})
    rows = {}
    for row in json.loads(raw)["results"]["bindings"]:
        label = row["districtLabel"]["value"].split("(")[0].split(",")[0]   # "Aksu (Antalya)" -> "Aksu"
        name = re.sub(r"\s+[iİ]lçe(?:si)?\b", "", label).strip()
        province = row["provinceLabel"]["value"].removesuffix(" ili").removesuffix(" (il)")
        lon, lat = (float(x) for x in row["coord"]["value"][6:-1].split())
        rows[(name, province)] = (lat, lon)
    names = [name for name, _ in rows]
    for (name, province), (lat, lon) in sorted(rows.items()):
        if name == "Merkez" or name.startswith("Q"):
            continue
        both = f"{name} {province}"
        if names.count(name) == 1 and name not in places:
            places[name] = {"lat": lat, "lon": lon, "aliases": [both], "province": province}
        else:                                   # aynı adlı birden fazla yer: il adıyla ayrılır
            places.setdefault(both, {"lat": lat, "lon": lon, "aliases": [], "province": province})


def main() -> None:
    places = provinces()
    cities = json.loads((DATA / "cities.json").read_text(encoding="utf-8"))
    for name, city in cities.items():
        if city.get("country") == "TR":
            places.setdefault(name, {"lat": city["lat"], "lon": city["lon"], "aliases": []})
    add_districts(places)
    airports = scheduled_airports()
    AIRPORTS_OUT.write_text(json.dumps(airports, ensure_ascii=False), encoding="utf-8")
    by_code = {a["iata"]: a for a in airports}
    for name, place in places.items():
        codes = {"İstanbul": ["IST", "SAW"], "Ankara": ["ESB"]}.get(name) or \
            nearest_airports(place["lat"], place["lon"], "TR", airports)
        place["airports"] = codes
        first = by_code[codes[0]]
        place["airport_lat"], place["airport_lon"] = first["lat"], first["lon"]
        place["airport_km"] = round(distance_km(place["lat"], place["lon"], first["lat"], first["lon"]))
    OUT.write_text(json.dumps(places, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(f"{len(places)} kalkış yeri yazıldı")


if __name__ == "__main__":
    main()
