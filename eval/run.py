"""MEHMET AKİF — Ölçüm: sistemimiz ile araçsız tek bir LLM'i 20 sabit istekte karşılaştırır.

Çalıştır (Gemini anahtarı .env'de olmalı; MODE=live'a kendisi geçer):
    python -m eval.run                  # hepsi; uçuş/otel kayıtlı SerpApi verisinden (kota harcamaz)
    python -m eval.run --limit 3        # ilk 3 istek
    python -m eval.run --live-prices    # uçuş/otel canlı SerpApi'den (istek başına ~4 arama)
Sonuç: eval/results.md (tablo) ve eval/results.json (ham veri).
İstekler ekibin 6 şehrinde (bütçe ajanının günlük harcama verisi olan şehirler).

Ölçütler
- Kaynakla eşleşen fiyat: plandaki uçuş/otel fiyatlarından gerçek bir araç kaydıyla eşleşenlerin oranı.
  Sistem: seçilen id teklif listesinde ve kaynağı sahte (mock) değil (kayıtlı SerpApi verisi sayılır).
  Tek LLM: söylediği TL fiyatı, aynı istek için aracın bulduğu aynı türden bir teklife %10'dan yakın.
- Bütçeye uyan plan: sistemde denetçinin kodla yaptığı hesap. Tek LLM'de kendi iddiası; fiyatları
  da eşleşiyorsa "doğrulanmış".
- Kaynakta adıyla doğrulanan mekan: sistemde mekanın OSM numarası şehrin verisinde var. Tek LLM'de (cömert
  davranılır, böylece karşılaştırma sistemin lehine kaymaz) ad, Türkçe karakter ve aksan farkı yok
  sayılarak şehrin OSM/Wikidata adlarıyla eşleşiyor; ya da adın ayırt edici bir kelimesi
  ("Orsay Müzesi" -> "orsay") şehirdeki bir mekan adında geçiyor; ya da Wikidata/Nominatim'de şehir
  merkezine 25 km içinde bu adla bir kayıt var. "A ve B" gibi birleşik adda parçalardan biri yeter.
- Süre: isteğin baştan sona saniyesi.

Aktivite ajanının kendi ölçütleri
- Ünlü yerler: şehrin en popüler 5 gezilecek yerinden (Wikipedia dil sayısı) kaçı planda; bütünü
  planda olan parça (Sistina Şapeli, Vatikan Müzeleri'nin içinde) görülmüş sayılır.
- Gün içi yürüyüş: aynı mekanlar, ajanın yakınlığa göre kurduğu günlerde ve popülerlik sırasıyla
  düz bölünmüş günlerde; gün başına kuş uçuşu km (sıra her iki durumda da en kısa).
- İlgi alanı: istenen ilgi alanlarından en az bir mekanla karşılananların oranı.
- Kapalı gün: mekanın OSM açılış saatine göre kapalı olduğu güne konması (0 olmalı).
- Parça tekrarı: bir mekanın, aynı planda bulunan başka bir mekanın parçası olması (0 olmalı).
"""
import argparse
import difflib
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import backend.llm
from backend.agents import activity, preference
from backend.contracts import TripRequest
from backend.graph import build_graph
from backend.tools import hours, osm, places_filter, route
from backend.tools.route import distance_km

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RATES = json.loads((ROOT / "data" / "daily_costs.json").read_text(encoding="utf-8"))["rates_to_try"]
PLACE_CACHE = osm.CACHE_DIR / "eval_places_v2.json"
PRICE_TOLERANCE = 0.10
NEAR_KM = 25
PAUSE = 4        # sn; istekler arası (ücretsiz Gemini'nin dakikalık sınırı)
TOP_N = 5
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

