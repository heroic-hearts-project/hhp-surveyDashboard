#!/usr/bin/env python3
"""Read the five HHP Google Sheets with a service account and write them as local CSV files for ingest.py.

Needs only the 'cryptography' package (signs the Google sign-in token itself; no Google libraries).
Secrets come from the environment, never from files in the repo:
  GCP_SA_KEY      full contents of the service account JSON key
  HHP_SHEET_IDS   JSON object: program_experience, retreat_experience, signs_symptoms, roster_2025, roster_2026

  python3 sheets_reader.py --test            # prints tab names, row counts and column NAMES only. No row values.
  python3 sheets_reader.py --out work/raw    # writes rx.csv pe.csv ssm.csv roster_2025.csv roster_2026.csv

Privacy: this script never prints cell values. On any failure it stops with a short message and writes nothing usable,
so the publish step does not run.
"""
import argparse, base64, csv, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

SCOPE = 'https://www.googleapis.com/auth/spreadsheets.readonly'
SOURCES = {  # sheet key -> (output file, kind, columns that must exist)
    'retreat_experience': ('rx.csv', 'survey', ['Submitted Date', 'SF Retreat Participant ID', 'SF Retreat ID']),
    'program_experience': ('pe.csv', 'survey', ['Submitted Date', 'SF Retreat Participant ID', 'SF Retreat ID']),
    'signs_symptoms':     ('ssm.csv', 'survey', ['Submitted Date', 'SF Retreat Participant ID', 'SF Retreat ID', 'SSM Survey Type']),
    'roster_2025':        ('roster_2025.csv', 'roster', ['Retreat Participant: ID', 'Retreat Program: ID']),
    'roster_2026':        ('roster_2026.csv', 'roster', ['Retreat Participant: ID', 'Retreat Program: ID']),
}

def die(msg):
    print('STOP:', msg, file=sys.stderr); sys.exit(1)

def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b'=').decode()

def token(key):
    now = int(time.time())
    head = b64u(json.dumps({'alg': 'RS256', 'typ': 'JWT'}).encode())
    claim = b64u(json.dumps({'iss': key['client_email'], 'scope': SCOPE, 'aud': key['token_uri'], 'iat': now, 'exp': now + 3000}).encode())
    pk = serialization.load_pem_private_key(key['private_key'].encode(), password=None)
    sig = b64u(pk.sign(f'{head}.{claim}'.encode(), padding.PKCS1v15(), hashes.SHA256()))
    body = urllib.parse.urlencode({'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer', 'assertion': f'{head}.{claim}.{sig}'}).encode()
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(key['token_uri'], body)))['access_token']
    except urllib.error.HTTPError as e:
        die(f'Google sign-in failed (HTTP {e.code}). Check the GCP_SA_KEY secret.')

def api(tok, url):
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + tok})
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        try: why = json.load(e)['error'].get('message', '')
        except Exception: why = ''
        hint = {403: 'Sheet not shared with the service account, or the Google Sheets API is not enabled in the project',
                404: 'Sheet ID not found'}.get(e.code, '')
        die(f'Sheets API HTTP {e.code}. {hint}. {why[:200]}')

def fetch(tok, sid, tab=None):
    meta = api(tok, f'https://sheets.googleapis.com/v4/spreadsheets/{sid}?fields=sheets.properties(title,gridProperties)')
    tabs = [(s['properties']['title'], s['properties']['gridProperties']['rowCount']) for s in meta['sheets']]
    name = tab or tabs[0][0]
    q = urllib.parse.quote(f"'{name}'", safe='')
    vals = api(tok, f'https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{q}?valueRenderOption=FORMATTED_VALUE').get('values', [])
    width = max((len(r) for r in vals), default=0)
    return tabs, name, [r + [''] * (width - len(r)) for r in vals]

def header_row(rows, kind, need):
    """Index of the header row: the first of the first 25 rows that holds every required column."""
    for i, r in enumerate(rows[:25]):
        if all(c in r for c in need): return i
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--test', action='store_true'); ap.add_argument('--out', default='work/raw')
    A = ap.parse_args()
    try:
        key = json.loads(os.environ['GCP_SA_KEY']); ids = json.loads(os.environ['HHP_SHEET_IDS'])
    except (KeyError, ValueError):
        die('GCP_SA_KEY or HHP_SHEET_IDS is missing or is not valid JSON.')
    missing = [k for k in SOURCES if k not in ids]
    if missing: die('HHP_SHEET_IDS lacks: ' + ', '.join(missing))
    tok = token(key)
    if not A.test: os.makedirs(A.out, exist_ok=True)
    bad = 0
    for k, (fname, kind, need) in SOURCES.items():
        tabs, name, rows = fetch(tok, ids[k])
        h = header_row(rows, kind, need)
        if A.test:
            print(f'\n== {k} ({kind})')
            print('tabs:', '; '.join(f'{t} ({n} rows)' for t, n in tabs), '| reading first tab:', name)
            print('rows read:', len(rows), '| columns:', len(rows[0]) if rows else 0)
            print('header found at row', None if h is None else h + 1, '| required columns present:', h is not None)
            if h is None:
                print('missing required columns:', [c for c in need if not any(c in r for r in rows[:25])])  # names only, never cell values
            else:
                print('column names:', [c for c in rows[h] if c][:80], '...' if len(rows[h]) > 80 else '')
                print('data rows:', len(rows) - h - 1)
            bad += h is None
            continue
        if h is None: die(f'{k}: required columns {need} not found in the first 25 rows. Nothing published.')
        if len(rows) - h - 1 < 1: die(f'{k}: no data rows. Nothing published.')
        # Normalize to the FormAssembly layout ingest.py expects: 2 preamble lines, then the header (rosters keep their preamble as-is)
        out = rows[h:] if kind == 'survey' else rows
        with open(os.path.join(A.out, fname), 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            if kind == 'survey':
                w.writerow([]); w.writerow([])
            w.writerows(out)
        print(f'{k}: {len(rows) - h - 1} data rows')
    if A.test and bad: sys.exit(2)

if __name__ == '__main__': main()
