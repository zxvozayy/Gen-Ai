"""HASAN - Orkestratör: ajanları LangGraph ile bağlar ve aralarındaki mesajları taşır.

preference -> travel -> activity -> budget -> routes -> verifier -> advisor
                ^          |           |
                +----------+-----------+   (aktivite "otel uzak", bütçe "pahalı" diye geri gönderebilir)
"""
import json
import operator
import os
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from backend import cities
from backend.agents import activity, advisor, budget, preference, travel, verifier
from backend.tools import osm
from backend.contracts import (
    AgentMessage, BudgetReport, DayPlan, Feedback, NeedsInfo, Offer, Place, Recommendation, TripRequest,
    Verification,
)

# Proje kökündeki .env; sistemdeki değişkenleri ezmez, böylece testler MODE=mock kalır.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

MAX_RETRIES = 2


class State(TypedDict, total=False):
    text: str
    previous: TripRequest                       # kullanıcının bir önceki planı (değişiklik istekleri için)
    request: TripRequest
    offers: list[Offer]
    selected_ids: list[str]
    places: list[Place]
    days: list[DayPlan]
    report: BudgetReport
    recommendation: Recommendation
    check: Verification
    weather_warning: str                        # hava hesaba katılamadıysa nedeni
    places_warning: str                         # mekan verisi indirilemediyse: program yok, nedeni
    feedback: Feedback | None
    retries: int
    rejected: list[list[str]]                   # denetçinin reddettiği uçuş+otel seçimleri
    hotel_objection: str                        # aktivite ajanının otel itirazı ("" değilse bir kez yapıldı)
    log: Annotated[list[AgentMessage], operator.add]
    errors: Annotated[list[str], operator.add]


def _msg(agent: str, text: str, to: str | None = None) -> list[AgentMessage]:
    return [AgentMessage(agent=agent, text=text, to=to)]


def _mock_warning(agent: str, items) -> list[AgentMessage]:
    """Gerçek modda bir ajan örnek veri döndürürse bunu akışta saklama."""
    if os.environ.get("MODE", "live") == "mock" or not any(i.source.mode == "mock" for i in items):
        return []
    return _msg(agent, "Warning: this agent does not use real data yet; its results are sample data.")


def _failed(agent: str, error: Exception) -> dict:
    text = f"Error: {type(error).__name__}: {error}"
    return {"errors": [f"{agent}: {text}"], "log": _msg(agent, text)}


def _hotel(state: State) -> Offer | None:
    chosen = state.get("selected_ids") or []
    return next((o for o in state.get("offers") or [] if o.id in chosen and o.kind == "hotel"), None)


def _location(offer: Offer | None) -> tuple[float, float] | None:
    if not offer or offer.details.get("lat") is None:
        return None
    return offer.details["lat"], offer.details["lon"]


def preference_node(state: State):
    try:
        previous = state.get("previous")
        request, notes = (preference.run(state["text"], previous=previous) if previous
                          else preference.run(state["text"]))
    except NeedsInfo:
        raise  # kullanıcıya soru; API bunu `question` olayına çevirir
    except Exception as error:
        return _failed("preference", error)
    interests = ", ".join(request.interests) or "not specified"
    summary = (f"{cities.label(request.destination)}, {request.nights} nights, {request.travelers} traveler(s), "
               f"{request.budget_try:,.0f} TL. Interests: {interests}.")
    log = _msg("preference", summary, "travel")
    for note in notes:
        log += _msg("preference", note)
    return {"request": request, "retries": 0, "feedback": None, "rejected": [], "hotel_objection": "",
            "log": log}


def travel_node(state: State):
    feedback = state.get("feedback")
    before = state.get("selected_ids")
    try:
        offers, selected, notes = travel.plan(state["request"], feedback)
    except Exception as error:
        return _failed("travel", error)
    titles = {o.id: o.title for o in offers}
    chosen = " + ".join(titles.get(i, i) for i in selected)

    if feedback is None:
        log = _msg("travel", f"I picked from {len(offers)} offers: {chosen}. Plan the days around the hotel.",
                   "activity")
    else:
        asker = "activity" if feedback.near_lat is not None else "budget"
        answer = (f"I changed the selection: {chosen}." if selected != before
                  else f"I could not find a better one, the selection stays the same: {chosen}.")
        log = _msg("travel", answer, asker)
    log += _mock_warning("travel", offers)
    seen = {m.text for m in state.get("log", []) if m.agent == "travel"}   # aynı not her turda tekrarlanmasın
    flight = next((o for o in offers if o.id in selected and o.kind == "flight"), None)
    for note in notes + travel.odd_hours(flight):
        if note not in seen:
            log += _msg("travel", note)
    return {"offers": offers, "selected_ids": selected, "log": log}


