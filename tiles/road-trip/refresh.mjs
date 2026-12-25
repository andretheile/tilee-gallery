#!/usr/bin/env node
// Refresh script of "Road trip". It does two things the page cannot do, because a tile's page has no
// network:
//
//   - it looks up the stops and suggestions that were typed as a name only (Open-Meteo's place search:
//     no key, free for non-commercial use, places from GeoNames under CC BY 4.0);
//   - it asks for the road between two neighbouring stops: its line, length and driving time
//     (routing.openstreetmap.de, run by FOSSGIS e.V. on donations, data of OpenStreetMap, ODbL).
//
//   ./refresh.mjs                                fill in what is missing, store it
//   ./refresh.mjs --print 47.996,7.849 45.9,6.12   print the road between two points, store nothing
//
// Every answer is kept in the tile's data, so each road is asked for once, and a run with nothing
// missing sends nothing and stores nothing. The routing server allows one request a second from one
// connection, wants to know the application, and is not for heavy or commercial use:
// https://www.fossgis.de/arbeitsgruppen/osm-server/nutzungsbedingungen/
// Another OSRM server fits in ROUTER.

import { execFileSync } from 'node:child_process';
import { realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROUTER = 'https://routing.openstreetmap.de/routed-car/route/v1/driving/';
const PLACES = 'https://geocoding-api.open-meteo.com/v1/search';
const AGENT = 'tilee-road-trip-tile/1';
const PAUSE_MS = 1100;
// A run may take 60 seconds; what is left over waits for the next one.
const TIME_MS = 40_000;
const ANSWER_MS = 12_000;
// A point farther than this from any road (an island without a ferry, the open sea) has no road.
const OFF_ROAD_M = 25_000;
const MAX_POINTS = 90;

const WIDGET = path.basename(path.dirname(fileURLToPath(import.meta.url)));
const BOARD_CLI = fileURLToPath(new URL('../../bin/board', import.meta.url));

const isObject = (v) => Boolean(v) && typeof v === 'object' && !Array.isArray(v);
const number = (v) => typeof v === 'number' && Number.isFinite(v);
const list = (v) => (Array.isArray(v) ? v.filter(isObject) : []);
const placed = (s) => number(s.lat) && number(s.lon) && Math.abs(s.lat) <= 85 && Math.abs(s.lon) <= 180;
const nameOf = (s) => (typeof s.name === 'string' ? s.name.trim().slice(0, 60) : '');

/** The key a road is kept under. The page makes the same one. */
export const roadKey = (a, b) => [a, b].map((s) => `${s.lat.toFixed(3)},${s.lon.toFixed(3)}`).join('>');

/** What the data still lacks: names without a point, and roads between neighbours. */
export function missing(data) {
  const stops = list(data?.stops);
  const roads = isObject(data?.roads) ? data.roads : {};
  const names = [...new Set([...stops, ...list(data?.ideas)].filter((s) => !placed(s) && s.lost !== true).map(nameOf).filter(Boolean))];
  const legs = new Map();
  stops.forEach((b, i) => {
    const a = stops[i - 1];
    if (!a || !placed(a) || !placed(b)) return;
    const key = roadKey(a, b);
    const [from, to] = key.split('>');
    if (from !== to && !Object.hasOwn(roads, key)) legs.set(key, [a, b]);
  });
  return { names, legs };
}

// ---------------------------------------------------------------- the two services

async function ask(address) {
  const res = await fetch(address, { headers: { 'User-Agent': AGENT }, signal: AbortSignal.timeout(ANSWER_MS) });
  const host = new URL(address).host;
  const answer = await res.json().catch(() => null);
  // A router that finds no road says so with status 400 and a code.
  if (res.status === 400 && isObject(answer) && typeof answer.code === 'string') return answer;
  if (res.status === 429) throw new Error(`${host} takes no more requests for now; the next refresh tries again`);
  if (!res.ok || !isObject(answer)) throw new Error(`${host} answered ${res.status}${res.ok ? ' with something that is not JSON' : ''}`);
  return answer;
}

/** The best match for "Hallstatt" or "Neustadt, Austria": what follows a comma picks among places of one name. */
export function pickPlace(wish, results) {
  const [, ...rest] = wish.split(',').map((part) => part.trim().toLowerCase()).filter(Boolean);
  const best = list(results).filter((r) => number(r.latitude) && number(r.longitude)).find((r) => {
    const about = [r.admin1, r.admin2, r.admin3, r.country, r.country_code].filter(Boolean).map((s) => String(s).toLowerCase());
    return rest.every((part) => about.some((s) => s === part || (part.length > 2 && s.includes(part))));
  });
  return best && Math.abs(best.latitude) <= 85 ? { lat: Number(best.latitude.toFixed(3)), lon: Number(best.longitude.toFixed(3)) } : null;
}

export async function findPlace(wish, get = ask) {
  const name = wish.split(',')[0].trim();
  if (name.length < 2) return null;
  // "Graz, Österreich" matches only among German names, "Graz, Austria" only among English ones.
  for (const language of process.env.BOARD_LANGUAGE === 'de' ? ['de', 'en'] : ['en', 'de']) {
    const answer = await get(`${PLACES}?${new URLSearchParams({ name, count: '50', language, format: 'json' })}`);
    if (answer.error || answer.code) throw new Error('the place search of Open-Meteo refused the request');
    const place = pickPlace(wish, answer.results);
    if (place) return place;
  }
  return null;
}

/** An answer of the router as the page draws it: { km, min, line: [lat, lon, lat, lon, …] }, or { none: true } when it has none. */
export function toRoad(answer) {
  if (typeof answer.code === 'string' && answer.code !== 'Ok') return { none: true };
  const route = Array.isArray(answer.routes) ? answer.routes[0] : null;
  const points = route?.geometry?.coordinates;
  if (!route || !number(route.distance) || !number(route.duration) || !Array.isArray(points)) throw new Error('the router answered nothing usable');
  if (list(answer.waypoints).some((w) => w.distance > OFF_ROAD_M)) return { none: true };
  const step = Math.max(1, (points.length - 1) / (MAX_POINTS - 1));
  const line = [];
  for (let i = 0; i < points.length - 1; i += step) line.push(points[Math.round(i)]);
  line.push(points.at(-1));
  return {
    km: Math.round(route.distance / 100) / 10,
    min: Math.round(route.duration / 60),
    line: line.flatMap(([lon, lat]) => [Number(lat.toFixed(3)), Number(lon.toFixed(3))]),
  };
}

export async function findRoad(a, b, get = ask) {
  const points = [a, b].map((s) => `${s.lon.toFixed(3)},${s.lat.toFixed(3)}`).join(';');
  return toRoad(await get(`${ROUTER}${points}?overview=simplified&geometries=geojson&steps=false`));
}

// ---------------------------------------------------------------- the tile's data

/**
 * Asks for what is missing, one request after the other. A failure ends the asking and is handed back
 * with what was found until then, so that nothing found is lost and nobody is asked again at once.
 */
export async function collect(data, { place = findPlace, road = findRoad, pause = PAUSE_MS, time = TIME_MS } = {}) {
  const until = Date.now() + time;
  const found = { places: new Map(), roads: {}, error: null };
  const rest = () => new Promise((done) => { setTimeout(done, pause); });
  try {
    for (const name of missing(data).names) {
      if (Date.now() > until) return found;
      found.places.set(name, await place(name));
      await rest();
    }
    // The places just found make new neighbours.
    for (const [key, [a, b]] of missing(merge(data, found)).legs) {
      if (Date.now() > until) return found;
      found.roads[key] = await road(a, b);
      await rest();
    }
  } catch (error) {
    found.error = error;
  }
  return found;
}

/** The data with what was found, laid over the latest state. Roads no longer driven go. */
export function merge(data, found) {
  const fill = (s) => {
    if (!isObject(s) || placed(s) || s.lost === true || !found.places.has(nameOf(s))) return s;
    const at = found.places.get(nameOf(s));
    return at ? { ...s, ...at } : { ...s, lost: true };
  };
  const next = { ...data };
  for (const key of ['stops', 'ideas']) if (Array.isArray(data[key])) next[key] = data[key].map(fill);
  const stops = list(next.stops);
  const roads = { ...(isObject(data.roads) ? data.roads : {}), ...found.roads };
  const driven = new Set(stops.slice(1).flatMap((b, i) => (placed(stops[i]) && placed(b) ? [roadKey(stops[i], b)] : [])));
  next.roads = Object.fromEntries(Object.entries(roads).filter(([key]) => driven.has(key)));
  return next;
}

const boardGet = () => JSON.parse(execFileSync(process.execPath, [BOARD_CLI, 'data', 'get', WIDGET], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
const boardSet = (data) => execFileSync(process.execPath, [BOARD_CLI, 'data', 'set', WIDGET, '-'], { input: JSON.stringify(data), stdio: ['pipe', 'inherit', 'inherit'] });

export async function refresh({ get = boardGet, set = boardSet, ...how } = {}) {
  const before = get();
  if (!isObject(before)) return;
  const found = await collect(before, how);
  if (found.places.size || Object.keys(found.roads).length) {
    // Someone may have changed the trip meanwhile: what was found goes into the trip as it is now.
    const latest = get();
    if (isObject(latest)) set(merge(latest, found));
  }
  if (found.error) throw found.error;
}

const asCommand = (() => {
  try {
    return Boolean(process.argv[1]) && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url);
  } catch {
    return false;
  }
})();

if (asCommand) {
  try {
    if (process.argv[2] === '--print') {
      const [a, b] = process.argv.slice(3, 5).map((p) => { const [lat, lon] = p.split(',').map(Number); return { lat, lon }; });
      console.log(JSON.stringify(await findRoad(a, b)));
    } else await refresh();
  } catch (err) {
    console.error(`${WIDGET}: ${err.status ? 'bin/board could not read or store the data (see above)' : err.message}`);
    process.exit(1);
  }
}
