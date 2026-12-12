"""Tercih Analisti'ni gerçek LLM ile 11 cümlede dener (pytest çalıştırmaz, kota harcar).

    python -m tests.live_preference                       # .env'deki model
    python -m tests.live_preference gemini-3.5-flash ...  # modelleri karşılaştır
"""
import os
import sys
import time
from datetime import date

import backend.graph  # noqa: F401  .env'i yükler
from backend.agents import preference
from backend.contracts import CITIES, NeedsInfo

TODAY = date(2026, 12, 12)

# (cümle, beklenen alanlar) ya da (cümle, "soru:<sorunun içinde geçmesi gereken kelime>")
CASES = [
    ("Ankara'dan martta 4 gece Roma'ya gitmek istiyorum, 40 bin TL bütçem var, müze severim",
     {"origin": "ANK", "destination": "Roma", "month": (2027, 3), "nights": 4, "budget_try": 40000, "interests": "museum"}),
    ("İstanbul'dan 20 Şubat'ta Barselona, 3 gece, 2 kişiyiz, toplam 60.000 TL. Gece hayatı ve yemek.",
     {"origin": "IST", "destination": "Barselona", "start_date": date(2027, 2, 20), "nights": 3,
      "travelers": 2, "budget_try": 60000, "interests": "food"}),
    ("Bir yere gitmek istiyorum", "soru:bütçen"),
    ("Ankara'dan 11 Ocak'ta 3 gece Budapeşte, 45 bin TL, tarih ve yemek",
     {"origin": "ANK", "destination": "Budapeşte", "nights": 3, "interests": "history"}),
    ("Ankara çıkışlı, 15 Nisan, 5 gece, 30 bin lira, doğa ve tarih seviyorum, şehir fark etmez",
     {"origin": "ANK", "destination": "*", "start_date": date(2027, 4, 15), "nights": 5, "budget_try": 30000}),
    ("İzmir'den Roma'ya 10 Mart 4 gece 40.000 TL", "soru:Ankara ya da İstanbul"),
    ("İstanbul'dan Paris'e 1 Mayıs 3 gece 50 bin TL", "soru:Barselona"),
    ("Ankara'dan Budapeşte'ye 5 Ocak'ta 4 gece, bütçem 800 euro", "soru:Türk lirası"),
    ("İstanbul'dan Tiflis'e hafta sonu kaçamağı, 15 Ocak cuma, 25k TL",
     {"origin": "IST", "destination": "Tiflis", "start_date": date(2027, 1, 15), "nights": 2, "budget_try": 25000}),
    ("Ankara'dan Belgrad'a 7 Şubat'ta 12 gece, 70 bin TL", "soru:gecelik"),
    ("İstanbul'dan Saraybosna'ya 3 Mart'ta 4 gece gideceğim, sakin bir tempo istiyorum", "soru:bütçen"),
]


def check(expected, request) -> list[str]:
    wrong = []
    for field, value in expected.items():
        if field == "month":
            ok = (request.start_date.year, request.start_date.month) == value
        elif field == "interests":
            ok = value in request.interests
        elif value == "*":
            ok = getattr(request, field) in CITIES
        else:
            ok = getattr(request, field) == value
        if not ok:
            wrong.append(f"{field}={getattr(request, field, request.start_date)!r}")
    return wrong


def run_model(model: str) -> tuple[int, float]:
    os.environ["LLM_MODEL"] = model
    passed, started = 0, time.time()
    for text, expected in CASES:
        t = time.time()
        try:
            request, _ = preference.run(text, TODAY)
            outcome = f"plan: {request.origin}->{request.destination} {request.start_date} {request.nights}g {request.budget_try:,.0f}TL"
            wrong = ["soru bekleniyordu"] if isinstance(expected, str) else check(expected, request)
        except NeedsInfo as q:
            outcome = f"soru: {q.question}"
            wrong = [] if isinstance(expected, str) and expected[5:] in q.question else ["yanlış/beklenmeyen soru"]
        except Exception as error:
            outcome, wrong = f"HATA: {str(error)[:120]}", ["hata"]
        passed += not wrong
        print(f"  {'OK ' if not wrong else 'XX '} {time.time() - t:4.1f}s  {text[:45]:45}  {outcome[:90]}"
              + (f"  <- {', '.join(wrong)}" if wrong else ""))
    return passed, time.time() - started


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    os.environ["MODE"] = "live"
    models = sys.argv[1:] or [os.environ["LLM_MODEL"]]
    results = {}
    for model in models:
        print(f"\n== {model}")
        results[model] = run_model(model)
    print("\nÖzet:")
    for model, (passed, seconds) in results.items():
        print(f"  {model:26} {passed}/{len(CASES)} doğru, ortalama {seconds / len(CASES):.1f}s")
