import { AmbientLight, DirectionalLight, FlyToInterpolator, LightingEffect, type MapViewState, type PickingInfo } from "@deck.gl/core";
import { TripsLayer } from "@deck.gl/geo-layers";
import { PathLayer, ScatterplotLayer, SolidPolygonLayer, TextLayer } from "@deck.gl/layers";
import DeckGL from "@deck.gl/react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Base, Building, Campus, Hotspot, LiveBus, Place, Result } from "./types";
import { clock, hex, ramp, runs, unpack, type RGB, type XY } from "./util";

/** The map shows one thing at a time. */
export type View = "change" | "walking" | "driving" | "parking" | "buildings" | "buses";
export type Target = { lon: number; lat: number; zoom?: number; at: number };

const MATTE = { ambient: 0.62, diffuse: 0.5, shininess: 1, specularColor: [0, 0, 0] as RGB };
const LIGHT = new LightingEffect({
  ambient: new AmbientLight({ color: [255, 255, 255], intensity: 1.05 }),
  sun: new DirectionalLight({ color: [255, 250, 240], intensity: 1.2, direction: [-1.2, -1.4, -2.6] }),
});
const HOME: MapViewState = { longitude: -78.5085, latitude: 38.0355, zoom: 14.6, pitch: 38, bearing: 0, minZoom: 13, maxZoom: 18.5, maxPitch: 70 };

// Everything that isn't the subject stays quiet.
const GROUND = hex("#eceeea"), GREEN = hex("#dbe5d0"), WATER = hex("#c3d8e4"), ROAD = hex("#ffffff"), WALL = hex("#f6f5f1"), PAVED = hex("#dcdfde"), RAIL = hex("#cfd2cf"), INK = hex("#1c2232"), NAVY = hex("#232d4b");
const BETTER = hex("#14804a"), WORSE = hex("#c4161c");
const FULL = ["#e8eef5", "#9dbbe0", "#4a7fc4", "#1d4b94"].map(hex);
/** One scale for people, cars and lots: fine, busy, jammed. Matches the key in style.css. */
export const LEVELS = [hex("#f0b429"), hex("#e8690b"), hex("#a8121a")];
const level = (v: number, busy: number, jammed: number) => LEVELS[v >= jammed ? 2 : v >= busy ? 1 : 0];

type Label = { lon: number; lat: number; text: string; venue?: boolean; good?: boolean };
type Props = {
  campus: Campus; base: Base; network: number[][]; result: Result; before: Result | null; minute: number; view: View; playing: boolean; selected: string | null;
  target: Target | null; places: Place[]; hotspots: Hotspot[]; liveBuses: LiveBus[]; onPick: (id: string | null) => void;
};

