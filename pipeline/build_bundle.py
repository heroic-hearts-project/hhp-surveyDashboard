#!/usr/bin/env python3
"""Build the demo bundle (aggregates only) and the restricted safety review list.

site/data/bundle.json   -> served to the browser. Contains counts only: no responses, no free text, no person or response IDs.
restricted/*.csv        -> staff-only. Never publish or commit.

Disclosure rules enforced here (not in the browser):
  * Retreat-level cells with fewer than MIN respondents are pooled into one "small retreats" bucket (dropped if that is also < MIN).
  * Item-level counts with fewer than MIN answers are blanked.
  * Coach / facilitator rows need MIN_STAFF respondents or they are not published.
  * Demographic cells under MIN are merged into "Other"; if that leaves 1-2 people it is folded into the largest cell.
"""
import argparse, json, os, re, difflib
import pandas as pd
from openpyxl import load_workbook

ap = argparse.ArgumentParser()
ap.add_argument('--data', default='data_out')
ap.add_argument('--dict', required=True, help='data dictionary xlsx (sheet "fields 2")')
ap.add_argument('--site', default='site/data')
ap.add_argument('--restricted', default='restricted')
ap.add_argument('--asof', default='')
A = ap.parse_args()
MIN, MIN_STAFF = 3, 5
os.makedirs(A.site, exist_ok=True); os.makedirs(A.restricted, exist_ok=True)

rd = lambda n: pd.read_csv(f'{A.data}/{n}.csv', dtype={'retreat_id': str, 'participant_id': str, 'person_id': str})
ret, ppl, rx, pe, sm, ff = (rd(n) for n in ['retreats', 'participants', 'retreat_responses', 'program_responses', 'symptom_assessments', 'facilitator_feedback'])
xw = pd.read_csv(f'{A.data}/field_crosswalk.csv')
CODE = ret.set_index('retreat_id')['retreat_code'].to_dict()
for d in (rx, pe, sm): d['code'] = d['retreat_id'].map(CODE)

def clean_label(h):
    t = re.sub(r'^\s*\d+[a-z]?\.\s*', '', str(h)).strip()
    t = re.sub(r'^[a-z]\.\s+', '', t).rstrip('.')
    return t[:1].upper() + t[1:]

def find(sub, prefix, kinds=('ordinal', 'wai', 'yesno')):
    m = xw[xw.field.str.startswith(prefix) & xw.header.str.lower().str.contains(sub.lower(), regex=False) & xw.kind.isin(kinds)]
    if m.empty: raise SystemExit(f'field not found: {prefix} / {sub}')
    return m.iloc[0].field

RXG = [('Overall experience', ['my overall retreat experience', 'welcome and included', 'safe and supported at all times', 'organized and well coordinated', 'where i needed to be', 'would recommend a similar retreat']),
       ('Retreat center', ['destination was desirable', 'accommodations were', 'meals were', 'onsite staff', 'emergency medical plan']),
       ('Programming', ['spacing of ceremonies', 'number of ceremonies', 'sharing circles', 'integration activities such as']),
       ('Facilitators', ['professional, ethical', 'knowledgeable about the medicines', 'right skills', 'culturally competent']),
       ('Ceremonies', ['setting where i consumed', 'rituals and practices', 'spiritually safe'])]
PEG = [('Welcome packet & preparation', ['welcome packet was clear', 'before my retreat in a timely', 'preparation diet', 'group signal chat easily', 'properly pack', 'spouse received', 'itinerary in a timely', 'flights and hotel']),
       ('Group coaching', ['group coaching calls were scheduled', 'knew when the calls', 'who was leading', 'effectively managed', 'arrived at my retreat feeling', 'found the group calls useful', 'opportunity to share', 'enough preparation sessions with my group', 'enough integration sessions with my group']),
       ('Retreat & integration, as seen from the program survey', ['retreat was a valuable', 'facilitation staff was excellent', 'extremely well supported during my integration', 'parts of the program that could be dropped']),
       ('Overall', ['got something valuable'])]
