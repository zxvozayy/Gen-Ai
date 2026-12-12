import { money } from "@/lib/format";
import type { Report } from "@/lib/types";

export default function BudgetBar({ report, budget }: { report: Report; budget: number }) {
  const scale = Math.max(budget, report.total_try);
  const parts = [
    { label: "Uçuş", value: report.flights_try, color: "bg-sky-500" },
    { label: "Otel", value: report.hotel_try, color: "bg-violet-500" },
    { label: "Günlük harcama (tahmini)", value: report.daily_try, color: "bg-emerald-500" },
  ];
  return (
    <section className="rounded-xl bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">Bütçe</h2>
        <p className={`text-sm font-semibold ${report.within_budget ? "text-emerald-700" : "text-rose-700"}`}>
          {money(report.total_try)} / {money(budget)} — {report.within_budget ? "bütçeye uygun" : "uygun değil"}
        </p>
      </div>
      <div className="relative mt-3 flex h-4 overflow-hidden rounded-full bg-slate-200">
        {parts.map((part) => (
          <div key={part.label} className={part.color} style={{ width: `${(part.value / scale) * 100}%` }} />
        ))}
        {report.total_try > budget && (
          <div className="absolute inset-y-0 w-1 bg-rose-600" style={{ left: `${(budget / scale) * 100}%` }} />
        )}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {parts.map((part) => (
          <li key={part.label} className="flex items-center gap-2">
            <span className={`h-2.5 w-2.5 rounded-full ${part.color}`} />
            {part.label}: {money(part.value)}
          </li>
        ))}
      </ul>
      {report.problems.length > 0 && (
        <ul className="mt-3 list-disc pl-5 text-sm text-rose-700">
          {report.problems.map((problem) => <li key={problem}>{problem}</li>)}
        </ul>
      )}
    </section>
  );
}
