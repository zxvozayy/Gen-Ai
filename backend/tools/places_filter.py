"""MEHMET AKİF — Ham OpenStreetMap kayıtlarından gezilecek yer listesi çıkarır (ağ yok, saf kurallar).

Kurallar: kişi ve olay kayıtları, konaklama yerleri ve tek noktası olmayan tarihi kayıtlar elenir;
aynı yerin iki kaydı birleştirilir; her kategoriden en popüler olanlar kalır.
"""
import re
import unicodedata

from backend.tools.route import distance_km

MUSEUM_LIMIT = 10   # şehir başına en fazla müze
SIGHT_LIMIT = 30    # müze dahil gezilecek yer toplamı
FOOD_LIMIT = 10     # restoran
EXTRA_LIMITS = {"nightlife": 8, "shopping": 6, "art": 8}   # ilgi alanı varsa kullanılır
EXTRA_CATEGORIES = set(EXTRA_LIMITS)
EXTRA_NEAR_KM = 4   # bundan uzak semt kültür merkezi ve AVM'ler sona kalır
NIGHTLIFE = {"bar", "pub", "nightclub", "biergarten"}
WIKIDATA_MATCH_KM = 15  # Wikidata koordinatı OSM kaydından bundan uzaksa etiket başka şeyi gösteriyor
ACCOMMODATION = {"hotel", "hostel", "guest_house", "apartment", "motel",
                 "camp_site", "caravan_site", "chalet"}
# Tek bir noktası olmayan ya da gezilecek yer sayılmayan tarihi kayıtlar
SKIP_HISTORIC = {"district", "citywalls", "boundary_stone", "milestone"}
# Plaket ve kaldırım taşının wikidata'sı anılan şeyi gösterir; kendisi gezilecek yer değil
SKIP_MEMORIAL = {"plaque", "blue_plaque", "stolperstein"}
INDOOR_HISTORIC = {"building", "cistern", "palace", "mosque", "church", "monastery",
                   "tomb", "mausoleum", "manor", "synagogue", "bath"}
CATEGORY_RANK = {"museum": 0, "art": 1, "history": 2, "sight": 3, "nature": 4, "shopping": 5,
                 "nightlife": 6}
# Yalnızca bunları sunan yer öğün yemeği için uygun değil
NOT_A_MEAL = {"coffee_shop", "cake", "ice_cream", "tea", "sandwich", "bubble_tea",
              "donut", "dessert", "juice", "crepe", "waffle", "breakfast"}
_TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g"})


def _fold(text: str) -> str:
    """Küçük harf, Türkçe harfler ve aksanlar sadeleşir; her alfabe korunur."""
    text = unicodedata.normalize("NFKD", text.translate(_TR).casefold())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _norm_name(name: str) -> str:
    """Ad karşılaştırması için: 'Musée du Louvre' -> 'musee du louvre'; Gürcüce, Arapça da çalışır."""
    return re.sub(r"[\W_]+", " ", _fold(name)).strip()


def is_latin(text: str) -> bool:
    return all("LATIN" in unicodedata.name(ch, "") for ch in text if ch.isalpha())


def _qid(tags: dict) -> str | None:
    value = tags.get("wikidata", "").strip()
    return value if re.fullmatch(r"Q\d+", value) else None


def classify(tags: dict) -> str | None:
    """OSM etiketlerinden kategori: museum, art, history, sight, nature, shopping, nightlife,
    food ya da None (alma). Kapalıçarşı gibi ünlü çarşılar da alışveriştir; ajan ünlü olanı
    alışveriş istemeyen kullanıcıya da gösterebilir."""
    amenity, tourism = tags.get("amenity"), tags.get("tourism")
    if amenity == "restaurant":
        return "food"
    if tourism in ACCOMMODATION or "place" in tags:
        return None
    if amenity in NIGHTLIFE:
        return "nightlife"
    if tourism == "museum":
        return "museum"
    if tourism == "gallery" or amenity == "arts_centre":
        return "art"
    if amenity == "marketplace" or tags.get("shop") in ("mall", "department_store"):
        return "shopping"
    skip = tags.get("historic") in SKIP_HISTORIC or tags.get("memorial") in SKIP_MEMORIAL
    if ("historic" in tags and not skip) or amenity == "place_of_worship":
        return "history"
    if tags.get("leisure") in ("park", "garden") or "natural" in tags:
        return "nature"
    if tourism in ("attraction", "viewpoint"):
        return "sight"          # "tarihi bölge" etiketli ama gezilecek yer olan kayıt da buraya
    return None