ALUMNI = ['monthly alumni calls', 'alumni group signal', 'alumni announcements', 'weekly women', 'trauma release', 'breathwork', 'hope project', "guide to psychedelics", '21-day mindfulness', 'resources that i need']
COACH_SAT = ['scheduling one-on-one', 'coach was organized', 'on track to complete all 6', 'coach was knowledgeable', 'comfortable reaching out',
             'helpful preparation and integration support', 'well prepared when i arrived', 'enough preparation sessions with my coach', 'enough integration sessions with my coach', 'recommend this coach']

groups, Q = [], {}
def add_group(view, title, subs, prefix, kinds=('ordinal',)):
    ids = []
    for s in subs:
        f = find(s, prefix, kinds); ids.append(f)
        Q[f] = dict(t=clean_label(xw[xw.field == f].iloc[0].header), s=prefix[:-1], k='yn' if xw[xw.field == f].iloc[0].kind == 'yesno' else 'lk')
    groups.append(dict(view=view, title=title, q=ids))
    return ids
for t, s in RXG: add_group('retreat', t, s, 'rx_')
for t, s in PEG: add_group('program', t, s, 'pe_')
alumni_ids = add_group('program', 'Alumni resources (revised form only)', ALUMNI, 'pe_', ('yesno',))
coach_ids = add_group('coach_tbl', 'Coaching', COACH_SAT, 'pe_')
fac_ids = [f for g in groups if g['title'] in ('Facilitators', 'Ceremonies') for f in g['q']]
wai_ids = xw[xw.field.str.startswith('pe_') & (xw.kind == 'wai')].field.tolist()
groups = [g for g in groups if g['view'] != 'coach_tbl']
LK_ALL = [f for g in groups for f in g['q'] if Q[f]['k'] == 'lk']

# ---------------------------------------------------------------- aggregation helpers
def counts(series, yn=False):
    s = series.dropna()
    if yn: return [int((s == 'Yes').sum()), int((s == 'No').sum()), int((s == 'Unsure').sum())]
    s = pd.to_numeric(s, errors='coerce').dropna()
    return [int((s == k).sum()) for k in range(1, 6)]

def agg(df, fields):
    out = {}
    for f in fields:
        if f not in df: continue
        c = counts(df[f], Q.get(f, {}).get('k') == 'yn')
        out[f] = c if sum(c) >= MIN else None
    return out

def per_retreat(df, fields):
    out, small = {}, []
    for code, g in df.groupby('code'):
        if len(g) >= MIN: out[code] = dict(n=len(g), q=agg(g, fields))
        else: small.append(g)
    if small:
        g = pd.concat(small)
        if len(g) >= MIN: out['_small'] = dict(n=len(g), q=agg(g, fields), small=True)
    return out

all_pe_fields = [f for g in groups if g['view'] == 'program' for f in g['q']]
all_rx_fields = [f for g in groups if g['view'] == 'retreat' for f in g['q']]
RX_AGG = per_retreat(rx.dropna(subset=['code']), all_rx_fields)
PE_AGG = per_retreat(pe.dropna(subset=['code']), all_pe_fields)

# ---------------------------------------------------------------- retreats + demographics
shown = ret[ret.status.isin(['completed', 'in_progress'])].copy()
shown['place'] = shown['city'].fillna('Unspecified').str.split(',').str[0].str.strip()
def merge_small(counter):
    big = {k: v for k, v in counter.items() if v >= MIN}; other = sum(v for v in counter.values() if v < MIN)
    if other and not big: return {'Other': other} if other >= MIN else {'Suppressed': other}
    if 0 < other < MIN: big[max(big, key=big.get)] += other
    elif other: big['Other'] = other
    return big
dem = {}
for rid, g in ppl.groupby('retreat_id'):
    c = CODE.get(rid)
    if c is None or rid not in set(shown.retreat_id): continue
    dem[c] = dict(n=len(g), vets=int(g.is_veteran.sum()),
                  gender=merge_small(g.gender.value_counts().to_dict()),
                  age=merge_small(g.age_bin.fillna('Unknown').value_counts().to_dict()),
                  branch=merge_small(g.branch.value_counts().to_dict()))
