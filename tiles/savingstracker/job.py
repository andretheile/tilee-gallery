#!/usr/bin/env python3
# Jobs für das SavingsTracker-Widget (manual/package-tiles.md, savingstracker 0.2.0):
# - `./job.py import`: historischer, fortsetzbarer Backfill mit NDJSON-Fortschritt (`savingstracker sync backfill`)
# - `./job.py sync`: vollständiger FinTS-Sync (`savingstracker sync once`)

import json
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True
from refresh import (  # noqa: E402
    BUSY,
    JOBS,
    NOT_FINISHED,
    OK,
    RATE_LIMITED,
    SIGNIN_ENV,
    SIGNIN_NEEDED,
    STEP_JOBS,
    STEP_SIGNIN,
    Failed,
    Run,
    fill,
    mark,
    write_shown,
)

NOTE = re.compile(r'^[\w .,:/()+-]{1,40}$')
BUSY_TRIES, BUSY_WAIT_S = 4, 30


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
        raise Failed(f'Befehl {argv[0]} nicht gefunden: ist das Projekt savingstracker eingerichtet?') from None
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
        raise Failed(f'Unbekannter Job {name!r}')
    if not all(os.environ.get(var) for var in SIGNIN_ENV):
        raise Failed('Bank-Zugangsdaten fehlen: bitte BLZ, Login und PIN in den Secrets hinterlegen')
    places = fill(name, os.environ.get('BOARD_JOB_INPUT'))
    argv = [part.format_map(places) for part in JOBS[name]]
    with Run() as run:
        run.migrate()
        say({'progress': 0.05, 'note': 'Starte Bank-Sync'})
        for _ in range(BUSY_TRIES):
            answer, finished = program(run, argv)
            if answer != BUSY:
                break
            say({'progress': 0.05, 'note': 'Warte auf laufenden Sync'})
            time.sleep(BUSY_WAIT_S)
        if answer == SIGNIN_NEEDED:
            run.signed_out = True
            mark(STEP_SIGNIN, False)
            raise Failed('Bank verlangt eine neue Anmeldung: bitte zuerst auf der Kachel neu verbinden')
        if answer == BUSY:
            raise Failed('Ein anderer Sync läuft noch; bitte später erneut starten')
        if answer == RATE_LIMITED:
            message = 'Bank limitiert Anfragen gerade. Fortschritt gespeichert – bitte später erneut starten.'
        elif answer == NOT_FINISHED or (answer == OK and not finished):
            message = 'Bank-Sync pausiert (ggf. App-Freigabe nötig oder Zeitlimit erreicht). Fortschritt gespeichert – einfach erneut starten.'
        elif answer == OK:
            if name in STEP_JOBS:
                mark(STEP_JOBS[name])
            write_shown()
            message = 'Import abgeschlossen – die Kachel zeigt jetzt die aktuellen Zahlen.' if name == 'import' else 'Bank-Sync abgeschlossen.'
        else:
            raise Failed('Der Bank-Job ist fehlgeschlagen; gespeicherter Fortschritt bleibt erhalten')
    say({'done': True, 'message': message})


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else '')
    except Failed as failure:
        print(f'job failed: {failure}', file=sys.stderr)
        sys.exit(1)
