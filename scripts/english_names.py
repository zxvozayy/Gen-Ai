"""Mekan dosyalarındaki adları ve kısa açıklamaları İngilizceye çevirir (arayüz İngilizce).

    python -m scripts.english_names

Ad sırası: Wikidata'daki İngilizce etiket -> Latin alfabesindeki yerel ad -> eldeki ad.
Açıklama: Wikidata'daki İngilizce açıklama, yoksa boş. Koordinat ve id'ler değişmez.
"""
import json
import time
import urllib.parse

from backend.tools import osm
from backend.tools.places_filter import is_latin

BATCH = 500   # az sayıda büyük istek: Wikidata sık isteği reddediyor (429)

# Elle eklenmiş, Wikidata kaydı olmayan yerler (6 çekirdek şehir)
HAND = {
    "Ada Villası": "Villa Ada", "Torlonia Villası": "Villa Torlonia", "Sciarra Villası": "Villa Sciarra",
    "Aldobrandini Villası": "Villa Aldobrandini", "Roma Müzesi (Palazzo Braschi)": "Museum of Rome (Palazzo Braschi)",
    "Barselona Botanik Bahçesi": "Barcelona Botanical Garden", "Joan Miró Parkı": "Joan Miró Park",
    "Espanya Industrial Parkı": "Espanya Industrial Park", "Aigües Parkı": "Aigües Park",
    "Guinardó Parkı": "Guinardó Park", "Creueta del Coll Parkı": "Creueta del Coll Park",
    "Santa Caterina Pazar Yeri": "Santa Caterina Market", "Joan Reventós Parkı": "Joan Reventós Park",
    "Turó del Putget Bahçesi": "Turó del Putget Gardens", "Kraliyet Kompleksi": "Royal Compound",
    "Vračar Yaylası": "Vračar Plateau", "Knez Mihailova Caddesi": "Knez Mihailova Street",
    "Gazi Hüsrev Bey Bedesteni": "Gazi Husrev-beg Bezistan", "Saraybosna Pazar Hali": "Sarajevo Market Hall",
    "Sarı Tabya": "Yellow Bastion", "Bosna-Hersek Sanat Galerisi": "National Gallery of Bosnia and Herzegovina",
    "Bosna-Hersek Edebiyat ve Tiyatro Sanatları Müzesi":
        "Museum of Literature and Theatre Arts of Bosnia and Herzegovina",
    "Margaret Adası": "Margaret Island", "Macar Ulusal Galerisi": "Hungarian National Gallery",
    "Óbuda Adası": "Óbuda Island", "Arena Alışveriş Merkezi": "Arena Mall", "Koller Galerisi": "Koller Gallery",
    "Széchenyi István Meydanı": "Széchenyi István Square", "Vérmező Parkı": "Vérmező Park",
    "Bródy Sándor Sokağı, 8": "8 Bródy Sándor Street",
    "Gürcistan Milli Botanik Bahçesi": "National Botanical Garden of Georgia", "Vake Parkı": "Vake Park",
    "Muştaid Bahçesi": "Mushtaid Garden", "Gudiashvili Meydanı, Tiflis": "Gudiashvili Square",
    "Haydar Aliyev Parkı": "Heydar Aliyev Park", "Vera Parkı": "Vera Park", "Rike Parkı": "Rike Park",
    "Mtatsminda Parkı": "Mtatsminda Park", "9 Nisan Parkı": "9 April Park",
    "Zurab Tsereteli Modern Sanat Müzesi": "Zurab Tsereteli Museum of Modern Art",
    "Zarya Vostoka binası": "Zarya Vostoka Building", "Rustaveli Caddesi": "Rustaveli Avenue",
    "Aghmashenebeli Caddesi": "Aghmashenebeli Avenue",
}


def english(qids: list[str]) -> dict[str, dict]:
    """Q-id -> {"name", "description"} (İngilizce; yoksa None)."""
    found = {}
    for start in range(0, len(qids), BATCH):
        values = " ".join(f"wd:{qid}" for qid in qids[start:start + BATCH])
        query = """SELECT ?item ?en ?mul ?desc WHERE {
  VALUES ?item { %s }
  OPTIONAL { ?item rdfs:label ?en . FILTER(LANG(?en) = "en") }
  OPTIONAL { ?item rdfs:label ?mul . FILTER(LANG(?mul) = "mul") }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
}""" % values
        body = urllib.parse.urlencode({"query": query}).encode()
        data = osm._with_retry(
            lambda: osm.request_json(osm.WIKIDATA_SPARQL_URL, data=body, timeout=60,
                                     headers={"Accept": "application/sparql-results+json"}),
            "Wikidata", attempts=4, wait=15)
        for row in data["results"]["bindings"]:
            qid = row["item"]["value"].rsplit("/", 1)[-1]
            found[qid] = {"name": (row.get("en") or row.get("mul") or {}).get("value"),
                          "description": row.get("desc", {}).get("value")}
        time.sleep(1)
    return found


def rename(places: list[dict], info: dict[str, dict]) -> None:
    for place in places:
        meta = info.get(place.get("wikidata"), {})
        local = place.get("local_name") or ""
        for candidate in (meta.get("name"), local, HAND.get(place["name"]), place["name"]):
            if candidate and is_latin(candidate):
                place["name"] = candidate.strip()
                break
        place["description"] = meta.get("description")
    # İki kayıt aynı İngilizce adı aldıysa (iki ayrı "St. George Church") yerel adla ayrılır
    names = [p["name"] for p in places]
    for place in places:
        local = place.get("local_name") or ""
        if names.count(place["name"]) > 1 and local and is_latin(local) and local != place["name"]:
            place["name"] = local


def main() -> None:
    files = {path: json.loads(path.read_text(encoding="utf-8"))
             for path in sorted(osm.SNAPSHOT_DIR.glob("places_*.json")) if path.name != osm.INDEX_NAME}
    qids = sorted({p["wikidata"] for data in files.values() for p in data["places"] if p.get("wikidata")})
    print(f"{len(files)} şehir, {len(qids)} Wikidata kaydı")
    info = english(qids)
    for path, data in files.items():
        rename(data["places"], info)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"{sum(bool(v['name']) for v in info.values())} kayıtta İngilizce ad bulundu")


if __name__ == "__main__":
    main()
