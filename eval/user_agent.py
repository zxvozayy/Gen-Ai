"""Kullanıcı ajanı: sistemi gerçek bir kullanıcı gibi dener ve denetler (canlı; LLM ve SerpApi kotası harcar).

    python -m eval.user_agent            # bütün bölümler
    python -m eval.user_agent butce ilgi # yalnızca seçilenler (butce ilgi tercih takip uc turkce)

Kota uyarısı: tam bir tur yaklaşık 200 LLM isteği yapar; Gemini ücretsiz katmanda model başına günde 500 istek
var. Demo günü çalıştırmayın ya da yalnızca gereken bölümü çalıştırın.

Bir temel cümle sorar, sonra tek bir şeyi değiştirip cevabın da değişip değişmediğine bakar;
önceki planın üstüne "bütçe 200 bin olsun" gibi takip cümleleri yazar; konu dışı ve eksik
mesajlar dener. Her planda veriyle çelişen cümle, hata ve mantıksız seçim arar.
"""
import re
import sys
import time

from backend.agents import activity, preference, travel
from backend.contracts import NeedsInfo
from backend.graph import build_graph

PAUSE = 6   # sn; ücretsiz LLM'in dakikalık sınırı
BASE = "Ankara'dan 11 Ocak'ta 4 gece Roma, 60 bin TL, müze"
problems: list[str] = []
cache: dict = {}


def fail(where: str, text: str) -> None:
    problems.append(f"{where}: {text}")
    print(f"    ✗ {text}")


def ask(text: str, previous=None) -> dict:
    """Bir kullanıcı mesajı gönderir: {"question"} ya da grafiğin son durumu."""
    key = (text, previous.model_dump_json() if previous else "")
    if key not in cache:
        time.sleep(PAUSE)
        try:
            state = {"text": text, "log": [], **({"previous": previous} if previous else {})}
            cache[key] = build_graph().invoke(state)
        except NeedsInfo as question:
            cache[key] = {"question": question.question}
    return cache[key]


class Plan:
    def __init__(self, result: dict):
        offers = {o.id: o for o in result["offers"]}
        chosen = [offers[i] for i in result["selected_ids"]]
        self.request = result["request"]
        self.flight = next(o for o in chosen if o.kind == "flight")
        self.hotel = next(o for o in chosen if o.kind == "hotel")
        self.offers = list(offers.values())
        self.places = result["places"]
        self.days = result["days"]
        self.report = result["report"]
        self.advice = result["recommendation"]
        self.log = result["log"]

    def share(self, category: str) -> float:
        return sum(p.category == category for p in self.places) / max(1, len(self.places))

    def line(self) -> str:
        return (f"{self.flight.title[:34]} {self.flight.price:.0f}€ | {self.hotel.title[:38]} "
                f"{self.hotel.price:.0f}€ ({self.hotel.details.get('rating')}) | {self.report.total_try:,.0f} TL "
                f"{'uygun' if self.report.within_budget else 'AŞIYOR'} | {len(self.places)} mekan")


def plan(where: str, text: str, previous=None) -> Plan | None:
    result = ask(text, previous)
    print(f"  [{where}] «{text}»")
    if "question" in result:
        fail(where, f"plan beklerken soru sordu: {result['question']}")
        return None
    if result.get("errors"):
        fail(where, f"hata: {result['errors'][0][:200]}")
        return None
    p = Plan(result)
    print(f"      {p.line()}")
    check(where, p)
    return p