retreats = []
for _, r in shown.sort_values('start_date').iterrows():
    c = r.retreat_code
    retreats.append(dict(code=c, site=r.site_code if isinstance(r.site_code, str) else '', start=r.start_date[:10], end=str(r.end_date)[:10], loc=r.location_type, med=r.medicine, place=r.place,
                         tags=r.cohort_tags if isinstance(r.cohort_tags, str) else '', enrolled=int(r.enrolled_count),
                         rx_n=RX_AGG.get(c, {}).get('n'), pe_n=PE_AGG.get(c, {}).get('n')))

# ---------------------------------------------------------------- coaches & facilitators (staff: MIN_STAFF)
coaches = []
pe_c = pe.dropna(subset=['coach_id']).copy()
pe_c['wai'] = pe_c[wai_ids].mean(axis=1)
for cid, g in pe_c.groupby('coach_id'):
    if len(g) < MIN_STAFF: continue
    name = g.coach_name.dropna().mode()
    coaches.append(dict(name=name.iloc[0] if len(name) else 'Unnamed coach', n=len(g), q=agg(g, coach_ids), wai=round(float(g.wai.mean()), 2) if g.wai.notna().any() else None))
for c in coach_ids: Q[c]['coach'] = True
lead = ff[ff.role == 'Lead'].drop_duplicates('response_id')
rxl = rx.merge(lead[['response_id', 'facilitator_id', 'facilitator_name_typed']], on='response_id', how='left')
rxl['fkey'] = rxl.facilitator_id.fillna(rxl.facilitator_name_typed)
facilitators = []
for k, g in rxl.dropna(subset=['fkey']).groupby('fkey'):
    if len(g) < MIN_STAFF: continue
    name = g.facilitator_name_typed.dropna().mode()
    facilitators.append(dict(name=name.iloc[0] if len(name) else 'Unnamed facilitator', n=len(g), retreats=int(g.code.nunique()), q=agg(g, fac_ids)))

# ---------------------------------------------------------------- outcomes (paired pre/post, aggregate only)
MEAS = [('phq2', 'Depression (PHQ-2)', 3, '>='), ('gad2', 'Anxiety (GAD-2)', 3, '>='), ('isi2', 'Insomnia (ISI-2)', 6, '>='), ('ptsd', 'PTSD (PC-PTSD-5)', 4, '>='), ('els', 'Enriched life', 3, '<=')]
pre = sm[sm.timepoint == 'pre'].set_index('person_id'); post = sm[sm.timepoint == 'post'].set_index('person_id')
both = pre.index.intersection(post.index)
pos = lambda v, c, d: v >= c if d == '>=' else v <= c
outcomes = []
for mid, label, cut, d in MEAS:
    a, z = pre.loc[both, mid], post.loc[both, mid]; ok = a.notna() & z.notna(); a, z = a[ok], z[ok]
    bp = a[[pos(v, cut, d) for v in a]].index
    better = same = worse = 0
    for p in bp:
        if mid == 'els': dl = z[p] - a[p]; b, w = dl >= 2, dl <= -2
        else: b, w = not pos(z[p], cut, d), z[p] > a[p]
        better += bool(b); worse += bool((not b) and w); same += bool((not b) and (not w))
    n_pos = len(bp)
    outcomes.append(dict(id=mid, label=label, pairs=int(len(a)), n_pos=n_pos,
                         better=better if n_pos >= MIN else None, same=same if n_pos >= MIN else None, worse=worse if n_pos >= MIN else None,
                         pos_pre=int(sum(pos(v, cut, d) for v in a)) if len(a) >= MIN else None,
                         pos_post=int(sum(pos(v, cut, d) for v in z)) if len(a) >= MIN else None))

# ---------------------------------------------------------------- safety: rules from the dictionary, counts only
norm = lambda t: re.sub(r'[^a-z0-9]+', ' ', re.sub(r'^\s*\d+[a-z]?\.\s*', '', str(t).lower())).strip()
ws = load_workbook(A.dict, data_only=True)['fields 2']
RULES = {}
for r in range(4, ws.max_row + 1):
    txt, sig = ws.cell(r, 4).value, ws.cell(r, 7).value
    m = re.search(r'values? of ([\d, or]+)', str(sig or ''))
    if txt and m: RULES[norm(txt)] = max(map(int, re.findall(r'\d', m.group(1))))
