#!/usr/bin/env python3
"""HHP ingestion: Salesforce roster + three FormAssembly CSV exports -> normalized tables.

Usage:
  python3 ingest.py --roster SF1.xlsx [SF2.xlsx ...] --rx RX.csv --pe PE.csv --ssm SSM.csv --out out [--asof YYYY-MM-DD]

Rules (agreed with the project owner):
  * IDs are matched on the 15-character Salesforce prefix.
  * Repeat submissions: keep the ORIGINAL (earliest) per person per instrument/timepoint; later ones are logged.
  * Rows that cannot be linked to the roster are quarantined, never silently dropped.
  * Ratings are parsed from the leading digit of the label (labels contain typos and drift); numeric values are stored.
  * PII (IP, response HTML, referrer URLs, phone numbers, emails) never reaches the output.
"""
import argparse, re, sys, os
from datetime import date
from urllib.parse import urlparse, parse_qs
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument('--roster', nargs='+', required=True)
ap.add_argument('--rx', required=True)
ap.add_argument('--pe', required=True)
ap.add_argument('--ssm', required=True)
ap.add_argument('--out', default='out')
ap.add_argument('--asof', default=str(date.today()))
A = ap.parse_args()
os.makedirs(A.out, exist_ok=True)
ASOF = pd.Timestamp(A.asof)

DQ = []  # data-quality log
def log(source, row_id, reason, action):
    DQ.append(dict(source=source, row_id=row_id, reason=reason, action=action))

k15 = lambda s: s.astype('string').str.strip().str[:15]

