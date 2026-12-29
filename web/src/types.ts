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
  measures: Record<string, string>; widths: number[]; games: Game[];
};
export type Game = { date: string; opponent: string; start: number; expected: number; weekend: boolean; day_type: Scenario["day_type"]; copeley: Copeley; tentative: boolean };
export type Copeley = "open" | "one_way" | "closed";

export type EventSpec = { venue_id: string; name: string; attendees: number; start: number; duration: number };
export type Scenario = {
  title: string; day_type: "academic" | "exam" | "recess"; weekend: boolean;
  weather: { kind: "clear" | "rain" | "snow"; start: number; end: number };
  event: EventSpec | null; closed_buildings: string[]; suspended_routes: string[]; measures: string[]; copeley: Copeley;
};

type Flow = { edges: number[]; values: number[][] };
export type Hotspot = {
  edge: number; name: string; people_per_min: number; width_m: number; density: number; level: string; time: string; minute: number;
  queue_minutes: number; crowded: [string, string] | null; lon: number; lat: number; phase: string | null;
};
type Wait = { riders: number; gave_up: number; wait_avg: number; wait_p90: number; longest_line: number; line: number[] };
export type Result = {
  id: string; scenario: Scenario; grid: { start: number; step: number; frames: number };
  occupancy: { usual: number[][]; scenario: number[][] };
  kpis: { label: string; value: string; detail: string }[];
  routes: { id: string; name: string; running: boolean; suspended: boolean; riders: number; riders_usual: number; peak_load: number; peak_usual: number; peak_at: string }[];
  event: { venue: string; end: number; modes: Record<string, number>; cars: number } | null;
  hotspots: Hotspot[];
  roads: { name: string; minute: number; lon: number; lat: number; peak_in: number; peak_out: number; delay_in: number; delay_out: number; time: string }[];
  lots: { id: string; cars: number; open: number; full_at: string | null; walk_minutes: number; out_minutes: number; rule: string; fill: number[] }[];
  shuttles: { name: string; buses: number; trip_minutes: number; before: Wait; after: Wait }[];
  shifts: { id: string; name: string; usual: number; now: number; hour: string }[];
  tips?: { do: string; text: string }[];
  timeline: { minute: number; time: string; text: string }[]; lost: Record<string, number> | null; metrics: Metrics | null;
  notes: string[]; walk: Flow; road_load?: Flow;
  agents: { routes: { p: number[]; t: number[] }[]; trips: [number, number, number][]; each_walker: number } | null;
};
export type Metrics = { lost: number; crowding: number; clear_minutes: number; shuttle_wait: number; overflow_cars: number };
export type Effect = { what: string; change: number; unit: string; better: boolean };
export type Advice = {
  options: { measure: string; title: string; needs: string; effects: Effect[]; lost: number }[];
  plan: { measures: string[]; steps: { measure: string; title: string; needs: string; saves: number }[]; before: Metrics; after: Metrics; effects: Effect[]; note?: string } | null;
  runs: number;
};
/** The in-browser simulator, while it downloads and once it runs. */
export type EngineState = { share: number; ready: boolean; broken: boolean };
export type Place = { id: string; name: string; lon: number; lat: number; walk_minutes?: number; estimated_full?: number; average_walk?: number; capacity?: number; note: string };
export type Action =
  | { type: "scenario"; id: string; scenario: Scenario }
  | { type: "places"; places: Place[]; minute: number }
  | { type: "focus"; id: string; minute?: number };
export type Answer = { answer: string; actions: Action[]; tools: string[]; by: string; model?: string };
export type Neighbour = { id: string; rel: string; minutes: number | null; type: string; name: string; lon: number | null; lat: number | null };
export type GraphNode = { id: string; type: string; name: string; links: Neighbour[]; lines: string[] };

export type Base = {
  buildings: [string | 0, number, ...number[][]][]; green: number[][][]; water: number[][][]; streams: number[][];
  roads: [number, number[]][]; rail: number[][]; parking: [string, number[]][];
};

export type Role = "fan" | "staff";
