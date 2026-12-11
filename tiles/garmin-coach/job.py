#!/usr/bin/env python3
# Job-Skript für den historischen Garmin-Import über das PyPI-Paket `thresy` (manual/package-tiles.md).
# Startet `coach sync backfill --since <Datum> --json`, gibt nur validierten Fortschritt (0..1) und
# kurze Hinweise weiter, speichert erneuerte Session-Tokens automatisch und aktualisiert die Kachel.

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
    SIGNIN_NEEDED,
    STEP_JOBS,
    STEP_SIGNIN,
    WIDGET,
    Failed,
    Run,
    board,
    fill,
    mark,
    read_data,
    shown,
    steps_done,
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
        raise Failed(f'Befehl {argv[0]} nicht gefunden: ist das Projekt thresy eingerichtet?') from None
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


def refresh_tile_snapshot():
    try:
        data = shown()
        data['setup'] = steps_done(read_data())
        board('data', 'set', WIDGET, '-', value=json.dumps(data))
    except Failed:
        pass


def main(name):
    if name not in JOBS:
        raise Failed(f'Unbekannter Job {name!r}')
    places = fill(os.environ.get('BOARD_JOB_INPUT'))
    argv = [part.format_map(places) for part in JOBS[name]]
    with Run() as run:
        run.migrate()
        say({'progress': 0, 'note': 'Starte Import'})
        answer, finished = 1, False
        for _ in range(BUSY_TRIES):
            answer, finished = program(run, argv)
            if answer != BUSY:
                break
            say({'progress': 0, 'note': 'Warte auf laufenden Sync'})
            time.sleep(BUSY_WAIT_S)
        if answer == SIGNIN_NEEDED:
            run.signed_out = True
            mark(STEP_SIGNIN, False)
            raise Failed('Garmin verlangt eine neue Anmeldung: bitte neu anmelden und Import danach fortsetzen')
        if answer == BUSY:
            raise Failed('Ein anderer Sync-Lauf blockiert gerade; bitte Import später erneut starten')
        if answer == RATE_LIMITED:
            refresh_tile_snapshot()
            message = 'Garmin limitiert Anfragen gerade. Der Fortschritt ist gespeichert – starte den Import später einfach erneut.'
        elif answer == NOT_FINISHED or (answer == OK and not finished):
            refresh_tile_snapshot()
            message = 'Der Import wurde vor dem Ende angehalten. Der Fortschritt ist gespeichert – starte ihn zum Fortsetzen einfach erneut.'
        elif answer == OK:
            mark(STEP_JOBS[name])
            refresh_tile_snapshot()
            message = 'Der Import ist abgeschlossen.'
        else:
            raise Failed('Der Import von thresy ist fehlgeschlagen; beim Neustart macht er dort weiter, wo er war')
    say({'done': True, 'message': message})


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv) > 1 else '')
    except Failed as failure:
        print(f'Job fehlgeschlagen: {failure}', file=sys.stderr)
        sys.exit(1)