def _flight_times(state: State) -> dict:
    """Seçilen uçuşun iniş ve dönüş kalkış saati: aktivite ajanı varış ve dönüş gününü hafifletir."""
    chosen = state.get("selected_ids") or []
    flight = next((o for o in state.get("offers") or [] if o.id in chosen and o.kind == "flight"), None)
    details = flight.details if flight else {}
    return {"arrive": details.get("arrive"), "depart": details.get("return_depart")}


def activity_node(state: State):
    hotel = _hotel(state)
    location = _location(hotel)
    try:
        places, days = activity.run(state["request"], state.get("feedback"), hotel=location,
                                    **_flight_times(state))
        far = activity.review_hotel(places, *location) if location else None
    except osm.PlaceDataError as error:   # harita sunucuları cevap vermedi: uçuş, otel ve bütçe yine de çıkar
        text = (f"The map servers did not answer, so I could not build a day-by-day itinerary "
                f"({str(error).split(': ')[0]}). Flights, stay and budget are still checked.")
        return {"places": [], "days": [], "feedback": None, "places_warning": text,
                "log": _msg("activity", text, "budget")}
    except Exception as error:
        return _failed("activity", error)
    log = _mock_warning("activity", places)
    if state["request"].interests and not state.get("feedback"):
        log += _msg("activity", activity.interest_report(places, state["request"].interests))
    if venues := activity.venue_report(places):
        log += _msg("activity", venues)

    if far and not state.get("hotel_objection") and not cities.lavish(state["request"]):   # lüks tesis uzakta olabilir
        km, center = far
        text = (f"{hotel.title} is about {km:.1f} km from the center of the places to visit. "
                "Find a more central hotel.")
        guide = travel.flight_hotel_budget(state["request"], json.loads(travel.COSTS.read_text(encoding="utf-8")))
        feedback = Feedback(target="travel", instruction=text, max_total_try=guide,
                            near_lat=center[0], near_lon=center[1])
        return {"places": places, "days": days, "feedback": feedback, "hotel_objection": text,
                "log": log + _msg("activity", text, "travel")}

    text = f"Itinerary ready: {len(days)} days, {len(places)} places."
    if hotel and location:
        text += " Each day starts from the end closest to the hotel."
    return {"places": places, "days": days, "feedback": None,
            "log": log + _msg("activity", text, "budget")}


def routes_node(state: State):
    """Bütçe onaylandıktan sonra aktivite ajanı yolları çıkarır (kesinleşen plan için bir kez)."""
    if state.get("places_warning"):   # program yok, yol da yok
        return {}
    hotel = _hotel(state)
    request = state["request"]
    try:
        days, text = activity.plan_routes(state["days"], state["places"], _location(hotel),
                                          hotel.title if hotel else None)
    except Exception as error:   # yol tarifi çıkmaması planı bozmaz
        return {"log": _msg("activity", f"Could not get directions ({type(error).__name__}).", "advisor")}
    log = _msg("activity", text, "advisor")
    warning = ""
    if os.environ.get("MODE", "live") == "live":
        report, missing = activity.weather_report(request, *cities.center(request.destination))
        log += _msg("activity", report, "advisor")
        warning = report if missing else ""
    return {"days": days, "weather_warning": warning, "log": log}