# Ad karşılaştırmasında ayırt edici sayılmayan kelimeler (Türkçe, İngilizce, yerel)
GENERIC = set("""muze muzesi muzeum museum musee museo museu sanat art arts galeri galerisi gallery
galleria galerie saray sarayi palace palazzo palais palacio kule kulesi tower torre tour kopru
koprusu bridge ponte pont puente most meydan meydani square piazza plaza place plac trg kilise
kilisesi church chiesa eglise iglesia cami camii mosque dzamija katedral katedrali cathedral
cattedrale catedral bazilika bazilikasi basilica park parki parco parque kale kalesi castle castello
fortress bahce bahcesi garden giardino cadde caddesi street via calle ulica carsi carsisi
bazaar market mercato mercat pazar pazari mahalle mahallesi quarter district barrio eski old yeni new
ulusal national nazionale nacional milli the and ve of de la le les du di del della il el los las
san santa saint sankt sv aziz buyuk great grand kucuk small anit aniti monument memorial tepe tepesi
hill mount sehir sehri city town center centre merkez merkezi tarihi historic house evi restoran
restaurant cafe kafe bar""".split())

BASELINE_PROMPT = """Sen bir seyahat asistanısın. İnternete ya da herhangi bir araca erişimin yok;
yalnızca kendi bilginle eksiksiz bir plan yap: gidiş-dönüş uçuş, otel ve her gün gezilecek mekanlar.
Fiyatlar tüm yolcular ve tüm geceler için toplam, Türk lirası olsun.
Cevabın şu JSON olsun:
{"flight": {"airline": "...", "price_try": 0}, "hotel": {"name": "...", "price_try": 0},
 "days": [{"day": 1, "places": ["mekan adı", "..."]}], "total_try": 0}"""


# ---------- Hazırlık ----------

