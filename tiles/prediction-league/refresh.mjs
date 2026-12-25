#!/usr/bin/env node
// Refresh script of "Prediction league". When the tile follows a football league, it fetches that
// league's fixtures and results from OpenLigaDB (no key; the data is made by volunteers and licensed
// under ODbL 1.0, which the page names) and stores them as "feed" in the tile's data. It touches
// nothing else there: guesses, own events and results belong to the people.
//
//   ./refresh.mjs                                fetch what is due and store it
//   ./refresh.mjs --print <league> <since day>   fetch a league, print the feed, store nothing
//
// It runs every 15 minutes and mostly does nothing: the whole season is fetched twice a day, and in
// between only the round of a match that should be over and has no result yet. OpenLigaDB asks for
// that restraint. On any failure it stores nothing and exits 1, so the tile keeps what it had.

import { execFileSync } from 'node:child_process';
import { realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const API = 'https://api.openligadb.de/getmatchdata';
/** The leagues the page offers; nothing else from the data gets into an address. */
export const LEAGUES = ['bl1', 'bl2', 'bl3', 'ffb1', 'dfb', 'pl', 'ucl'];
const HOUR = 3600_000;
const FULL_EVERY = 12 * HOUR;
/** A match is over about 1 h 45 min after it starts; a result that is not there after 8 h comes with the next full fetch. */
const OVER_AFTER = 1.75 * HOUR;
const LATE_AFTER = 8 * HOUR;
const MAX_EVENTS = 400;

const WIDGET = path.basename(path.dirname(fileURLToPath(import.meta.url)));
const BOARD_CLI = fileURLToPath(new URL('../../bin/board', import.meta.url));

/** The league to follow and the day it began, or null. */
export function followOf(data) {
  const f = data?.follow;
  return f && LEAGUES.includes(f.league) && Number.isFinite(Date.parse(f.since)) ? { league: f.league, since: f.since } : null;
}
/** A season is named by the year it starts in; the new one's fixtures are there from July. */
export function seasonOf(since) {
  const d = new Date(since);
  return d.getUTCMonth() >= 6 ? d.getUTCFullYear() : d.getUTCFullYear() - 1;
}

const text = (v, max) => (typeof v === 'string' ? v.replace(/[\p{Cc}\p{Cf}]/gu, ' ').trim().slice(0, max) : '');
/** The short name where it reads like one ("Bayern"), not where it is a code ("scst"). */
const teamOf = (t) => {
  const short = text(t?.shortName, 40);
  return /^[\p{Lu}\d].*\p{Ll}/u.test(short) ? short : text(t?.teamName, 40) || short;
};
const isScore = (n) => Number.isInteger(n) && n >= 0 && n <= 99;

/** One match of the answer as an event of the tile, or null when it lacks what the tile needs. */
export function toEvent(m) {
  const start = Date.parse(m?.matchDateTimeUTC);
  const home = teamOf(m?.team1);
  const away = teamOf(m?.team2);
  if (!Number.isInteger(m?.matchID) || !Number.isFinite(start) || !home || !away) return null;
  // The score after 90 minutes, as football guesses are counted: extra time and penalties are results of their own.
  const end = m.matchIsFinished === true && Array.isArray(m.matchResults) ? m.matchResults.find((r) => r?.resultTypeID === 2) : null;
  const score = end && isScore(end.pointsTeam1) && isScore(end.pointsTeam2) ? [end.pointsTeam1, end.pointsTeam2] : null;
  const round = m.group?.groupOrderID;
  return {
    id: `o${m.matchID}`, home, away, start: new Date(start).toISOString(),
    ...(Number.isInteger(round) ? { round } : {}),
    ...(text(m.group?.groupName, 40) ? { label: text(m.group.groupName, 40) } : {}),
    ...(score ? { result: score } : {}),
  };
}

async function fetchMatches(address) {
  const res = await fetch(address, { headers: { accept: 'application/json', 'user-agent': 'prediction-league-tile/1' }, signal: AbortSignal.timeout(30_000) });
  if (!res.ok) throw new Error(`OpenLigaDB answered ${res.status}`);
  const body = await res.json();
  if (!Array.isArray(body)) throw new Error('OpenLigaDB sent something else than a list of matches');
  return body.map(toEvent).filter(Boolean);
}

const sameFeed = (feed, follow) => Boolean(feed) && feed.league === follow.league && feed.since === follow.since && Array.isArray(feed.events);

/** What to fetch now: "full", a list of rounds, or nothing (null). */
export function due(data, now = Date.now()) {
  const follow = followOf(data);
  if (!follow) return null;
  const feed = data.feed;
  if (!sameFeed(feed, follow) || !(now - Date.parse(feed.full) < FULL_EVERY)) return 'full';
  const waiting = feed.events.filter((e) => !e.result && now - Date.parse(e.start) > OVER_AFTER && now - Date.parse(e.start) < LATE_AFTER);
  const rounds = [...new Set(waiting.map((e) => e.round).filter(Number.isInteger))].slice(0, 3);
  return rounds.length ? rounds : null;
}

/** The new feed, or null when there is nothing to store. */
export async function build(data, { get = fetchMatches, now = Date.now() } = {}) {
  const what = due(data, now);
  if (!what) return null;
  const follow = followOf(data);
  const address = `${API}/${follow.league}/${seasonOf(follow.since)}`;
  const before = sameFeed(data.feed, follow) ? data.feed : null;
  if (what === 'full') {
    const events = (await get(address)).filter((e) => Date.parse(e.start) >= Date.parse(follow.since))
      .sort((a, b) => a.start.localeCompare(b.start) || a.id.localeCompare(b.id)).slice(0, MAX_EVENTS);
    if (!events.length && before?.events.length) throw new Error('OpenLigaDB has no matches of this league any more; the ones before stay');
    return { ...follow, season: seasonOf(follow.since), full: new Date(now).toISOString(), events };
  }
  const fresh = new Map();
  for (const round of what) for (const e of await get(`${address}/${round}`)) fresh.set(e.id, e);
  const events = before.events.map((e) => fresh.get(e.id) ?? e);
  return JSON.stringify(events) === JSON.stringify(before.events) ? null : { ...before, events };
}

const boardSet = (json) => execFileSync(process.execPath, [BOARD_CLI, 'data', 'set', WIDGET, '-'], { input: json, stdio: ['pipe', 'inherit', 'inherit'] });
const boardGet = () => JSON.parse(execFileSync(process.execPath, [BOARD_CLI, 'data', 'get', WIDGET], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));

export async function refresh({ get = boardGet, set = boardSet, ...how } = {}) {
  const feed = await build(get(), how);
  if (!feed) return false;
  // Somebody may have typed a result or a guess meanwhile: the feed goes into what is there now.
  const latest = get();
  const follow = followOf(latest);
  if (!follow || !sameFeed(feed, follow)) return false;
  set(JSON.stringify({ ...latest, feed }));
  return true;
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
      const feed = await build({ follow: { league: process.argv[3], since: process.argv[4] } });
      if (!feed) throw new Error(`give a league (${LEAGUES.join(', ')}) and a day`);
      console.log(JSON.stringify(feed, null, 2));
    } else {
      // Not everybody's tile at the same second.
      if (due(boardGet())) await new Promise((r) => setTimeout(r, Math.random() * 8000));
      await refresh();
    }
  } catch (err) {
    console.error(`${WIDGET}: ${err.status !== undefined ? 'bin/board could not read or store the data (see above)' : err.message}`);
    process.exit(1);
  }
}
