#!/usr/bin/env python3
# Refresh-Skript für das Garmin-Lauf-Coach-Widget auf Basis des PyPI-Pakets `thresy` (manual/package-tiles.md).
# Läuft als eigener Projekt-User (`project: "thresy"`), mit den Befehlen von `thresy` zuerst auf PATH:
# Migrationen, ein inkrementeller Sync innerhalb des Budgets, dann Lesen der stabilen Views (`runs`, `wellness`,
# `shoes`) ohne persönliche Spalten (`name`, `location`, `fit_path`, `raw`, `notes`).
#
# Zugangsdaten und Session-Tokens werden ausschließlich als Secret (`THRESY_GARMIN_SESSION`) gehalten, niemals
# im Dateiraum, in der Datenbank, in den Widget-Daten oder in Logs.

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

# ---- Einstellungen aus thresy/contract.toml ----------------------------------------------------------

SIGNIN_ENV = ['COACH_GARMIN_EMAIL', 'COACH_GARMIN_PASSWORD']
TOKEN_DIR_ENV = 'COACH_GARMIN_TOKEN_DIR'
PERSISTENT = ['garmin_tokens.json']
SESSION_SECRET = 'THRESY_GARMIN_SESSION'
DATABASE_ENV = 'COACH_DATABASE_URL'
DATA_DIR_ENV = 'COACH_DATA_DIR'
# Zeitzone bei Bedarf anpassen (IANA-Name, z. B. Europe/Berlin)
EXTRA_ENV = {'COACH_NO_DOTENV': '1', 'COACH_TZ': 'Europe/Berlin'}

MIGRATE = ['coach', 'db', 'migrate', '--json']
LOGIN_START = ['coach', 'sync', 'login', '--json']
LOGIN_CODE = ['coach', 'sync', 'login', '--code', '-', '--json']
SYNC_ONCE = ['coach', 'sync', 'once', '--budget-s', '25', '--json']
JOBS = {'import': ['coach', 'sync', 'backfill', '--since', '{since}', '--json']}


def fill(answer):
    """Füllt die Platzhalter des Jobs aus BOARD_JOB_INPUT (gewählte Anzahl Tage zurück)."""
    if answer is None:
        raise Failed('Der Import hat keinen Zeitraum erhalten (BOARD_JOB_INPUT): bitte auf der Kachel starten')
    if not answer.isdigit() or not 1 <= int(answer) <= 36500:
        raise Failed(f'Ungültiger Zeitraum {answer[:20]!r} (erwartet Anzahl Tage in BOARD_JOB_INPUT)')
    return {'since': (date.today() - timedelta(days=int(answer))).isoformat()}

CODE_PATTERN = r'^[0-9]{6}$'
CODE_LABEL = '6-stelliger Garmin-Bestätigungscode'
SYNC_BUDGET_S, SYNC_OVERRUN_S = 25, 10

OK = 0
CODE_NEEDED = 3
NOT_FINISHED = 3
SIGNIN_NEEDED = 4
BUSY = 5
RATE_LIMITED = 75

STEP_SIGNIN = 'signin'
STEP_JOBS = {'import': 'import'}

# ---- Board-Anbindung ---------------------------------------------------------------------------------

HERE = Path(__file__).resolve().parent
WIDGET = HERE.name
BOARD = str(HERE.parent.parent / 'bin' / 'board')
SECRET_MAX_BYTES = 8 * 1024
REFRESH_S, MIGRATE_S, READ_S, BOARD_S = 60, 10, 5, 5

signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))


class Failed(Exception):
    """Eigene kurze Meldung dieses Skripts – niemals Programmausgaben."""