def is_indoor(tags: dict, category: str) -> bool:
    """Yağmurlu günde gidilebilir mi (kaba kural)."""
    return (category in ("museum", "food")
            or tags.get("amenity") in ("place_of_worship", "marketplace")
            or tags.get("indoor") == "yes"
            or tags.get("historic") in INDOOR_HISTORIC)


def display_name(tags: dict, meta: dict) -> str:
    """Türkçe ad varsa o; yoksa Latin alfabesindeki yerel ad; o da değilse İngilizce ad."""
    local = tags.get("name", "").strip()
    for candidate in (tags.get("name:tr"), meta.get("label_tr")):
        if candidate and candidate.strip() and is_latin(candidate):
            return candidate.strip()
    if is_latin(local):
        return local
    for candidate in (tags.get("name:en"), meta.get("label_en")):
        if candidate and candidate.strip() and is_latin(candidate):
            return candidate.strip()
    return local


def _food_score(tags: dict) -> int:
    """Restoranda popülerlik verisi yok; bilgisi eksiksiz kayıt daha güvenilir."""
    score = sum(1 for key in ("website", "opening_hours") if key in tags)
    score += 1 if ("phone" in tags or "contact:phone" in tags) else 0
    score += 3 if (_qid(tags) or "wikipedia" in tags) else 0
    cuisines = {c.strip() for c in tags.get("cuisine", "").split(";") if c.strip()}
    if cuisines <= NOT_A_MEAL or len(cuisines) > 4:     # kafe ya da her şeyi yazan kayıt
        score -= 3
    return score


def build_places(raw: dict, mode: str) -> list[dict]:
    """Ham cevaptan en fazla MUSEUM/SIGHT/FOOD_LIMIT kadar mekan (Place alanları + ekler)."""
    c_lat, c_lon = raw["geocode"]["lat"], raw["geocode"]["lon"]
    wikidata = raw["wikidata"]

    candidates = []
    elements = raw["overpass"]["elements"] + (raw.get("extras") or {}).get("elements", [])
    for element in elements:
        tags = element.get("tags", {})
        local = tags.get("name", "").strip()
        lat = element.get("lat", element.get("center", {}).get("lat"))
        lon = element.get("lon", element.get("center", {}).get("lon"))
        category = classify(tags)
        if not local or lat is None or lon is None or category is None:
            continue
        qid = _qid(tags)
        meta = wikidata.get(qid, {}) if qid else {}
        free = category == "food" or category in EXTRA_CATEGORIES   # bar, çarşı: çoğunun sayfası yok
        if not free and (meta.get("popularity", 0) < 1 or not meta.get("is_place")):
            continue        # Wikipedia'da sayfası yok ya da kayıt bir kişi/olay
        if free and category != "food" and tags.get("brand"):
            continue        # zincir mağaza ya da bar
        if meta.get("lat") is not None and distance_km(lat, lon, meta["lat"], meta["lon"]) \
                > WIKIDATA_MATCH_KM:
            continue        # wikidata etiketi başka bir yeri (bölge, ülke) gösteriyor
        candidates.append({
            "id": f"osm-{element['id']}",
            "name": display_name(tags, meta),
            "category": category,
            "lat": lat,
            "lon": lon,
            "source": {"provider": "osm",
                       "url": f"https://www.openstreetmap.org/{element['type']}/{element['id']}",
                       "fetched_at": raw["fetched_at"], "mode": mode},
            # Place modeli aşağıdakileri yok sayar; seçimde ve LLM bağlamında kullanılır.
            "local_name": local,
            "wikidata": qid,
            "popularity": meta.get("popularity", 0),
            "description": meta.get("description"),
            "part_of": meta.get("part_of", []),
            "indoor": is_indoor(tags, category),
            "cuisine": tags.get("cuisine") if category == "food" else None,
            "opening_hours": tags.get("opening_hours"),
            "_score": _food_score(tags),
            "_km": distance_km(c_lat, c_lon, lat, lon),
            "_tags": len(tags),
        })

    extras = [c for c in candidates if c["category"] in EXTRA_CATEGORIES]
    candidates = [c for c in candidates if c["category"] not in EXTRA_CATEGORIES]
    sights = _dedupe([c for c in candidates if c["category"] != "food"],
                     key=lambda c: c["wikidata"],
                     better=lambda c: (-CATEGORY_RANK[c["category"]], c["_tags"]))
    sights = _dedupe(sights, key=lambda c: _norm_name(c["local_name"]),
                     better=lambda c: (c["popularity"], c["_tags"]))
    sights.sort(key=lambda c: -c["popularity"])
    sights = _drop_near_duplicates(sights)
    museums = [c for c in sights if c["category"] == "museum"][:MUSEUM_LIMIT]
    others = [c for c in sights if c["category"] != "museum"]
    chosen = museums + others[:SIGHT_LIMIT - len(museums)]

    foods = _dedupe([c for c in candidates if c["category"] == "food"],
                    key=lambda c: _norm_name(c["local_name"]),   # şube tekrarı: en yakını kalsın
                    better=lambda c: -c["_km"])
    foods.sort(key=lambda c: (-c["_score"], c["_km"]))
    chosen += foods[:FOOD_LIMIT]

    # Gece hayatı, alışveriş, sanat: ünlüsü (Wikipedia) önce, sonra bilgisi zengin ve merkeze yakın
    extras = _dedupe(extras, key=lambda c: _norm_name(c["local_name"]), better=lambda c: -c["_km"])
    extras.sort(key=lambda c: (c["_km"] > EXTRA_NEAR_KM, -c["popularity"],
                               -(c["_score"] + c["_tags"] / 10), c["_km"]))
    for category, limit in EXTRA_LIMITS.items():
        chosen += [c for c in extras if c["category"] == category][:limit]

    # Aynı OSM numarası node ve way'de olabilir; id benzersiz kalsın.
    chosen = _dedupe(chosen, key=lambda c: c["id"], better=lambda c: c["popularity"])
    chosen.sort(key=lambda c: (c["category"] == "food", -c["popularity"], c["_km"]))
    for place in chosen:
        for key in ("_score", "_km", "_tags"):
            place.pop(key)
    return chosen


