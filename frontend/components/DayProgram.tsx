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
    <Card label={`${days.length} günlük program · güne tıkla: harita ve yol tarifi`}>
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
              {active === day.day && day.legs && day.legs.length > 0 && (
                <ul className="mb-2 ml-14 space-y-2 border-l-2 border-slate-200 pl-3 text-sm">
                  {day.legs.map((leg) => (
                    <li key={`${leg.from_name}-${leg.to_name}`}>
                      <p className="text-slate-700">
                        {leg.from_name} → {leg.to_name}:{" "}
                        <strong>
                          {leg.mode === "transit" ? `toplu taşıma ${leg.transit_minutes} dk` : `yürü ${leg.walk_minutes} dk`}
                        </strong>
                      </p>
                      <p className="text-xs text-slate-500">
                        {leg.mode === "transit" && `Yürürsen ${leg.walk_minutes} dk · `}
                        {leg.drive_minutes != null && `Araba/taksi ${leg.drive_minutes} dk · `}
                        <a href={leg.maps_url} target="_blank" rel="noreferrer" className="font-bold text-accent-dark underline underline-offset-4">
                          Google Maps&apos;te kontrol et ↗
                        </a>
                      </p>
                      {leg.lines.map((line) => (
                        <p key={line} className="text-xs text-slate-600">🚇 {line}</p>
                      ))}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