def board(*args, value=None):
    result = subprocess.run(['node', BOARD, *args], input=value, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise Failed(f'bin/board {args[0]} {args[1]} fehlgeschlagen (Exit {result.returncode})')
    return result.stdout


def read_data():
    try:
        return json.loads(board('data', 'get', WIDGET))
    except (Failed, ValueError):
        return None


def steps_done(data):
    setup = data.get('setup') if isinstance(data, dict) else None
    if not isinstance(setup, dict) or not all(value is True for value in setup.values()):
        return {}
    return dict(setup)


def mark(step, done=True):
    data = read_data()
    data = data if isinstance(data, dict) else {}
    setup = steps_done(data)
    if done:
        setup[step] = True
    else:
        setup.pop(step, None)
    data['setup'] = setup
    board('data', 'set', WIDGET, '-', value=json.dumps(data))


# ---- Privates Token-Verzeichnis als Secret -----------------------------------------------------------


def pack(folder):
    files = {}
    for name in PERSISTENT:
        path = folder / name
        if path.is_file() and not path.is_symlink():
            files[name] = base64.b64encode(path.read_bytes()).decode('ascii')
    return json.dumps({'v': 1, 'files': files}, separators=(',', ':'), sort_keys=True) if files else ''


def unpack(value, folder):
    try:
        files = json.loads(value)['files']
    except (ValueError, KeyError, TypeError):
        return
    if not isinstance(files, dict):
        return
    for name in PERSISTENT:
        content = files.get(name)
        if not isinstance(content, str):
            continue
        try:
            (folder / name).write_bytes(base64.b64decode(content, validate=True))
        except ValueError:
            continue
        (folder / name).chmod(0o600)


class Run:
    def __init__(self, signin=False):
        self.signin = signin
        self.signed_out = False
        self.private = Path(tempfile.mkdtemp(prefix='run-'))
        self.tokens = self.private / 'tokens'
        self.tokens.mkdir(mode=0o700)
        self.env = {**os.environ, **EXTRA_ENV}
        self.before = '' if signin else self.env.get(SESSION_SECRET, '')
        for name in [SESSION_SECRET, *SIGNIN_ENV]:
            self.env.pop(name, None)
        if signin:
            self.env.update({name: os.environ[name] for name in SIGNIN_ENV if os.environ.get(name)})
        else:
            unpack(self.before, self.tokens)
            self.env[DATA_DIR_ENV] = str(files_folder())
        self.env[TOKEN_DIR_ENV] = str(self.tokens)
        self.env[DATABASE_ENV] = database_address()

    def __enter__(self):
        return self

    def __exit__(self, failure, *_):
        try:
            if not self.signin and not self.signed_out:
                self.keep()
        except Failed:
            if failure is None:
                raise
        finally:
            shutil.rmtree(self.private, ignore_errors=True)

    def command(self, argv, timeout, fill=None, stdin=None):
        argv = [part.format_map(fill) for part in argv] if fill else argv
        given = {'input': stdin} if stdin is not None else {'stdin': subprocess.DEVNULL}
        try:
            return subprocess.run(
                argv,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=max(1, timeout),
                **given,
            ).returncode
        except FileNotFoundError:
            raise Failed(f'Befehl {argv[0]} nicht gefunden: ist das Projekt thresy eingerichtet?') from None
        except subprocess.TimeoutExpired:
            raise Failed(f'{argv[0]} hat länger als {int(timeout)} Sekunden gedauert') from None

    def migrate(self, timeout=60):
        if self.command(MIGRATE, timeout) != OK:
            raise Failed('Datenbank-Migration von thresy fehlgeschlagen')

    def keep(self):
        now = pack(self.tokens)
        if now and now != self.before:
            if len(now.encode('utf-8')) > SECRET_MAX_BYTES:
                raise Failed('Garmin-Session ist größer als das Secret-Limit (8 KB)')
            board('secret', 'update', SESSION_SECRET, value=now)
        return bool(now)


def database_address():
    host = os.environ.get('PGHOST', '/run/board/db').replace('/', '%2F')
    database = os.environ.get('PGDATABASE', 'board')
    schema = os.environ.get('PROJECT_SCHEMA', 'public')
    return f'postgresql:///{database}?host={host}&options=-csearch_path%3D{schema}%2Cpublic'


def files_folder():
    folder = Path(os.environ.get('BOARD_FILES', '/files')) / WIDGET
    folder.mkdir(mode=0o2770, exist_ok=True)
    return folder


def _f(val, digits=1):
    if val is None:
        return None
    return round(float(val), digits)


def _i(val):
    if val is None:
        return None
    return int(round(float(val)))


def shown():
    """Liest zusammengefasste Daten aus den stabilen Thresy-Views ohne persönliche Spalten."""
    try:
        import psycopg

        with psycopg.connect(connect_timeout=READ_S) as db:
            night_row = db.execute("""
                SELECT
                    to_char(wake_date, 'YYYY-MM-DD'),
                    sleep_h, sleep_s, sleep_score,
                    deep_s, rem_s, light_s, awake_s,
                    hrv_night_avg, hrv_weekly_avg, hrv_status,
                    hrv_balanced_low, hrv_balanced_high,
                    resting_hr, steps, stress_avg, body_battery_charged
                FROM wellness
                WHERE sleep_s IS NOT NULL OR hrv_night_avg IS NOT NULL OR resting_hr IS NOT NULL
                ORDER BY wake_date DESC
                LIMIT 1
            """).fetchone()

            wellness_rows = db.execute("""
                SELECT
                    to_char(wake_date, 'YYYY-MM-DD'),
                    sleep_h, sleep_score,
                    hrv_night_avg, hrv_balanced_low, hrv_balanced_high,
                    resting_hr, steps
                FROM wellness
                WHERE wake_date >= current_date - 27
                ORDER BY wake_date ASC
            """).fetchall()

            run_rows = db.execute("""
                SELECT
                    id,
                    to_char(local_date, 'YYYY-MM-DD'),
                    type,
                    distance_km,
                    coalesce(moving_s, duration_s),
                    pace_s_per_km,
                    pace,
                    avg_hr,
                    max_hr,
                    elev_gain_m,
                    avg_cadence_spm,
                    vo2max,
                    training_load
                FROM runs
                ORDER BY local_date DESC, start_utc DESC NULLS LAST
                LIMIT 20
            """).fetchall()

            week_rows = db.execute("""
                SELECT
                    to_char(date_trunc('week', local_date)::date, 'YYYY-MM-DD') AS wk,
                    coalesce(sum(distance_km), 0),
                    count(*),
                    coalesce(sum(elev_gain_m), 0)
                FROM runs
                WHERE local_date >= date_trunc('week', current_date)::date - interval '11 weeks'
                GROUP BY 1
                ORDER BY 1 ASC
            """).fetchall()

            recent_row = db.execute("""
                SELECT
                    coalesce(sum(distance_km) FILTER (WHERE local_date >= date_trunc('week', current_date)::date), 0),
                    count(*) FILTER (WHERE local_date >= date_trunc('week', current_date)::date),
                    coalesce(sum(distance_km) FILTER (WHERE local_date >= current_date - 6), 0),
                    count(*) FILTER (WHERE local_date >= current_date - 6)
                FROM runs
                WHERE local_date >= current_date - 14
            """).fetchone()

            year_rows = db.execute("""
                SELECT
                    extract(year FROM local_date)::int AS yr,
                    coalesce(sum(distance_km), 0),
                    coalesce(sum(distance_km) FILTER (
                        WHERE (extract(month FROM local_date)::int * 100 + extract(day FROM local_date)::int)
                           <= (extract(month FROM current_date)::int * 100 + extract(day FROM current_date)::int)
                    ), 0),
                    count(*),
                    coalesce(max(distance_km), 0)
                FROM runs
                WHERE local_date IS NOT NULL
                GROUP BY 1
                ORDER BY 1 DESC
                LIMIT 5
            """).fetchall()

            month_rows = db.execute("""
                SELECT
                    extract(year FROM local_date)::int AS yr,
                    extract(month FROM local_date)::int AS mo,
                    coalesce(sum(distance_km), 0)
                FROM runs
                WHERE local_date IS NOT NULL
                  AND extract(year FROM local_date)::int >= extract(year FROM current_date)::int - 4
                GROUP BY 1, 2
                ORDER BY 1 DESC, 2 ASC
            """).fetchall()

            shoe_rows = db.execute("""
                SELECT
                    coalesce(nullif(trim(coalesce(brand, '') || ' ' || coalesce(model, '')), ''), name, 'Laufschuh'),
                    coalesce(lower(status), 'active'),
                    to_char(first_use_date, 'YYYY-MM-DD'),
                    coalesce(total_distance_km, 0),
                    max_distance_km,
                    coalesce(total_activities, 0)
                FROM shoes
                ORDER BY
                    CASE WHEN lower(coalesce(status, 'active')) IN ('active', 'aktiv') THEN 0 ELSE 1 END,
                    coalesce(total_distance_km, 0) DESC
                LIMIT 24
            """).fetchall()
    except Exception:  # noqa: BLE001
        raise Failed('Die Views von thresy konnten nicht gelesen werden') from None

    # Fill 12 contiguous ISO weeks so gaps show as 0 km
    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    week_map = {wk: (_f(km, 1) or 0.0, int(cnt), _i(elev) or 0) for wk, km, cnt, elev in week_rows}
    weeks = []
    for i in range(11, -1, -1):
        wk_date = (this_monday - timedelta(weeks=i)).isoformat()
        km, cnt, elev = week_map.get(wk_date, (0.0, 0, 0))
        weeks.append({'weekStart': wk_date, 'km': km, 'runs': cnt, 'elevM': elev})

    # Monthly map per year for cumulative curves
    months_by_year = {}
    for yr, mo, km in month_rows:
        arr = months_by_year.setdefault(int(yr), [0.0] * 12)
        if 1 <= int(mo) <= 12:
            arr[int(mo) - 1] = _f(km, 1) or 0.0

    years = []
    for yr, total_km, ytd_km, cnt, max_km in year_rows:
        y = int(yr)
        tot = _f(total_km, 1) or 0.0
        n = int(cnt)
        years.append({
            'year': y,
            'totalKm': tot,
            'ytdKm': _f(ytd_km, 1) or 0.0,
            'runs': n,
            'avgKm': _f(tot / n, 1) if n > 0 else 0.0,
            'longestKm': _f(max_km, 1) or 0.0,
            'months': months_by_year.get(y, [0.0] * 12),
        })

    cur_year = today.year
    cur_year_entry = next((y for y in years if y['year'] == cur_year), None)
    prev_year_entry = next((y for y in years if y['year'] == cur_year - 1), None)

    summary = {
        'year': cur_year,
        'yearKm': cur_year_entry['totalKm'] if cur_year_entry else 0.0,
        'yearRuns': cur_year_entry['runs'] if cur_year_entry else 0,
        'prevYear': cur_year - 1,
        'prevYtdKm': prev_year_entry['ytdKm'] if prev_year_entry else None,
        'weekKm': _f(recent_row[0], 1) if recent_row else 0.0,
        'weekRuns': int(recent_row[1]) if recent_row else 0,
        'last7Km': _f(recent_row[2], 1) if recent_row else 0.0,
        'last7Runs': int(recent_row[3]) if recent_row else 0,
    }

    night = None
    if night_row:
        night = {
            'date': night_row[0],
            'sleepH': _f(night_row[1], 2),
            'sleepS': _i(night_row[2]),
            'sleepScore': _i(night_row[3]),
            'deepS': _i(night_row[4]),
            'remS': _i(night_row[5]),
            'lightS': _i(night_row[6]),
            'awakeS': _i(night_row[7]),
            'hrvNight': _i(night_row[8]),
            'hrvWeekly': _i(night_row[9]),
            'hrvStatus': str(night_row[10]) if night_row[10] else None,
            'hrvLow': _i(night_row[11]),
            'hrvHigh': _i(night_row[12]),
            'restingHr': _i(night_row[13]),
            'steps': _i(night_row[14]),
            'stressAvg': _i(night_row[15]),
            'bodyBatteryCharged': _i(night_row[16]),
        }

    runs = [
        {
            'id': int(r[0]),
            'date': r[1],
            'type': str(r[2] or 'running'),
            'km': _f(r[3], 2),
            'movingS': _i(r[4]),
            'paceS': _i(r[5]),
            'pace': str(r[6]) if r[6] else None,
            'avgHr': _i(r[7]),
            'maxHr': _i(r[8]),
            'elevM': _i(r[9]),
            'cadence': _i(r[10]),
            'vo2max': _f(r[11], 1),
            'load': _i(r[12]),
        }
        for r in run_rows
    ]

    wellness28 = [
        {
            'date': w[0],
            'sleepH': _f(w[1], 2),
            'sleepScore': _i(w[2]),
            'hrv': _i(w[3]),
            'hrvLow': _i(w[4]),
            'hrvHigh': _i(w[5]),
            'rhr': _i(w[6]),
            'steps': _i(w[7]),
        }
        for w in wellness_rows
    ]

    shoes = [
        {
            'label': str(s[0]),
            'status': 'active' if str(s[1]) in ('active', 'aktiv') else 'retired',
            'firstUse': s[2],
            'km': _f(s[3], 1) or 0.0,
            'maxKm': _f(s[4], 0),
            'runs': int(s[5]),
        }
        for s in shoe_rows
    ]

    return {
        'updatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'summary': summary,
        'night': night,
        'runs': runs,
        'weeks': weeks,
        'wellness28': wellness28,
        'shoes': shoes,
        'years': years,
    }


def main():
    if MIGRATE_S + SYNC_BUDGET_S + SYNC_OVERRUN_S + READ_S + BOARD_S > REFRESH_S - 5:
        raise Failed(f'Sync-Budget ({SYNC_BUDGET_S} + {SYNC_OVERRUN_S} s) passt nicht in einen Refresh')
    if not os.environ.get(SESSION_SECRET):
        return
    with Run() as run:
        run.migrate(MIGRATE_S)
        answer = run.command(SYNC_ONCE, SYNC_BUDGET_S + SYNC_OVERRUN_S)
        if answer == SIGNIN_NEEDED:
            run.signed_out = True
            mark(STEP_SIGNIN, False)
            raise Failed('Garmin verlangt eine neue Anmeldung: bitte auf der Kachel erneut anmelden')
        if answer in (BUSY, RATE_LIMITED):
            print(f'{WIDGET}: Garmin ist gerade beschäftigt oder limitiert Anfragen; Daten bleiben erhalten', file=sys.stderr)
            return
        if answer != OK:
            raise Failed('Ein Sync-Durchlauf von thresy ist fehlgeschlagen')
        data = shown()
        data['setup'] = steps_done(read_data())
        board('data', 'set', WIDGET, '-', value=json.dumps(data))


if __name__ == '__main__':
    try:
        main()
    except Failed as failure:
        print(f'{WIDGET} Refresh fehlgeschlagen: {failure}', file=sys.stderr)
        sys.exit(1)