rule_for = {}
for _, x in xw[xw.kind == 'ordinal'].iterrows():
    n = norm(x.header)
    k = n if n in RULES else (difflib.get_close_matches(n, list(RULES), 1, .9) or [None])[0]
    if k and x.field in Q and Q[x.field]['k'] == 'lk' and x.field not in coach_ids: rule_for[x.field] = RULES[k]
rule_for = {f: v for f, v in rule_for.items() if f in Q}

NEG = re.compile(r"\b(unsafe|dismiss\w*|ignor\w*|disrespect\w*|harass\w*|assault\w*|inappropriate|uncomfortable|scared|unprofessional|abus\w*|injur\w*|hospital\w*|emergency|panic\w*|neglect\w*|unsupported|disorganized|terrible|rude|touched (me|my)|cross\w* (a |the )?(boundar\w*|line)|medical (condition|issue|emergency|history)|not informed|never (told|explained))\b", re.I)
NEGATION = re.compile(r"(never|not|no|nothing|n't|without|nor)\W+(?:\w+\W+){0,2}$", re.I)
def text_flag(t):
    if not isinstance(t, str): return None
    for m in NEG.finditer(t):
        if NEGATION.search(t[max(0, m.start() - 30):m.start()]): continue
        return m.group(0).lower()

review = []; S_RET = {'rx': {}, 'pe': {}}; S_ITEM = {}; text_flagged = 0
for sv, df in (('rx', rx), ('pe', pe)):
    fields = [f for f in rule_for if f.startswith(sv + '_')]
    texts = [x.field for x in xw[xw.field.str.startswith(sv + '_') & (xw.kind == 'text')].itertuples() if 'please enter the name' not in x.header.lower()]
    for _, row in df.iterrows():
        fl = [f for f in fields if pd.notna(row[f]) and row[f] <= rule_for[f]]
        for f in fl:
            S_ITEM[f] = S_ITEM.get(f, 0) + 1
            review.append(dict(kind='rating', survey=sv, response_id=row.response_id, retreat=row.code, submitted=str(row.submitted_at)[:10], item=Q[f]['t'],
                               value=int(row[f]), rule=f'<= {rule_for[f]}', open_to_followup=row.get('rx_open_to_followup') if sv == 'rx' else ''))
        tf = [(f, text_flag(row[f])) for f in texts if f in row and text_flag(row[f])]
        for f, kw in tf:
            text_flagged += 1
            review.append(dict(kind='comment', survey=sv, response_id=row.response_id, retreat=row.code, submitted=str(row.submitted_at)[:10],
                               item=clean_label(xw[xw.field == f].iloc[0].header), value=row[f], rule=f'keyword: {kw}',
                               open_to_followup=row.get('rx_open_to_followup') if sv == 'rx' else ''))
        if fl and row.code in (RX_AGG if sv == 'rx' else PE_AGG):
            S_RET[sv][row.code] = S_RET[sv].get(row.code, 0) + 1
for sv in S_RET: S_RET[sv] = {k: (v if v >= MIN else None) for k, v in S_RET[sv].items()}
for k in (set(RX_AGG) | set(PE_AGG)):  # retreats with zero flags must read 0, not missing
    for sv, A_ in (('rx', RX_AGG), ('pe', PE_AGG)):
        if k in A_ and k not in S_RET[sv]: S_RET[sv][k] = 0
safety = dict(by_retreat=S_RET, by_item={f: (v if v >= MIN else None) for f, v in S_ITEM.items()},
              rules={f: rule_for[f] for f in rule_for}, comments_for_review=text_flagged if text_flagged >= MIN else None,
              rated_items=len(rule_for))
rv = pd.DataFrame(review)
if len(rv): rv.sort_values(['submitted'], ascending=False).to_csv(f'{A.restricted}/safety_review.csv', index=False)


