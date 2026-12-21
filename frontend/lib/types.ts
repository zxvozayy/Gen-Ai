// backend/contracts.py tiplerinin arayüzde kullanılan karşılığı
export type Source = {
  provider: string;
  url: string | null;
  fetched_at: string;
  mode: "live" | "cache" | "snapshot" | "mock";
};

export type Offer = {
  id: string;
  kind: "flight" | "road" | "transfer" | "hotel";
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
    duration_min?: number | null;
    logo?: string | null;
    from_code?: string | null;
    to_code?: string | null;
    via?: string[];
    return_from?: string | null;
    return_to?: string | null;
    return_via?: string[];
    return_duration_min?: number | null;
    image?: string | null;
    reviews?: number | null;
    stars?: number | null;
    drive_minutes?: number | null;
    transit_minutes?: number | null;
    transit_walk_minutes?: number | null;
    cabin?: string | null;
    lines?: string[];
    maps_url?: string | null;
    bus_url?: string | null;
  };
  source: Source;
};

export type Place = { id: string; name: string; category: string; lat: number; lon: number; source: Source };
export type Leg = {
  from_name: string;
  to_name: string;
  mode: "walk" | "transit";
  walk_minutes: number;
  transit_minutes: number | null;
  drive_minutes: number | null;
  lines: string[];
  maps_url: string;
};
export type DayPlan = { day: number; place_ids: string[]; walking_minutes: number | null; note: string; legs?: Leg[] };

export type Report = {
  flights_try: number;
  hotel_try: number;
  daily_try: number;
  daily_luxury?: boolean;
  total_try: number;
  within_budget: boolean;
  problems: string[];
};

export type AgentName = "preference" | "travel" | "activity" | "budget" | "verifier" | "advisor";
export type Message = { agent: AgentName; text: string; to?: AgentName | null };

export type Recommendation = {
  headline: string;
  reasons: string[];
  cautions: string[];
  within_budget: boolean;
  total_try: number;
  remaining_try: number;
  price_check?: string;
  links?: { label: string; url: string }[];
};

export type Result = {
  destination_name?: string; // şehrin İngilizce adı
  request: { origin: string; destination: string; nights: number; travelers: number; budget_try: number; start_date: string };
  offers: Offer[];
  selected_ids: string[];
  places: Place[];
  days: DayPlan[];
  report: Report;
  recommendation?: Recommendation | null;
};
