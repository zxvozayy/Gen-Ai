import { dayColor, tripDay } from "@/lib/format";
import type { DayPlan, Place } from "@/lib/types";
import Card from "./Card";

const CATEGORY: Record<string, string> = {
  museum: "Müze", history: "Tarih", art: "Sanat", food: "Yemek",
  sight: "Gezi", nature: "Doğa", shopping: "Alışveriş", nightlife: "Gece",
};

type Props = { days: DayPlan[]; places: Place[]; start: string; active: number | null; onSelect: (day: number | null) => void };

export default function DayProgram({ days, places, start, active, onSelect }: Props) {
  const byId = new Map(places.map((place) => [place.id, place]));
  return (
    <Card label={`${days.length} günlük program · güne tıkla, haritada gör`}>
      <ol className="mt-2 max-h-[calc(100%-1.5rem)] space-y-1 overflow-y-auto">
        {days.map((day) => {
          const stops = day.place_ids.map((id) => byId.get(id)).filter((p): p is Place => Boolean(p));
          const categories = [...new Set(stops.map((p) => CATEGORY[p.category] ?? p.category))];
          return (
            <li key={day.day} className="slide" style={{ animationDelay: `${day.day * 90}ms` }}>
              <button
                type="button"
                aria-pressed={active === day.day}
                onClick={() => onSelect(active === day.day ? null : day.day)}
                className={`flex w-full items-center gap-3 rounded-xl p-2 text-left transition-colors hover:bg-slate-100 ${active === day.day ? "bg-slate-100" : ""}`}
              >
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-lg font-bold text-white" style={{ background: dayColor(day.day) }}>
                {day.day}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-xs text-slate-500">
                  {day.day}. Gün · {tripDay(start, day.day)}
                  {day.walking_minutes != null && ` · ${day.walking_minutes} dk yürüme`}
                </p>
                <p className="font-bold">{stops.map((p) => p.name).join(" → ") || "Serbest gün"}</p>
                {day.note && <p className="text-sm text-slate-500">{day.note}</p>}
              </div>
              {categories[0] && <span className="text-xs font-bold uppercase tracking-wide text-accent-dark">{categories[0]}</span>}
              </button>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
