#!/usr/bin/env python3
# Connect script for SavingsTracker (project: "savingstracker"):
# Performs 1-2 step FinTS bank sign-in and initial sync (including TAN or decoupled app approval).
# Passes TAN / "OK" safely via stdin (`--code -`), never as a process argument.

import json
import os
import re
import sys

sys.dont_write_bytecode = True
from job import (  # noqa: E402
    CODE_NEEDED,
    CODE_PATTERN,
    LOGIN_CODE,
    OK,
    RATE_LIMITED,
    SIGNIN_ENV,
    SIGNIN_NEEDED,
    STEP_SIGNIN,
    Failed,
    Run,
    code_label,
    mark,
    tr,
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
    say({'step': 'need-code', 'label': code_label()})
    raw = sys.stdin.readline()
    if not raw:
        finish(False, tr(
            'Sign-in dialog was cancelled or timed out. Please start the sign-in step again.',
            'Der Anmelde-Dialog wurde abgebrochen oder ist abgelaufen. Bitte die Anmeldung neu starten.',
        ))
    code = raw.strip().strip('"\' ')
    if code.upper() in CONFIRM_WORDS:
        code = 'OK'
    if not CODE.match(code) or (CODE_PATTERN and not re.search(CODE_PATTERN, code)):
        finish(False, tr(
            'Invalid input (expected "OK" after app approval or a 4-12 digit TAN). Please try again.',
            'Ungültige Eingabe (erwartet „OK“ nach App-Freigabe oder eine 4–12-stellige TAN). Bitte erneut starten.',
        ))
    return code


def send_code(run, code):
    if any('{code}' in part for part in LOGIN_CODE):
        return run.command(LOGIN_CODE, 180, fill_map={'code': code})
    return run.command(LOGIN_CODE, 180, stdin=f'{code}\n')


def main():
    if not all(os.environ.get(name) for name in SIGNIN_ENV):
        finish(False, tr(
            'Please enter your sort code (BLZ), online banking login and PIN in the steps above first.',
            'Bitte zuerst BLZ, Online-Banking-Login und PIN in den Schritten darüber hinterlegen.',
        ))
    with Run(signin=True) as run:
        run.migrate()
        answer = run.command(['savingstracker', 'sync', 'once', '--json'], 180)
        tries = 0
        while answer == CODE_NEEDED and tries < CODE_TRIES:
            tries += 1
            answer = send_code(run, ask_code())
        if answer == RATE_LIMITED:
            finish(False, tr(
                'The bank is currently rate-limiting sign-ins. Please try again later.',
                'Die Bank limitiert Anmeldungen gerade. Bitte später erneut versuchen.',
            ))
        if answer == SIGNIN_NEEDED:
            finish(False, tr(
                'Credentials were rejected by the bank. Please check your BLZ, login and PIN.',
                'Zugangsdaten wurden von der Bank abgelehnt. Bitte BLZ, Login und PIN prüfen.',
            ))
        if answer == CODE_NEEDED:
            finish(False, tr(
                'Approval or TAN has not been confirmed yet. Please start sign-in again.',
                'Freigabe bzw. TAN wurde noch nicht bestätigt. Bitte Anmeldung erneut starten.',
            ))
        if answer != OK and tries:
            finish(False, tr(
                f'Step 2 (app approval / TAN) failed (code {answer}). Please try again.',
                f'Schritt 2 (App-Freigabe/TAN) fehlgeschlagen (Code {answer}). Bitte erneut starten.',
            ))
        if answer != OK:
            finish(False, tr(
                f'Step 1 (bank connection) failed (code {answer}). Please check your BLZ, login and PIN.',
                f'Schritt 1 (Bank-Verbindung) fehlgeschlagen (Code {answer}). Bitte BLZ, Login und PIN prüfen.',
            ))
        run.keep(strict=False)
        mark(STEP_SIGNIN)
        try:
            write_shown()
        except Failed:
            pass
    finish(True, tr(
        'Bank connected and latest balances/transactions synced.',
        'Bank verbunden & aktuelle Kontostände/Umsätze synchronisiert.',
    ))


if __name__ == '__main__':
    try:
        main()
    except Failed as failure:
        print(f'connect failed: {failure}', file=sys.stderr)
        finish(False, tr(
            f'Bank sign-in cancelled: {failure}',
            f'Bank-Anmeldung abgebrochen: {failure}',
        ))