def check(where: str, p: Plan) -> None:
    """Her planda aranan saçmalıklar."""
    r = p.request
    for offer in (p.flight, p.hotel):
        if offer.source.mode not in ("live", "cache"):
            why = next((m.text for m in p.log if "Live prices could not be fetched" in m.text), "")
            fail(where, f"{offer.kind} canlı değil ({offer.source.mode}) {why[:150]}")
    origin = p.flight.title.split("→")[0].split()[-1]
    if origin not in {"ANK": {"ESB"}, "IST": {"IST", "SAW"}}[r.origin]:
        fail(where, f"kalkış {origin}, istenen {r.origin}")
    if p.flight.details.get("depart", "")[:10] != r.start_date.isoformat():
        fail(where, f"uçuş tarihi {p.flight.details.get('depart')}, istenen {r.start_date}")
    if not p.flight.details.get("return_depart"):
        fail(where, "dönüş uçuşu saati yok")
    if f"({r.nights} nights)" not in p.hotel.title:
        fail(where, "otel gece sayısı uyuşmuyor")
    free = activity.day_factors(len(p.days), r.start_date, p.flight.details.get("arrive"),
                                p.flight.details.get("return_depart"))
    if len(p.days) != r.nights + 1 or any(not d.place_ids and f for d, f in zip(p.days, free)):   # uçuş günü boş olabilir
        fail(where, "gün programı eksik")
    names = [x.name for x in p.places]
    if len(names) != len(set(names)):
        fail(where, "aynı mekan iki kez")
    km = travel.center_km(r.destination, p.hotel)
    stops = p.flight.details.get("stops")
    said = " ".join([p.advice.headline, *p.advice.reasons,
                     *[m.text for m in p.log if m.text.startswith("Reason")]]).lower()
    if re.search(r"\b(?:direct|direkt)\b", said) and stops != 0:
        fail(where, f"aktarmalı uçuşa 'direkt' dedi: {said[:120]}")
    if re.search(r"\bcentral\b|\bcity cent|merkez", said) and not re.search(r"\bfar\b|uzak", said) and km is not None and km > 2.5:
        fail(where, f"{km} km uzaktaki otele 'merkezi' dedi")
    if not p.report.within_budget and "not recommend" not in said and "recommend" in said and "exceed" not in said:
        fail(where, f"bütçe aşılırken öneriyor: {p.advice.headline[:120]}")
    fallback = [m.text for m in p.log if "could not be used" in m.text and "auditor's limit" not in m.text]
    if fallback:
        fail(where, f"LLM yedek kurala düştü: {fallback[0][:120]}")


def differs(where: str, what: str, a: Plan | None, b: Plan | None, same: bool) -> None:
    if a and b and same:
        fail(where, f"{what} değişti ama sonuç aynı kaldı")


# ---------- bölümler ----------

def butce() -> None:
    low = plan("bütçe", BASE.replace("60 bin", "35 bin"))
    mid = plan("bütçe", BASE)
    high = plan("bütçe", BASE.replace("60 bin", "200 bin"))
    if low and mid and high:
        if (high.hotel.price, high.flight.price) == (low.hotel.price, low.flight.price):
            fail("bütçe", "35 bin ile 200 bin aynı uçuş ve oteli verdi")
        if high.hotel.price < mid.hotel.price:
            fail("bütçe", "bütçe artınca otel ucuzladı")
        if low.report.total_try > mid.report.total_try:
            fail("bütçe", "bütçe azalınca plan pahalılaştı")


def ilgi() -> None:
    museum = plan("ilgi", BASE)
    for word, category, minimum in [("doğa ve park", "nature", 0.3), ("alışveriş", "shopping", 0.2),
                                    ("gece hayatı", "nightlife", 0.2), ("sanat", "art", 0.25),
                                    ("yemek", "food", 0.25)]:
        other = plan("ilgi", BASE.replace("müze", word))
        if other:
            if other.share(category) < minimum:
                fail("ilgi", f"'{word}' istendi ama mekanların yalnızca %{other.share(category) * 100:.0f} kadarı {category}")
            differs("ilgi", word, museum, other,
                    bool(museum) and {p.id for p in museum.places} == {p.id for p in other.places})


def tercih() -> None:
    base = plan("tempo", BASE)
    slow = plan("tempo", BASE + ", sakin bir tempo")
    busy = plan("tempo", BASE + ", yoğun tempo, olabildiğince çok yer")
    if base and slow and busy and not len(slow.places) < len(base.places) < len(busy.places):
        fail("tempo", f"mekan sayısı tempoyla değişmedi: {len(slow.places)}, {len(base.places)}, {len(busy.places)}")
    two = plan("kişi", BASE.replace("60 bin", "120 bin") + ", 2 kişiyiz")
    if base and two:
        if two.request.travelers != 2 or two.flight.price < base.flight.price * 1.5:
            fail("kişi", f"2 kişide uçuş {two.flight.price:.0f}€, 1 kişide {base.flight.price:.0f}€")
    short = plan("gece", BASE.replace("4 gece", "2 gece"))
    if base and short and short.report.total_try >= base.report.total_try:
        fail("gece", "gece azalınca toplam azalmadı")
    plan("şehir", "İstanbul'dan 20 Şubat'ta 3 gece Budapeşte, 70 bin TL, tarih")
    direct = plan("istek", BASE.replace("60 bin", "90 bin") + ", direkt uçuş istiyorum")
    if direct and direct.flight.details.get("stops") != 0 and any(
            o.kind == "flight" and o.details.get("stops") == 0 for o in direct.offers):
        fail("istek", "direkt uçuş varken aktarmalı seçildi")
    lux = plan("istek", BASE.replace("60 bin", "200 bin") + ", lüks bir otel istiyorum")
    best = max((o.details.get("rating") or 0 for o in lux.offers if o.kind == "hotel"), default=0) if lux else 0
    if lux and base and lux.hotel.price <= base.hotel.price and (lux.hotel.details.get("rating") or 0) < best:
        fail("istek", "lüks otel istendi ama daha pahalı/iyi otel seçilmedi")


