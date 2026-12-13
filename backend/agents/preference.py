"""HASAN — Tercih Analisti: serbest metni TripRequest'e çevirir.

LLM alanları çıkarır, ama her kritik alan için mesajdan birebir alıntı (evidence) vermek zorundadır.
Alıntı mesajda yoksa alan uydurulmuş sayılır ve kullanıcıya sorulur.
"""
import json
import os
import re
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ValidationError

from backend import cities, llm
from backend.text import fold
from backend.contracts import CITIES, ORIGINS, NeedsInfo, TripRequest

INTERESTS = ["museum", "history", "art", "food", "nightlife", "nature", "shopping"]
MIN_NIGHTS, MAX_NIGHTS = 2, 7
MAX_DAYS_AHEAD = 365
CHECKED_FIELDS = ["origin", "destination", "start_date", "nights", "budget_try"]

SYSTEM = f"""Sen bir seyahat asistanının tercih analistisin. Kullanıcının mesajından seyahat isteğini çıkar ve yalnızca JSON döndür.

Alanlar:
- is_travel_request: mesaj bir seyahatle ilgiliyse true; tarif, sohbet, ödev gibi konu dışıysa false
- origin: "ANK" (Ankara), "IST" (İstanbul), başka bir şehir adı ya da null
- destination: gidilecek şehrin Türkçe adı (ör. "Londra", "Viyana", "Tokyo") ya da null
- start_date: "YYYY-MM-DD" ya da null. Bugünün tarihine göre çöz. Yalnızca ay verilmişse o ayın ilk cumasını al ve assumptions'a yaz.
- nights: tam sayı ya da null. "hafta sonu" 2 gecedir.
- travelers: tam sayı; söylenmemişse 1
- budget_try: bütçe Türk lirasıysa sayı ("40 bin", "40.000", "40k" = 40000), değilse ya da yoksa null
- budget_currency: "TRY" ya da kullanıcının yazdığı başka para birimi
- interests: {INTERESTS} içinden. Mesajdaki TÜM ilgileri yaz. "tarih ve yemek", "tarih severim" gibi ifadelerde "tarih" ilgi alanıdır (history), takvim tarihi değil
- pace: "relaxed", "normal" ya da "busy"
- wishes: uçuş ya da otelle ilgili istekler ("lüks otel", "direkt uçuş", "merkezde kalayım"); yoksa boş metin
- evidence: {CHECKED_FIELDS} alanlarının her biri için mesajdan BİREBİR kopyalanmış kısa alıntı ya da null
- assumptions: yaptığın varsayımlar, kısa Türkçe cümleler
- suggested_destination: destination null ise (ya da yalnızca ülke/bölge söylendiyse) isteğe en uygun şehir, değilse null
- suggestion_reason: bu önerinin tek cümlelik Türkçe gerekçesi

Kullanıcı Türkçe karakter kullanmayabilir ("muze", "Istanbul", "butce"), hepsini büyük harfle yazabilir ya da
yazım hatası yapabilir ("Tifilis", "direk ucus"); anlamı çıkar. evidence alıntılarını mesajdaki yazımıyla kopyala.
Sayılar yazıyla da olabilir ("elli beş bin" = 55000).
Aynı bilgi birden fazla kez farklı yazılmışsa EN SON yazılanı al.
Mesajda olmayan bilgiyi uydurma; null bırak."""

FOLLOW_UP = """
Kullanıcının önceki planı: {previous}
Bu mesaj o plan için bir DEĞİŞİKLİK olabilir ("bütçe 80 bin olsun", "bir gece daha ekle", "müze yerine doğa").
Yalnızca bu mesajda değişen alanları doldur, diğerlerini null bırak (travelers dahil; interests için boş liste).
"artır", "azalt", "bir gece daha" gibi göreli isteklerde önceki değerden yeni değeri hesapla; alıntı olarak o ifadeyi ver."""


