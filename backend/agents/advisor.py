"""HASAN — Öneri ajanı: diğer ajanların sonuçlarını ve konuşmalarını dinler, son öneriyi verir.

Rakamlar ve uyarılar kodda üretilir; LLM yalnızca başlık ve gerekçeleri (rakamsız) yazar.
"""
import json
import os

from backend import llm
from backend.contracts import (
    AgentMessage, BudgetReport, DayPlan, Offer, Place, Recommendation, TripRequest,
)

LONG_WALK_MINUTES = 60

SYSTEM_PROMPT = """Sen bir seyahat ekibinin baş danışmanısın. Diğer ajanlar (tercih, ulaşım, aktivite, bütçe) işlerini yaptı
ve aralarında konuştu. Konuşmalarını ve sonuçlarını okuyup kullanıcıya son öneriyi yaz.
- headline: tek cümlelik net karar (bu plan önerilir mi, neden).
- reasons: en fazla üç kısa gerekçe; uçuş/otel, program ve ilgi alanlarıyla ilişkilendir.
- Bütçe aşılıyorsa planı olduğu gibi önerme, bunu açıkça söyle.
- Yalnızca verilen bilgileri kullan. Hiç rakam, fiyat, tarih ya da saat yazma.
Cevabın şu JSON olsun: {"headline": "...", "reasons": ["..."]}"""


def _clean(text) -> str | None:
    """LLM metni: boş, çok uzun ya da rakamlı ise kullanılmaz."""
    if not isinstance(text, str) or not text.strip() or len(text) > 250 or any(c.isdigit() for c in text):
        return None
    return text.strip()


def cautions_for(offers: list[Offer], selected_ids: list[str], places: list[Place],
                 days: list[DayPlan], report: BudgetReport, open_issues: list[str]) -> list[str]:
    cautions = list(open_issues)
    if not report.within_budget:
        cautions.append("Plan bütçeyi aşıyor; bütçeyi artır, geceyi kısalt ya da başka bir şehir seç.")
    chosen = [o for o in offers if o.id in selected_ids]
    if any(o.source.mode == "snapshot" for o in chosen):
        cautions.append("Uçuş ve otel fiyatları kayıtlı veriden; satın almadan önce güncelini kontrol et.")
    if any(x.source.mode == "mock" for x in [*chosen, *places]):
        cautions.append("Bu planda örnek veri var; gerçek fiyat sayma.")
    if any((d.walking_minutes or 0) > LONG_WALK_MINUTES for d in days):
        cautions.append("Bazı günlerde mekanlar arası uzak; toplu taşıma kullan.")
    return cautions


def run(request: TripRequest, offers: list[Offer], selected_ids: list[str], places: list[Place],
        days: list[DayPlan], report: BudgetReport, log: list[AgentMessage],
        open_issues: list[str] | None = None) -> Recommendation:
    chosen = [o for o in offers if o.id in selected_ids]
    if report.within_budget:
        headline = f"{request.destination} planı bütçene uyuyor, bu haliyle öneriyorum."
    else:
        headline = f"{request.destination} planı bütçeni aşıyor; bu haliyle önermiyorum."
    reasons = [o.title for o in chosen]

    if os.environ.get("MODE", "live") == "live" and os.environ.get("LLM_MODEL"):
        user = {
            "trip": {"destination": request.destination, "interests": request.interests, "pace": request.pace},
            "within_budget": report.within_budget,
            "problems": report.problems,
            "selected": [o.title for o in chosen],
            "places": [p.name for p in places],
            "conversation": [f"{m.agent} -> {m.to or 'herkes'}: {m.text}" for m in log],
        }
        try:
            answer = llm.ask_json(SYSTEM_PROMPT, json.dumps(user, ensure_ascii=False))
            headline = _clean(answer.get("headline")) or headline
            written = [r for r in map(_clean, answer.get("reasons") or []) if r]
            reasons = written[:3] or reasons
        except Exception:
            pass   # kurala dayalı metin kalır

    return Recommendation(
        headline=headline,
        reasons=reasons,
        cautions=cautions_for(offers, selected_ids, places, days, report, open_issues or []),
        within_budget=report.within_budget,
        total_try=report.total_try,
        remaining_try=round(request.budget_try - report.total_try, 2),
    )
