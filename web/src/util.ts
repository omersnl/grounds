import type { Route, Scenario } from "./types";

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

/** 0 at night, 1 in daylight, with an hour of dusk and dawn. */
export function daylight(minute: number): number {
  const h = (minute / 60) % 24;
  return Math.max(0, Math.min(1, h < 12 ? h - 6.2 : 19.6 - h));
}

export const PLAIN: Scenario = {
  title: "An ordinary weekday", day_type: "academic", weekend: false, weather: { kind: "clear", start: 0, end: 1560 },
  event: null, closed_buildings: [], suspended_routes: [], measures: [],
};
const football = { venue_id: "scott-stadium", name: "Football at Scott Stadium", attendees: 55000, start: 1140, duration: 210 };
export const PRESETS: { label: string; scenario: Scenario }[] = [
  { label: "Rainy football night", scenario: { ...PLAIN, title: "Virginia Tech at Scott Stadium, in the rain", weekend: true, weather: { kind: "rain", start: 1020, end: 1560 }, event: football } },
  { label: "Basketball sell-out", scenario: { ...PLAIN, title: "Sold-out basketball at JPJ", event: { venue_id: "john-paul-jones-arena", name: "Basketball at JPJ", attendees: 14000, start: 1140, duration: 130 } } },
  { label: "Shannon closed in finals", scenario: { ...PLAIN, title: "Shannon Library closes during finals", day_type: "exam", closed_buildings: ["shannon-library"] } },
  { label: "Snowstorm", scenario: { ...PLAIN, title: "A major snowstorm", weather: { kind: "snow", start: 0, end: 1560 } } },
  { label: "No Gold Line", scenario: { ...PLAIN, title: "The Gold Line is suspended", suspended_routes: ["gold"] } },
  { label: "Ordinary weekday", scenario: PLAIN },
];
export const QUESTIONS = [
  "UVA plays Virginia Tech at Scott Stadium Saturday at 7 PM. Assume 55,000 people and heavy rain from 5 PM.",
  "Where should I study right now if I want somewhere quiet, within a 10-minute walk, with food nearby?",
  "What would happen if Alderman Library closed during finals week?",
  "Find the best location for a Turkish Student Association event expecting 150 people.",
];
/** Is this line on the road at this time of this kind of day? */
export function runs(r: Route, s: Scenario, minute: number): boolean {
  const week = s.weekend ? "weekend" : "weekday", h = minute / 60;
  return !s.suspended_routes.includes(r.id) && r.service.some(([day, w, from, to]) => day === s.day_type && (w === "any" || w === week) && h >= from && h < to);
}
export const sameScenario = (a: Scenario, b: Scenario) => JSON.stringify({ ...a, title: "" }) === JSON.stringify({ ...b, title: "" });
