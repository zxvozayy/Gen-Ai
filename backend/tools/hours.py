"""MEHMET AKİF - OSM `opening_hours` etiketinden mekanın hangi haftanın günü kapalı olduğunu okur.

Temkinli: yalnızca kesin anlaşılan kapalı günler döner. Mevsime, tarihe ya da resmî tatile bağlı
kurallar ("Jul-Aug ...", "Dec 25 off", "PH off") yok sayılır; anlaşılmayan yazım "bilinmiyor"
demektir (boş küme), yani mekan her gün açık sayılır.
Biçim: https://wiki.openstreetmap.org/wiki/Key:opening_hours
"""
import re

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]          # 0 = pazartesi (date.weekday())
_DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)"
_SELECTOR = re.compile(rf"^({_DAY}(?:-{_DAY})?(?:,{_DAY}(?:-{_DAY})?)*)(?![a-z])\s*(.*)$")
# "Mo 19:00-23:00,Tu-Sa 12:00-23:00": saatten ya da off'tan sonra gün gelen virgül yeni kuraldır
_RULE_COMMA = re.compile(rf"(?:(?<=\d)|(?<=off)|(?<=closed))\s*,\s*(?={_DAY}\b)")
_DATED = re.compile(r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|week|easter|SH|\d{4})")


def _days(selector: str) -> set[int]:
    found: set[int] = set()
    for part in selector.split(","):
        if part == "PH":
            continue
        start, _, end = part.partition("-")
        if start not in DAYS or (end and end not in DAYS):
            continue
        a, b = DAYS.index(start), DAYS.index(end or start)
        found |= set(range(a, b + 1)) if a <= b else set(range(a, 7)) | set(range(0, b + 1))
    return found


def closed_weekdays(spec: str | None) -> frozenset[int]:
    """Kapalı olduğu haftanın günleri (0 = pazartesi). Bilinmiyorsa boş küme.

    "Tu-Su 10:00-18:00" -> {0}; "Mo off; Tu-Su 10:00-18:00" -> {0}; "closed" -> hepsi
    (kalıcı olarak kapalı); "Jul-Aug Tu-Fr 10:00-18:00" gibi mevsimlik kural -> yok sayılır."""
    if not spec or not spec.strip():
        return frozenset()
    text = re.sub(r'"[^"]*"', " ", spec)                     # tırnak içi açıklamalar
    state: dict[int, str] = {}
    for rule in re.split(r";|\|\|", _RULE_COMMA.sub(";", text)):
        rule = re.sub(r"\s*([-,])\s*", r"\1", rule.strip())  # "Tu- Su" -> "Tu-Su"
        if not rule or _DATED.match(rule):
            continue
        match = _SELECTOR.match(rule)
        days, rest = (_days(match.group(1)), match.group(2)) if match else (set(range(7)), rule)
        if not days:
            continue                                         # yalnızca resmî tatil kuralı
        rest = rest.strip().lower()
        if rest.startswith(("off", "closed")):
            status = "closed"
        elif rest == "24/7" or re.search(r"\d{1,2}:\d{2}", rest):
            status = "open"
        else:
            continue                                         # anlaşılmadı: yok say
        for day in days:
            state[day] = status
    if "open" in state.values():                             # OSM: yazılmayan gün kapalıdır
        return frozenset(d for d in range(7) if state.get(d) != "open")
    return frozenset(d for d, s in state.items() if s == "closed")
