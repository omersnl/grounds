export type Building = {
  id: string; name: string; kind: string; lon: number; lat: number; capacity: number;
  capacity_basis: "published" | "estimated"; capacity_source: string | null; aliases: string[]; floors: number; bookable: boolean;
};
export type Stop = { id: string; name: string; lon: number; lat: number };
export type Route = { id: string; name: string; color: string; stops: string[]; path: number[]; service: [string, string, number, number, number][] };
export type LiveBus = { id: number; route: string | null; lon: number; lat: number; mph: number; seconds_old: number };
export type Lot = { id: string; name: string; lon: number; lat: number; spaces: number; basis: string; gameday: string };
export type Campus = {
  source: string; buildings: Building[]; stops: Stop[]; routes: Route[]; parking: Lot[];
  measures: Record<string, string>; widths: number[];
};

export type EventSpec = { venue_id: string; name: string; attendees: number; start: number; duration: number };
export type Scenario = {
  title: string; day_type: "academic" | "exam" | "recess"; weekend: boolean;
  weather: { kind: "clear" | "rain" | "snow"; start: number; end: number };
  event: EventSpec | null; closed_buildings: string[]; suspended_routes: string[]; measures: string[];
};

type Flow = { edges: number[]; values: number[][] };
export type Hotspot = {
  edge: number; name: string; people_per_min: number; width_m: number; density: number; level: string; time: string; minute: number;
  queue_minutes: number; lon: number; lat: number; phase: string | null;
};
type Wait = { riders: number; gave_up: number; wait_avg: number; wait_p90: number; longest_line: number; line: number[] };
export type Result = {
  id: string; scenario: Scenario; grid: { start: number; step: number; frames: number };
  occupancy: { usual: number[][]; scenario: number[][] };
  kpis: { label: string; value: string; detail: string }[];
  routes: { id: string; name: string; running: boolean; suspended: boolean; riders: number; riders_usual: number; peak_load: number; peak_usual: number; peak_at: string }[];
  event: { venue: string; end: number; modes: Record<string, number>; cars: number } | null;
  hotspots: Hotspot[];
  roads: { name: string; peak_in: number; peak_out: number; delay_in: number; delay_out: number; time: string }[];
  lots: { id: string; cars: number; open: number; full_at: string | null; walk_minutes: number; fill: number[] }[];
  shuttles: { name: string; buses: number; trip_minutes: number; before: Wait; after: Wait }[];
  shifts: { id: string; name: string; usual: number; now: number; hour: string }[];
  notes: string[]; walk: Flow; road_load?: Flow;
  agents: { routes: { p: number[]; t: number[] }[]; trips: [number, number, number][]; each_walker: number } | null;
};
export type Advice = { measure: string; title: string; effects: { what: string; change: number; unit: string; better: boolean }[] };
export type Place = { id: string; name: string; lon: number; lat: number; walk_minutes?: number; estimated_full?: number; average_walk?: number; capacity?: number; note: string };
export type Action =
  | { type: "scenario"; id: string; scenario: Scenario }
  | { type: "places"; places: Place[]; minute: number }
  | { type: "focus"; id: string; minute?: number };
export type Answer = { answer: string; actions: Action[]; by: string };
export type Neighbour = { id: string; rel: string; minutes: number | null; type: string; name: string; lon: number | null; lat: number | null };
export type GraphNode = { id: string; type: string; name: string; links: Neighbour[]; lines: string[] };

export type Base = {
  buildings: [string | 0, number, ...number[][]][]; green: number[][][]; water: number[][][]; streams: number[][];
  roads: [number, number[]][]; rail: number[][]; parking: [string, number[]][];
};
