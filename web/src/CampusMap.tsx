import { AmbientLight, DirectionalLight, FlyToInterpolator, LightingEffect, type MapViewState, type PickingInfo } from "@deck.gl/core";
import { TripsLayer } from "@deck.gl/geo-layers";
import { PathLayer, ScatterplotLayer, SolidPolygonLayer, TextLayer } from "@deck.gl/layers";
import DeckGL from "@deck.gl/react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Base, Building, Campus, Hotspot, LiveBus, Place, Result } from "./types";
import { clock, daylight, hex, mix, ramp, runs, unpack, type RGB, type XY } from "./util";

export type Layers = { buildings: boolean; walking: boolean; traffic: boolean; buses: boolean; parking: boolean; live: boolean };
export type Target = { lon: number; lat: number; zoom?: number; at: number };

const MATTE = { ambient: 0.62, diffuse: 0.5, shininess: 1, specularColor: [0, 0, 0] as RGB };
const HOME: MapViewState = { longitude: -78.5085, latitude: 38.0355, zoom: 14.6, pitch: 52, bearing: -18, minZoom: 13, maxZoom: 18.5, maxPitch: 70 };

// Day and night versions of the same drawing.
const GROUND: [RGB, RGB] = [hex("#1c2333"), hex("#e6e9e2")];
const GREEN: [RGB, RGB] = [hex("#1f3133"), hex("#c9d8b8")];
const WATER: [RGB, RGB] = [hex("#17344f"), hex("#a5c6d9")];
const ROAD: [RGB, RGB] = [hex("#38425a"), hex("#ffffff")];
const PLAIN_WALL: [RGB, RGB] = [hex("#333c52"), hex("#f7f6f2")];
const PAVED: [RGB, RGB] = [hex("#2b344a"), hex("#d3d7d6")];
// One hue per measure, pale to strong. At night the ramp flips so "more" always stands out.
const FULL = { day: ["#e8eef5", "#9dbbe0", "#4a7fc4", "#1d4b94"].map(hex), night: ["#39435b", "#3f66a0", "#6d9fe6", "#c5dcff"].map(hex) };
const CROWD = { day: ["#f2b98a", "#e57200", "#b23c00", "#6d1700"].map(hex), night: ["#7a4a2c", "#d96f14", "#ff9d4d", "#ffe0c2"].map(hex) };
const CARS = { day: ["#d3b4dd", "#9a5fb5", "#6b2f8f", "#401060"].map(hex), night: ["#513e63", "#8f62b3", "#c493e8", "#f0dcff"].map(hex) };

type Props = {
  campus: Campus; base: Base; network: number[][]; result: Result; minute: number; layers: Layers; selected: string | null;
  target: Target | null; places: Place[]; hotspots: Hotspot[]; liveBuses: LiveBus[]; onPick: (id: string | null) => void;
};