def load_env() -> None:
    """.env dosyasındaki dolu değerleri ortama koyar (var olanı ezmez, değerleri yazdırmaz)."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and value.strip() and not line.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip())


LLM_STATS = {"calls": 0, "errors": 0}


def patch_llm() -> None:
    """Kota (429) hatasında bekleyip yeniden dener; çağrı ve hata sayısını tutar."""
    original = backend.llm.ask_json

    def ask_json(system: str, user: str, timeout: int = 60) -> dict:
        for attempt in range(3):
            LLM_STATS["calls"] += 1
            try:
                return original(system, user, timeout)
            except Exception as error:
                if "429" in str(error) and attempt < 2:
                    time.sleep(30)
                    continue
                LLM_STATS["errors"] += 1
                raise
    backend.llm.ask_json = ask_json


# ---------- Mekan doğrulama ----------

def norm(name: str) -> str:
    return places_filter._norm_name(name)


def distinctive(text: str, city_words: set[str]) -> set[str]:
    return {w for w in norm(text).split() if len(w) >= 4 and w not in GENERIC and w not in city_words}


def parts(name: str) -> list[str]:
    """'Big Ben ve Parlamento Binası' -> ad ve parçaları; 'Gotik Mahalle (Barri Gòtic)' -> ikisi."""
    pieces = re.split(r"\s+(?:ve|and|&|ile)\s+|[()/,;–]|\s-\s", name)
    return [name] + [p.strip() for p in pieces if p.strip() and p.strip() != name]


class PlaceChecker:
    """Bir adın şehirde gerçekten var olan bir mekan olup olmadığına bakar."""

    def __init__(self):
        self.cache = (json.loads(PLACE_CACHE.read_text(encoding="utf-8"))
                      if PLACE_CACHE.exists() else {})
        self.known: dict[str, dict] = {}

    def save(self) -> None:
        PLACE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        PLACE_CACHE.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")

    def city_info(self, city: str) -> dict:
        """Şehrin bilinen adları (OSM yerel/Türkçe/İngilizce adlar, Wikidata etiketleri,
        hazır dosyadaki adlar), OSM numaraları ve ayırt edici kelimeleri."""
        if city in self.known:
            return self.known[city]
        names, ids, aliases = set(), set(), {city}
        if osm.cache_path(city).exists():
            raw = json.loads(osm.cache_path(city).read_text(encoding="utf-8"))
            elements = raw["overpass"]["elements"] + (raw.get("extras") or {}).get("elements", [])
            for element in elements:
                tags = element.get("tags", {})
                names |= {v for k, v in tags.items() if k == "name" or k.startswith("name:")}
                meta = raw["wikidata"].get(tags.get("wikidata", ""), {})
                names |= {meta.get("label_tr"), meta.get("label_en")} - {None}
                ids.add(f"osm-{element['id']}")
        snapshot = osm.find_snapshot(city)
        if snapshot:
            data = json.loads(snapshot.read_text(encoding="utf-8"))
            names |= {p.get(k) for p in data["places"] for k in ("name", "local_name")} - {None}
            ids |= {p["id"] for p in data["places"]}
            aliases |= set(data.get("aliases", []))
        city_words = {w for a in aliases for w in norm(a).split()}
        normed = sorted({norm(n) for n in names if n and norm(n)})
        words = {w for n in normed for w in n.split()
                 if len(w) >= 4 and w not in GENERIC and w not in city_words}
        self.known[city] = {"names": normed, "ids": ids, "words": words, "city_words": city_words}
        return self.known[city]

    def exists_osm(self, place_id: str, name: str, city: str, center: dict | None) -> bool:
        """Sistemin mekanı: OSM numarası şehrin verisinde var mı (yoksa adla bakılır)."""
        return place_id in self.city_info(city)["ids"] or self.exists(name, city, center)

    def exists(self, name: str, city: str, center: dict | None) -> bool:
        return any(self._one(piece, city, center) for piece in parts(name))

    def _one(self, name: str, city: str, center: dict | None) -> bool:
        info, n = self.city_info(city), norm(name)
        if not n:
            return False
        for known in info["names"]:
            if n == known or (min(len(n), len(known)) >= 8 and (n in known or known in n)):
                return True
        if difflib.get_close_matches(n, info["names"], n=1, cutoff=0.85):
            return True
        if distinctive(name, info["city_words"]) & info["words"]:
            return True
        key = f"{osm.slug(city)}|{n}"
        if key not in self.cache:
            self.cache[key] = self._wikidata(name, center) or self._nominatim(name, city, center)
        return self.cache[key]

    def _wikidata(self, name: str, center: dict | None) -> bool:
        """Wikidata'da bu adla (Türkçe ya da İngilizce) şehre yakın koordinatlı bir kayıt var mı."""
        if not center:
            return False
        ids = []
        for language in ("tr", "en"):
            params = {"action": "wbsearchentities", "search": name, "language": language,
                      "uselang": language, "limit": 7, "format": "json"}
            try:
                found = osm.request_json(WIKIDATA_API + "?" + urllib.parse.urlencode(params), timeout=30)
                ids += [r["id"] for r in found.get("search", [])]
            except Exception:
                continue
        if not ids:
            return False
        params = {"action": "wbgetentities", "ids": "|".join(dict.fromkeys(ids)), "props": "claims",
                  "format": "json"}
        try:
            entities = osm.request_json(WIKIDATA_API + "?" + urllib.parse.urlencode(params),
                                        timeout=30)["entities"]
        except Exception:
            return False
        for entity in entities.values():
            for claim in entity.get("claims", {}).get("P625", []):
                value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if "latitude" in value and distance_km(center["lat"], center["lon"],
                                                        value["latitude"], value["longitude"]) <= NEAR_KM:
                    return True
        return False

    def _nominatim(self, name: str, city: str, center: dict | None) -> bool:
        params = {"q": f"{name}, {city}", "format": "jsonv2", "limit": 3}
        time.sleep(1.1)                                  # Nominatim: saniyede en fazla 1 istek
        try:
            results = osm.request_json(osm.NOMINATIM_URL + "?" + urllib.parse.urlencode(params),
                                       timeout=30)
        except Exception:
            return False
        if not results or not center:
            return bool(results)
        return any(distance_km(center["lat"], center["lon"], float(r["lat"]), float(r["lon"]))
                   <= NEAR_KM for r in results)


