import type { Source } from "./types";

export const money = (value: number, currency: "EUR" | "TRY" = "TRY") =>
  `${Math.round(value).toLocaleString("tr-TR")} ${currency === "TRY" ? "TL" : "€"}`;

// "2026-12-12T08:30:00" -> "12.12.2026" (saat varsa "12.12.2026 08:30")
export function dateText(value: string, withTime = false) {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?/);
  if (!match) return value;
  const [, year, month, day, time] = match;
  return `${day}.${month}.${year}${withTime && time ? ` ${time}` : ""}`;
}

export const MODE_LABEL: Record<Source["mode"], string> = {
  live: "canlı veri",
  cache: "önbellek",
  snapshot: "kayıtlı veri",
  mock: "örnek veri",
};

export const DAY_COLORS = ["#0d9488", "#7c3aed", "#2563eb", "#ea580c", "#db2777", "#e11d48", "#65a30d", "#0891b2"];
export const dayColor = (day: number) => DAY_COLORS[(day - 1) % DAY_COLORS.length];

// Seyahatin n. gününün tarihi: "15 Mar · Salı"
export function tripDay(start: string, day: number) {
  const date = new Date(`${start}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + day - 1);
  const part = (options: Intl.DateTimeFormatOptions) => date.toLocaleDateString("tr-TR", { ...options, timeZone: "UTC" });
  return `${part({ day: "numeric", month: "short" })} · ${part({ weekday: "long" })}`;
}
