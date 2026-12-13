import { useEffect, useState } from "react";
import { money } from "@/lib/format";
import type { Report } from "@/lib/types";
import Card from "./Card";
import CountUp from "./CountUp";

export default function BudgetBar({ report, budget }: { report: Report; budget: number }) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), 150); // çubuklar 0'dan dolsun
    return () => clearTimeout(timer);
  }, []);
  const scale = Math.max(budget, report.total_try);
  const parts = [
    { label: "Uçuş", value: report.flights_try, color: "bg-accent" },
    { label: "Otel", value: report.hotel_try, color: "bg-navy" },
    { label: "Günlük harcama (tahmini)", value: report.daily_try, color: "bg-sage" },
  ];
  return (
    <Card label="Bütçe">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p>
          <span className="text-3xl font-extrabold"><CountUp value={report.total_try} /></span>
          <span className="text-slate-600"> / {money(budget)}</span>
        </p>
        <span className={`text-sm font-bold uppercase tracking-wide ${report.within_budget ? "text-accent-dark" : "text-rose-600"}`}>
          {report.within_budget ? "Bütçeye uygun" : "Bütçeye uygun değil"}
        </span>
      </div>
      <div className="relative mt-2 flex h-2 overflow-hidden bg-slate-200">
        {parts.map((part) => (
          <div key={part.label} className={`grow ${part.color}`} style={{ width: ready ? `${(part.value / scale) * 100}%` : 0 }} />
        ))}
        {report.total_try > budget && (
          <div className="absolute inset-y-0 w-1 bg-rose-600" style={{ left: `${(budget / scale) * 100}%` }} />
        )}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {parts.map((part) => (
          <li key={part.label} className="flex items-center gap-2">
            <span className={`h-3 w-3 rounded-sm ${part.color}`} />
            {part.label} <strong>{money(part.value)}</strong>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-slate-500">Dahil değil: müze biletleri, havalimanı ulaşımı, bagaj ücreti.</p>
      {report.problems.length > 0 && (
        <ul className="mt-3 list-disc pl-5 text-sm text-rose-700">
          {report.problems.map((problem) => <li key={problem}>{problem}</li>)}
        </ul>
      )}
    </Card>
  );
}