# ---------------------------------------------------------------- symptoms over time (all assessments, not just pairs)
TPS = [('pre', 'Before program'), ('post', 'After program'), ('3mo', '3 months'), ('6mo', '6 months'), ('9mo', '9 months')]
SM_ITEMS = {'phq2': [('sm_little_interest_or_pleasure_in_doing_things', 'Little interest or pleasure in doing things', 'ge2'), ('sm_feeling_down_depressed_or_hopeless', 'Feeling down, depressed or hopeless', 'ge2')],
            'gad2': [('sm_feeling_nervous_anxious_or_on_edge', 'Feeling nervous, anxious or on edge', 'ge2'), ('sm_not_being_able_to_stop_or_control_worrying', 'Not being able to stop or control worrying', 'ge2')],
            'ptsd': [('sm_had_nightmares_about_the_event_s_or_thought_about_the_e', 'Nightmares or unwanted thoughts about the event', 'yes'), ('sm_tried_hard_not_to_think_about_the_event_s_or_went_out_o', 'Avoided thinking about or reminders of the event', 'yes'),
                     ('sm_been_constantly_on_guard_watchful_or_easily_startled', 'Constantly on guard or easily startled', 'yes'), ('sm_felt_numb_or_detached_from_people_activities_or_your_su', 'Felt numb or detached from people and activities', 'yes'),
                     ('sm_felt_guilty_or_unable_to_stop_blaming_yourself_or_other', 'Felt guilty or unable to stop blaming yourself', 'yes')]}
def item_hit(series, rule):
    s = series.dropna()
    if rule == 'yes': return int((s == 'Yes').sum()), len(s)
    v = pd.to_numeric(s, errors='coerce').dropna(); return int((v >= 2).sum()), len(v)
sym = []
for mid, label, cut, d in MEAS:
    tp = {}
    for t, _ in TPS:
        g = sm[sm.timepoint == t]; v = pd.to_numeric(g[mid], errors='coerce').dropna()
        ok = len(v) >= MIN
        tp[t] = dict(n=int(len(v)) if ok else None, pos=int(sum(pos(x, cut, d) for x in v)) if ok else None, mean=round(float(v.mean()), 2) if ok else None)
    items = []
    for col, lab, rule in SM_ITEMS.get(mid, []):
        row = {}
        for t, _ in TPS:
            h, n = item_hit(sm[sm.timepoint == t][col], rule) if col in sm else (0, 0)
            row[t] = dict(n=n, hit=h) if n >= MIN and h >= MIN or (n >= MIN and h == 0) else (dict(n=n, hit=None) if n >= MIN else None)
        items.append(dict(label=lab, tp=row, rule=rule))
    sym.append(dict(id=mid, label=label, cutoff=cut, dir=d, tp=tp, items=items))

bundle = dict(meta=dict(generated=A.asof, label='Test extract', min_cell=MIN, min_staff=MIN_STAFF,
                        n_pairs=int(len(both)), counts=dict(rx=len(rx), pe=len(pe), sm=len(sm))),
              q=Q, groups=groups, alumni=alumni_ids, coach_items=coach_ids, fac_items=fac_ids, lk=LK_ALL,
              retreats=retreats, rx=RX_AGG, pe=PE_AGG, dem=dem, coaches=sorted(coaches, key=lambda c: -c['n']),
              facilitators=sorted(facilitators, key=lambda c: -c['n']), outcomes=outcomes, safety=safety, symptoms=dict(timepoints=[dict(id=t, label=l) for t, l in TPS], measures=sym))
json.dump(bundle, open(f'{A.site}/bundle.json', 'w'), separators=(',', ':'))
print('retreats', len(retreats), '| rx buckets', len(RX_AGG), '| pe buckets', len(PE_AGG), '| coaches', len(coaches), '| facilitators', len(facilitators),
      '| pairs', len(both), '| rated items with rules', len(rule_for), '| review rows', len(rv), '| bundle KB', round(os.path.getsize(f'{A.site}/bundle.json') / 1024))
