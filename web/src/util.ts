import type { Game, Role, Route, Scenario } from "./types";

export type XY = [number, number];
/** Undo the pipeline's delta encoding. */
export function unpack(a: number[]): XY[] {
  const out: XY[] = [];
  let x = 0, y = 0;
  for (let i = 0; i < a.length; i += 2) out.push([(x += a[i]) / 1e5, (y += a[i + 1]) / 1e5]);
  return out;
}

export function clock(minute: number): string {
  const m = ((Math.round(minute) % 1440) + 1440) % 1440;
  return `${((Math.floor(m / 60) + 11) % 12) + 1}:${String(m % 60).padStart(2, "0")} ${m < 720 ? "AM" : "PM"}`;
}

export type RGB = [number, number, number];
export const hex = (h: string): RGB => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) as RGB;
export const mix = (a: RGB, b: RGB, t: number): RGB => a.map((v, i) => Math.round(v + (b[i] - v) * t)) as RGB;
export function ramp(stops: RGB[], t: number): RGB {
  const x = Math.min(0.9999, Math.max(0, t)) * (stops.length - 1);
  return mix(stops[Math.floor(x)], stops[Math.floor(x) + 1], x % 1);
}

export const PLAIN: Scenario = {
  title: "An ordinary weekday", day_type: "academic", weekend: false, weather: { kind: "clear", start: 0, end: 1560 },
  event: null, closed_buildings: [], suspended_routes: [], measures: [], copeley: "open",
};
const football = { venue_id: "scott-stadium", name: "Football at Scott Stadium", attendees: 55000, start: 1140, duration: 210 };
export const PRESETS: { label: string; scenario: Scenario }[] = [
  { label: "Rainy football night", scenario: { ...PLAIN, title: "Virginia Tech at Scott Stadium, in the rain", weekend: true, weather: { kind: "rain", start: 1020, end: 1560 }, event: football } },
  { label: "Shannon closed in finals", scenario: { ...PLAIN, title: "Shannon Library closes during finals", day_type: "exam", closed_buildings: ["shannon-library"] } },
  { label: "Snowstorm", scenario: { ...PLAIN, title: "A major snowstorm", weather: { kind: "snow", start: 0, end: 1560 } } },
  { label: "No Gold Line", scenario: { ...PLAIN, title: "The Gold Line is suspended", suspended_routes: ["gold"] } },
  { label: "Ordinary weekday", scenario: PLAIN },
];
export const JPJ = "john-paul-jones-arena";
/** The recorder saves the first list, so it works where the simulator can't run. Keep in step with pipeline/record_demo.py. */
export const QUESTIONS: Record<Role, { recorded: string[]; live: string[]; claude: string[] }> = {
  fan: { recorded: ["Where should I park without a pass?", "When should I leave to beat the crowd?", "Find a quiet place to study near food"], live: ["What if it rains starting at 5 PM?"], claude: ["Which home game is easiest to drive to?"] },
  staff: { recorded: ["What would help the most?", "How busy is Clemons at 9 PM?"], live: ["What if it rains starting at 5 PM?", "What if Copeley Road is fully closed?"], claude: ["Which home game needs the most help?"] },
};
/** A scheduled game as a scenario, with the crowd that game is likely to draw. */
export function fromGame(g: Game): Scenario {
  return { ...PLAIN, title: `${g.opponent} at JPJ`, day_type: g.day_type, weekend: g.weekend, copeley: g.copeley,
    event: { venue_id: JPJ, name: `${g.opponent} at JPJ`, attendees: g.expected, start: g.start, duration: 130 } };
}
export function gameDate(g: Game): string {
  const [y, m, d] = g.date.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}
/** The next game by the visitor's own calendar, or the last one once the season is over. */
export function nextGame(games: Game[], now = new Date()): Game {
  const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((v) => String(v).padStart(2, "0")).join("-");
  return games.find((g) => g.date >= today) ?? games[games.length - 1];
}
export const bare = (s: Scenario): Scenario => ({ ...s, measures: [] });
export const low = (s: string) => s[0].toLowerCase() + s.slice(1);
/** Is this line on the road at this time of this kind of day? */
export function runs(r: Route, s: Scenario, minute: number): boolean {
  const week = s.weekend ? "weekend" : "weekday", h = minute / 60;
  return !s.suspended_routes.includes(r.id) && r.service.some(([day, w, from, to]) => day === s.day_type && (w === "any" || w === week) && h >= from && h < to);
}
export const sameScenario = (a: Scenario, b: Scenario) => JSON.stringify({ ...a, title: "" }) === JSON.stringify({ ...b, title: "" });
/** "Path by the arena" reads better mid-sentence as "the path by the arena". */
export const the = (name: string) => /^(Sidewalk|Path|Steps|Crossing|Drive)/.test(name) ? `the ${low(name)}` : name;

/** "claude-haiku-5-5" reads as "Claude Haiku 5.5". */
export function modelName(id?: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(id ?? "");
  return m ? `Claude ${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}` : id || "AI";
}