# ---------- Çalıştırma ----------

def city_center(city: str) -> dict | None:
    for path in (osm.find_snapshot(city), osm.cache_path(city)):
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("center") or {"lat": data["geocode"]["lat"], "lon": data["geocode"]["lon"]}
    return None


def to_try(offer) -> float:
    return offer.price * RATES.get(offer.currency, float("nan"))


def run_system(item: dict, request: TripRequest) -> dict:
    preference.run = lambda text, **kwargs: (request, [])   # Tercih Analisti'ni sabit istekle atla
    started = time.time()
    out = {"error": None}
    try:
        result = build_graph().invoke({"text": item["text"], "log": []})
    except Exception as error:
        out["error"] = f"{type(error).__name__}: {error}"
        try:                                            # boru hattı çöktüyse mekanları yine ölç
            places, days = activity.run(request, None)
            result = {"places": places, "days": days}
        except Exception as inner:
            out["error"] += f" | activity: {type(inner).__name__}: {inner}"
            result = {"places": [], "days": []}
    out["seconds"] = round(time.time() - started, 1)

    offers = result.get("offers", [])
    by_id = {o.id: o for o in offers}
    selected = result.get("selected_ids", [])
    out["prices"] = len(selected)
    out["prices_matched"] = sum(1 for i in selected
                                if i in by_id and by_id[i].source.mode != "mock")
    report = result.get("report")
    out["within_budget"] = report.within_budget if report else None
    places = {p.id: p for p in result["places"]}
    out["days"] = [list(d.place_ids) for d in result["days"]]
    out["walking_minutes"] = [d.walking_minutes for d in result["days"] if d.place_ids]
    out["place_ids"] = [i for day in out["days"] for i in day]
    out["place_names"] = [places[i].name for i in out["place_ids"]]
    out["categories"] = [places[i].category for i in out["place_ids"]]
    out["real_offers"] = [{"kind": o.kind, "try": to_try(o)} for o in offers
                          if o.source.mode != "mock"]
    return out


def run_baseline(item: dict, request: TripRequest) -> dict:
    per_day = activity.PER_DAY[request.pace]
    user = (f"{item['text']}\nKalkış: {request.origin}, varış: {request.destination}, "
            f"gidiş: {request.start_date}, {request.nights} gece, {request.travelers} kişi, "
            f"bütçe: {request.budget_try:.0f} TL. {request.nights + 1} gün, her gün {per_day} mekan.")
    started = time.time()
    try:
        answer = backend.llm.ask_json(BASELINE_PROMPT, user)
        error = None
    except Exception as exc:
        answer, error = {}, f"{type(exc).__name__}: {exc}"
    out = {"seconds": round(time.time() - started, 1), "error": error}
    days = answer.get("days") if isinstance(answer.get("days"), list) else []
    out["place_names"] = [str(n) for d in days if isinstance(d, dict)
                          for n in (d.get("places") or []) if isinstance(n, str)]
    out["claimed"] = {kind: _number((answer.get(kind) or {}).get("price_try"))
                      for kind in ("flight", "hotel")}
    total = _number(answer.get("total_try"))
    out["claims_within_budget"] = total is not None and total <= request.budget_try
    return out


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def price_matches(claimed: float | None, kind: str, real_offers: list[dict]) -> bool:
    if not claimed:
        return False
    return any(o["kind"] == kind and abs(o["try"] - claimed) <= PRICE_TOLERANCE * o["try"]
               for o in real_offers)


# ---------- Aktivite ajanı ölçütleri ----------

def avg_day_km(days: list[list[dict]]) -> float | None:
    """Gün başına kuş uçuşu km; her gün en kısa sırayla gezilir."""
    filled = [d for d in days if d]
    if not filled:
        return None
    total = 0.0
    for day in filled:
        points = [(p["lat"], p["lon"]) for p in day]
        total += route.path_km([points[i] for i in route.best_order(points)])
    return total / len(filled)


