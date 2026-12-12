import { money } from "@/lib/format";
import type { Recommendation } from "@/lib/types";

// Öneri ajanının son kararı: sonucun en üstünde durur
export default function RecommendationCard({ value }: { value: Recommendation }) {
  const ok = value.within_budget;
  return (
    <section className={`rounded-xl border-2 p-4 ${ok ? "border-emerald-500 bg-emerald-50" : "border-rose-500 bg-rose-50"}`}>
      <p className="text-sm font-bold uppercase tracking-wide text-slate-600">Ajanların önerisi</p>
      <h2 className="mt-1 text-lg font-bold">{value.headline}</h2>
      <p className="text-sm text-slate-600">
        {money(value.total_try)} · {ok ? `${money(value.remaining_try)} artıyor` : `${money(-value.remaining_try)} aşım`}
      </p>
      <ul className="mt-2 list-disc pl-5 text-sm">
        {value.reasons.map((reason) => <li key={reason}>{reason}</li>)}
      </ul>
      {value.cautions.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm text-amber-800">
          {value.cautions.map((caution) => <li key={caution}>⚠ {caution}</li>)}
        </ul>
      )}
    </section>
  );
}
