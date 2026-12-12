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
