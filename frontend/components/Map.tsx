"use client";
// Leaflet yalnızca tarayıcıda çalışır; page.tsx bunu ssr: false ile yükler.
import { useMemo } from "react";
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip } from "react-leaflet";
import type { DayPlan, Offer, Place } from "@/lib/types";
import { DAY_COLORS } from "./DayProgram";

export default function Map({ days, places, hotel }: { days: DayPlan[]; places: Place[]; hotel?: Offer }) {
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
      className="isolate h-80 w-full rounded-xl"
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {days.map((day) => {
        const stops = day.place_ids.map((id) => byId.get(id)).filter((p): p is Place => Boolean(p));
        const color = DAY_COLORS[(day.day - 1) % DAY_COLORS.length];
        return (
          <span key={day.day}>
            {stops.length > 1 && <Polyline positions={stops.map((p) => [p.lat, p.lon])} pathOptions={{ color }} />}
            {stops.map((p) => (
              <CircleMarker key={p.id} center={[p.lat, p.lon]} radius={8} pathOptions={{ color, fillOpacity: 0.8 }}>
                <Tooltip>{day.day}. gün: {p.name}</Tooltip>
              </CircleMarker>
            ))}
          </span>
        );
      })}
      {hotel && lat != null && lon != null && (
        <CircleMarker center={[lat, lon]} radius={10} pathOptions={{ color: "#0f172a", fillOpacity: 1 }}>
          <Tooltip>Otel: {hotel.title}</Tooltip>
        </CircleMarker>
      )}
    </MapContainer>
  );
}
