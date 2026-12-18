"use client";
// Leaflet yalnızca tarayıcıda çalışır; page.tsx bunu ssr: false ile yükler.
import { divIcon } from "leaflet";
import { useEffect, useMemo } from "react";
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import { dayColor } from "@/lib/format";
import type { DayPlan, Offer, Place } from "@/lib/types";

const pin = (label: string | number, color: string) =>
  divIcon({
    className: "",
    iconSize: [30, 30],
    html: `<span style="display:grid;place-items:center;width:30px;height:30px;border-radius:50%;background:${color};border:3px solid #fff;color:#fff;font-weight:700;box-shadow:0 2px 6px #0004">${label}</span>`,
  });

// Sol panel açılıp kapanınca harita yeni genişliğe uysun
function FollowSize() {
  const map = useMap();
  useEffect(() => {
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(map.getContainer());
    return () => observer.disconnect();
  }, [map]);
  return null;
}

export default function Map({ days, places, hotel, active }: { days: DayPlan[]; places: Place[]; hotel?: Offer; active: number | null }) {
  const byId = new globalThis.Map(places.map((place) => [place.id, place]));
  const lat = hotel?.details.lat;
  const lon = hotel?.details.lon;
  const points: [number, number][] = useMemo(() => {
    const all: [number, number][] = places.map((p) => [p.lat, p.lon]);
    if (lat != null && lon != null) all.push([lat, lon]);
    return all;
  }, [places, lat, lon]);

  if (points.length === 0) return null;
  return (
    <MapContainer
      key={JSON.stringify(points)}
      bounds={points}
      boundsOptions={{ padding: [30, 30], maxZoom: 15 }}
      scrollWheelZoom={false}
      className="isolate h-full min-h-72 w-full rounded-2xl"
    >
      <FollowSize />
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · walking route <a href="https://routing.openstreetmap.de/about.html">FOSSGIS</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {days.filter((day) => active == null || day.day === active).map((day) => {
        const stops = day.place_ids.map((id) => byId.get(id)).filter((p): p is Place => Boolean(p));
        const color = dayColor(day.day);
        return (
          <span key={day.day}>
            {stops.length > 1 && <Polyline positions={stops.map((p) => [p.lat, p.lon])} pathOptions={{ color, className: "route-line" }} />}
            {stops.map((p) => (
              <Marker key={p.id} position={[p.lat, p.lon]} icon={pin(day.day, color)}>
                <Tooltip>Day {day.day}: {p.name}</Tooltip>
              </Marker>
            ))}
          </span>
        );
      })}
      {hotel && lat != null && lon != null && (
        <Marker position={[lat, lon]} icon={pin("🛏", "#021f42")}>
          <Tooltip>Hotel: {hotel.title}</Tooltip>
        </Marker>
      )}
    </MapContainer>
  );
}
