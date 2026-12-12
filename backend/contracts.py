"""Ortak veri sözleşmesi. Değiştirmeden önce ekibe sor."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

AgentName = Literal["preference", "travel", "activity", "budget"]


class TripRequest(BaseModel):
    origin: str                      # "ANK" | "IST"
    destination: str | None          # None: Tercih Analisti önerir
    start_date: date
    nights: int
    travelers: int = 1
    budget_try: float
    interests: list[str]
    pace: Literal["relaxed", "normal", "busy"] = "normal"


class Source(BaseModel):
    provider: str                    # "serpapi", "osm", "mock"
    url: str | None = None
    fetched_at: datetime
    mode: Literal["live", "cache", "snapshot", "mock"]


class Offer(BaseModel):
    id: str
    kind: Literal["flight", "hotel"]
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


class DayPlan(BaseModel):
    day: int
    place_ids: list[str]
    walking_minutes: int | None = None
    note: str = ""                   # LLM yazar, rakam içermez


class BudgetReport(BaseModel):
    flights_try: float
    hotel_try: float
    daily_try: float
    total_try: float
    within_budget: bool
    problems: list[str] = []


class Feedback(BaseModel):
    """Bütçe Denetçisi'nin başka bir ajana verdiği geri bildirim."""
    target: Literal["travel", "activity"]
    instruction: str
    max_total_try: float | None = None   # hedef ajanın toplamı için üst sınır


class AgentMessage(BaseModel):
    """Arayüzde canlı akışta görünen satır."""
    agent: AgentName
    text: str


ORIGINS = ["ANK", "IST"]
CITIES = ["Roma", "Barselona", "Belgrad", "Saraybosna", "Budapeşte", "Tiflis"]


class NeedsInfo(Exception):
    """Tercih Analisti eksik bilgi olduğunda kullanıcıya sorulacak soruyla fırlatır."""

    def __init__(self, question: str):
        super().__init__(question)
        self.question = question
