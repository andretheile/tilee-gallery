#!/usr/bin/env python3
# Connect-Skript für das SavingsTracker-Widget (manual/package-tiles.md, savingstracker 0.2.0):
# Führt die FinTS-Bankanmeldung in 1–2 Schritten durch (inkl. TAN oder Decoupled App-Freigabe).
# Übergibt TAN bzw. „OK“ sicher über stdin (`--code -`), niemals als Prozess-Argument.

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
    SIGNIN_NEEDED,
    STEP_SIGNIN,
    Failed,
    Run,
    mark,
    write_shown,
)

CODE = re.compile(r'^[A-Za-z0-9-]{2,12}$')
CONFIRM_WORDS = {'OK', 'OKAY', 'JA', 'YES', 'DONE', 'FERTIG'}
CODE_TRIES = 3


def say(step):
    print(json.dumps(step), flush=True)


def finish(ok, message):
    say({'step': 'done', 'ok': ok, 'message': message})
    sys.exit(0 if ok else 1)


def ask_code():
    say({'step': 'need-code', 'label': CODE_LABEL})
    raw = sys.stdin.readline()
    if not raw:
        finish(False, 'Der Anmelde-Dialog wurde abgebrochen oder ist abgelaufen. Bitte Schritt 4 neu starten.')
    code = raw.strip().strip('"\' ')
    if code.upper() in CONFIRM_WORDS:
        code = 'OK'
    if not CODE.match(code) or (CODE_PATTERN and not re.search(CODE_PATTERN, code)):
        finish(False, 'Ungültige Eingabe (erwartet „OK“ nach App-Freigabe oder eine 4–12-stellige TAN). Bitte erneut starten.')
    return code


def send_code(run, code):
    if any('{code}' in part for part in LOGIN_CODE):
        return run.command(LOGIN_CODE, 180, fill_map={'code': code})
    return run.command(LOGIN_CODE, 180, stdin=f'{code}\n')


def main():
    if not all(os.environ.get(name) for name in SIGNIN_ENV):
        finish(False, 'Bitte zuerst BLZ, Online-Banking-Login und PIN in den Schritten darüber hinterlegen.')
    with Run(signin=True) as run:
        run.migrate()
        answer = run.command(LOGIN_START, 120)
        tries = 0
        while answer == CODE_NEEDED and tries < CODE_TRIES:
            tries += 1
            answer = send_code(run, ask_code())
        if answer == RATE_LIMITED:
            finish(False, 'Die Bank limitiert Anmeldungen gerade. Bitte später erneut versuchen.')
        if answer == SIGNIN_NEEDED:
            finish(False, 'Zugangsdaten wurden von der Bank abgelehnt. Bitte BLZ, Login und PIN prüfen.')
        if answer == CODE_NEEDED:
            finish(False, 'Freigabe bzw. TAN wurde noch nicht bestätigt. Bitte Anmeldung erneut starten.')
        if answer != OK and tries:
            finish(False, f'Schritt 2 (App-Freigabe/TAN) fehlgeschlagen (Code {answer}). Bitte erneut starten.')
        if answer != OK:
            finish(False, f'Schritt 1 (Bank-Verbindung) fehlgeschlagen (Code {answer}). Bitte BLZ, Login und PIN prüfen.')
        kept = run.keep(strict=False)
        mark(STEP_SIGNIN)
        try:
            write_shown()
        except Failed:
            pass
    if kept:
        finish(True, 'Bank erfolgreich verbunden. Als Nächstes kannst du den Umsatzverlauf importieren.')
    finish(True, 'Bank erfolgreich verbunden (FinTS-State war >8 KB und bleibt ungespeichert). Du kannst jetzt den Import starten.')


if __name__ == '__main__':
    try:
        main()
    except Failed as failure:
        print(f'connect failed: {failure}', file=sys.stderr)
        finish(False, f'Bank-Anmeldung abgebrochen: {failure}')
