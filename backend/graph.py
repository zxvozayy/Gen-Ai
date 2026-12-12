"""HASAN — Orkestratör: ajanları LangGraph ile bağlar."""
import operator
import os
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from backend.agents import activity, budget, preference, travel
from backend.contracts import (
    AgentMessage, BudgetReport, DayPlan, Feedback, NeedsInfo, Offer, Place, TripRequest,
)

# Proje kökündeki .env; sistemdeki değişkenleri ezmez, böylece testler MODE=mock kalır.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

MAX_RETRIES = 2


class State(TypedDict, total=False):
    text: str
    request: TripRequest
    offers: list[Offer]
    selected_ids: list[str]
    places: list[Place]
    days: list[DayPlan]
    report: BudgetReport
    feedback: Feedback | None
    retries: int
    rejected: list[list[str]]                   # denetçinin reddettiği uçuş+otel seçimleri
    log: Annotated[list[AgentMessage], operator.add]
    errors: Annotated[list[str], operator.add]  # paralel ajanlar aynı anda yazabilir


def _msg(agent: str, text: str) -> list[AgentMessage]:
    return [AgentMessage(agent=agent, text=text)]


def _mock_warning(agent: str, items) -> list[AgentMessage]:
    """Gerçek modda bir ajan örnek veri döndürürse bunu akışta saklama."""
    if os.environ.get("MODE", "live") == "mock" or not any(i.source.mode == "mock" for i in items):
        return []
    return _msg(agent, "Uyarı: bu ajan henüz gerçek veri kullanmıyor; sonuçları örnek veridir.")


def _failed(agent: str, error: Exception) -> dict:
    text = f"Hata: {type(error).__name__}: {error}"
    return {"errors": [f"{agent}: {text}"], "log": _msg(agent, text)}


def preference_node(state: State):
    try:
        request, notes = preference.run(state["text"])
    except NeedsInfo:
        raise  # kullanıcıya soru; API bunu `question` olayına çevirir
    except Exception as error:
        return _failed("preference", error)
    summary = f"{request.destination}, {request.nights} gece, {request.budget_try:,.0f} TL"
    return {"request": request, "retries": 0, "feedback": None, "rejected": [],
            "log": _msg("preference", summary) + [AgentMessage(agent="preference", text=n) for n in notes]}


def travel_node(state: State):
    try:
        offers, selected, notes = travel.plan(state["request"], state.get("feedback"))
    except Exception as error:
        return _failed("travel", error)
    titles = {o.id: o.title for o in offers}
    chosen = " + ".join(titles.get(i, i) for i in selected)
    log = _msg("travel", f"{len(offers)} teklif arasından seçildi: {chosen}") + _mock_warning("travel", offers)
    seen = {m.text for m in state.get("log", []) if m.agent == "travel"}   # aynı not her turda tekrarlanmasın
    return {"offers": offers, "selected_ids": selected,
            "log": log + [AgentMessage(agent="travel", text=n) for n in notes if n not in seen]}


def activity_node(state: State):
    try:
        places, days, notes = activity.plan(state["request"], state.get("feedback"))
    except Exception as error:
        return _failed("activity", error)
    log = _msg("activity", f"{len(places)} mekan, {len(days)} günlük program")
    log += _mock_warning("activity", places)
    return {"places": places, "days": days,
            "log": log + [AgentMessage(agent="activity", text=n) for n in notes]}


def budget_node(state: State):
    if state.get("errors"):
        return {"feedback": None}  # bir ajan çöktü; denetlenecek tam plan yok
    try:
        report, feedback = budget.run(state["request"], state["offers"], state["selected_ids"])
    except Exception as error:
        return {"feedback": None, **_failed("budget", error)}
    retries = state["retries"]
    rejected = state.get("rejected", [])
    text = f"Toplam {report.total_try:,.0f} TL. "
    text += "Bütçeye uygun." if report.within_budget else "; ".join(report.problems)
    if feedback and state["selected_ids"] in rejected:
        feedback = None  # ulaşım ajanı reddedilen seçimi tekrar getirdi: daha ucuzu yok
        text += (". Daha ucuz uçuş ve otel bulunamadı; bütçeyi artırmak, geceyi kısaltmak"
                 " ya da başka bir şehir seçmek gerekiyor.")
    elif feedback and retries >= MAX_RETRIES:
        feedback = None  # pes et, aşımı dürüstçe raporla
    if feedback:
        text += f" -> {feedback.target}: {feedback.instruction}"
        retries += 1
        rejected = rejected + [state["selected_ids"]]
    return {"report": report, "feedback": feedback, "retries": retries, "rejected": rejected,
            "log": _msg("budget", text)}


def after_preference(state: State):
    return END if state.get("errors") else ["travel", "activity"]  # paralel


def after_budget(state: State):
    return state["feedback"].target if state.get("feedback") else END


def build_graph():
    graph = StateGraph(State)
    graph.add_node("preference", preference_node)
    graph.add_node("travel", travel_node)
    graph.add_node("activity", activity_node)
    graph.add_node("budget", budget_node)
    graph.add_edge(START, "preference")
    graph.add_conditional_edges("preference", after_preference, ["travel", "activity", END])
    graph.add_edge("travel", "budget")
    graph.add_edge("activity", "budget")
    graph.add_conditional_edges("budget", after_budget, ["travel", "activity", END])
    return graph.compile()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    text = " ".join(sys.argv[1:]) or "Ankara'dan 4 gece Roma, 40.000 TL"
    try:
        result = build_graph().invoke({"text": text, "log": []})
    except NeedsInfo as question:
        print(f"[soru] {question.question}")
        sys.exit(0)
    for message in result["log"]:
        print(f"[{message.agent}] {message.text}")