class Extraction(BaseModel):
    is_travel_request: bool = True
    origin: str | None = None
    destination: str | None = None
    start_date: date | None = None
    nights: int | None = None
    travelers: int | None = None
    budget_try: float | None = None
    budget_currency: str | None = None
    interests: list[str] = []
    pace: Literal["relaxed", "normal", "busy"] | None = None
    wishes: str | None = None
    evidence: dict[str, str | None] = {}
    assumptions: list[str] = []
    suggested_destination: str | None = None
    suggestion_reason: str | None = None


def _extract(text: str, today: date, previous: TripRequest | None = None) -> Extraction:
    user = f"Bugünün tarihi: {today.isoformat()}\nMesaj: {text}"
    if previous:
        user += FOLLOW_UP.format(previous=previous.model_dump_json())
    raw = llm.ask_json(SYSTEM, user)
    try:
        return Extraction.model_validate(raw)
    except ValidationError as error:
        retry = f"{user}\n\nÖnceki cevabın şemaya uymadı:\n{error}\nÖnceki cevap: {json.dumps(raw, ensure_ascii=False)}"
        return Extraction.model_validate(llm.ask_json(SYSTEM, retry))


def _drop_unsupported(data: Extraction, text: str) -> list[str]:
    """Mesajda alıntısı bulunmayan alanları siler; silinenleri döner."""
    message = fold(text)
    dropped = []
    for field in CHECKED_FIELDS:
        quote = data.evidence.get(field)
        if getattr(data, field) is not None and not (quote and fold(quote) in message):
            setattr(data, field, None)
            dropped.append(field)
    return dropped


def _origin_code(origin: str | None) -> str | None:
    """Model bazen "ANK" yerine "Ankara" yazar; kodlara çevirir. Diğer şehirleri olduğu gibi bırakır."""
    if origin is None:
        return None
    name = fold(origin)
    if name in ("ank", "esb") or name.startswith("ankara"):
        return "ANK"
    if name in ("ist", "saw") or name.startswith("istanbul"):
        return "IST"
    return origin


def _city_name(city: str | None) -> str | None:
    """Model "Budapeste", "TIFLIS" ya da "London" yazsa da listedeki yazıma çevirir."""
    if city is None:
        return None
    return cities.find(city) or city


def _mock() -> TripRequest:
    return TripRequest(
        origin="ANK",
        destination="Roma",
        start_date=date(2027, 3, 12),
        nights=4,
        budget_try=40000,
        interests=["museum", "food"],
    )


def _inherit(data: Extraction, previous: TripRequest, notes: list[str]) -> None:
    """Mesajda söylenmeyen alanları önceki plandan alır. Mesaj baştan sona yeni bir istekse dokunmaz."""
    if all(getattr(data, f) is not None for f in ("origin", "start_date", "nights", "budget_try")):
        return
    kept = [f for f in CHECKED_FIELDS if getattr(data, f) is None and not (f == "budget_try" and data.budget_currency
                                                                          not in (None, "TRY"))]
    for field in kept:
        setattr(data, field, getattr(previous, field))
    data.travelers = data.travelers or previous.travelers
    data.interests = data.interests or previous.interests
    data.pace = data.pace or previous.pace
    data.wishes = data.wishes or previous.wishes
    changed = [f for f in CHECKED_FIELDS if f not in kept]
    names = {"origin": "kalkış", "destination": "şehir", "start_date": "tarih", "nights": "gece sayısı",
             "budget_try": "bütçe"}
    text = ", ".join(names[f] for f in changed) or "tercihler"
    notes.append(f"Önceki planını hatırlıyorum; yalnızca {text} değişti.")


