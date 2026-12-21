// Uçuş ve otel sekmesi: bilet görünümlü uçuş, fotoğraflı otel ve ajanların baktığı diğer seçenekler.
/* eslint-disable @next/next/no-img-element -- logo ve otel fotoğrafları arama sonucundaki dış adreslerden gelir */
import { useState } from "react";
import { dateText, MODE_LABEL, money } from "@/lib/format";
import type { Offer, Report } from "@/lib/types";
import OfferCard from "./OfferCard";

type Link = { label: string; url: string };

type Props = {
  offers: Offer[]; selectedIds: string[]; report: Report; nights: number; travelers: number; links: Link[];
};

const duration = (minutes?: number | null) =>
  minutes ? `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min` : "";

// "2027-01-11 11:00" -> "11:00"; iniş ertesi günse "+1"
const clock = (value?: string | null) => value?.slice(11, 16) ?? "";
const nextDay = (from?: string | null, to?: string | null) => Boolean(from && to && to.slice(0, 10) > from.slice(0, 10));

function Logo({ src, name }: { src?: string | null; name: string }) {
  return src ? (
    <img src={src} alt="" referrerPolicy="no-referrer" className="h-9 w-9 shrink-0 object-contain" />
  ) : (
    <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center bg-slate-100 text-xs font-bold text-navy">{name.slice(0, 2)}</span>
  );
}

// Bir yön: saat ve havalimanı, ortada süre ve aktarma noktaları
function Way({ label, depart, arrive, from, to, via, stops, minutes }: {
  label: string; depart: string; arrive?: string | null; from?: string | null; to?: string | null;
  via?: string[]; stops?: number | null; minutes?: number | null;
}) {
  const changes = via?.length ?? stops ?? 0;
  return (
    <div className="grid grid-cols-[5.5rem_auto_1fr_auto] items-center gap-3">
      <p className="text-xs text-slate-500">{label}<br /><strong className="text-navy">{dateText(depart.slice(0, 10))}</strong></p>
      <p className="text-right"><span className="block text-xl font-extrabold">{clock(depart)}</span><span className="text-xs text-slate-500">{from}</span></p>
      <div className="min-w-24 text-center text-xs text-slate-500">
        <p>{duration(minutes)}</p>
        <div className="relative my-1 h-px bg-slate-300">
          {Array.from({ length: changes }, (_, i) => (
            <span key={i} className="absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-accent bg-white"
              style={{ left: `${((i + 1) * 100) / (changes + 1)}%` }} />
          ))}
        </div>
        <p className={changes ? "text-accent-dark" : "font-bold text-emerald-700"}>
          {changes ? `${changes} ${changes === 1 ? "stop" : "stops"}${via?.length ? ` in ${via.join(", ")}` : ""}` : "Direct"}
        </p>
      </div>
      <p>
        <span className="block text-xl font-extrabold">
          {clock(arrive)}{nextDay(depart, arrive) && <sup className="ml-0.5 text-xs text-rose-600">+1</sup>}
        </span>
        <span className="text-xs text-slate-500">{to}</span>
      </p>
    </div>
  );
}

function Source({ offer }: { offer: Offer }) {
  const { source } = offer;
  return (
    <p className="text-xs text-slate-500">
      Source: {source.url?.startsWith("http")
        ? <a className="underline" href={source.url} target="_blank" rel="noreferrer">{source.provider}</a>
        : source.provider}{" "}
      · {MODE_LABEL[source.mode]} · {dateText(source.fetched_at, true)}
    </p>
  );
}

function Ticket({ offer, price, travelers, links }: { offer: Offer; price: number; travelers: number; links: Link[] }) {
  const d = offer.details;
  const name = d.airline || offer.title;
  return (
    <section className="rise grid bg-white shadow-lg shadow-slate-200/70 md:grid-cols-[1fr_12rem]">
      <div className="space-y-3 p-4">
        <div className="flex items-center gap-3">
          <Logo src={d.logo} name={name} />
          <p className="flex-1 font-bold">{name}{d.cabin === "business" && " · Business class"}</p>
          <span className="bg-emerald-50 px-2 py-1 text-xs font-bold uppercase text-emerald-800">Chosen by the agents</span>
        </div>
        {d.depart && <Way label="Outbound" depart={d.depart} arrive={d.arrive} from={d.from_code} to={d.to_code}
          via={d.via} stops={d.stops} minutes={d.duration_min} />}
        {d.return_depart && <Way label="Return" depart={d.return_depart} arrive={d.return_arrive} from={d.return_from}
          to={d.return_to} via={d.return_via} stops={d.stops} minutes={d.return_duration_min} />}
        <Source offer={offer} />
      </div>
      <div className="flex flex-col justify-center gap-2 border-t border-dashed border-slate-300 p-4 md:border-t-0 md:border-l">
        <p className="text-2xl font-extrabold">{money(price)}</p>
        <p className="text-xs text-slate-500">
          {money(offer.price, offer.currency)} · round trip · {travelers} {travelers === 1 ? "passenger" : "passengers"}
        </p>
        {links.map((link) => (
          <a key={link.url} href={link.url} target="_blank" rel="noreferrer"
            className="bg-accent px-3 py-2 text-center text-sm font-bold text-white hover:brightness-110">{link.label} ↗</a>
        ))}
      </div>
    </section>
  );
}

