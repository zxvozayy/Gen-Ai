"""MEHMET AKİF — Ölçüm: sistemimiz ile araçsız tek bir LLM'i 20 sabit istekte karşılaştırır.

Çalıştır (Gemini anahtarı .env'de olmalı; MODE=live'a kendisi geçer):
    python -m eval.run              # hepsi
    python -m eval.run --limit 3    # ilk 3 istek
Sonuç: eval/results.md (tablo) ve eval/results.json (ham veri).

Ölçütler
- Kaynakla eşleşen fiyat: plandaki uçuş/otel fiyatlarından gerçek bir araç kaydıyla eşleşenlerin oranı.
  Sistem: seçilen id teklif listesinde ve kaynağı sahte (mock) değil. Tek LLM: söylediği TL fiyatı,
  aynı istek için aracın bulduğu aynı türden bir teklife %10'dan yakın.
- Bütçeye uyan plan: sistemde denetçinin kodla yaptığı hesap. Tek LLM'de kendi iddiası; fiyatları
  da eşleşiyorsa "doğrulanmış".
- Gerçekte var olan mekan: plandaki mekan adı şehrin OSM verisinde (yerel, Türkçe, İngilizce adlar)
  bulunuyor ya da Nominatim'de şehir merkezine 25 km içinde bir kayıt dönüyor.
- Süre: isteğin baştan sona saniyesi.
"""
import argparse
import difflib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
from datetime import datetime
from pathlib import Path

import backend.llm
from backend.agents import activity, preference
from backend.contracts import TripRequest
from backend.graph import build_graph
from backend.tools import osm, places_filter
from backend.tools.route import distance_km

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RATES = json.loads((ROOT / "data" / "daily_costs.json").read_text(encoding="utf-8"))["rates_to_try"]
PLACE_CACHE = osm.CACHE_DIR / "eval_places.json"
PRICE_TOLERANCE = 0.10
NEAR_KM = 25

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
            except urllib.error.HTTPError as error:
                if error.code == 429 and attempt < 2:
                    time.sleep(30)
                    continue
                LLM_STATS["errors"] += 1
                raise
            except Exception:
                LLM_STATS["errors"] += 1
                raise
    backend.llm.ask_json = ask_json


# ---------- Mekan doğrulama ----------

class PlaceChecker:
    def __init__(self):
        self.cache = (json.loads(PLACE_CACHE.read_text(encoding="utf-8"))
                      if PLACE_CACHE.exists() else {})
        self.osm_names: dict[str, list[str]] = {}
        self.osm_ids: dict[str, set[str]] = {}

    def save(self) -> None:
        PLACE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        PLACE_CACHE.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")

    def _names(self, city: str) -> list[str]:
        if city not in self.osm_names:
            names = set()
            path = osm.cache_path(city)
            if path.exists():
                raw = json.loads(path.read_text(encoding="utf-8"))
                for element in raw["overpass"]["elements"]:
                    tags = element.get("tags", {})
                    for key, value in tags.items():
                        if key == "name" or key.startswith("name:"):
                            names.add(places_filter._norm_name(value))
                    meta = raw["wikidata"].get(tags.get("wikidata", ""), {})
                    for label in (meta.get("label_tr"), meta.get("label_en")):
                        if label:
                            names.add(places_filter._norm_name(label))
                self.osm_ids.setdefault(city, set()).update(
                    f"osm-{e['id']}" for e in raw["overpass"]["elements"])
            self.osm_names[city] = sorted(names)
        return self.osm_names[city]

    def exists_osm(self, place_id: str, name: str, city: str, center: dict | None) -> bool:
        """Sistemin mekanı: OSM numarası şehrin ham OSM verisinde var mı (yoksa adla bakılır)."""
        self._names(city)
        return place_id in self.osm_ids.get(city, set()) or self.exists(name, city, center)

    def exists(self, name: str, city: str, center: dict | None) -> bool:
        norm = places_filter._norm_name(name)
        if not norm:
            return False
        for known in self._names(city):
            if norm == known or (min(len(norm), len(known)) >= 8 and (norm in known or known in norm)):
                return True
        if difflib.get_close_matches(norm, self._names(city), n=1, cutoff=0.88):
            return True
        key = f"{osm.slug(city)}|{norm}"
        if key not in self.cache:
            self.cache[key] = self._nominatim(name, city, center)
        return self.cache[key]

    def _nominatim(self, name: str, city: str, center: dict | None) -> bool:
        params = {"q": f"{name}, {city}", "format": "jsonv2", "limit": 3}
        time.sleep(1.1)                                  # Nominatim: saniyede en fazla 1 istek
        try:
            results = osm.request_json(osm.NOMINATIM_URL + "?" + urllib.parse.urlencode(params),
                                       timeout=30)
        except Exception:
            return False
        if not results:
            return False
        if not center:
            return True
        return any(distance_km(center["lat"], center["lon"], float(r["lat"]), float(r["lon"]))
                   <= NEAR_KM for r in results)


