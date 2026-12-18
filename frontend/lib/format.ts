import type { Source } from "./types";

export const money = (value: number, currency: "EUR" | "TRY" = "TRY") =>
  `${Math.round(value).toLocaleString("en-US")} ${currency === "TRY" ? "TL" : "€"}`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "2026-12-12T08:30:00" -> "12 Dec 2026" (with time: "12 Dec 2026 08:30")
export function dateText(value: string, withTime = false) {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?/);
  if (!match) return value;
  const [, year, month, day, time] = match;
  return `${Number(day)} ${MONTHS[Number(month) - 1]} ${year}${withTime && time ? ` ${time}` : ""}`;
}

export const MODE_LABEL: Record<Source["mode"], string> = {
  live: "live data",
  cache: "cache",
  snapshot: "recorded data",
  mock: "sample data",
};

export const DAY_COLORS = ["#021f42", "#8f7e4f", "#4a93ad", "#524632", "#6b7a4b", "#5b7394", "#8a5a44", "#9a8f7a"];
export const dayColor = (day: number) => DAY_COLORS[(day - 1) % DAY_COLORS.length];

// Seyahatin n. gününün tarihi: "15 Mar · Salı"
export function tripDay(start: string, day: number) {
  const date = new Date(`${start}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + day - 1);
  const part = (options: Intl.DateTimeFormatOptions) => date.toLocaleDateString("en-GB", { ...options, timeZone: "UTC" });
  return `${part({ day: "numeric", month: "short" })} · ${part({ weekday: "long" })}`;
}