def _drop_near_duplicates(places: list[dict], within_km: float = 0.2) -> list[dict]:
    """Aynı yerin farklı kayıtlarını eler: birbirine çok yakın ve adında ayırt edici ortak kelime
    olan iki kayıttan popüler olan kalır ("MAAT" ile "Museu ... (MAAT)" gibi). Şehirde ikiden
    fazla adda geçen kelime ("museu", "camii") ayırt edici sayılmaz; dilden bağımsız çalışır.
    `places` popülerliğe göre azalan sırada gelmeli."""
    words = [set(w for w in _norm_name(p.get("local_name") or p["name"]).split() if len(w) >= 4)
             for p in places]
    counts: dict[str, int] = {}
    for ws in words:
        for w in ws:
            counts[w] = counts.get(w, 0) + 1
    kept: list[int] = []
    for i, place in enumerate(places):
        distinct = {w for w in words[i] if counts[w] <= 2}
        if not any(distinct & words[j]
                   and distance_km(place["lat"], place["lon"], places[j]["lat"], places[j]["lon"])
                   <= within_km for j in kept):
            kept.append(i)
    return [places[i] for i in kept]


def _dedupe(items: list[dict], key, better) -> list[dict]:
    """Aynı anahtarlı kayıtlardan `better` değeri en büyük olanı tutar; anahtarı boş olanlar kalır."""
    best: dict = {}
    loose = []
    for item in items:
        k = key(item)
        if not k:
            loose.append(item)
        elif k not in best or better(item) > better(best[k]):
            best[k] = item
    return list(best.values()) + loose


def make_catalog(raw: dict, mode: str) -> dict:
    geo = raw["geocode"]
    return {"city": raw["city"], "display_name": geo["display_name"],
            "center": {"lat": geo["lat"], "lon": geo["lon"]}, "city_wikidata": geo["wikidata"],
            "fetched_at": raw["fetched_at"], "places": build_places(raw, mode)}
