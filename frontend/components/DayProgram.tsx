import type { DayPlan, Place } from "@/lib/types";

export const DAY_COLORS = ["#0284c7", "#7c3aed", "#059669", "#d97706", "#e11d48", "#0d9488", "#4f46e5", "#65a30d"];

export default function DayProgram({ days, places }: { days: DayPlan[]; places: Place[] }) {
  const byId = new Map(places.map((place) => [place.id, place]));
  return (
    <section className="rounded-xl bg-white p-4 shadow-sm">
      <h2 className="font-semibold">Günlük program</h2>
      <ol className="mt-3 space-y-3">
        {days.map((day) => (
          <li key={day.day} className="border-l-4 pl-3" style={{ borderColor: DAY_COLORS[(day.day - 1) % DAY_COLORS.length] }}>
            <p className="text-sm font-semibold">
              {day.day}. gün
              {day.walking_minutes != null && <span className="font-normal text-slate-500"> · {day.walking_minutes} dk yürüme</span>}
            </p>
            <p className="text-sm">{day.place_ids.map((id) => byId.get(id)?.name).filter(Boolean).join(" → ") || "Serbest gün"}</p>
            {day.note && <p className="text-sm text-slate-500">{day.note}</p>}
          </li>
        ))}
      </ol>
    </section>
  );
}
