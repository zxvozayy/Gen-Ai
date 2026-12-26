"""Ortak veri sözleşmesi. Değiştirmeden önce ekibe sor."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

AgentName = Literal["preference", "travel", "activity", "budget", "verifier", "advisor"]


class TripRequest(BaseModel):
    origin: str                      # "ANK" | "IST" ya da başka bir Türkiye şehri ("İzmir")
    destination: str | None          # None: Tercih Analisti önerir
    start_date: date
    nights: int
    travelers: int = 1
    budget_try: float
    interests: list[str]
    pace: Literal["relaxed", "normal", "busy"] = "normal"
    wishes: str = ""                 # uçuş/otel isteği, ör. "lüks otel", "direkt uçuş"


class Source(BaseModel):
    provider: str                    # "serpapi", "osm", "mock"
    url: str | None = None
    fetched_at: datetime
    mode: Literal["live", "cache", "snapshot", "mock"]


class Offer(BaseModel):
    id: str
    kind: Literal["flight", "road", "transfer", "hotel"]   # road/transfer: karayolu, bilet fiyatı yok
    title: str
    price: float                     # tüm yolcular ve geceler için toplam
    currency: str                    # "EUR", "TRY"
    details: dict = {}
    source: Source


class Place(BaseModel):
    id: str
    name: str
    category: str
    lat: float
    lon: float
    source: Source


class Leg(BaseModel):
    """Bir duraktan diğerine nasıl gidileceği (Aktivite & Rota ajanı yazar)."""
    from_name: str
    to_name: str
    mode: Literal["walk", "transit"]     # ajanın önerisi
    walk_minutes: int                    # tamamını yürüyerek
    transit_minutes: int | None = None
    drive_minutes: int | None = None     # araba / taksi
    lines: list[str] = []                # "Metro A (Termini → Ottaviano)"
    maps_url: str


class DayPlan(BaseModel):
    day: int
    place_ids: list[str]
    walking_minutes: int | None = None
    note: str = ""                   # LLM yazar, rakam içermez
    legs: list[Leg] = []             # otelden ilk mekana ve mekanlar arası yollar


class BudgetReport(BaseModel):
    flights_try: float
    hotel_try: float
    daily_try: float
    daily_luxury: bool = False       # büyük bütçe: günlük tahmin ortalamanın katı
    total_try: float
    within_budget: bool
    problems: list[str] = []


class Feedback(BaseModel):
    """Bütçe Denetçisi'nin başka bir ajana verdiği geri bildirim."""
    target: Literal["travel", "activity"]
    instruction: str
    max_total_try: float | None = None   # hedef ajanın toplamı için üst sınır
    near_lat: float | None = None        # aktivite ajanı: "otel bu noktaya yakın olsun"
    near_lon: float | None = None


class AgentMessage(BaseModel):
    """Ajanlar arası mesaj; arayüzde canlı akışta görünür."""
    agent: AgentName
    text: str
    to: AgentName | None = None          # mesajın gittiği ajan (None: herkese)


class Link(BaseModel):
    label: str
    url: str


class Verification(BaseModel):
    """Doğrulama ajanının sonucu: seçilen fiyat satıcılarda da aynı mı?"""
    status: Literal["ok", "differs", "unchecked"]
    text: str
    links: list[Link] = []               # kullanıcının tek tıkla kontrol edeceği sayfalar


class Recommendation(BaseModel):
    """Öneri ajanının bütün ajanları dinledikten sonra verdiği son karar."""
    headline: str
    reasons: list[str]
    cautions: list[str]
    within_budget: bool
    total_try: float
    remaining_try: float                 # negatifse bütçe aşımı
    price_check: str = ""                # doğrulama ajanının cümlesi
    links: list[Link] = []


# Numbeo verisi ve kayıtlı uçuş/otel yedeği olan 6 şehir. Planlanabilen bütün şehirler: backend/cities.py
CITIES = ["Roma", "Barselona", "Belgrad", "Saraybosna", "Budapeşte", "Tiflis"]


class NeedsInfo(Exception):
    """Tercih Analisti eksik bilgi olduğunda kullanıcıya sorulacak soruyla fırlatır."""

    def __init__(self, question: str):
        super().__init__(question)
        self.question = question