// Google, sayfa adresi gönderilen fotoğraf isteğini reddediyor: referrerPolicy="no-referrer"
function Photo({ src, className }: { src?: string | null; className: string }) {
  const [failed, setFailed] = useState("");
  return src && failed !== src
    ? <img src={src} alt="" referrerPolicy="no-referrer" onError={() => setFailed(src)} className={`object-cover ${className}`} />
    : <div aria-hidden className={`grid place-items-center bg-slate-100 text-xs text-slate-400 ${className}`}>No photo</div>;
}

function Stars({ offer }: { offer: Offer }) {
  const { stars, rating, reviews } = offer.details;
  return (
    <p className="text-sm text-slate-600">
      {stars ? <span className="mr-2 text-accent">{"★".repeat(stars)}</span> : null}
      {rating != null && <><strong className="text-navy">{Math.round(Number(rating) * 10) / 10}</strong> / 5</>}
      {reviews ? ` · ${reviews.toLocaleString("en-US")} reviews` : ""}
    </p>
  );
}

export default function Offers({ offers, selectedIds, report, nights, travelers, links }: Props) {
  const chosen = offers.filter((o) => selectedIds.includes(o.id));
  const flight = chosen.find((o) => o.kind === "flight");
  const hotel = chosen.find((o) => o.kind === "hotel");
  const road = chosen.filter((o) => o.kind === "road" || o.kind === "transfer");
  // TL karşılığı: denetçinin seçilen teklif için kullandığı kur
  const flightRate = flight?.price ? report.flights_try / flight.price : 0;
  const hotelRate = hotel?.price ? report.hotel_try / hotel.price : 0;

  const otherFlights = offers.filter((o) => o.kind === "flight" && !selectedIds.includes(o.id) && o.details.depart)
    .sort((a, b) => a.price - b.price).slice(0, 5);
  const otherHotels = offers.filter((o) => o.kind === "hotel" && !selectedIds.includes(o.id))
    .sort((a, b) => Number(b.details.rating ?? 0) - Number(a.details.rating ?? 0)).slice(0, 6);
  const flightLinks = links.filter((link) => !link.label.startsWith("Hotel"));

  return (
    <div className="grid grid-cols-1 gap-3 pb-2 [&>*]:min-w-0">
      {road.filter((o) => o.id === "T1" || o.kind === "road").map((o) => (
        <OfferCard key={o.id} offer={o} totalTry={0} nights={nights} travelers={travelers} />
      ))}
      {flight && <Ticket offer={flight} price={report.flights_try} travelers={travelers} links={flightLinks} />}
      {road.filter((o) => o.id === "T2").map((o) => (
        <OfferCard key={o.id} offer={o} totalTry={0} nights={nights} travelers={travelers} />
      ))}

      {hotel && (
        <section className="rise grid bg-white shadow-lg shadow-slate-200/70 md:grid-cols-[14rem_1fr_12rem]">
          <Photo src={hotel.details.image} className="h-44 w-full md:h-full" />
          <div className="space-y-1 p-4">
            <span className="bg-emerald-50 px-2 py-1 text-xs font-bold uppercase text-emerald-800">Chosen by the agents</span>
            <h3 className="text-lg font-bold">{hotel.title}</h3>
            <Stars offer={hotel} />
            <p className="text-sm text-slate-600">
              {hotel.details.checkin && `Check-in ${hotel.details.checkin}`}
              {hotel.details.checkout && ` · Check-out ${hotel.details.checkout}`}
            </p>
            <Source offer={hotel} />
          </div>
          <div className="flex flex-col justify-center gap-1 border-t border-dashed border-slate-300 p-4 md:border-t-0 md:border-l">
            <p className="text-2xl font-extrabold">{money(report.hotel_try)}</p>
            <p className="text-xs text-slate-500">{money(hotel.price, hotel.currency)} · {nights} {nights === 1 ? "night" : "nights"}</p>
          </div>
        </section>
      )}

      {flightRate > 0 && otherFlights.length > 0 && (
        <section className="bg-white p-4 shadow-lg shadow-slate-200/70">
          <p className="text-xs font-bold uppercase tracking-wide text-accent-dark">Other flights the agents compared</p>
          <ul className="divide-y divide-slate-200">
            {otherFlights.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                <Logo src={o.details.logo} name={o.details.airline || o.title} />
                <span className="w-44 truncate font-bold">{o.details.airline}</span>
                <span className="font-bold">
                  {clock(o.details.depart)} → {clock(o.details.arrive)}
                  {nextDay(o.details.depart, o.details.arrive) && <sup className="text-rose-600">+1</sup>}
                </span>
                <span className="flex-1 text-slate-500">
                  {duration(o.details.duration_min)} · {o.details.stops ? `${o.details.stops} ${o.details.stops === 1 ? "stop" : "stops"}` : "Direct"}
                </span>
                <strong className="text-base">{money(o.price * flightRate)}</strong>
              </li>
            ))}
          </ul>
        </section>
      )}

      {hotelRate > 0 && otherHotels.length > 0 && (
        <section className="bg-white p-4 shadow-lg shadow-slate-200/70">
          <p className="text-xs font-bold uppercase tracking-wide text-accent-dark">Other stays the agents compared</p>
          <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {otherHotels.map((o) => (
              <a key={o.id} href={o.source.url?.startsWith("http") ? o.source.url : undefined} target="_blank" rel="noreferrer"
                className="lift block min-w-0 border border-slate-200">
                <Photo src={o.details.image} className="h-28 w-full" />
                <div className="p-2">
                  <p className="truncate font-bold">{o.title}</p>
                  <Stars offer={o} />
                  <p className="text-right font-extrabold">{money(o.price * hotelRate)}</p>
                </div>
              </a>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