def run(text: str, today: date | None = None,
        previous: TripRequest | None = None) -> tuple[TripRequest, list[str]]:
    """(istek, log'a yazılacak notlar) döner. Bilgi eksikse NeedsInfo fırlatır."""
    if os.environ.get("MODE", "live") == "mock":
        return _mock(), []

    today = today or date.today()
    data = _extract(text, today, previous)
    if not data.is_travel_request and not previous and not any((data.destination, data.start_date, data.nights, data.budget_try)):
        raise NeedsInfo("Ben yalnızca seyahat planlayabiliyorum. Nereden, ne zaman, kaç gece ve hangi "
                        "bütçeyle gitmek istediğini yazar mısın?")
    data.origin = _origin_code(data.origin)
    data.destination = _city_name(data.destination)
    notes = [f"Alıntısı bulunmadığı için yok sayıldı: {field}" for field in _drop_unsupported(data, text)]
    if previous:
        _inherit(data, previous, notes)

    if data.origin and data.origin not in ORIGINS:
        raise NeedsInfo("Şimdilik yalnızca Ankara ya da İstanbul çıkışlı planlıyorum. Hangisinden çıkacaksın?")
    if data.destination and data.destination not in cities.all_cities():
        raise NeedsInfo(f"{data.destination} için veri bulamadım. Bir şehir adı yazar mısın? (ör. Roma, Paris, Tokyo)")
    if data.destination and data.origin and fold(data.destination) == {"ANK": "ankara", "IST": "istanbul"}[data.origin]:
        raise NeedsInfo("Kalkış ve varış aynı şehir görünüyor. Nereye gitmek istiyorsun?")
    if data.budget_try is None and data.budget_currency not in (None, "TRY"):
        raise NeedsInfo("Bütçeni Türk lirası olarak yazar mısın?")

    missing = []
    if data.origin is None:
        missing.append("nereden çıkacağın (Ankara ya da İstanbul)")
    if data.start_date is None:
        missing.append("ne zaman gideceğin")
    if data.nights is None:
        missing.append("kaç gece kalacağın")
    if data.budget_try is None or data.budget_try <= 0:
        missing.append("toplam bütçen (TL)")
    if missing:
        raise NeedsInfo("Planı çıkarmam için şunlar eksik: " + ", ".join(missing) + ".")

    year_written = re.search(r"\b20\d\d\b", data.evidence.get("start_date") or "")
    if data.start_date <= today and not year_written:
        # Kullanıcı yıl yazmadı, model geçmiş bir yıl seçti: aynı günün bir sonraki yılı.
        try:
            moved = data.start_date.replace(year=data.start_date.year + 1)
        except ValueError:  # 29 Şubat
            moved = data.start_date + timedelta(days=365)
        if today < moved:
            notes.append(f"Yıl belirtilmediği için tarih {moved.isoformat()} alındı.")
            data.start_date = moved
    if not today < data.start_date <= today + timedelta(days=MAX_DAYS_AHEAD):
        raise NeedsInfo("Gidiş tarihi bugünden sonra ve en fazla bir yıl içinde olmalı. Ne zaman gideceksin?")
    if not MIN_NIGHTS <= data.nights <= MAX_NIGHTS:
        raise NeedsInfo(f"Şimdilik {MIN_NIGHTS}-{MAX_NIGHTS} gecelik geziler planlayabiliyorum. Kaç gece olsun?")

    interests = [i for i in data.interests if i in INTERESTS]
    destination = data.destination
    if destination is None:
        suggested = cities.find(data.suggested_destination)
        destination = suggested or CITIES[0]
        reason = data.suggestion_reason if suggested else "Varsayılan şehir."
        notes.append(f"Şehir belirtilmedi, {destination} önerildi: {reason}")

    request = TripRequest(
        origin=data.origin,
        destination=destination,
        start_date=data.start_date,
        nights=data.nights,
        travelers=max(1, data.travelers or 1),
        budget_try=data.budget_try,
        interests=interests,
        pace=data.pace or "normal",
        wishes=(data.wishes or "")[:200],
    )
    return request, notes + data.assumptions
