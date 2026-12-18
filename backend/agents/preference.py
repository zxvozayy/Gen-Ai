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
from backend.contracts import CITIES, NeedsInfo, TripRequest

INTERESTS = ["museum", "history", "art", "food", "nightlife", "nature", "shopping"]
MIN_NIGHTS, MAX_NIGHTS = 2, 7
MAX_DAYS_AHEAD = 365
CHECKED_FIELDS = ["origin", "destination", "start_date", "nights", "budget_try"]

SYSTEM = f"""You are the preference analyst of a travel assistant. Extract the travel request from the user's message and return JSON only.

Fields:
- is_travel_request: true if the message is about a trip; false if it is off topic (recipe, chat, homework)
- origin: the city the user leaves from: "ANK" (Ankara), "IST" (Istanbul), any other city name, or null
- destination: name of the city or town to visit (e.g. "Rome", "Vienna", "Tokyo"); null if only a country or a continent is named
- start_date: "YYYY-MM-DD" or null. Resolve it relative to today's date. Only if NO day number is written (just a month), take the first Friday of that month and note it in assumptions.
- nights: integer or null. "weekend" means 2 nights.
- travelers: integer; 1 if not stated
- budget_try: the budget as a number if it is in Turkish lira ("40 bin", "40.000", "40,000", "40k" = 40000), otherwise or if missing null
- budget_currency: "TRY" or the other currency the user wrote
- interests: from {INTERESTS}. Write ALL interests in the message. In phrases like "history and food", "I love history", "history" is an interest (history), not a calendar date. The Turkish word "tarih" among the preferences ("70 bin TL tarih", "tarih ve yemek") also means the history interest, not a date
- pace: "relaxed", "normal" or "busy"
- wishes: requests about transport or the hotel ("luxury hotel", "direct flight", "by bus", "stay in the center"); empty text if none
- evidence: for each of {CHECKED_FIELDS}, a short quote copied VERBATIM from the message, or null
- assumptions: the assumptions you made, as short English sentences
- suggested_destination: if destination is null (or only a country/region was given), the most suitable city for the request, otherwise null
- suggestion_reason: a one-sentence English reason for that suggestion

The user may write in English or Turkish. They may skip Turkish characters ("muze", "Istanbul", "butce"), write in capitals or
make typos ("Tifilis", "direk ucus"); work out the meaning. Copy the evidence quotes exactly as spelled in the message.
Numbers may be written in words ("fifty five thousand", "elli beş bin" = 55000).
If the same information is written several times differently, take the LAST one.
Do not invent information that is not in the message; leave it null."""

FOLLOW_UP = """
The user's previous plan: {previous}
This message may be a CHANGE to that plan ("make the budget 80,000", "add one more night", "nature instead of museums").
Fill in only the fields changed in this message and leave the others null (including travelers; an empty list for interests).
For relative requests such as "increase", "decrease", "one more night", compute the new value from the previous one; give that phrase as the quote."""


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
    user = f"Today's date: {today.isoformat()}\nMessage: {text}"
    if previous:
        user += FOLLOW_UP.format(previous=previous.model_dump_json())
    raw = llm.ask_json(SYSTEM, user)
    try:
        return Extraction.model_validate(raw)
    except ValidationError as error:
        retry = f"{user}\n\nYour previous answer did not match the schema:\n{error}\nPrevious answer: {json.dumps(raw, ensure_ascii=False)}"
        return Extraction.model_validate(llm.ask_json(SYSTEM, retry))


# Ay adları fold() yazımıyla. Türkçede ek alır ("ocakta"), İngilizcede tam kelime aranır ("may", "maybe" değil)
_TR_MONTHS = "ocak subat mart nisan mayis haziran temmuz agustos eylul ekim kasim aralik".split()
_EN_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = "(?:" + "|".join([f"{m}\\w*" for m in _TR_MONTHS] + [f"{m}\\b" for m in _EN_MONTHS]) + ")"
_DAY = r"(\d{1,2})(?:st|nd|rd|th|s?[iu]nd[ae]|[dt][ae])?"   # "11th", "5inde", "3unde", "20de"
DATE_PATTERNS = [   # (desen, gün grubu, ay grubu); ilk uyan alınır
    (rf"\b{_DAY}\s+(?:(?:to|and|ile|ve)\s+)?\d{{1,2}}(?:st|nd|rd|th)?\s+({_MONTH})", 1, 2),   # "11-15 ocak"
    (rf"\b{_DAY}\s+(?:of\s+)?({_MONTH})", 1, 2),                                            # "11 January"
    (rf"\b({_MONTH})\s+{_DAY}\b(?!\s*(?:night|gece|day|gun|people|person|kisi|travel))", 2, 1),  # "January 11"
]