export default function CampusMap({ campus, base, network, result, minute, layers, selected, target, places, hotspots, liveBuses, onPick }: Props) {
  const [view, setView] = useState<MapViewState>(() => target ? { ...HOME, longitude: target.lon, latitude: target.lat, zoom: target.zoom ?? 15.8 } : HOME);
  const opened = useRef(target);                            // already in view, no need to fly there
  useEffect(() => {
    if (target && target !== opened.current) setView((v) => ({ ...v, longitude: target.lon, latitude: target.lat, zoom: target.zoom ?? Math.max(v.zoom, 15.8), transitionDuration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 900, transitionInterpolator: new FlyToInterpolator() }));
  }, [target]);

  const sun = Math.round(daylight(minute) * 8) / 8;           // steps, so geometry colours aren't rebuilt every tick
  const theme = sun > 0.5 ? "day" : "night";
  const tone = (pair: [RGB, RGB]) => mix(pair[0], pair[1], sun);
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
  const spaces = useMemo(() => new Map(campus.parking.map((p) => [p.id, p.spaces])), [campus]);

  const fullness = (i: number) => {
    const row = result.occupancy.scenario[i], next = Math.min(25, hour + 1), t = (minute % 60) / 60;
    return (row[hour] * (1 - t) + row[next] * t) / campus.buildings[i].capacity;
  };
  const step = Math.floor(minute / 10);

  const effects = useMemo(() => [new LightingEffect({
    ambient: new AmbientLight({ color: [255, 255, 255], intensity: 1.0 + 0.55 * (1 - sun) }),
    sun: new DirectionalLight({ color: sun > 0.5 ? [255, 246, 232] : [190, 205, 255], intensity: 0.5 + 0.75 * sun, direction: [Math.cos((hour / 24) * 6.28 - 1.5) * 2, -1.4, -2.6] }),
  })], [sun, hour]);

  const flat = { pickable: false, parameters: { depthCompare: "always" as const } };
  const list = [
    new SolidPolygonLayer<XY[]>({ id: "ground", data: shapes.ground, getPolygon: (d) => d, getFillColor: tone(GROUND), material: false, updateTriggers: { getFillColor: sun }, ...flat }),
    new SolidPolygonLayer<XY[][]>({ id: "green", data: shapes.green, getPolygon: (d) => d, getFillColor: tone(GREEN), material: false, updateTriggers: { getFillColor: sun }, ...flat }),
    new SolidPolygonLayer<XY[][]>({ id: "water", data: shapes.water, getPolygon: (d) => d, getFillColor: tone(WATER), material: false, updateTriggers: { getFillColor: sun }, ...flat }),
    new PathLayer<XY[]>({ id: "streams", data: shapes.streams, getPath: (d) => d, getColor: tone(WATER), getWidth: 4, updateTriggers: { getColor: sun }, ...flat }),
    new SolidPolygonLayer<{ id: string; ring: XY[] }>({
      id: "lots", data: shapes.parking, getPolygon: (d) => d.ring, material: false, ...flat,
      getFillColor: (d) => {
        const l = lotFill.get(d.id);
        return layers.parking && l ? ramp(CARS[theme], l.fill[frame] / (spaces.get(d.id) || 1)) : tone(PAVED);
      },
      updateTriggers: { getFillColor: [sun, frame, layers.parking, result.id] },
    }),
    new PathLayer<{ c: number; path: XY[] }>({
      id: "roads", data: shapes.roads, getPath: (d) => d.path, getColor: tone(ROAD), capRounded: true, jointRounded: true,
      getWidth: (d) => [1.6, 7, 9, 12, 15][d.c], widthMinPixels: 0.6, updateTriggers: { getColor: sun }, ...flat,
    }),
    new PathLayer<XY[]>({ id: "rail", data: shapes.rail, getPath: (d) => d, getColor: mix(tone(ROAD), tone(PLAIN_WALL), 0.2).map((v) => v * 0.8) as RGB, getWidth: 3, updateTriggers: { getColor: sun }, ...flat }),
    layers.traffic && result.road_load && new PathLayer<number>({
      id: "traffic", data: result.road_load.edges.map((_, i) => i), getPath: (i) => paths[result.road_load!.edges[i]], capRounded: true, ...flat,
      getColor: (i) => { const v = result.road_load!.values[i][frame] / 100; return [...ramp(CARS[theme], (v - 0.4) / 1.3), v < 0.45 ? 0 : 235]; },
      getWidth: 9, widthMinPixels: 2, updateTriggers: { getColor: [frame, theme, result.id], getPath: result.id },
    }),
    layers.walking && new PathLayer<number>({
      id: "walking", data: result.walk.edges.map((_, i) => i), getPath: (i) => paths[result.walk.edges[i]], capRounded: true, jointRounded: true, ...flat,
      getColor: (i) => { const v = result.walk.values[i][frame], d = v / campus.widths[result.walk.edges[i]]; return [...ramp(CROWD[theme], d / 82), v < 1 ? 0 : 130 + Math.min(120, d * 3)]; },
      getWidth: (i) => 1.5 + Math.sqrt(result.walk.values[i][frame]) * 0.62, widthMinPixels: 1,
      updateTriggers: { getColor: [frame, theme, result.id], getWidth: [frame, result.id], getPath: result.id }, transitions: { getWidth: 250 },
    }),
    layers.buses && new PathLayer<Campus["routes"][number]>({
      id: "routes", data: campus.routes.filter((r) => runs(r, result.scenario, minute)), getPath: (r) => unpack(r.path), getColor: (r) => hex(r.color),
      getWidth: 5, widthMinPixels: 2.5, jointRounded: true, ...flat,
    }),
    layers.buses && new ScatterplotLayer({ id: "stops", data: campus.stops, getPosition: (s) => [s.lon, s.lat], getRadius: 7, radiusMinPixels: 3, getFillColor: tone(PLAIN_WALL), getLineColor: hex("#5b6478"), stroked: true, lineWidthMinPixels: 1.5, ...flat }),
    new SolidPolygonLayer<(typeof shapes.other)[number]>({
      id: "other", data: shapes.other, getPolygon: (d) => d.rings, extruded: true, getElevation: (d) => d.h, getFillColor: tone(PLAIN_WALL), updateTriggers: { getFillColor: sun },
      material: MATTE,
    }),
    new SolidPolygonLayer<(typeof shapes.known)[number]>({
      id: "known", data: shapes.known, getPolygon: (d) => d.rings, extruded: true, pickable: true, getElevation: (d) => d.h,
      getFillColor: (d) => campus.buildings[d.i].id === selected ? hex("#e57200")
        : result.scenario.closed_buildings.includes(campus.buildings[d.i].id) ? hex("#8a8f9c")
        : layers.buildings ? ramp(FULL[theme], fullness(d.i) / 0.9) : tone(PLAIN_WALL),
      updateTriggers: { getFillColor: [sun, step, selected, layers.buildings, result.id] }, material: MATTE,
    }),
    layers.walking && trips.length > 0 && new TripsLayer<(typeof trips)[number]>({
      id: "people", data: trips, getPath: (d) => d.path, getTimestamps: (d) => d.times, currentTime: minute - 360, trailLength: 1.6,
      getColor: (d) => d.kind ? CARS[theme][2] : theme === "night" ? [255, 236, 214] : [96, 30, 0], getWidth: (d) => (d.kind ? 7 : 4), widthMinPixels: 2, capRounded: true, fadeTrail: true,
      updateTriggers: { getColor: theme }, parameters: { depthCompare: "always" },
    }),
    new ScatterplotLayer<Hotspot>({
      id: "spots", data: hotspots.filter((h) => Math.abs(h.minute - minute) < 45), getPosition: (h) => [h.lon, h.lat], getRadius: 26, radiusMinPixels: 9, filled: false, stroked: true,
      getLineColor: theme === "night" ? [255, 255, 255] : [60, 12, 0], lineWidthMinPixels: 2.5, parameters: { depthCompare: "always" },
    }),
    new ScatterplotLayer<Place>({
      id: "place-dots", data: places, getPosition: (p) => [p.lon, p.lat, 30], getRadius: 8, radiusMinPixels: 13, getFillColor: hex("#e57200"), stroked: true, getLineColor: [255, 255, 255], lineWidthMinPixels: 2, billboard: true,
      pickable: true, parameters: { depthCompare: "always" },
    }),
    new TextLayer<Place>({ id: "place-rank", data: places, getPosition: (p) => [p.lon, p.lat, 30], getText: (p) => String(places.indexOf(p) + 1), getSize: 15, getColor: [20, 14, 8], fontWeight: 700, fontFamily: "Libre Franklin Variable, sans-serif", parameters: { depthCompare: "always" }, updateTriggers: { getText: places } }),
    layers.live && new ScatterplotLayer<LiveBus>({
      id: "live", data: liveBuses, getPosition: (b) => [b.lon, b.lat, 6], getRadius: 14, radiusMinPixels: 9, getFillColor: (b) => hex(campus.routes.find((r) => r.id === b.route)?.color ?? "#5b6478"),
      stroked: true, getLineColor: [255, 255, 255], lineWidthMinPixels: 3, billboard: true, pickable: true, parameters: { depthCompare: "always" }, transitions: { getPosition: 1500 },
    }),
    new TextLayer<Building>({
      id: "names", data: LANDMARKS.map((id) => campus.buildings.find((b) => b.id === id)!).filter(Boolean), getPosition: (b) => [b.lon, b.lat, 26], getText: (b) => SHORT[b.id] ?? b.name,
      getSize: 13, fontFamily: "Libre Franklin Variable, sans-serif", fontWeight: 600, getColor: sun > 0.5 ? [28, 34, 50] : [255, 255, 255], outlineColor: [...tone(GROUND), 255], outlineWidth: 4, fontSettings: { sdf: true, fontSize: 96, buffer: 12 },
      visible: view.zoom > 14 && !places.length, updateTriggers: { getColor: sun }, parameters: { depthCompare: "always" },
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
      layers={list} effects={effects} getTooltip={tooltip} style={{ background: `rgb(${tone(GROUND)})` }}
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
