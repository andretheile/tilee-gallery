#!/usr/bin/env python3
# Jobs and shared runtime helpers for SavingsTracker (project: "savingstracker"):
# - `./job.py import`: resumable historical backfill with NDJSON progress (`savingstracker sync backfill`)
# - `./job.py sync`: full FinTS sync (`savingstracker sync once`)
# Credentials and FinTS session state stay exclusively in secrets — never in the database,
# file space, tile data or logs.

import base64
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib

SIGNIN_ENV = [
    'SAVINGSTRACKER_BANK_BLZ',
    'SAVINGSTRACKER_BANK_LOGIN',
    'SAVINGSTRACKER_BANK_PIN',
]
TOKEN_DIR_ENV = 'SAVINGSTRACKER_TOKEN_DIR'
PERSISTENT = ['fints_state.bin']
SESSION_SECRET = 'SAVINGSTRACKER_SESSION'
DATABASE_ENV = 'SAVINGSTRACKER_DATABASE_URL'
SCHEMA_ENV = 'SAVINGSTRACKER_DATABASE_SCHEMA'

MIGRATE = ['savingstracker', 'db', 'migrate', '--json']
LOGIN_START = ['savingstracker', 'sync', 'login', '--json']
LOGIN_CODE = ['savingstracker', 'sync', 'login', '--code', '-', '--json']
JOBS = {
    'import': ['savingstracker', 'sync', 'backfill', '--since', '{since}', '--json'],
    'sync': ['savingstracker', 'sync', 'once', '--json'],
}

CODE_PATTERN = r'^([0-9]{4,12}|OK|ok)$'

# [commands.exit_codes] from savingstracker/contract.toml
OK = 0
CODE_NEEDED = 3
NOT_FINISHED = 3
SIGNIN_NEEDED = 4
BUSY = 5
RATE_LIMITED = 75

STEP_SIGNIN = 'signin'
STEP_JOBS = {'import': 'import'}

HERE = Path(__file__).resolve().parent
WIDGET = HERE.name
BOARD = str(HERE.parent.parent / 'bin' / 'board')
SECRET_MAX_BYTES = 8 * 1024
READ_S = 5

NOTE = re.compile(r'^[\w .,:/()+-]{1,40}$')
BUSY_TRIES, BUSY_WAIT_S = 4, 30

signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))


def is_de():
    return (os.environ.get('BOARD_LANGUAGE') or '').lower().startswith('de')


def tr(en_text, de_text):
    return de_text if is_de() else en_text


def code_label():
    return tr(
        'Approve in your banking app, then type OK here (or enter TAN)',
        'In der Banking-App freigeben, dann hier OK eintippen (oder TAN)',
    )


class Failed(Exception):
    """Short script-owned message — never raw program output."""


