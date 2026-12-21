import { dateText, MODE_LABEL, money } from "@/lib/format";
import type { Offer } from "@/lib/types";
import Card from "./Card";
import CountUp from "./CountUp";

const ICONS = {
  flight: "M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.500z",
  road: "M4 16c0 .9.4 1.7 1 2.2V20a1 1 0 0 0 1 1h1a1 1 0 0 0 1-1v-1h8v1a1 1 0 0 0 1 1h1a1 1 0 0 0 1-1v-1.8c.6-.5 1-1.3 1-2.2V6c0-3.500-3.600-4-8-4s-8 .5-8 4v10zm3.500 1a1.500 1.500 0 1 1 0-3 1.500 1.500 0 0 1 0 3zm9 0a1.500 1.500 0 1 1 0-3 1.500 1.500 0 0 1 0 3zM18 11H6V6h12v5z",
  hotel: "M3 5v14h2v-3h14v3h2v-7a3 3 0 0 0-3-3h-7v5H5V5zm4 3a2 2 0 1 0 0 4 2 2 0 0 0 0-4z",
};

function Leg({ label, from, to }: { label: string; from: string; to?: string | null }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-1.5">
      <p className="text-xs text-slate-500">{label}</p>
      <div className="flex items-center justify-between gap-2 font-bold">
        <span>{dateText(from, true)}</span>
        {to && (<><span className="text-accent-dark">→</span><span>{dateText(to, true)}</span></>)}
      </div>
    </div>
  );
}

const duration = (minutes: number) =>
  minutes >= 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes} min`;

// totalTry: seçilen teklifin TL karşılığı (denetçi raporundan)
export default function OfferCard({ offer, totalTry, nights, travelers }: { offer: Offer; totalTry: number; nights: number; travelers: number }) {
  const d = offer.details;
  const { source } = offer;
  const flight = offer.kind === "flight";
  const road = offer.kind === "road" || offer.kind === "transfer"; // bilet fiyatı olmayan karayolu
  const stops = d.stops == null ? "" : d.stops === 0 ? "Direct" : `${d.stops} ${d.stops === 1 ? "stop" : "stops"}`;
  return (
    <Card>
      <div className="flex h-full flex-col">
        <div className="flex items-center gap-3">
          <span aria-hidden className="grid h-9 w-9 place-items-center rounded-lg bg-accent/10 text-accent-dark">
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="currentColor"><path d={ICONS[offer.kind === "transfer" ? "road" : offer.kind]} /></svg>
          </span>
          <p className="flex-1 text-xs font-bold uppercase tracking-wide text-accent-dark">
            {offer.kind === "transfer" ? "Airport transfer" : road ? "Road · both ways" : flight ? "Flight · round trip" : `Stay · ${nights} ${nights === 1 ? "night" : "nights"}`}
          </p>
          {source.mode === "mock" && (
            <span className="border-b-2 border-[#ffd43b] text-xs font-bold uppercase">sample data</span>
          )}
        </div>
        <h3 className="mt-2 break-words text-base font-bold">{offer.title}</h3>
        {road ? (
          <p className="font-bold text-slate-600">Fare not included</p>
        ) : (
          <p>
            <span className="text-3xl font-extrabold"><CountUp value={totalTry} /></span>
            <span className="text-sm text-slate-600"> {flight ? `${travelers} ${travelers === 1 ? "passenger" : "passengers"}` : `${nights} ${nights === 1 ? "night" : "nights"}`}</span>
          </p>
        )}
        <p className="text-sm text-slate-600">
          {[
            offer.currency !== "TRY" && money(offer.price, offer.currency),
            d.rating != null && `${Math.round(Number(d.rating) * 10) / 10} / 5 rating`,
            flight && stops,
          ].filter(Boolean).join(" · ")}
        </p>
        <div className="mt-2 mb-2 space-y-1.5 text-sm">
          {road ? (
            <>
              {d.drive_minutes != null && <p>Car/taxi about {duration(Number(d.drive_minutes))} each way</p>}
              {d.transit_minutes != null && <p>Public transport about {duration(Number(d.transit_minutes))} each way</p>}
              {Number(d.transit_walk_minutes) > 30 && (
                <p>{duration(Number(d.transit_walk_minutes))} of that is walking, a taxi for the last part is easier</p>
              )}
              {(d.lines as string[] | undefined)?.map((line) => <p key={line} className="text-slate-600">{line}</p>)}
              <p className="flex flex-wrap gap-4 pt-1 font-bold text-accent-dark">
                {d.maps_url && <a className="underline" href={String(d.maps_url)} target="_blank" rel="noreferrer">Route on Google Maps ↗</a>}
                {d.bus_url && <a className="underline" href={String(d.bus_url)} target="_blank" rel="noreferrer">Bus tickets on enuygun ↗</a>}
              </p>
            </>
          ) : flight ? (
            <>
              {d.airline && <p className="text-slate-600">{d.airline}</p>}
              {d.depart && <Leg label="Outbound" from={d.depart} to={d.arrive} />}
              {d.return_depart && <Leg label="Return" from={d.return_depart} to={d.return_arrive} />}
            </>
          ) : (
            <>
              {d.address && (
                <div className="rounded-lg bg-slate-50 px-3 py-1.5">
                  <p className="text-xs text-slate-500">Address</p>
                  <p>{d.address}</p>
                </div>
              )}
              {(d.checkin || d.checkout) && (
                <p className="text-slate-600">
                  {d.checkin && `Check-in ${dateText(d.checkin)}`} {d.checkout && `· Check-out ${dateText(d.checkout)}`}
                </p>
              )}
            </>
          )}
        </div>
        <p className="mt-auto border-t border-dashed border-slate-300 pt-2 text-xs text-slate-500">
          <strong className="text-navy">Source:</strong>{" "}
          {source.url?.startsWith("http") ? (
            <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.provider}</a>
          ) : (
            source.provider
          )}{" "}
          · {MODE_LABEL[source.mode]} · {dateText(source.fetched_at, true)}
        </p>
      </div>
    </Card>
  );
}