def budget_node(state: State):
    if state.get("errors"):
        return {"feedback": None}  # bir ajan çöktü; denetlenecek tam plan yok
    try:
        report, feedback = budget.run(state["request"], state["offers"], state["selected_ids"])
    except Exception as error:
        return {"feedback": None, **_failed("budget", error)}
    retries = state["retries"]
    rejected = state.get("rejected", [])
    text = f"Total {report.total_try:,.0f} TL. "
    text += "Within budget." if report.within_budget else "; ".join(report.problems)
    if not feedback:
        by_road = any(o.kind == "road" and o.id in state["selected_ids"] for o in state["offers"])
        text += (" (Museum tickets and the bus or car fare are not included.)" if by_road else
                 " (Museum tickets, airport transport and baggage fees are not included.)")
        if cities.estimated_costs(state["request"].destination):
            text += " Daily spending in this city is estimated from the country price level."
    if feedback and state["selected_ids"] in rejected:
        feedback = None  # ulaşım ajanı reddedilen seçimi tekrar getirdi: daha ucuzu yok
        text += (". No cheaper flight and hotel found; increase the budget, shorten the stay"
                 " or pick another city.")
    elif feedback and retries >= MAX_RETRIES:
        feedback = None  # pes et, aşımı dürüstçe raporla
    if feedback:
        text += f" -> {feedback.target}: {feedback.instruction}"
        retries += 1
        rejected = rejected + [state["selected_ids"]]
    return {"report": report, "feedback": feedback, "retries": retries, "rejected": rejected,
            "log": _msg("budget", text, feedback.target if feedback else "activity")}


def verifier_node(state: State):
    try:
        check = verifier.run(state["request"], state["offers"], state["selected_ids"])
    except Exception as error:   # doğrulama yapılamaması planı bozmaz
        check = Verification(status="unchecked", text=f"Price could not be verified ({type(error).__name__}).")
    return {"check": check, "log": _msg("verifier", check.text, "advisor")}


def advisor_node(state: State):
    hotel = _hotel(state)
    location = _location(hotel)
    issues = []
    if location and activity.review_hotel(state["places"], *location):
        issues.append("The hotel is far from the places to visit; no more central option fit the budget.")
    chosen = state.get("selected_ids") or []
    issues += travel.odd_hours(next((o for o in state["offers"] if o.id in chosen and o.kind == "flight"), None))
    if cities.estimated_costs(state["request"].destination):
        issues.append("Daily spending for this city is estimated from the country price level; real prices may differ.")
    if state.get("weather_warning"):
        issues.append(state["weather_warning"])
    if state.get("places_warning"):
        issues.append("There is no day-by-day itinerary: the map servers did not answer. Ask again in a few minutes.")
    try:
        result = advisor.run(state["request"], state["offers"], state["selected_ids"], state["places"],
                             state["days"], state["report"], state.get("log", []), issues, state.get("check"))
    except Exception as error:
        return _failed("advisor", error)
    return {"recommendation": result, "log": _msg("advisor", result.headline)}


def after_preference(state: State):
    return END if state.get("errors") else "travel"


def after_activity(state: State):
    feedback = state.get("feedback")
    return "travel" if feedback and feedback.near_lat is not None else "budget"


def after_budget(state: State):
    if state.get("errors"):
        return END
    return state["feedback"].target if state.get("feedback") else "routes"


def build_graph():
    graph = StateGraph(State)
    graph.add_node("preference", preference_node)
    graph.add_node("travel", travel_node)
    graph.add_node("activity", activity_node)
    graph.add_node("budget", budget_node)
    graph.add_node("routes", routes_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("advisor", advisor_node)
    graph.add_edge(START, "preference")
    graph.add_conditional_edges("preference", after_preference, ["travel", END])
    graph.add_edge("travel", "activity")          # aktivite, seçilen oteli bilmeli
    graph.add_conditional_edges("activity", after_activity, ["travel", "budget"])
    graph.add_conditional_edges("budget", after_budget, ["travel", "activity", "routes", END])
    graph.add_edge("routes", "verifier")
    graph.add_edge("verifier", "advisor")
    graph.add_edge("advisor", END)
    return graph.compile()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    text = " ".join(sys.argv[1:]) or "From Ankara, 4 nights in Rome, 40,000 TL"
    try:
        result = build_graph().invoke({"text": text, "log": []})
    except NeedsInfo as question:
        print(f"[question] {question.question}")
        sys.exit(0)
    for message in result["log"]:
        print(f"[{message.agent}{' -> ' + message.to if message.to else ''}] {message.text}")
    if recommendation := result.get("recommendation"):
        print("\nRECOMMENDATION:", recommendation.headline)
        for reason in recommendation.reasons:
            print("  +", reason)
        for caution in recommendation.cautions:
            print("  !", caution)