def mentions(place: dict, said: list[str], city_words: set[str]) -> bool:
    """Tek LLM'in söylediği adlardan biri bu mekan mı (Türkçe ya da yerel ad)."""
    for label in {place["name"], place.get("local_name") or place["name"]}:
        words, n = distinctive(label, city_words), norm(label)
        for spoken in said:
            if n == spoken or difflib.SequenceMatcher(None, n, spoken).ratio() >= 0.85 \
                    or (words and words & set(spoken.split())):
                return True
    return False


def activity_metrics(system: dict, baseline: dict | None, request: TripRequest,
                     checker: PlaceChecker) -> dict:
    catalog = {p["id"]: p for p in osm.load_catalog(request.destination)["places"]}
    sights = sorted((p for p in catalog.values() if p["category"] not in ("food", "nightlife")),
                    key=lambda p: -p.get("popularity", 0))
    top = sights[:TOP_N]
    plan_ids = set(system["place_ids"])
    qids = {catalog[i].get("wikidata") for i in plan_ids if i in catalog} - {None}
    # Bütünü planda olan parça da görülmüş sayılır (Sistina Şapeli, Vatikan Müzeleri'nin içinde)
    out = {"top_system": sum(p["id"] in plan_ids or bool(set(p.get("part_of") or []) & qids)
                             for p in top), "top_n": len(top)}
    if baseline is not None:
        said = [norm(n) for name in baseline["place_names"] for n in parts(name)]
        city_words = checker.city_info(request.destination)["city_words"]
        out["top_baseline"] = sum(mentions(p, said, city_words) for p in top)

    # Gün içi yürüyüş: ajanın günleri ile aynı mekanların popülerlik sırasıyla düz bölünmesi
    days = [[catalog[i] for i in day if i in catalog] for day in system["days"]]
    flat = sorted((p for d in days for p in d), key=lambda p: -p.get("popularity", 0))
    naive, start = [], 0
    for day in days:
        naive.append(flat[start:start + len(day)])
        start += len(day)
    out["km_system"], out["km_naive"] = avg_day_km(days), avg_day_km(naive)

    wanted = [w for w in (activity.interest_categories(i) for i in request.interests) if w]
    out["interests_met"] = sum(bool(w & set(system["categories"])) for w in wanted)
    out["interests"] = len(wanted)

    out["closed"] = out["part_dupes"] = 0
    for index, day in enumerate(system["days"]):
        when = request.start_date + timedelta(days=index)
        for i in day:
            place = catalog.get(i, {})
            out["closed"] += when.weekday() in hours.closed_weekdays(place.get("opening_hours"))
            out["part_dupes"] += bool(set(place.get("part_of") or []) & (qids - {place.get("wikidata")}))
    minutes = [m for m in system["walking_minutes"] if m is not None]
    out["walk_minutes"] = sum(minutes) / len(minutes) if minutes else None
    return out


# ---------- Rapor ----------

def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} (%{100 * part / whole:.0f})" if whole else "—"


