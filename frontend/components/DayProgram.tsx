import { dayColor, tripDay } from "@/lib/format";
import type { DayPlan, Place } from "@/lib/types";
import Card from "./Card";

const CATEGORY: Record<string, string> = {
  museum: "Museum", history: "History", art: "Art", food: "Food",
  sight: "Sightseeing", nature: "Nature", shopping: "Shopping", nightlife: "Nightlife",
};

type Props = { days: DayPlan[]; places: Place[]; start: string; active: number | null; onSelect: (day: number | null) => void };

export default function DayProgram({ days, places, start, active, onSelect }: Props) {
  const byId = new Map(places.map((place) => [place.id, place]));
  if (days.length === 0) {
    return (
      <Card label="Itinerary">
        <p className="mt-2 text-sm text-slate-600">
          No day-by-day itinerary this time: the map servers did not answer. Your flight, hotel and budget above
          are still checked. Ask for the plan again in a few minutes.
        </p>
      </Card>
    );
  }
  return (
    <Card label={`${days.length}-day itinerary · click a day for the map and directions`}>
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
                  Day {day.day} · {tripDay(start, day.day)}
                  {day.walking_minutes != null && ` · ${day.walking_minutes} min walking`}
                </p>
                <p className="font-bold">{stops.map((p) => p.name).join(" → ") || "Free day"}</p>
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
                          {leg.mode === "transit" ? `transit ${leg.transit_minutes} min` : `walk ${leg.walk_minutes} min`}
                        </strong>
                      </p>
                      <p className="text-xs text-slate-500">
                        {leg.mode === "transit" && `Walking ${leg.walk_minutes} min · `}
                        {leg.drive_minutes != null && `Car/taxi ${leg.drive_minutes} min · `}
                        <a href={leg.maps_url} target="_blank" rel="noreferrer" className="font-bold text-accent-dark underline underline-offset-4">
                          Check on Google Maps ↗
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
