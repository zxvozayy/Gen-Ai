// backend/contracts.py tiplerinin arayüzde kullanılan karşılığı
export type Source = {
  provider: string;
  url: string | null;
  fetched_at: string;
  mode: "live" | "cache" | "snapshot" | "mock";
};

export type Offer = {
  id: string;
  kind: "flight" | "hotel";
  title: string;
  price: number;
  currency: "EUR" | "TRY";
  details: {
    airline?: string | null;
    depart?: string | null;
    arrive?: string | null;
    return_depart?: string | null;
    return_arrive?: string | null;
    stops?: number | null;
    rating?: number | null;
    address?: string | null;
    checkin?: string | null;
    checkout?: string | null;
    lat?: number | null;
    lon?: number | null;
  };
  source: Source;
};

export type Place = { id: string; name: string; category: string; lat: number; lon: number; source: Source };
export type DayPlan = { day: number; place_ids: string[]; walking_minutes: number | null; note: string };

export type Report = {
  flights_try: number;
  hotel_try: number;
  daily_try: number;
  total_try: number;
  within_budget: boolean;
  problems: string[];
};

export type Message = { agent: "preference" | "travel" | "activity" | "budget"; text: string };

export type Result = {
  request: { origin: string; destination: string; nights: number; travelers: number; budget_try: number; start_date: string };
  offers: Offer[];
  selected_ids: string[];
  places: Place[];
  days: DayPlan[];
  report: Report;
};