# ---------------------------------------------------------------- text hygiene
PHONE = re.compile(r'(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
STAFF_RE = None          # set once staff names are collected (see collect_staff)
SELF_INTRO = re.compile(r"\b(my name is|this is|name's)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]*\.?)?")
SIGN_OFF = re.compile(r"(?:\n|\s{2,})[A-Z][a-z]+(?:\s+[A-Z]\.?|\s+[A-Z][a-z]+)?\s*$")
# Common words that are also first names; masking them would damage ordinary text.
NAME_STOP = {'Will', 'Mark', 'Grant', 'Hope', 'Faith', 'Joy', 'Rose', 'May', 'Art', 'Bill', 'Dr', 'Mr', 'Mrs', 'The', 'And'}
def redact(t):
    """Remove contact details, staff names and self-introductions. Imperfect by design: the demo bundle
    carries no free text at all; this protects the normalized tables and the restricted review list."""
    if not isinstance(t, str): return t
    t = EMAIL.sub('[email removed]', t)
    t = PHONE.sub('[phone removed]', t)
    t = SELF_INTRO.sub(lambda m: m.group(1) + ' [name removed]', t)
    if STAFF_RE: t = STAFF_RE.sub('[staff]', t)
    if len(t) > 20: t = SIGN_OFF.sub(' [name removed]', t)
    return t

def collect_staff(pe_path, rx_path):
    """Staff names come from the form's own pre-filled/typed name fields (coach, lead facilitator, facilitators 1-5)."""
    names = set()
    for p in (pe_path, rx_path):
        d = pd.read_csv(p, skiprows=2, dtype=str)
        for c in d.columns:
            if c.startswith('Our records show') or c.startswith('9a.') or re.fullmatch(r'Facilitator \d:', c):
                names |= {x.strip() for x in d[c].dropna() if len(x.strip()) > 2}
    parts = set(names)
    for n in names:
        parts |= {w for w in re.findall(r"[A-Za-z]{3,}", n) if w[0].isupper() and w not in NAME_STOP}
    return re.compile(r'(?<![A-Za-z])(?:' + '|'.join(re.escape(x) for x in sorted(parts, key=len, reverse=True)) + r')(?![A-Za-z])') if parts else None

TEST = re.compile(r'TEST DATA|automated test', re.I)

# ---------------------------------------------------------------- roster
def read_roster(f):
    rd_ = (lambda **k: pd.read_csv(f, dtype=str, **k)) if f.lower().endswith('.csv') else (lambda **k: pd.read_excel(f, **k))
    raw = rd_(header=None)
    hr = raw.notna().sum(axis=1).idxmax()
    d = rd_(header=hr).dropna(axis=1, how='all')
    return d[d['Retreat Participant: ID'].astype(str).str.startswith('a1I')]

R = pd.concat([read_roster(f) for f in A.roster], ignore_index=True)
R = R.rename(columns={
    'Retreat Program: ID': 'rid', 'Retreat Program: Retreat Program Code': 'code', 'Retreat Type': 'rtype',
    'Retreat Start Date': 'start', 'Retreat End Date': 'end', 'City': 'city', 'Country': 'country',
    'Retreat Participant Contact: Contact ID': 'cid', 'Retreat Participant: ID': 'pid',
    'Retreat Participant Contact: Age': 'age', 'Gender': 'gender', 'Retreat Participant Contact: Branch of Service': 'branch',
    'Retreat Participant Contact: Veteran': 'is_veteran', 'Retreat Participant Contact: Spouse of Veteran': 'is_spouse',
    'Retreat Participant Contact: Non-Veteran': 'is_nonveteran'})
for c in ('rid', 'cid', 'pid'): R[c] = k15(R[c])
R['start'] = pd.to_datetime(R['start'], errors='coerce'); R['end'] = pd.to_datetime(R['end'], errors='coerce')
R = R.drop_duplicates('pid')

GENDER = {'Male': 'Male', 'Female': 'Female', 'Non-Binary': 'Nonbinary', 'Nonbinary': 'Nonbinary', 'Other': 'Nonbinary'}
BRANCH = {'Army': 'Army', 'Marine Corps': 'Marine Corps', 'Navy': 'Navy', 'Air Force': 'Air Force', 'Coast Guard': 'Coast Guard',
          'Army National Guard': 'National Guard', 'Air National Guard': 'National Guard',
          'Foreign Military (Non-US)': 'Foreign/other', 'Other Governmental Agencies': 'Foreign/other'}
R['gender'] = R['gender'].map(GENDER).fillna('Unknown')
R['branch'] = R['branch'].map(BRANCH).fillna('Unknown')
R['age'] = pd.to_numeric(R['age'], errors='coerce')

def tags(s): return [t.strip() for t in str(s).split(';') if t.strip()]
ret = R.groupby('rid').agg(code=('code', 'first'), rtype=('rtype', 'first'), start=('start', 'first'), end=('end', 'first'),
                           city=('city', 'first'), country=('country', 'first'), enrolled_count=('pid', 'size')).reset_index()
ret['is_test'] = ret['code'].str.contains('TEST', na=False)
ret['location_type'] = ret['rtype'].map(lambda s: 'international' if 'International' in tags(s) else 'domestic' if 'Domestic' in tags(s) else 'unknown')
ret['medicine'] = ret['rtype'].map(lambda s: next((t for t in tags(s) if t in ('Ayahuasca', 'Psilocybin')), 'Unknown'))
ret['cohort_tags'] = ret['rtype'].map(lambda s: '; '.join(t for t in tags(s) if t not in ('International', 'Domestic', 'Ayahuasca', 'Psilocybin')))
# Center is not in the roster. The 4-letter segment of the code is a site code; map it to a name in a lookup later.
ret['site_code'] = ret['code'].str.extract(r'^\d\d\.\d\d\s+([A-Z]{4,6})')[0]
ret['status'] = ret['start'].map(lambda d: 'upcoming' if d > ASOF else None)
ret.loc[ret['status'].isna(), 'status'] = ret['end'].map(lambda d: 'completed' if d < ASOF else 'in_progress')
# Legacy codes with DD.MM prefixes and dates that do not fit a single retreat window are flagged, not fixed.
ret['date_span_days'] = (ret['end'] - ret['start']).dt.days
for _, r in ret[ret['date_span_days'] > 21].iterrows():
    log('roster', r['code'], f"implausible retreat length ({int(r['date_span_days'])} days)", 'kept, flagged')
for _, r in ret[ret['is_test']].iterrows():
    log('roster', r['code'], 'test retreat', 'excluded from outputs')
ret_ok = ret[~ret['is_test']]

ppl = R.merge(ret[['rid', 'is_test']], on='rid')
ppl = ppl[~ppl['is_test']]
ppl['age_bin'] = pd.cut(ppl['age'], [0, 34, 44, 54, 200], labels=['25-34', '35-44', '45-54', '55+']).astype('string')
ppl.loc[ppl['age'].notna() & (ppl['age'] < 25), 'age_bin'] = '25-34'
# Sheets hand booleans over as text (TRUE/FALSE, 1/0); Excel gave real booleans. Accept all.
for _c in ('is_spouse', 'is_nonveteran'):
    ppl[_c] = ppl[_c].astype('string').str.strip().str.lower().isin(['true', '1', '1.0', 'yes']).astype(int)
ppl['is_veteran'] = ppl['is_veteran'].astype('string').str.strip().str.lower().isin(['true', '1', '1.0', 'yes']).astype(int)

PID = R.set_index('pid'); RID_OK = set(ret_ok['rid'])
CODE = ret.set_index('rid')['code']

# ---------------------------------------------------------------- FormAssembly helpers
DROP = {'Response Html Beta', 'Response Html', 'Response Text', 'Response', 'Response Url', 'Resume Email', 'File List',
        'Unprotected File List', 'Referrer', 'Ip Address', 'Form Name', 'Creation Date', 'Modified Date', 'Completion Time'}

def read_fa(path):
    d = pd.read_csv(path, skiprows=2, dtype=str)
    d = d.dropna(axis=1, how='all')
    d['Submitted Date'] = pd.to_datetime(d['Submitted Date'], errors='coerce')
    return d

def referrer_params(d):
    p = d['Referrer'].map(lambda u: {k: v[0] for k, v in parse_qs(urlparse(str(u)).query).items()})
    return pd.DataFrame(list(p), index=d.index)

def slug(h, prefix):
    t = re.sub(r'^\s*\d+[a-z]?\.\s*', '', str(h)).strip()
    t = re.sub(r'^[a-z]\.\s+', '', t)
    s = re.sub(r'[^a-z0-9]+', '_', t.lower()).strip('_')[:55]
    return f'{prefix}_{s}'

WAI = {'seldom': 1, 'sometimes': 2, 'fairly often': 3, 'very often': 4, 'always': 5}
LEAD = re.compile(r'^\s*(\d)\s*[-=]\s')

def kind_of(s):
    v = s.dropna().astype(str).str.strip()
    if v.empty: return 'empty'
    low = v.str.lower()
    if low.isin(['true', 'false']).all(): return 'bool'
    if low.isin(['yes', 'no', 'unsure']).all(): return 'yesno'
    if low.isin(WAI).mean() > .9: return 'wai'
    if (v.map(lambda x: bool(LEAD.match(x))) | low.eq('not applicable')).mean() > .9: return 'ordinal'
    return 'text'

def convert(s, kind, header=''):
    v = s.astype('string').str.strip()
    if kind == 'bool': return v.str.lower().map({'true': True, 'false': False})
    if kind == 'yesno': return v.str.capitalize()
    if kind == 'wai': return v.str.lower().map(WAI)
    if kind == 'ordinal':
        n = v.str.extract(LEAD.pattern)[0].astype('Float64')
        # AUDIT-C Q1 is labelled 1-5 but is scored 0-4.
        if header.startswith('How often do you have a drink containing alcohol'): n = n - 1
        return n
    return v.map(redact)

def convert_frame(d, prefix, id_cols):
    out = pd.DataFrame(index=d.index); xw = []; seen = {}
    for h in d.columns:
        if h in DROP or h in id_cols: continue
        k = kind_of(d[h])
        if k == 'empty': continue
        name = slug(h, prefix)
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1: name += f'_{seen[name]}'
        out[name] = convert(d[h], k, h)
        xw.append(dict(field=name, kind=k, header=h))
    return out, xw

def keep_earliest(d, keys, source, idcol='response_id'):
    d = d.sort_values('submitted_at')
    dup = d.duplicated(keys, keep='first')
    for _, r in d[dup].iterrows():
        log(source, r[idcol], 'repeat submission (original kept)', 'excluded')
    return d[~dup]

def quarantine(d, mask, source, idcol, reason):
    for _, r in d[mask].iterrows(): log(source, r[idcol], reason, 'quarantined')
    return d[~mask]

STAFF_RE = collect_staff(A.pe, A.rx)

# ---------------------------------------------------------------- Retreat Experience Survey
rx = read_fa(A.rx)
rx['response_id'] = rx['Response Id'].str.replace(r'\.0$', '', regex=True)
rx['participant_id'] = k15(rx['SF Retreat Participant ID']); rx['form_rid'] = k15(rx['SF Retreat ID'])
rx['retreat_id'] = rx['participant_id'].map(PID['rid']).astype('string')
rx['retreat_id'] = rx['retreat_id'].fillna(rx['form_rid'].where(rx['form_rid'].isin(set(ret['rid']))))
rx['submitted_at'] = rx['Submitted Date']
test_txt = rx.apply(lambda s: s.astype(str).str.contains(TEST)).any(axis=1)
rx = quarantine(rx, test_txt, 'retreat_experience', 'response_id', 'test submission')
rx = quarantine(rx, rx['retreat_id'].isna(), 'retreat_experience', 'response_id', 'participant/retreat not in roster')
rx = quarantine(rx, rx['retreat_id'].map(lambda r: r in set(ret[ret['is_test']]['rid'])), 'retreat_experience', 'response_id', 'test retreat')
rx = keep_earliest(rx, ['participant_id'], 'retreat_experience')
rx = rx.reset_index(drop=True)

# facilitator slots: name / role id / comments, in header order
ROLES = [('Facilitator 1:', 'Lead Facilitator ID', 'Facilitator 1 Comments:', 'Lead'),
         ('Facilitator 2:', 'Deputy (2IC) Facilitator ID', 'Facilitator 2 Comments:', 'Deputy'),
         ('Facilitator 3:', 'Day Facilitator 1 ID', 'Facilitator 3 Comments:', 'Day 1'),
         ('Facilitator 4:', 'Day Facilitator 2 ID', 'Facilitator 4 Comments:', 'Day 2'),
         ('Facilitator 5:', 'Assistant Facilitator ID', 'Facilitator 5 Comments:', 'Assistant')]
ff = []
for nm, idc, cm, role in ROLES:
    if nm not in rx.columns: continue
    t = rx[['response_id', 'retreat_id', 'submitted_at']].copy()
    t['role'] = role; t['facilitator_id'] = k15(rx[idc]) if idc in rx.columns else pd.NA
    t['facilitator_name_typed'] = rx[nm].str.strip()
    t['comment'] = rx[cm].map(redact) if cm in rx.columns else pd.NA
    ff.append(t[t['facilitator_name_typed'].notna() | t['facilitator_id'].notna()])
ff = pd.concat(ff, ignore_index=True)
miss = ff['facilitator_id'].isna()
for rid_ in ff[miss]['response_id']: log('retreat_experience', rid_, 'facilitator slot has name but no Salesforce ID', 'kept, id blank')

# follow-up consent: free text -> boolean; the text itself is not stored (it can carry contact details)
fu = next((c for c in rx.columns if c.startswith('Would you be open to someone')), None)
def consent(t):
    if not isinstance(t, str): return pd.NA
    s = t.strip().lower()
    if re.match(r"^(no\b|nope|no need|not at this)", s): return False
    return True
rx_conv, xw_rx = convert_frame(rx, 'rx', {'participant_id', 'form_rid', 'retreat_id', 'submitted_at', 'response_id', 'Response Id',
                                          'SF Retreat Participant ID', 'SF Retreat ID', 'Submitted Date'} |
                               {c for r in ROLES for c in r[:3]})
rx_conv = rx_conv.drop(columns=[c for c in rx_conv.columns if c.startswith('rx_would_you_be_open')], errors='ignore')
if fu: rx_conv['rx_open_to_followup'] = rx[fu].map(consent)
rx_out = pd.concat([rx[['response_id', 'participant_id', 'retreat_id', 'submitted_at']], rx_conv], axis=1)

# ---------------------------------------------------------------- Program Experience Survey
pe = read_fa(A.pe)
pe['response_id'] = pe['Response Id'].str.replace(r'\.0$', '', regex=True)
pe['participant_id'] = k15(pe['SF Retreat Participant ID']); pe['form_rid'] = k15(pe['SF Retreat ID'])
pe['retreat_id'] = pe['participant_id'].map(PID['rid']).astype('string')
pe['retreat_id'] = pe['retreat_id'].fillna(pe['form_rid'].where(pe['form_rid'].isin(set(ret['rid']))))
pe['submitted_at'] = pe['Submitted Date']
pe = quarantine(pe, pe['participant_id'].isna(), 'program_experience', 'response_id', 'blank participant ID (not recoverable)')
pe = quarantine(pe, pe['retreat_id'].isna(), 'program_experience', 'response_id', 'participant/retreat not in roster')
pe = quarantine(pe, pe['retreat_id'].isin(set(ret[ret['is_test']]['rid'])), 'program_experience', 'response_id', 'test retreat')
pe = keep_earliest(pe, ['participant_id'], 'program_experience').reset_index(drop=True)
pe['coach_id'] = k15(pe['SF Coach ID']); pe['coach_team_lead_id'] = k15(pe['SF Coach Team Lead ID'])
pe['lead_facilitator_id'] = k15(pe['SF Lead Facilitator ID'])
coach_nm = next(c for c in pe.columns if c.startswith('Our records show that your assigned'))
fac_nm = next(c for c in pe.columns if c.startswith("Our records show that your Program"))
pe['coach_name'] = pe[coach_nm].str.strip(); pe['lead_facilitator_name'] = pe[fac_nm].str.strip()
pe_conv, xw_pe = convert_frame(pe, 'pe', {'participant_id', 'form_rid', 'retreat_id', 'submitted_at', 'response_id', 'Response Id',
                                          'SF Retreat Participant ID', 'SF Retreat ID', 'SF Coach ID', 'SF Coach Team Lead ID',
                                          'SF Lead Facilitator ID', coach_nm, fac_nm, 'Submitted Date'})
# instrument version: alumni matrix + overall-valuable item exist only on the revised form
pe_conv['instrument_version'] = pe['submitted_at'].map(lambda d: 'rev-2026-07' if d >= pd.Timestamp('2026-07-21') else 'pre-rev')
pe_out = pd.concat([pe[['response_id', 'participant_id', 'retreat_id', 'submitted_at', 'coach_id', 'coach_name', 'coach_team_lead_id',
                        'lead_facilitator_id', 'lead_facilitator_name']], pe_conv], axis=1)

# ---------------------------------------------------------------- Symptom Survey Measures
sm = read_fa(A.ssm)
P = referrer_params(sm)
sm['response_id'] = sm['Response Id'].str.replace(r'\.0$', '', regex=True)
sm['timepoint'] = sm['SSM Survey Type'].map({'Pre-SSM': 'pre', 'Post-Program': 'post', '3 months': '3mo', '6 months': '6mo', '9 months': '9mo'})
sm['submitted_at'] = sm['Submitted Date']
param_c = P.get('contactid', pd.Series(index=sm.index, dtype=str))
# Post links put the retreat PARTICIPANT id in 'contactid'; recover and map to the person via the roster.
sm['participant_id'] = k15(sm['SF Retreat Participant ID'])
cross = sm['participant_id'].isna() & (sm['timepoint'] != 'pre') & param_c.astype(str).str.startswith('a1I')
sm.loc[cross, 'participant_id'] = k15(param_c[cross])
sm['person_id'] = k15(sm['SF Contact ID'])
from_param = sm['person_id'].isna() & (sm['timepoint'] == 'pre') & param_c.astype(str).str.startswith('003')
sm.loc[from_param, 'person_id'] = k15(param_c[from_param])
need = sm['person_id'].isna() & sm['participant_id'].notna()
sm.loc[need, 'person_id'] = sm.loc[need, 'participant_id'].map(PID['cid'])
sm['retreat_id'] = sm['participant_id'].map(PID['rid']).astype('string')
sm['retreat_id'] = sm['retreat_id'].fillna(k15(sm['SF Retreat ID']).where(k15(sm['SF Retreat ID']).isin(set(ret['rid']))))
sm['pre_in_roster'] = sm['person_id'].isin(set(R['cid']))
sm = quarantine(sm, sm['timepoint'].isna(), 'symptom', 'response_id', 'unknown survey type')
sm = quarantine(sm, sm['person_id'].isna(), 'symptom', 'response_id', 'cannot link to a person')
test_rids = set(ret[ret['is_test']]['rid'])
sm = quarantine(sm, sm['retreat_id'].isin(test_rids) | sm['SF Retreat Code'].astype(str).str.contains('TEST'), 'symptom', 'response_id', 'test retreat')
sm = keep_earliest(sm, ['person_id', 'timepoint'], 'symptom').reset_index(drop=True)
sub = {c: sm[c].notna() for c in sm.columns if c.startswith('SF Contact Subtype')}
sm['contact_subtype'] = pd.Series(pd.NA, index=sm.index, dtype='string')
for c, m in sub.items(): sm.loc[m, 'contact_subtype'] = c.replace('SF Contact Subtype ', '').lower()
sm_conv, xw_sm = convert_frame(sm, 'sm', {'person_id', 'participant_id', 'retreat_id', 'submitted_at', 'response_id', 'Response Id', 'timepoint',
                                          'SSM Survey Type', 'SF Contact ID', 'SF Application ID', 'SF Retreat Participant ID', 'SF Retreat ID',
                                          'SF Retreat Code', 'Submitted Date', 'pre_in_roster', 'contact_subtype'} | set(sub))
col = lambda pfx: next(c for c in sm_conv.columns if c.startswith(pfx))
def ssum(*pfx):
    return sum(sm_conv[col(p)] for p in pfx)
sm_conv['phq2'] = ssum('sm_little_interest', 'sm_feeling_down')
sm_conv['gad2'] = ssum('sm_feeling_nervous', 'sm_not_being_able_to_stop')
sm_conv['isi2'] = ssum('sm_how_satisfied', 'sm_to_what_extent')
ptsd_items = [c for c in sm_conv.columns if c.startswith(('sm_had_nightmares', 'sm_tried_hard', 'sm_been_constantly', 'sm_felt_numb', 'sm_felt_guilty'))]
sm_conv['ptsd'] = sm_conv[ptsd_items].eq('Yes').sum(axis=1).astype('Float64').where(sm_conv[ptsd_items].notna().any(axis=1))
sm_conv['els'] = sm_conv[col('sm_how_enriched')]
sm_out = pd.concat([sm[['response_id', 'person_id', 'participant_id', 'retreat_id', 'timepoint', 'submitted_at', 'contact_subtype']], sm_conv], axis=1)

# ---------------------------------------------------------------- write
# exact age is deliberately NOT written out; only the bin
ppl_out = ppl[['pid', 'rid', 'cid', 'gender', 'age_bin', 'branch', 'is_veteran', 'is_spouse', 'is_nonveteran']].rename(
    columns={'pid': 'participant_id', 'rid': 'retreat_id', 'cid': 'person_id'})
ret_out = ret_ok.rename(columns={'rid': 'retreat_id', 'code': 'retreat_code', 'start': 'start_date', 'end': 'end_date'}).drop(columns=['is_test'])
tabs = {'participants': ppl_out, 'retreats': ret_out, 'retreat_responses': rx_out, 'facilitator_feedback': ff,
        'program_responses': pe_out, 'symptom_assessments': sm_out}
for n, t in tabs.items(): t.to_csv(f'{A.out}/{n}.csv', index=False)
pd.DataFrame(xw_rx + xw_pe + xw_sm).to_csv(f'{A.out}/field_crosswalk.csv', index=False)
dq = pd.DataFrame(DQ); dq.to_csv(f'{A.out}/data_quality_log.csv', index=False)

print({n: len(t) for n, t in tabs.items()})
print('\nquarantine / exclusion summary:')
print(dq.groupby(['source', 'reason', 'action']).size().to_string() if len(dq) else 'none')