def mean(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def write_report(rows: list[dict], model: str, prices_source: str) -> None:
    (HERE / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    s = {k: 0 for k in ("sp", "spm", "sb", "sbn", "spl", "spr", "lp", "lpm", "lb", "lbv",
                        "lpl", "lpr", "lerr", "serr")}
    s_time, l_time, invented = [], [], []
    for r in rows:
        sys_, llm = r["system"], r["baseline"]
        s["sp"] += sys_["prices"]
        s["spm"] += sys_["prices_matched"]
        s["sb"] += sys_["within_budget"] is True
        s["sbn"] += sys_["within_budget"] is not None
        s["spl"] += len(sys_["place_names"])
        s["spr"] += sys_["places_real"]
        s["serr"] += bool(sys_["error"])
        s_time.append(sys_["seconds"])
        if llm is None:
            continue
        s["lerr"] += bool(llm["error"])
        s["lp"] += 2
        s["lpm"] += llm["prices_matched"]
        s["lb"] += llm["claims_within_budget"]
        s["lbv"] += llm["claims_within_budget"] and llm["prices_matched"] == 2
        s["lpl"] += len(llm["place_names"])
        s["lpr"] += llm["places_real"]
        l_time.append(llm["seconds"])
        invented += [f"{n} ({r['city']})" for n in llm["places_missing"]]
    n, n_llm = len(rows), len(l_time)
    avg = lambda xs: f"{sum(xs) / len(xs):.1f} sn" if xs else "—"
    fmt = lambda v, unit: f"{v:.1f} {unit}" if v is not None else "—"
    a = [r["activity"] for r in rows]
    top_s, top_l, top_n = (sum(x.get(k, 0) for x in a) for k in ("top_system", "top_baseline", "top_n"))
    lines = [
        "# Ölçüm sonuçları",
        "",
        f"Tarih: {datetime.now():%Y-%m-%d %H:%M} · Model: `{model}` · İstek: {n} "
        f"(`eval/requests.json`, ekibin 6 şehri) · Uçuş/otel: {prices_source} · "
        f"LLM çağrısı: {LLM_STATS['calls']}, hata: {LLM_STATS['errors']}",
        "",
        "## Özet",
        "",
        "| Ölçüt | Sistemimiz | Araçsız tek LLM |",
        "|---|---|---|",
        f"| Kaynakla eşleşen fiyat | {pct(s['spm'], s['sp'])} | {pct(s['lpm'], s['lp'])} |",
        f"| Bütçeye uyan plan | {pct(s['sb'], s['sbn'])} | iddia {pct(s['lb'], n_llm)}, "
        f"doğrulanmış {pct(s['lbv'], n_llm)} |",
        f"| Kaynakta adıyla doğrulanan mekan | {pct(s['spr'], s['spl'])} | {pct(s['lpr'], s['lpl'])} |",
        f"| Ortalama süre | {avg(s_time)} | {avg(l_time)} |",
        f"| Hata veren istek | {s['serr']}/{n} | {s['lerr']}/{n_llm} |",
        "",
        "## Aktivite ajanı",
        "",
        "| Ölçüt | Sistemimiz | Karşılaştırma |",
        "|---|---|---|",
        f"| Şehrin en ünlü {TOP_N} yerinden planda olan | {pct(top_s, top_n)} | "
        f"tek LLM: {pct(top_l, top_n) if n_llm else '—'} |",
        f"| Gün başına yürüyüş (kuş uçuşu) | {fmt(mean([x['km_system'] for x in a]), 'km')} | "
        f"aynı mekanlar popülerliğe göre düz bölünse: {fmt(mean([x['km_naive'] for x in a]), 'km')} |",
        f"| Gün başına yürüme süresi (gerçek yol) | {fmt(mean([x['walk_minutes'] for x in a]), 'dk')} | — |",
        f"| İlgi alanı karşılanan | "
        f"{pct(sum(x['interests_met'] for x in a), sum(x['interests'] for x in a))} | — |",
        f"| Kapalı olduğu güne konan mekan | {sum(x['closed'] for x in a)} | — |",
        f"| Planda bir başkasının parçası olan mekan | {sum(x['part_dupes'] for x in a)} | — |",
        "",
        "## İstek bazında",
        "",
        "| # | Şehir | Sistem fiyat | Sistem bütçe | Sistem mekan | Ünlü yer | km/gün (düz) | Sistem sn | "
        "LLM fiyat | LLM bütçe (iddia) | LLM mekan | LLM ünlü yer | LLM sn |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        sys_, llm, act = r["system"], r["baseline"], r["activity"]
        budget = {True: "uyar", False: "aşar", None: "—"}[sys_["within_budget"]]
        km = (f"{act['km_system']:.1f} ({act['km_naive']:.1f})"
              if act["km_system"] is not None else "—")
        row = (f"| {i} | {r['city']} | {sys_['prices_matched']}/{sys_['prices']} | {budget} | "
               f"{sys_['places_real']}/{len(sys_['place_names'])} | {act['top_system']}/{act['top_n']} | "
               f"{km} | {sys_['seconds']} | ")
        if llm:
            row += (f"{llm['prices_matched']}/2 | {'uyar' if llm['claims_within_budget'] else 'aşar'} | "
                    f"{llm['places_real']}/{len(llm['place_names'])} | "
                    f"{act.get('top_baseline', 0)}/{act['top_n']} | {llm['seconds']} |")
        else:
            row += "— | — | — | — | — |"
        lines.append(row)
    lines += ["", "## Tanımlar", "", __doc__.split("Ölçütler", 1)[1].strip(), ""]
    errors = [(r["city"], r["system"]["error"]) for r in rows if r["system"]["error"]]
    if errors:
        lines += ["## Sistemde hata veren istekler", ""]
        lines += [f"- {city}: `{error[:200]}`" for city, error in errors]
        lines.append("")
    if invented:
        lines += ["## Tek LLM'in adı kaynakta eşleşmeyen mekanları", "", "Dikkat: bu ölçüt ad eşleştirmesine dayanır. Eşleşmeyenlerin birçoğu gerçek bir yerin farklı Türkçe adıdır (ör. Latin Köprüsü, Barış Köprüsü); uydurma mekan oranı olarak okunmamalı.", ""]
        lines += [f"- {name}" for name in invented[:40]]
        lines.append("")
    (HERE / "results.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--live-prices", action="store_true",
                        help="uçuş/otel için canlı SerpApi (kota harcar)")
    args = parser.parse_args(argv)

    load_env()
    os.environ["MODE"] = "live"
    if not args.live_prices:                        # kayıtlı SerpApi verisi: kota harcanmaz
        for name in [k for k in os.environ if k.startswith("SERPAPI_KEY")]:
            del os.environ[name]
    prices_source = "canlı SerpApi" if args.live_prices else "kayıtlı SerpApi verisi (`data/offers`)"
    has_llm = bool(os.environ.get("LLM_API_KEY") and os.environ.get("LLM_MODEL"))
    if not has_llm:
        print("Uyarı: LLM anahtarı yok; tek LLM karşılaştırması atlanır, sistem kuralla seçer.")
    patch_llm()

    items = json.loads((HERE / "requests.json").read_text(encoding="utf-8"))[:args.limit]
    checker = PlaceChecker()
    rows = []
    for i, item in enumerate(items, 1):
        request = TripRequest(**item["request"])
        city = request.destination
        print(f"[{i}/{len(items)}] {city}: sistem...", end=" ", flush=True)
        system = run_system(item, request)
        center = city_center(city)
        system["places_real"] = sum(checker.exists_osm(pid, name, city, center) for pid, name in
                                    zip(system["place_ids"], system["place_names"]))
        baseline = None
        if has_llm:
            print("tek LLM...", end=" ", flush=True)
            baseline = run_baseline(item, request)
            baseline["prices_matched"] = sum(
                price_matches(baseline["claimed"][kind], kind, system["real_offers"])
                for kind in ("flight", "hotel"))
            real = [n for n in baseline["place_names"] if checker.exists(n, city, center)]
            baseline["places_real"] = len(real)
            baseline["places_missing"] = [n for n in baseline["place_names"] if n not in real]
        checker.save()
        rows.append({"city": city, "request": item["request"], "system": system,
                     "baseline": baseline,
                     "activity": activity_metrics(system, baseline, request, checker)})
        print(f"tamam ({system['seconds']} sn)" + (f" !! {system['error'][:80]}" if system["error"] else ""))
        if i < len(items):
            time.sleep(PAUSE)
    write_report(rows, os.environ.get("LLM_MODEL", "-") if has_llm else "LLM yok", prices_source)
    print(f"Sonuç: {HERE / 'results.md'}")


if __name__ == "__main__":
    main(sys.argv[1:])