def _written_day(text: str | None) -> tuple[int, int] | None:
    """Metinde açıkça yazılmış (gün, ay). Model günü atlayıp ayın ilk cumasını seçebiliyor."""
    message = fold(text or "")
    for pattern, day_group, month_group in DATE_PATTERNS:
        if found := re.search(pattern, message):
            word = found.group(month_group)
            month = next(i % 12 + 1 for i, name in enumerate(_TR_MONTHS + _EN_MONTHS) if word.startswith(name))
            return int(found.group(day_group)), month
    return None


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
    """Model "Ankara", "IST" ya da "izmir" yazabilir; kalkış değerine çevirir. Türkiye dışını olduğu gibi bırakır."""
    if origin is None:
        return None
    name = fold(origin)
    if name in ("ank", "esb") or name.startswith("ankara"):
        return "ANK"
    if name in ("ist", "saw") or name.startswith("istanbul"):
        return "IST"
    return cities.find_origin(origin) or origin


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
    names = {"origin": "departure", "destination": "city", "start_date": "date", "nights": "number of nights",
             "budget_try": "budget"}
    text = ", ".join(names[f] for f in changed) or "preferences"
    notes.append(f"I remember your previous plan; only {text} changed.")


def run(text: str, today: date | None = None,
        previous: TripRequest | None = None) -> tuple[TripRequest, list[str]]:
    """(istek, log'a yazılacak notlar) döner. Bilgi eksikse NeedsInfo fırlatır."""
    if os.environ.get("MODE", "live") == "mock":
        return _mock(), []

    today = today or date.today()
    data = _extract(text, today, previous)
    if not data.is_travel_request and not previous and not any((data.destination, data.start_date, data.nights, data.budget_try)):
        raise NeedsInfo("I can only plan trips. Could you tell me where from, when, how many nights and "
                        "with what budget you want to go?")
    data.origin = _origin_code(data.origin)
    data.destination = _city_name(data.destination)
    notes = [f"Ignored because no supporting quote was found: {field}" for field in _drop_unsupported(data, text)]
    if written := _written_day(data.evidence.get("start_date")) or _written_day(text):
        day, month = written
        try:   # yıl modelden; model tarih vermediyse bu yıl (geçmişse aşağıda bir yıl ileri alınır)
            data.start_date = date(data.start_date.year if data.start_date else today.year, month, day)
        except ValueError:   # "30 Şubat"
            pass
    if previous:
        _inherit(data, previous, notes)

    if data.origin and data.origin not in cities.CODES and data.origin not in cities.origins():
        raise NeedsInfo("For now I only plan trips that start in Turkey. Which Turkish city will you leave from?")
    if data.destination and data.destination not in cities.all_cities():
        if found := cities.discover(data.destination):
            data.destination = found
            data.assumptions.append(f"{found} is new to me; I am collecting its places, which can take a minute.")
    if data.destination and data.destination not in cities.all_cities():
        raise NeedsInfo(f"I could not find data for {data.destination}. Could you write a city name? (e.g. Rome, Paris, Tokyo)")
    if data.destination and data.origin and fold(data.destination) == fold(cities.origin_label(data.origin)):
        raise NeedsInfo("Departure and arrival look like the same city. Where do you want to go?")
    if data.budget_try is None and data.budget_currency not in (None, "TRY"):
        raise NeedsInfo("Could you write your budget in Turkish lira?")

    missing = []
    if data.origin is None:
        missing.append("where you will depart from (a city in Turkey)")
    if data.start_date is None:
        missing.append("when you want to go")
    if data.nights is None:
        missing.append("how many nights you will stay")
    if data.budget_try is None or data.budget_try <= 0:
        missing.append("your total budget (TL)")
    if missing:
        raise NeedsInfo("To make the plan I am missing: " + ", ".join(missing) + ".")

    year_written = re.search(r"\b20\d\d\b", data.evidence.get("start_date") or "")
    if data.start_date <= today and not year_written:
        # Kullanıcı yıl yazmadı, model geçmiş bir yıl seçti: aynı günün bir sonraki yılı.
        try:
            moved = data.start_date.replace(year=data.start_date.year + 1)
        except ValueError:  # 29 Şubat
            moved = data.start_date + timedelta(days=365)
        if today < moved:
            notes.append(f"No year was given, so the date was set to {moved.isoformat()}.")
            data.start_date = moved
    if not today < data.start_date <= today + timedelta(days=MAX_DAYS_AHEAD):
        raise NeedsInfo("The departure date must be after today and within one year. When will you go?")
    if not MIN_NIGHTS <= data.nights <= MAX_NIGHTS:
        raise NeedsInfo(f"For now I can plan trips of {MIN_NIGHTS}-{MAX_NIGHTS} nights. How many nights do you want?")

    interests = [i for i in data.interests if i in INTERESTS]
    destination = data.destination
    if destination is None:
        suggested = cities.find(data.suggested_destination)
        destination = suggested or CITIES[0]
        reason = data.suggestion_reason if suggested else "Default city."
        notes.append(f"No city was given, {cities.label(destination)} was suggested: {reason}")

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