# ---------- Çalıştırma ----------

def city_center(city: str) -> dict | None:
    for path in (osm.cache_path(city), osm.snapshot_path(city)):
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("center") or {"lat": data["geocode"]["lat"], "lon": data["geocode"]["lon"]}
    return None


def to_try(offer) -> float:
    return offer.price * RATES.get(offer.currency, float("nan"))


def run_system(item: dict, request: TripRequest) -> dict:
    preference.run = lambda text, today=None: (request, [])   # Tercih Analisti'ni sabit istekle atla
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
    places = {p.id: p.name for p in result["places"]}
    out["place_ids"] = [i for d in result["days"] for i in d.place_ids]
    out["place_names"] = [places[i] for i in out["place_ids"]]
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


# ---------- Rapor ----------

def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} (%{100 * part / whole:.0f})" if whole else "—"


def write_report(rows: list[dict], model: str) -> None:
    (HERE / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    s = {k: 0 for k in ("sp", "spm", "sb", "sbn", "spl", "spr", "lp", "lpm", "lb", "lbv",
                        "lpl", "lpr", "lerr", "serr")}
    s_time, l_time = [], []
    invented = []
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
    n = len(rows)
    n_llm = len(l_time)
    avg = lambda xs: f"{sum(xs) / len(xs):.1f} sn" if xs else "—"
    lines = [
        "# Ölçüm sonuçları",
        "",
        f"Tarih: {datetime.now():%Y-%m-%d %H:%M} · Model: `{model}` · İstek: {n} "
        f"(`eval/requests.json`) · LLM çağrısı: {LLM_STATS['calls']}, hata: {LLM_STATS['errors']}",
        "",
        "## Özet",
        "",
        "| Ölçüt | Sistemimiz | Araçsız tek LLM |",
        "|---|---|---|",
        f"| Kaynakla eşleşen fiyat | {pct(s['spm'], s['sp'])} | {pct(s['lpm'], s['lp'])} |",
        f"| Bütçeye uyan plan | {pct(s['sb'], s['sbn'])} | iddia {pct(s['lb'], n_llm)}, "
        f"doğrulanmış {pct(s['lbv'], n_llm)} |",
        f"| Gerçekte var olan mekan | {pct(s['spr'], s['spl'])} | {pct(s['lpr'], s['lpl'])} |",
        f"| Ortalama süre | {avg(s_time)} | {avg(l_time)} |",
        f"| Hata veren istek | {s['serr']}/{n} | {s['lerr']}/{n_llm} |",
        "",
        "## İstek bazında",
        "",
        "| # | Şehir | Sistem fiyat | Sistem bütçe | Sistem mekan | Sistem sn | LLM fiyat | "
        "LLM bütçe (iddia) | LLM mekan | LLM sn |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        sys_, llm = r["system"], r["baseline"]
        budget = {True: "uyar", False: "aşar", None: "—"}[sys_["within_budget"]]
        row = (f"| {i} | {r['city']} | {sys_['prices_matched']}/{sys_['prices']} | {budget} | "
               f"{sys_['places_real']}/{len(sys_['place_names'])} | {sys_['seconds']} | ")
        if llm:
            row += (f"{llm['prices_matched']}/2 | {'uyar' if llm['claims_within_budget'] else 'aşar'} | "
                    f"{llm['places_real']}/{len(llm['place_names'])} | {llm['seconds']} |")
        else:
            row += "— | — | — | — |"
        lines.append(row)
    lines += ["", "## Tanımlar", "", __doc__.split("Ölçütler", 1)[1].strip(), ""]
    errors = [(r["city"], r["system"]["error"]) for r in rows if r["system"]["error"]]
    if errors:
        lines += ["## Sistemde hata veren istekler", ""]
        lines += [f"- {city}: `{error[:200]}`" for city, error in errors]
        lines.append("")
    if invented:
        lines += ["## Tek LLM'in bulunamayan mekanları (örnek)", ""]
        lines += [f"- {name}" for name in invented[:30]]
        lines.append("")
    (HERE / "results.md").write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)

    load_env()
    os.environ["MODE"] = "live"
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
        system["places_real"] = sum(checker.exists_osm(i, n, city, center) for i, n in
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
                     "baseline": baseline})
        print(f"tamam ({system['seconds']} sn)" + (f" !! {system['error'][:80]}" if system["error"] else ""))
    write_report(rows, os.environ.get("LLM_MODEL", "-") if has_llm else "LLM yok")
    print(f"Sonuç: {HERE / 'results.md'}")


if __name__ == "__main__":
    main(sys.argv[1:])
