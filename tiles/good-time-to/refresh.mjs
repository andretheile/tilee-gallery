#!/usr/bin/env node
// Refresh script of "Good time to…". Fetches the forecast for the tile's place from Open-Meteo (no
// key; free for non-commercial use, data under CC BY 4.0), judges every hour from 6 to 22 of today
// and the next two days for each activity, and stores the result as the tile's data. It also says
// one line in the board's Today row when today has a good time for laundry or a run.
//
//   ./refresh.mjs                   fetch, judge, store, say the line
//   ./refresh.mjs --print [place]   fetch and judge for a place, print it, store nothing
//
// The place is typed into the tile, which keeps it in its data as "wish"; this script reads it from
// there. On any failure it stores nothing and exits 1, so the tile keeps the last good forecast.

import { execFileSync } from 'node:child_process';
import { realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Shown until someone types a place into the tile.
const DEFAULT_PLACE = { for: null, name: 'Berlin', region: null, latitude: 52.52, longitude: 13.405 };

// Hours of the day that are judged: from 6:00 up to 22:00.
const FIRST_HOUR = 6;
const END_HOUR = 22;
const DAYS = 3;
const HOUR_MS = 3600_000;

// How many hours in a row an activity needs, and how many must be left for it to be worth starting.
export const NEEDS = { laundry: { hours: 3, left: 2 }, run: { hours: 1, left: 0.5 }, air: { hours: 1, left: 0 } };

const LANGUAGE = process.env.BOARD_LANGUAGE === 'de' ? 'de' : 'en';
const TODAY_LINE = {
  en: { laundry: 'Good for drying laundry outside: {from} to {until}', run: 'Good for a run: {from} to {until}' },
  de: { laundry: 'Gut zum Wäschetrocknen draußen: {from} bis {until}', run: 'Gut zum Laufen: {from} bis {until}' },
};

const WIDGET = path.basename(path.dirname(fileURLToPath(import.meta.url)));
const BOARD_CLI = fileURLToPath(new URL('../../bin/board', import.meta.url));

// ---------------------------------------------------------------- the rules of thumb

const GOOD = 2;
const FAIR = 1;
const NO = 0;
const THUNDER = new Set([95, 96, 99]);
const SNOW = new Set([71, 73, 75, 77, 85, 86]);
const FREEZING = new Set([56, 57, 66, 67]);
const known = (...values) => values.every((v) => typeof v === 'number' && Number.isFinite(v));

/** The first reason that holds decides; an hour without one is good. */
const judge = (...rules) => {
  for (const [holds, level, why] of rules) if (holds) return [level, why];
  return [GOOD, null];
};

/** How fast laundry dries: how much water the air can still take (kPa), helped by wind (km/h). */
export function drying(temperature, humidity, wind) {
  const full = 0.6108 * Math.exp((17.27 * temperature) / (temperature + 237.3));
  return full * (1 - humidity / 100) * (1 + Math.min(wind, 30) / 20);
}

/**
 * One hour of weather, judged for each activity: [level, why]. Level 2 is good, 1 fair, 0 no; null
 * when the forecast lacks what the rule needs. `why` names what speaks against it.
 */
export function judgeHour(h) {
  // Without a chance of rain, the amount alone decides.
  const chance = known(h.chance) ? h.chance : known(h.rain) ? (h.rain > 0 ? 100 : 0) : null;
  const rain = known(h.rain) ? h.rain : 0;
  const gusts = known(h.gusts) ? h.gusts : 0;
  const unknown = [null, 'unknown'];
  const storm = THUNDER.has(h.code);
  const snow = SNOW.has(h.code);

  const dry = known(h.temperature, h.humidity, h.wind) ? drying(h.temperature, h.humidity, h.wind) : null;
  const laundry = !known(dry, chance) || typeof h.day !== 'boolean' ? unknown : judge(
    [storm, NO, 'storm'],
    [snow, NO, 'snow'],
    [chance >= 40 || rain >= 0.2, NO, 'rain'],
    [gusts >= 55, NO, 'wind'],
    [!h.day, NO, 'dark'],
    [dry < 0.4, NO, 'damp'],
    [chance >= 20, FAIR, 'maybeRain'],
    [dry < 0.8, FAIR, 'slow'],
  );

  const run = !known(h.temperature, h.feels, chance) || typeof h.day !== 'boolean' ? unknown : judge(
    [storm, NO, 'storm'],
    [FREEZING.has(h.code) || (h.temperature <= 1 && rain > 0 && !snow), NO, 'ice'],
    [chance >= 70 || rain >= 1, NO, 'rain'],
    [gusts >= 60, NO, 'wind'],
    [h.feels >= 28, NO, 'hot'],
    [h.feels <= -10, NO, 'cold'],
    [snow, FAIR, 'snow'],
    [chance >= 35 || rain >= 0.2, FAIR, 'maybeRain'],
    [known(h.uv) && h.uv >= 7, FAIR, 'sun'],
    [h.feels >= 22, FAIR, 'warm'],
    [h.feels <= 0, FAIR, 'chilly'],
    [gusts >= 45, FAIR, 'windy'],
    [!h.day, FAIR, 'dark'],
  );

  // Airing dries the flat only while the air outside holds less water than the air inside: at 21
  // degrees and 50 % humidity inside, that is a dew point outside below about 10 degrees.
  const air = !known(h.temperature, h.dew, chance) ? unknown : judge(
    [storm, NO, 'storm'],
    [gusts >= 60, NO, 'wind'],
    [h.temperature >= 26, NO, 'hot'],
    [h.dew >= 15, NO, 'muggy'],
    [chance >= 60 && gusts >= 40, FAIR, 'drivingRain'],
    [h.temperature >= 23, FAIR, 'warm'],
    [h.dew >= 10, FAIR, 'humid'],
  );

  return { laundry, run, air };
}

/**
 * Per activity the times to do it, day by day: first the good hours in a row, then the fair ones,
 * which take in the good hours beside them. Hours are neighbours when one starts as the other ends.
 */
export function timesOf(hours) {
  const times = [];
  for (const [what, need] of Object.entries(NEEDS)) {
    for (const date of [...new Set(hours.map((h) => h.date))]) {
      const day = hours.filter((h) => h.date === date);
      for (const level of [GOOD, FAIR]) {
        const runs = [];
        for (const h of day) {
          if (h[what][0] === null || h[what][0] < level) continue;
          const last = runs.at(-1);
          if (last && Date.parse(last.at(-1).time) + HOUR_MS === Date.parse(h.time)) last.push(h);
          else runs.push([h]);
        }
        const found = runs.filter((r) => r.length >= need.hours).map((r) => {
          const felt = r.map((h) => (what === 'run' ? h.feels : h.temperature));
          return {
            what, date, level,
            from: r[0].time,
            until: new Date(Date.parse(r.at(-1).time) + HOUR_MS).toISOString(),
            left: need.left,
            low: Math.min(...felt),
            high: Math.max(...felt),
          };
        });
        times.push(...found.filter((t) => !times.some((o) => o.what === what && o.from === t.from && o.until === t.until)));
      }
    }
  }
  return times;
}

// ---------------------------------------------------------------- Open-Meteo

async function ask(address, params) {
  const res = await fetch(`${address}?${new URLSearchParams(params)}`, { signal: AbortSignal.timeout(20_000) });
  if (res.status === 429) throw new Error('Open-Meteo takes no more requests from this address for now (its limit is reached); the next refresh tries again');
  if (!res.ok) throw new Error(`Open-Meteo answered ${res.status}`);
  const answer = await res.json().catch(() => null);
  if (answer === null || typeof answer !== 'object') throw new Error('Open-Meteo answered something that is not JSON');
  // Its limits also come as an answer with an error in it.
  if (answer.error) throw new Error(`Open-Meteo: ${String(answer.reason ?? 'unknown error').slice(0, 200)}`);
  return answer;
}

/** The best match for "Graz" or "Neustadt, Austria": what follows a comma picks among places of one name. */
export function pickPlace(wish, results) {
  const [, ...rest] = wish.split(',').map((part) => part.trim().toLowerCase()).filter(Boolean);
  const found = (Array.isArray(results) ? results : []).filter((r) => r && typeof r.name === 'string' && known(r.latitude, r.longitude));
  const fits = found.filter((r) => {
    const about = [r.admin1, r.admin2, r.admin3, r.country, r.country_code].filter(Boolean).map((s) => String(s).toLowerCase());
    return rest.every((part) => about.some((s) => s === part || (part.length > 2 && s.includes(part))));
  });
  const best = fits[0];
  if (!best) return null;
  return {
    for: wish,
    name: best.name,
    region: [best.admin1, best.country].filter((s) => typeof s === 'string' && s && s !== best.name).join(', ') || null,
    latitude: best.latitude,
    longitude: best.longitude,
  };
}

async function findPlace(wish) {
  const name = wish.split(',')[0].trim();
  if (name.length < 2) return null;
  // "Graz, Österreich" matches only among German names, "Graz, Austria" only among English ones.
  for (const language of LANGUAGE === 'de' ? ['de', 'en'] : ['en', 'de']) {
    const answer = await ask('https://geocoding-api.open-meteo.com/v1/search', { name, count: '50', language, format: 'json' });
    const place = pickPlace(wish, answer.results);
    if (place) return place;
  }
  return null;
}

const fetchForecast = (place) => ask('https://api.open-meteo.com/v1/forecast', {
  latitude: String(place.latitude),
  longitude: String(place.longitude),
  hourly: 'temperature_2m,apparent_temperature,relative_humidity_2m,dew_point_2m,precipitation_probability,precipitation,weather_code,wind_speed_10m,wind_gusts_10m,uv_index,is_day',
  timezone: 'auto',
  timeformat: 'unixtime',
  forecast_days: String(DAYS),
});

/** The forecast's hours, judged. Throws when it holds no hour that can be judged. */
export function toForecast(api, now = Date.now()) {
  const raw = api?.hourly;
  if (!raw || !Array.isArray(raw.time) || typeof api.timezone !== 'string') throw new Error('The answer of Open-Meteo has no hourly forecast');
  const local = new Intl.DateTimeFormat('en-CA', { timeZone: api.timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23' });
  const value = (key, i) => (known(raw[key]?.[i]) ? raw[key][i] : null);
  const hours = [];
  raw.time.forEach((unix, i) => {
    if (!known(unix)) return;
    const parts = Object.fromEntries(local.formatToParts(new Date(unix * 1000)).map((p) => [p.type, p.value]));
    const hour = Number(parts.hour);
    if (hour < FIRST_HOUR || hour >= END_HOUR) return;
    const isDay = value('is_day', i);
    const weather = {
      temperature: value('temperature_2m', i),
      feels: value('apparent_temperature', i),
      humidity: value('relative_humidity_2m', i),
      dew: value('dew_point_2m', i),
      chance: value('precipitation_probability', i),
      rain: value('precipitation', i),
      code: value('weather_code', i),
      wind: value('wind_speed_10m', i),
      gusts: value('wind_gusts_10m', i),
      uv: value('uv_index', i),
      day: isDay === null ? null : isDay === 1,
    };
    hours.push({
      time: new Date(unix * 1000).toISOString(),
      date: `${parts.year}-${parts.month}-${parts.day}`,
      hour,
      temperature: weather.temperature,
      feels: weather.feels,
      ...judgeHour(weather),
    });
  });
  const judged = hours.some((h) => Object.keys(NEEDS).some((what) => h[what][0] !== null));
  if (!judged) throw new Error('The forecast of Open-Meteo has no usable hours');
  return { timezone: api.timezone, fetchedAt: new Date(now).toISOString(), hours, times: timesOf(hours) };
}

// ---------------------------------------------------------------- the line in Today

/** One line for Today: today's good time for laundry, else for a run, while there is time left for it. */
export function todayLine(forecast, now = Date.now(), lang = LANGUAGE) {
  const clock = new Intl.DateTimeFormat('en-GB', { timeZone: forecast.timezone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: forecast.timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(now));
  for (const what of ['laundry', 'run']) {
    for (const t of forecast.times) {
      const last = Date.parse(t.until) - t.left * HOUR_MS;
      if (t.what !== what || t.level !== GOOD || t.date !== today || last <= now) continue;
      const text = TODAY_LINE[lang][what]
        .replace('{from}', clock.format(new Date(t.from)))
        .replace('{until}', clock.format(new Date(t.until)));
      return { text, until: new Date(last).toISOString() };
    }
  }
  return null;
}

// ---------------------------------------------------------------- the tile's data

const boardSet = (args, input) => execFileSync(process.execPath, [BOARD_CLI, ...args], { input, stdio: ['pipe', 'inherit', 'inherit'] });
const boardGet = () => JSON.parse(execFileSync(process.execPath, [BOARD_CLI, 'data', 'get', WIDGET], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));

export const wishOf = (data) => (typeof data?.wish === 'string' && data.wish.trim() ? data.wish.trim().slice(0, 80) : null);
const isPlace = (p) => Boolean(p) && typeof p.name === 'string' && known(p.latitude, p.longitude);

/** The new data for a wish, from the data before. A place that is not found leaves the last one in use and says so. */
export async function build(before, { find = findPlace, forecast = fetchForecast, now = Date.now() } = {}) {
  const wish = wishOf(before);
  let place = isPlace(before?.place) ? before.place : DEFAULT_PLACE;
  let notFound = null;
  if (!wish) place = DEFAULT_PLACE;
  else if (place.for !== wish) {
    const found = await find(wish);
    if (found) place = found;
    else notFound = wish;
  }
  return { ...(wish ? { wish } : {}), ...(notFound ? { notFound } : {}), place, ...toForecast(await forecast(place), now) };
}

export async function refresh({ get = boardGet, set = boardSet, ...how } = {}) {
  let data = await build(get(), how);
  // Someone may have typed another place while the forecast was on its way: theirs counts.
  const latest = get();
  if (wishOf(latest) !== wishOf(data)) data = await build(latest, how);
  set(['data', 'set', WIDGET, '-'], JSON.stringify(data));
  const line = todayLine(data, how.now);
  set(['now', 'say', WIDGET, '-'], JSON.stringify(line ? [line] : []));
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
      const data = await build({ wish: process.argv[3] ?? '' });
      console.log(JSON.stringify({ data, today: todayLine(data) }, null, 2));
    } else await refresh();
  } catch (err) {
    console.error(`${WIDGET}: ${err.status ? 'bin/board could not read or store the data (see above)' : err.message}`);
    process.exit(1);
  }
}
