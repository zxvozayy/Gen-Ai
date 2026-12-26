import { useEffect, useState } from "react";
import { money } from "@/lib/format";
import type { Report } from "@/lib/types";
import Card from "./Card";
import CountUp from "./CountUp";

// days: gece sayısı + 1. Günlük harcamanın kaç günle çarpıldığı görünsün.
export default function BudgetBar({ report, budget, days, travelers }: { report: Report; budget: number; days: number; travelers: number }) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), 150); // çubuklar 0'dan dolsun
    return () => clearTimeout(timer);
  }, []);
  const scale = Math.max(budget, report.total_try);
  const parts = [
    { label: "Flight", value: report.flights_try, color: "bg-accent" },
    { label: "Hotel", value: report.hotel_try, color: "bg-navy" },
    { label: report.daily_luxury ? "Daily spending (luxury estimate)" : "Daily spending (estimate)", value: report.daily_try, color: "bg-sage" },
  ].filter((part) => part.value > 0); // karayoluyla gidişte uçuş yoktur
  return (
    <Card label="Budget">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p>
          <span className="text-3xl font-extrabold"><CountUp value={report.total_try} /></span>
          <span className="text-slate-600"> / {money(budget)}</span>
        </p>
        <span className={`text-sm font-bold uppercase tracking-wide ${report.within_budget ? "text-accent-dark" : "text-rose-600"}`}>
          {report.within_budget ? "Within budget" : "Over budget"}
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
            {part.value === report.daily_try && (
              <span className="text-slate-500">
                = {days} days × {travelers > 1 && `${travelers} travelers × `}{money(Math.round(part.value / days / travelers))}
              </span>
            )}
          </li>
        ))}
      </ul>
      {report.daily_luxury && budget > report.total_try && (
        <p className="mt-2 text-sm">
          Still yours to spend: <strong>{money(Math.round(budget - report.total_try))}</strong>, about{" "}
          <strong>{money(Math.round((budget - report.total_try) / days))}</strong> more a day.
        </p>
      )}
      <p className="mt-2 text-xs text-slate-500">{report.flights_try > 0 ? "Not included: museum tickets, airport transport, baggage fees." : "Not included: bus or car fare, museum tickets."}</p>
      {report.problems.length > 0 && (
        <ul className="mt-3 list-disc pl-5 text-sm text-rose-700">
          {report.problems.map((problem) => <li key={problem}>{problem}</li>)}
        </ul>
      )}
    </Card>
  );
}