def board(*args, value=None):
    result = subprocess.run(['node', BOARD, *args], input=value, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise Failed(f'bin/board {args[0]} {args[1]} failed (exit {result.returncode})')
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


def fill(name, answer):
    """Fills job placeholders from BOARD_JOB_INPUT."""
    if name == 'sync':
        return {}
    if answer is None:
        raise Failed(tr(
            'Import did not receive a date range (BOARD_JOB_INPUT): please start it from the tile',
            'Der Import hat keinen Zeitraum erhalten (BOARD_JOB_INPUT): bitte auf der Kachel starten',
        ))
    if not answer.isdigit() or not 1 <= int(answer) <= 3650:
        raise Failed(tr(
            f'Invalid range {answer[:20]!r} (expected number of days)',
            f'Ungültiger Zeitraum {answer[:20]!r} (erwartet Anzahl Tage)',
        ))
    return {'since': (date.today() - timedelta(days=int(answer))).isoformat()}


def pack(folder):
    """Encodes persistent FinTS state files as JSON (zlib-compressed when smaller)."""
    files = {}
    for name in PERSISTENT:
        path = folder / name
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            if raw:
                files[name] = base64.b64encode(raw).decode('ascii')
    if not files:
        return ''
    plain = json.dumps({'v': 1, 'files': files}, separators=(',', ':'), sort_keys=True)
    if len(plain.encode('utf-8')) <= SECRET_MAX_BYTES:
        return plain
    zfiles = {}
    for name in PERSISTENT:
        path = folder / name
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            if raw:
                zfiles[name] = base64.b64encode(zlib.compress(raw, level=9)).decode('ascii')
    return json.dumps({'v': 2, 'z': True, 'files': zfiles}, separators=(',', ':'), sort_keys=True)


def unpack(value, folder):
    """Unpacks `pack()` into `folder` (supports v1 raw and v2 zlib-compressed)."""
    try:
        payload = json.loads(value)
        files = payload['files']
        compressed = bool(payload.get('z')) or payload.get('v') == 2
    except (ValueError, KeyError, TypeError):
        return
    if not isinstance(files, dict):
        return
    for name in PERSISTENT:
        content = files.get(name)
        if not isinstance(content, str):
            continue
        try:
            raw = base64.b64decode(content, validate=True)
            if compressed:
                raw = zlib.decompress(raw)
        except (ValueError, zlib.error):
            continue
        target = folder / name
        target.write_bytes(raw)
        target.chmod(0o600)


def database_address():
    host = os.environ.get('PGHOST', '/run/board/db').replace('/', '%2F')
    database = os.environ.get('PGDATABASE', 'board')
    schema = os.environ.get('PROJECT_SCHEMA', 'public')
    return f'postgresql:///{database}?host={host}&options=-csearch_path%3D{schema}%2Cpublic'


class Run:
    """Private runtime environment for savingstracker (0700 token dir, database URL, FinTS env)."""

    def __init__(self, signin=False, use_state=False):
        self.signin = signin
        self.use_state = use_state
        self.signed_out = False
        self.private = Path(tempfile.mkdtemp(prefix='st-run-'))
        self.tokens = self.private / 'tokens'
        self.tokens.mkdir(mode=0o700)
        self.env = {**os.environ, 'SAVINGSTRACKER_NO_DOTENV': '1'}
        tz = os.environ.get('BOARD_TIME_ZONE')
        if tz:
            self.env['TZ'] = tz
        self.before = '' if (signin or not use_state) else self.env.get(SESSION_SECRET, '')
        self.env.pop(SESSION_SECRET, None)
        for name in SIGNIN_ENV:
            val = os.environ.get(name)
            if val:
                self.env[name] = val
            else:
                self.env.pop(name, None)
        if use_state and not signin and self.before:
            unpack(self.before, self.tokens)
        self.env[TOKEN_DIR_ENV] = str(self.tokens)
        self.env[DATABASE_ENV] = database_address()
        schema = os.environ.get('PROJECT_SCHEMA')
        if schema:
            self.env[SCHEMA_ENV] = schema

    def __enter__(self):
        return self

    def __exit__(self, failure, *_):
        try:
            if not self.signin and not self.signed_out:
                self.keep(strict=False)
        except Failed:
            if failure is None:
                raise
        finally:
            shutil.rmtree(self.private, ignore_errors=True)

    def command(self, argv, timeout, fill_map=None, stdin=None):
        """Runs a savingstracker command; program output is never forwarded to the page."""
        cmd = [part.format_map(fill_map) for part in argv] if fill_map else argv
        given = {'input': stdin} if stdin is not None else {'stdin': subprocess.DEVNULL}
        try:
            return subprocess.run(
                cmd,
                env=self.env,
                capture_output=True,
                text=True,
                timeout=max(1, timeout),
                **given,
            ).returncode
        except FileNotFoundError:
            raise Failed(tr(
                f'Command {argv[0]} not found: is the savingstracker project ready?',
                f'Befehl {argv[0]} nicht gefunden: ist das Projekt savingstracker eingerichtet?',
            )) from None
        except subprocess.TimeoutExpired:
            raise Failed(tr(
                f'{argv[0]} took longer than {int(timeout)} seconds',
                f'{argv[0]} hat länger als {int(timeout)} Sekunden gedauert',
            )) from None

    def migrate(self, timeout=60):
        rc = self.command(MIGRATE, timeout)
        if rc != OK:
            raise Failed(tr(
                f'savingstracker database migration failed (exit {rc})',
                f'Datenbank-Migration von savingstracker fehlgeschlagen (Exit {rc})',
            ))

    def keep(self, strict=True):
        """Saves fints_state.bin as secret if changed and <= 8 KB."""
        now = pack(self.tokens)
        if not now:
            return False
        if now == self.before:
            return True
        size = len(now.encode('utf-8'))
        if size > SECRET_MAX_BYTES:
            if strict:
                raise Failed(tr(
                    'FinTS state exceeds the 8 KB secret limit',
                    'FinTS-State ist größer als das Secret-Limit (8 KB)',
                ))
            print(f'{WIDGET}: FinTS state > 8 KB ({size} B), skipped saving secret', file=sys.stderr)
            return False
        board('secret', 'update', SESSION_SECRET, value=now)
        return True


def _f(val, digits=2):
    if val is None:
        return None
    return round(float(val), digits)


def _i(val):
    if val is None:
        return 0
    return int(round(float(val)))


def shown():
    """Reads aggregated metrics from stable savingstracker views (no private columns)."""
    try:
        import psycopg

        with psycopg.connect(connect_timeout=READ_S) as db:
            account_rows = db.execute("""
                SELECT
                    id,
                    name,
                    currency,
                    include_in_household,
                    is_depot,
                    balance,
                    transaction_count,
                    to_char(last_transaction_date, 'YYYY-MM-DD')
                FROM account_balances
                ORDER BY is_depot ASC, include_in_household DESC, balance DESC, id ASC
            """).fetchall()

            cashflow_rows = db.execute("""
                SELECT
                    to_char(month, 'YYYY-MM'),
                    total_income,
                    total_expense,
                    net_cashflow,
                    savings_rate_pct,
                    transaction_count
                FROM monthly_cashflow
                ORDER BY month DESC
                LIMIT 12
            """).fetchall()

            latest_month = cashflow_rows[0][0] if cashflow_rows else None

            cat_month_exp_rows = []
            cat_month_inc_rows = []
            if latest_month:
                cat_month_exp_rows = db.execute("""
                    SELECT
                        category_name,
                        category_icon,
                        total_amount,
                        share_pct,
                        transaction_count
                    FROM monthly_category_totals
                    WHERE to_char(month, 'YYYY-MM') = %s
                      AND flow = 'expense'
                    ORDER BY total_amount DESC
                    LIMIT 8
                """, (latest_month,)).fetchall()

                cat_month_inc_rows = db.execute("""
                    SELECT
                        category_name,
                        category_icon,
                        total_amount,
                        share_pct,
                        transaction_count
                    FROM monthly_category_totals
                    WHERE to_char(month, 'YYYY-MM') = %s
                      AND flow = 'income'
                    ORDER BY total_amount DESC
                    LIMIT 6
                """, (latest_month,)).fetchall()

            cat_90d_rows = db.execute("""
                SELECT
                    display_category_name,
                    MAX(category_icon),
                    SUM(ABS(amount))::NUMERIC(14, 2) AS total,
                    COUNT(*)::INTEGER AS cnt
                FROM transactions_enriched
                WHERE counts_in_cashflow
                  AND amount < 0
                  AND transaction_date >= current_date - 90
                GROUP BY display_category_name
                ORDER BY total DESC
                LIMIT 8
            """).fetchall()

            kpi_rows = db.execute("""
                SELECT
                    kpi_id,
                    name,
                    description,
                    unit,
                    period,
                    to_char(period_start, 'YYYY-MM-DD'),
                    to_char(period_end, 'YYYY-MM-DD'),
                    value
                FROM kpi_latest
                ORDER BY name ASC
                LIMIT 12
            """).fetchall()

            tx_span = db.execute("""
                SELECT
                    COUNT(*)::INTEGER,
                    to_char(MIN(transaction_date), 'YYYY-MM-DD'),
                    to_char(MAX(transaction_date), 'YYYY-MM-DD')
                FROM transactions_enriched
            """).fetchone()
    except Exception:  # noqa: BLE001
        raise Failed(tr(
            'Could not read savingstracker views',
            'Die Views von savingstracker konnten nicht gelesen werden',
        )) from None

    accounts = []
    household_total = 0.0
    depot_total = 0.0
    all_total = 0.0
    currency = 'EUR'
    for row in account_rows:
        bal = _f(row[5], 2) or 0.0
        cur = str(row[2] or 'EUR')
        currency = cur
        inc_hh = bool(row[3])
        is_dep = bool(row[4])
        all_total += bal
        if is_dep:
            depot_total += bal
        elif inc_hh:
            household_total += bal
        accounts.append({
            'id': str(row[0]),
            'name': str(row[1] or tr('Account', 'Konto')),
            'currency': cur,
            'household': inc_hh,
            'depot': is_dep,
            'balance': bal,
            'txCount': _i(row[6]),
            'lastDate': row[7],
        })

    months = []
    for row in reversed(cashflow_rows):
        months.append({
            'month': str(row[0]),
            'income': _f(row[1], 2) or 0.0,
            'expense': _f(row[2], 2) or 0.0,
            'net': _f(row[3], 2) or 0.0,
            'savingsRate': _f(row[4], 1) or 0.0,
            'txCount': _i(row[5]),
        })

    uncat = tr('Other', 'Unkategorisiert')

    def _pack_view_cats(rows):
        return [
            {
                'name': str(r[0] or uncat),
                'icon': str(r[1] or ''),
                'amount': _f(r[2], 2) or 0.0,
                'sharePct': _f(r[3], 1) or 0.0,
                'count': _i(r[4]),
            }
            for r in rows
        ]

    def _pack_90d_cats(rows):
        total_sum = sum(float(r[2] or 0) for r in rows) or 1.0
        return [
            {
                'name': str(r[0] or uncat),
                'icon': str(r[1] or ''),
                'amount': _f(r[2], 2) or 0.0,
                'sharePct': round((float(r[2] or 0) / total_sum) * 100.0, 1),
                'count': _i(r[3]),
            }
            for r in rows
        ]

    kpis = [
        {
            'id': str(r[0]),
            'name': str(r[1] or ''),
            'description': str(r[2] or ''),
            'unit': str(r[3] or ''),
            'period': str(r[4] or ''),
            'periodStart': r[5],
            'periodEnd': r[6],
            'value': _f(r[7], 2),
        }
        for r in kpi_rows
    ]

    avg_savings_rate = None
    if months:
        rates = [m['savingsRate'] for m in months[-6:] if m['income'] > 0]
        if rates:
            avg_savings_rate = round(sum(rates) / len(rates), 1)

    return {
        'updatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'currency': currency,
        'summary': {
            'totalBalance': round(all_total, 2),
            'householdBalance': round(household_total, 2),
            'depotBalance': round(depot_total, 2),
            'accountCount': len(accounts),
            'txTotal': _i(tx_span[0]) if tx_span else 0,
            'firstTxDate': tx_span[1] if tx_span else None,
            'lastTxDate': tx_span[2] if tx_span else None,
            'latestMonth': latest_month,
            'avgSavingsRate6m': avg_savings_rate,
        },
        'accounts': accounts,
        'months': months,
        'categoriesMonth': _pack_view_cats(cat_month_exp_rows),
        'incomeCategoriesMonth': _pack_view_cats(cat_month_inc_rows),
        'categories90d': _pack_90d_cats(cat_90d_rows),
        'kpis': kpis,
    }


def write_shown(sync_note=None):
    data = shown()
    if sync_note:
        data['syncNote'] = sync_note
    data['setup'] = steps_done(read_data())
    board('data', 'set', WIDGET, '-', value=json.dumps(data))


def say(line):
    print(json.dumps(line), flush=True)


def passed_on(found):
    if not isinstance(found, dict):
        return None
    progress = found.get('progress')
    if isinstance(progress, bool) or not isinstance(progress, (int, float)) or not 0 <= progress <= 1:
        return None
    note = found.get('note')
    return {'progress': progress, **({'note': note} if isinstance(note, str) and NOTE.match(note) else {})}


def program(run, argv):
    try:
        child = subprocess.Popen(
            argv,
            env=run.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except FileNotFoundError:
        raise Failed(tr(
            f'Command {argv[0]} not found: is the savingstracker project ready?',
            f'Befehl {argv[0]} nicht gefunden: ist das Projekt savingstracker eingerichtet?',
        )) from None
    last = None
    for line in child.stdout:
        try:
            last = json.loads(line)
        except ValueError:
            last = None
            continue
        step = passed_on(last)
        if step:
            say(step)
    finished = last.get('finished') is not False if isinstance(last, dict) else True
    return child.wait(), finished


def main(name):
    if name not in JOBS:
        raise Failed(tr(f'Unknown job {name!r}', f'Unbekannter Job {name!r}'))
    if not all(os.environ.get(var) for var in SIGNIN_ENV):
        raise Failed(tr(
            'Bank credentials missing: please enter BLZ, login and PIN first',
            'Bank-Zugangsdaten fehlen: bitte BLZ, Login und PIN zuerst hinterlegen',
        ))
    places = fill(name, os.environ.get('BOARD_JOB_INPUT'))
    argv = [part.format_map(places) for part in JOBS[name]]
    with Run() as run:
        run.migrate()
        say({'progress': 0.05, 'note': tr('Starting bank sync', 'Starte Bank-Sync')})
        for _ in range(BUSY_TRIES):
            answer, finished = program(run, argv)
            if answer != BUSY:
                break
            say({'progress': 0.05, 'note': tr('Waiting for running sync', 'Warte auf laufenden Sync')})
            time.sleep(BUSY_WAIT_S)
        if answer == SIGNIN_NEEDED:
            run.signed_out = True
            mark(STEP_SIGNIN, False)
            raise Failed(tr(
                'Bank requires a new sign-in: please reconnect on the tile first',
                'Bank verlangt eine neue Anmeldung: bitte zuerst auf der Kachel neu verbinden',
            ))
        if answer == BUSY:
            raise Failed(tr(
                'Another sync is still running; please try again later',
                'Ein anderer Sync läuft noch; bitte später erneut starten',
            ))
        if answer == RATE_LIMITED:
            message = tr(
                'The bank is currently rate-limiting requests. Progress saved — please start again later.',
                'Bank limitiert Anfragen gerade. Fortschritt gespeichert – bitte später erneut starten.',
            )
        elif answer == NOT_FINISHED or (answer == OK and not finished):
            message = tr(
                'Bank sync paused (app approval may be required or time limit reached). Progress saved — start again to continue.',
                'Bank-Sync pausiert (ggf. App-Freigabe nötig oder Zeitlimit erreicht). Fortschritt gespeichert – einfach erneut starten.',
            )
        elif answer == OK:
            if name in STEP_JOBS:
                mark(STEP_JOBS[name])
            write_shown()
            message = (
                tr(
                    'Import complete — the tile now shows your latest numbers.',
                    'Import abgeschlossen – die Kachel zeigt jetzt die aktuellen Zahlen.',
                )
                if name == 'import'
                else tr('Bank sync complete.', 'Bank-Sync abgeschlossen.')
            )
        else:
            raise Failed(tr(
                'The bank job failed; saved progress has been kept',
                'Der Bank-Job ist fehlgeschlagen; gespeicherter Fortschritt bleibt erhalten',
            ))
    say({'done': True, 'message': message})


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else '')
    except Failed as failure:
        print(f'job failed: {failure}', file=sys.stderr)
        sys.exit(1)
