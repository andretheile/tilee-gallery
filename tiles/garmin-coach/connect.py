#!/usr/bin/env python3
# Connect-Skript für die Garmin-Anmeldung über das PyPI-Paket `thresy` (manual/package-tiles.md).
# Führt den zweistufigen Login (`coach sync login --json` und optional `--code -` über stdin) im
# privaten Temp-Ordner aus und speichert die persistenten Session-Dateien ausschließlich als Secret.

import json
import os
import re
import sys

sys.dont_write_bytecode = True
from refresh import (  # noqa: E402
    CODE_LABEL,
    CODE_NEEDED,
    CODE_PATTERN,
    LOGIN_CODE,
    LOGIN_START,
    OK,
    RATE_LIMITED,
    SIGNIN_ENV,
    STEP_SIGNIN,
    Failed,
    Run,
    mark,
)

CODE = re.compile(r'^[A-Za-z0-9-]{4,12}$')
CODE_TRIES = 3


def say(step):
    print(json.dumps(step), flush=True)


def finish(ok, message):
    say({'step': 'done', 'ok': ok, 'message': message})
    sys.exit(0 if ok else 1)


def ask_code():
    say({'step': 'need-code', 'label': CODE_LABEL})
    code = sys.stdin.readline().strip()
    if not CODE.match(code) or (CODE_PATTERN and not re.search(CODE_PATTERN, code)):
        finish(False, 'Das ist kein gültiger 6-stelliger Garmin-Code. Starte die Anmeldung erneut.')
    return code


def send_code(run, code):
    if any('{code}' in part for part in LOGIN_CODE):
        return run.command(LOGIN_CODE, 120, fill={'code': code})
    return run.command(LOGIN_CODE, 120, stdin=f'{code}\n')


def main():
    if not all(os.environ.get(name) for name in SIGNIN_ENV):
        finish(False, 'Gib zuerst deine Garmin-E-Mail-Adresse und dein Passwort in den Schritten darüber ein.')
    with Run(signin=True) as run:
        run.migrate()
        answer = run.command(LOGIN_START, 120)
        tries = 0
        while answer == CODE_NEEDED and tries < CODE_TRIES:
            tries += 1
            answer = send_code(run, ask_code())
        if answer == RATE_LIMITED:
            finish(False, 'Garmin limitiert Anmeldungen gerade. Bitte später erneut versuchen.')
        if answer == CODE_NEEDED:
            finish(False, 'Der Code wurde nicht akzeptiert. Starte die Anmeldung erneut.')
        if answer != OK and tries:
            finish(False, 'Die laufende Anmeldung ist abgelaufen. Starte die Anmeldung erneut.')
        if answer != OK:
            finish(False, 'Garmin hat die Anmeldung abgelehnt. Prüfe E-Mail-Adresse und Passwort.')
        try:
            if not run.keep():
                raise Failed('keine Session-Daten erhalten')
            mark(STEP_SIGNIN)
        except Failed:
            finish(False, 'Die Anmeldung hat geklappt, konnte aber nicht gespeichert werden. Später erneut versuchen.')
    finish(True, 'Mit Garmin angemeldet. Starte jetzt den Import oder warte auf den nächsten Sync.')


if __name__ == '__main__':
    try:
        main()
    except Failed as failure:
        print(f'connect fehlgeschlagen: {failure}', file=sys.stderr)
        finish(False, 'Die Anmeldung konnte nicht ausgeführt werden. Bitte später erneut versuchen.')
