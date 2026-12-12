"""KİŞİ 1 — Orkestratör: ajanları LangGraph ile bağlar."""
import operator
import sys
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.agents import activity, budget, preference, travel
from backend.contracts import (
    AgentMessage, BudgetReport, DayPlan, Feedback, Offer, Place, TripRequest,
)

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
    log: Annotated[list[AgentMessage], operator.add]


def _msg(agent: str, text: str) -> list[AgentMessage]:
    return [AgentMessage(agent=agent, text=text)]


def preference_node(state: State):
    request = preference.run(state["text"])
    return {"request": request, "retries": 0, "feedback": None,
            "log": _msg("preference", f"{request.destination}, {request.nights} gece, "
                                      f"{request.budget_try:,.0f} TL")}


def travel_node(state: State):
    offers, selected = travel.run(state["request"], state.get("feedback"))
    return {"offers": offers, "selected_ids": selected,
            "log": _msg("travel", f"{len(offers)} teklif, seçilen: {', '.join(selected)}")}


def activity_node(state: State):
    places, days = activity.run(state["request"], state.get("feedback"))
    return {"places": places, "days": days,
            "log": _msg("activity", f"{len(places)} mekan, {len(days)} günlük program")}


def budget_node(state: State):
    report, feedback = budget.run(state["request"], state["offers"], state["selected_ids"])
    retries = state["retries"]
    if feedback and retries >= MAX_RETRIES:
        feedback = None  # pes et, aşımı dürüstçe raporla
    text = f"Toplam {report.total_try:,.0f} TL. "
    text += "Bütçeye uygun." if report.within_budget else "; ".join(report.problems)
    if feedback:
        text += f" -> {feedback.target}: {feedback.instruction}"
        retries += 1
    return {"report": report, "feedback": feedback, "retries": retries,
            "log": _msg("budget", text)}


def after_budget(state: State):
    return state["feedback"].target if state["feedback"] else END


def build_graph():
    graph = StateGraph(State)
    graph.add_node("preference", preference_node)
    graph.add_node("travel", travel_node)
    graph.add_node("activity", activity_node)
    graph.add_node("budget", budget_node)
    graph.add_edge(START, "preference")
    graph.add_edge("preference", "travel")    # travel ve activity paralel
    graph.add_edge("preference", "activity")
    graph.add_edge("travel", "budget")
    graph.add_edge("activity", "budget")
    graph.add_conditional_edges("budget", after_budget, ["travel", "activity", END])
    return graph.compile()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = build_graph().invoke({"text": "Ankara'dan 4 gece Roma, 40.000 TL", "log": []})
    for message in result["log"]:
        print(f"[{message.agent}] {message.text}")
