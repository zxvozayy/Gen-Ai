import { money } from "@/lib/format";
import type { Recommendation } from "@/lib/types";
import Card from "./Card";

// Öneri ajanının bütün ajanları dinledikten sonraki son kararı
export default function RecommendationCard({ value }: { value: Recommendation }) {
  const ok = value.within_budget;
  return (
    <Card label="The agents' joint recommendation">
      <h2 className={`mt-1 border-l-4 pl-3 text-lg font-bold ${ok ? "border-accent" : "border-rose-500"}`}>{value.headline}</h2>
      <p className={`mt-2 text-sm font-bold ${ok ? "text-accent-dark" : "text-rose-700"}`}>
        {money(value.total_try)} · {ok ? `${money(value.remaining_try)} left` : `${money(-value.remaining_try)} over`}
      </p>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
        {value.reasons.map((reason) => <li key={reason}>{reason}</li>)}
      </ul>
      {value.price_check && <p className="mt-3 text-sm font-semibold text-slate-700">🔎 {value.price_check}</p>}
      {value.links && value.links.length > 0 && (
        <p className="mt-2 flex flex-wrap gap-4">
          {value.links.map((link) => (
            <a key={link.url} href={link.url} target="_blank" rel="noreferrer"
               className="text-xs font-bold text-accent-dark underline underline-offset-4 hover:text-navy">
              {link.label} ↗
            </a>
          ))}
        </p>
      )}
      {value.cautions.length > 0 && (
        <ul className="mt-3 space-y-1 border-l-2 border-amber-500 pl-3 text-sm text-amber-900">
          {value.cautions.map((caution) => <li key={caution}>⚠ {caution}</li>)}
        </ul>
      )}
    </Card>
  );
}