def takip() -> None:
    first = plan("takip", BASE)
    if not first:
        return
    for text, ok, what in [
        ("bütçe 200 bin olsun", lambda p: p.request.budget_try == 200_000 and p.request.destination == "Roma", "bütçe"),
        ("müze yerine doğa olsun", lambda p: p.request.interests == ["nature"] and p.request.budget_try == 60_000, "ilgi"),
        ("bir gece daha ekle", lambda p: p.request.nights == 5, "gece"),
        ("2 kişi olduk", lambda p: p.request.travelers == 2 and p.request.nights == 4, "kişi"),
        ("Roma yerine Barselona olsun", lambda p: p.request.destination == "Barselona", "şehir"),
    ]:
        next_plan = plan("takip", text, first.request)
        if next_plan and not ok(next_plan):
            fail("takip", f"'{text}' yanlış anlaşıldı: {next_plan.request.model_dump(mode='json')}")


def uc() -> None:
    for text, expected in [
        ("merhaba", "plan trips"), ("bana menemen tarifi ver", "plan trips"), ("Roma'ya gitmek istiyorum", "budget"),
        ("Berlin'den 11 Ocak'ta 4 gece Roma, 60 bin TL", "start in Turkey"),
        ("Ankara'dan 11 Ocak'ta 4 gece Qwzxville, 60 bin TL", "Qwzxville"),
        ("Ankara'dan 11 Ocak'ta 4 gece Roma, 900 euro", "Turkish lira"),
        ("Ankara'dan 11 Ocak'ta 1 gece Roma, 30 bin TL", "nights"),
        ("Ankara'dan 3 Mart 2026'da 4 gece Roma, 60 bin TL", "date"),
    ]:
        result = ask(text)
        answer = result.get("question") or str(result.get("errors") or "plan çıkardı")
        print(f"  [uç] «{text}» -> {answer[:120]}")
        if expected.lower() not in result.get("question", "").lower():
            fail("uç", f"«{text}» için beklenen cevap gelmedi: {answer[:150]}")


def turkce() -> None:
    """Türkçe karaktersiz, büyük harfli ve hatalı yazımlar doğru anlaşılıyor mu?"""
    cases = [
        ("ankaradan 11 ocakta 4 gece roma 60 bin tl muze ve yemek", ("ANK", "Roma", 4, 60_000, ["museum", "food"])),
        ("ISTANBUL'DAN 20 SUBAT 3 GECE BUDAPESTE 70 BIN TL TARIH", ("IST", "Budapeşte", 3, 70_000, ["history"])),
        ("İSTANBUL'DAN 20 ŞUBAT'TA 3 GECE BARSELONA'YA, 70 BİN LİRA, ALIŞVERİŞ",
         ("IST", "Barselona", 3, 70_000, ["shopping"])),
        ("ankara cikisli saraybosnaya martin 5inde 5 gece butcem 40k doga seviyom",
         ("ANK", "Saraybosna", 5, 40_000, ["nature"])),
        ("Ankaradan Tifilis'e 15 Ocakta üç gece gidicem, otuz bin liram var, gece hayati",
         ("ANK", "Tiflis", 3, 30_000, ["nightlife"])),
        ("From Ankara on 11 January, 4 nights in Rome, 60,000 TL, museums and food",
         ("ANK", "Roma", 4, 60_000, ["museum", "food"])),
        ("leaving Istanbul 20 February for three nights in Vienna, budget seventy thousand lira, history",
         ("IST", "Viyana", 3, 70_000, ["history"])),
    ]
    for text, (origin, city, nights, budget, interests) in cases:
        time.sleep(PAUSE)
        cache[(text, "")] = {}
        try:
            r, _ = preference.run(text)
        except NeedsInfo as question:
            fail("türkçe", f"«{text}» anlaşılmadı: {question.question}")
            continue
        got = (r.origin, r.destination, r.nights, r.budget_try, r.interests)
        ok = got == (origin, city, nights, budget, interests)
        print(f"  [türkçe] «{text}» -> {got}")
        if not ok:
            fail("türkçe", f"«{text}» yanlış anlaşıldı: {got}")


SECTIONS = {"butce": butce, "ilgi": ilgi, "tercih": tercih, "takip": takip, "uc": uc, "turkce": turkce}

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for name in sys.argv[1:] or list(SECTIONS):
        print(f"\n===== {name}")
        SECTIONS[name]()
    print(f"\n===== SONUÇ: {len(cache)} mesaj denendi, {len(problems)} sorun")
    for problem in problems:
        print("  -", problem)