export default function CampusMap({ campus, base, network, result, before, minute, view: showing, playing, selected, target, places, hotspots, liveBuses, onPick }: Props) {
  const [view, setView] = useState<MapViewState>(() => target ? { ...HOME, longitude: target.lon, latitude: target.lat, zoom: target.zoom ?? 15.8 } : HOME);
  const opened = useRef(target);                            // already in view, no need to fly there
  useEffect(() => {
    if (target && target !== opened.current) setView((v) => ({ ...v, longitude: target.lon, latitude: target.lat, zoom: target.zoom ?? Math.max(v.zoom, 15.8), transitionDuration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 900, transitionInterpolator: new FlyToInterpolator() }));
  }, [target]);

  const hour = Math.min(25, Math.floor(minute / 60));
  const frame = Math.min(result.grid.frames - 1, Math.max(0, Math.floor((minute - result.grid.start) / result.grid.step)));

  const shapes = useMemo(() => {
    const index = new Map(campus.buildings.map((b, i) => [b.id, i]));
    const all = base.buildings.map(([id, h, ...rings]) => ({ id, h, i: id ? index.get(id) ?? -1 : -1, rings: rings.map(unpack) }));
    const [w, s, e, n] = [-78.60, 37.99, -78.42, 38.09];
    return {
      ground: [[[w, s], [e, s], [e, n], [w, n]] as XY[]],
      known: all.filter((b) => b.i >= 0), other: all.filter((b) => b.i < 0),
      green: base.green.map((p) => p.map(unpack)), water: base.water.map((p) => p.map(unpack)),
      streams: base.streams.map(unpack), roads: base.roads.map(([c, p]) => ({ c, path: unpack(p) })).sort((a, b) => a.c - b.c),
      rail: base.rail.map(unpack), parking: base.parking.map(([id, p]) => ({ id, ring: unpack(p) })),
    };
  }, [base, campus]);
  const paths = useMemo(() => network.map(unpack), [network]);
  const trips = useMemo(() => {
    if (!result.agents) return [];
    const routes = result.agents.routes.map((r) => unpack(delta(r.p)));
    return result.agents.trips.map(([r, start, kind]) => ({ path: routes[r], times: result.agents!.routes[r].t.map((t) => t + start - 360), kind })).filter((t) => t.path.length > 1);
  }, [result]);
  const lotFill = useMemo(() => new Map(result.lots.map((l) => [l.id, l])), [result]);

  const fullness = (i: number) => {
    const row = result.occupancy.scenario[i], next = Math.min(25, hour + 1), t = (minute % 60) / 60;
    return (row[hour] * (1 - t) + row[next] * t) / campus.buildings[i].capacity;
  };
  const step = Math.floor(minute / 10);

  // Minutes each road spends over capacity, and each path spends busy, against the same game with nothing changed.
  const change = useMemo(() => {
    if (!before || showing !== "change") return [];
    const step = result.grid.step, out = new Map<string, { edge: number; road: boolean; by: number }>();
    const add = (r: Result, sign: number) => {
      const count = (edge: number, road: boolean, frames: number) => { const k = `${road}${edge}`, x = out.get(k) ?? { edge, road, by: 0 }; x.by += sign * frames * step; out.set(k, x); };
      r.road_load?.edges.forEach((e, i) => count(e, true, r.road_load!.values[i].filter((v) => v >= 100).length));
      r.walk.edges.forEach((e, i) => count(e, false, r.walk.values[i].filter((v) => v / campus.widths[e] >= 33).length));
    };
    add(before, -1); add(result, 1);
    return [...out.values()].filter((x) => Math.abs(x.by) >= 10).sort((a, b) => Math.abs(a.by) - Math.abs(b.by));
  }, [before, result, showing, campus]);
  const newLots = useMemo(() => new Set(before ? result.lots.filter((l) => l.cars > 0 && !before.lots.some((b) => b.id === l.id && b.cars > 0)).map((l) => l.id) : []), [before, result]);

  const labels = useMemo(() => {
    const out: Label[] = [], venue = campus.buildings.find((b) => b.id === result.scenario.event?.venue_id);
    if (venue) out.push({ lon: venue.lon, lat: venue.lat, text: SHORT[venue.id] ?? venue.name, venue: true });
    if (showing === "change") {
      const near = (a: Label, b: XY) => Math.hypot((a.lon - b[0]) * 0.79, a.lat - b[1]) < 0.0022;
      for (const x of [...change].reverse()) {
        const path = paths[x.edge], [lon, lat] = path[Math.floor(path.length / 2)];
        if (out.length > 4) break;
        if (!out.some((l) => near(l, [lon, lat]))) out.push({ lon, lat, text: `${Math.abs(x.by)} min ${x.by < 0 ? "less" : "more"} ${x.road ? "jammed" : "crowded"}`, good: x.by < 0 });
      }
      campus.parking.filter((p) => newLots.has(p.id)).forEach((p) => out.push({ lon: p.lon, lat: p.lat, text: "Now open", good: true }));
    }
    // Beside the venue its label would cover the venue's own, and the caption names the path anyway.
    if (showing === "walking") hotspots.slice(0, 1).filter((h) => !venue || Math.hypot((h.lon - venue.lon) * 0.79, h.lat - venue.lat) > 0.0022).forEach((h) => out.push({ ...h, text: "Most crowded path" }));
    if (showing === "driving") result.roads.slice(0, 4).forEach((r) => out.push({ ...r, text: r.name }));
    if (showing === "parking") result.lots.filter((l) => l.cars > 0).forEach((l) => {
      const p = campus.parking.find((x) => x.id === l.id);
      if (p && !out.some((o) => !o.venue && Math.abs(o.lon - p.lon) < 0.0045 && Math.abs(o.lat - p.lat) < 0.0011)) out.push({ lon: p.lon, lat: p.lat, text: `${p.name}: ${l.fill[frame] >= l.open * 0.97 ? "full" : `${Math.round((100 * l.fill[frame]) / l.open)}% full`}` });
    });
    return out;
  }, [campus, result, hotspots, showing, frame, change, newLots, paths]);

  const flat = { pickable: false, parameters: { depthCompare: "always" as const } };
  const list = [
    new SolidPolygonLayer<XY[]>({ id: "ground", data: shapes.ground, getPolygon: (d) => d, getFillColor: GROUND, material: false, ...flat }),
    new SolidPolygonLayer<XY[][]>({ id: "green", data: shapes.green, getPolygon: (d) => d, getFillColor: GREEN, material: false, ...flat }),
    new SolidPolygonLayer<XY[][]>({ id: "water", data: shapes.water, getPolygon: (d) => d, getFillColor: WATER, material: false, ...flat }),
    new PathLayer<XY[]>({ id: "streams", data: shapes.streams, getPath: (d) => d, getColor: WATER, getWidth: 4, ...flat }),
    new SolidPolygonLayer<{ id: string; ring: XY[] }>({
      id: "lots", data: shapes.parking, getPolygon: (d) => d.ring, material: false, ...flat,
      getFillColor: (d) => {
        const l = lotFill.get(d.id);
        return showing === "parking" && l && l.cars > 0 ? level(l.fill[frame] / l.open, 0.7, 0.97) : showing === "change" && newLots.has(d.id) ? BETTER : PAVED;
      },
      updateTriggers: { getFillColor: [frame, showing, result.id, newLots] },
    }),
    new PathLayer<{ c: number; path: XY[] }>({
      id: "roads", data: shapes.roads, getPath: (d) => d.path, getColor: ROAD, capRounded: true, jointRounded: true,
      getWidth: (d) => [1.6, 7, 9, 12, 15][d.c], widthMinPixels: 0.6, ...flat,
    }),
    new PathLayer<XY[]>({ id: "rail", data: shapes.rail, getPath: (d) => d, getColor: RAIL, getWidth: 3, ...flat }),
    showing === "driving" && result.road_load && new PathLayer<number>({
      id: "traffic", data: result.road_load.edges.map((_, i) => i), getPath: (i) => paths[result.road_load!.edges[i]], capRounded: true, ...flat,
      getColor: (i) => { const v = result.road_load!.values[i][frame] / 100; return [...level(v, 0.75, 1), v < 0.45 ? 0 : 255]; },
      getWidth: 12, widthMinPixels: 3, updateTriggers: { getColor: [frame, result.id], getPath: result.id },
    }),
    showing === "change" && new PathLayer<(typeof change)[number]>({
      id: "change", data: change, getPath: (x) => paths[x.edge], getColor: (x) => (x.by < 0 ? BETTER : WORSE), getWidth: (x) => (x.road ? 9 : 5) + Math.min(14, Math.abs(x.by) / 4), widthMinPixels: 3, capRounded: true, jointRounded: true, ...flat,
    }),
    showing === "walking" && new PathLayer<number>({
      id: "walking", data: result.walk.edges.map((_, i) => i), getPath: (i) => paths[result.walk.edges[i]], capRounded: true, jointRounded: true, ...flat,
      getColor: (i) => { const v = result.walk.values[i][frame], d = v / campus.widths[result.walk.edges[i]]; return [...level(d, 33, 82), v < 5 ? 0 : 255]; },
      getWidth: (i) => 3 + Math.sqrt(result.walk.values[i][frame]) * 0.8, widthMinPixels: 1.5,
      updateTriggers: { getColor: [frame, result.id], getWidth: [frame, result.id], getPath: result.id }, transitions: { getWidth: 250 },
    }),
    showing === "buses" && new PathLayer<Campus["routes"][number]>({
      id: "routes", data: campus.routes.filter((r) => runs(r, result.scenario, minute)), getPath: (r) => unpack(r.path), getColor: (r) => hex(r.color),
      getWidth: 5, widthMinPixels: 2.5, jointRounded: true, ...flat,
    }),
    showing === "buses" && new ScatterplotLayer({ id: "stops", data: campus.stops, getPosition: (s) => [s.lon, s.lat], getRadius: 7, radiusMinPixels: 3, getFillColor: WALL, getLineColor: hex("#5b6478"), stroked: true, lineWidthMinPixels: 1.5, ...flat }),
    new SolidPolygonLayer<(typeof shapes.other)[number]>({
      id: "other", data: shapes.other, getPolygon: (d) => d.rings, extruded: true, getElevation: (d) => d.h, getFillColor: WALL,
      material: MATTE,
    }),
    new SolidPolygonLayer<(typeof shapes.known)[number]>({
      id: "known", data: shapes.known, getPolygon: (d) => d.rings, extruded: true, pickable: true, getElevation: (d) => d.h,
      getFillColor: (d) => campus.buildings[d.i].id === selected ? hex("#e57200")
        : result.scenario.closed_buildings.includes(campus.buildings[d.i].id) ? hex("#8a8f9c")
        : campus.buildings[d.i].id === result.scenario.event?.venue_id ? NAVY
        : showing === "buildings" ? ramp(FULL, fullness(d.i) / 0.9) : WALL,
      updateTriggers: { getFillColor: [step, selected, showing, result.id] }, material: MATTE,
    }),
    playing && (showing === "walking" || showing === "driving") && trips.length > 0 && new TripsLayer<(typeof trips)[number]>({
      id: "people", data: trips.filter((d) => !!d.kind === (showing === "driving")), getPath: (d) => d.path, getTimestamps: (d) => d.times, currentTime: minute - 360, trailLength: 1.6,
      getColor: INK, getWidth: (d) => (d.kind ? 7 : 4), widthMinPixels: 2, capRounded: true, fadeTrail: true,
      parameters: { depthCompare: "always" },
    }),
    new ScatterplotLayer<Place>({
      id: "place-dots", data: places, getPosition: (p) => [p.lon, p.lat, 30], getRadius: 8, radiusMinPixels: 13, getFillColor: hex("#e57200"), stroked: true, getLineColor: [255, 255, 255], lineWidthMinPixels: 2, billboard: true,
      pickable: true, parameters: { depthCompare: "always" },
    }),
    new TextLayer<Place>({ id: "place-rank", data: places, getPosition: (p) => [p.lon, p.lat, 30], getText: (p) => String(places.indexOf(p) + 1), getSize: 15, getColor: [20, 14, 8], fontWeight: 700, fontFamily: "Libre Franklin Variable, sans-serif", parameters: { depthCompare: "always" }, updateTriggers: { getText: places } }),
    showing === "buses" && new ScatterplotLayer<LiveBus>({
      id: "live", data: liveBuses, getPosition: (b) => [b.lon, b.lat, 6], getRadius: 14, radiusMinPixels: 9, getFillColor: (b) => hex(campus.routes.find((r) => r.id === b.route)?.color ?? "#5b6478"),
      stroked: true, getLineColor: [255, 255, 255], lineWidthMinPixels: 3, billboard: true, pickable: true, parameters: { depthCompare: "always" }, transitions: { getPosition: 1500 },
    }),
    new TextLayer<Building>({
      id: "names", data: LANDMARKS.map((id) => campus.buildings.find((b) => b.id === id)!).filter((b) => b && b.id !== result.scenario.event?.venue_id), getPosition: (b) => [b.lon, b.lat, 26], getText: (b) => SHORT[b.id] ?? b.name,
      getSize: 12, fontFamily: "Libre Franklin Variable, sans-serif", fontWeight: 600, getColor: hex("#6a7182"), outlineColor: [...GROUND, 255], outlineWidth: 4, fontSettings: { sdf: true, fontSize: 96, buffer: 12 },
      visible: view.zoom > 14 && !places.length, parameters: { depthCompare: "always" },
    }),
    new TextLayer<Label>({
      id: "labels", data: labels, getPosition: (l) => [l.lon, l.lat, l.venue ? 30 : 4], getText: (l) => l.text, getSize: (l) => (l.venue ? 15 : 13), lineHeight: 1.25, fontFamily: "Libre Franklin Variable, sans-serif", fontWeight: 700,
      getColor: [255, 255, 255], background: true, getBackgroundColor: (l) => l.venue ? NAVY : l.good === undefined ? INK : l.good ? BETTER : WORSE, backgroundPadding: [8, 4], backgroundBorderRadius: 5, characterSet: "auto", getPixelOffset: (l) => (l.venue ? [0, 0] : [0, -20]),
      visible: !places.length, parameters: { depthCompare: "always" }, updateTriggers: { getText: labels },
    }),
  ];

  const tooltip = ({ object, layer }: PickingInfo) => {
    if (!object) return null;
    const b = layer?.id === "known" ? campus.buildings[object.i] : null;
    const text = b ? `${b.name}\nAbout ${Math.round(fullness(object.i) * 100)}% full at ${clock(minute)} (estimate)`
      : layer?.id === "live" ? `${campus.routes.find((r) => r.id === object.route)?.name ?? "UVA bus"}\n${object.mph ? `Moving at ${object.mph} mph` : "Stopped"}, live from UVA's bus tracker` : object.name;
    return { text, style: { background: "#fff", color: "#1c2232", borderRadius: "6px", padding: "8px 10px", font: "14px/1.4 Libre Franklin Variable, sans-serif", boxShadow: "0 2px 10px #0003" } };
  };

  return (
    <DeckGL viewState={view} onViewStateChange={(e) => setView(e.viewState as MapViewState)} controller={{ touchRotate: true, keyboard: true }}
      layers={list} effects={[LIGHT]} getTooltip={tooltip} style={{ background: `rgb(${GROUND})` }}
      getCursor={({ isHovering, isDragging }) => (isDragging ? "grabbing" : isHovering ? "pointer" : "grab")}
      onClick={(info) => onPick(info.layer?.id === "known" ? campus.buildings[info.object.i].id : info.layer?.id === "place-dots" ? info.object.id : null)} />
  );
}

const LANDMARKS = ["rotunda", "scott-stadium", "john-paul-jones-arena", "shannon-library", "newcomb-hall", "observatory-hill-dining", "aquatic-and-fitness-center", "university-of-virginia-hospital", "north-grounds-recreation-center", "old-cabell-hall"];
const SHORT: Record<string, string> = { "john-paul-jones-arena": "JPJ Arena", "observatory-hill-dining": "O-Hill", "aquatic-and-fitness-center": "AFC", "university-of-virginia-hospital": "UVA Hospital", "north-grounds-recreation-center": "North Grounds Rec" };

/** Agent paths arrive as absolute integers; unpack() wants steps. */
function delta(p: number[]): number[] {
  return p.map((v, i) => (i < 2 ? v : v - p[i - 2]));
}
