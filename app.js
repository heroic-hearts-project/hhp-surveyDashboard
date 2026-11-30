/* HHP Evaluation Console — aggregate-only demo. The bundle contains counts, never responses or free text. */
(function (root) {
  'use strict';
  var B = null, view = 'overview', sel = { retreat: '_all', q: null, group: null, qview: 'retreat' };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var sum = function (a) { return a.reduce(function (x, y) { return x + y; }, 0); };
  var pct = function (x) { return Math.round(x * 100); };
  var DEM_COLORS = ['#1C2906', '#4D6A17', '#8AA544', '#D6F25F', '#E3A57F', '#B8482C'];

  /* ---- data helpers (pure; exported for tests) ---- */
  function addCounts(a, b) { if (!b) return a; if (!a) return b.slice(); return a.map(function (v, i) { return v + b[i]; }); }
  // Pool every retreat bucket (incl. pooled small retreats) for one survey -> {n, q:{field:counts}}
  function pool(src, fields, only) {
    var n = 0, q = {};
    Object.keys(src).forEach(function (k) {
      if (only && only !== '_all' && k !== only) return;
      var r = src[k]; n += r.n;
      fields.forEach(function (f) { if (r.q[f]) q[f] = addCounts(q[f], r.q[f]); });
    });
    fields.forEach(function (f) { if (q[f] && sum(q[f]) < B.meta.min_cell) delete q[f]; });
    return { n: n, q: q };
  }
  function favorable(c, kind) { // share of 4-5 (lk) or Yes (yn) among answered
    if (!c) return null;
    var tot = kind === 'yn' ? sum(c) : sum(c), good = kind === 'yn' ? c[0] : c[3] + c[4];
    return tot ? good / tot : null;
  }
  function allFields(view) { var o = []; B.groups.forEach(function (g) { if (g.view === view) g.q.forEach(function (f) { o.push(f); }); }); return o; }
  function retreatLabel(code) { var r = B.retreats.filter(function (x) { return x.code === code; })[0]; return r ? code + (r.place && r.place !== 'Unspecified' ? ' · ' + r.place : r.site ? ' · ' + r.site : '') + (r.med ? ' · ' + r.med : '') : code === '_small' ? 'Smaller retreats (pooled)' : code; }
  function heroOutcome() {
    var o = B.outcomes.filter(function (x) { return x.id === 'phq2'; })[0];
    return o && o.n_pos >= B.meta.min_cell && o.better != null ? o : null;
  }

  /* ---- components ---- */
  function legend() { return '<div class="legend"><span class="l1">Strongly disagree</span><span class="l2">Disagree</span><span class="l3">Neutral</span><span class="l4">Agree</span><span class="l5">Strongly agree</span></div>'; }
  function likertRow(label, c, kind) {
    if (!c) return '<div class="q"><div class="lbl">' + esc(label) + '</div><div class="na">Not enough responses to show</div><div></div></div>';
    var t = sum(c), f = favorable(c, kind), bars;
    if (kind === 'yn') bars = ['yes', 'no', 'uns'].map(function (k, i) { return '<i class="' + k + '" style="width:' + (c[i] / t * 100) + '%" title="' + ['Yes', 'No', 'Unsure'][i] + ': ' + c[i] + '"></i>'; }).join('');
    else bars = c.map(function (v, i) { return '<i class="l' + (i + 1) + '" style="width:' + (v / t * 100) + '%" title="' + v + ' of ' + t + '"></i>'; }).join('');
    return '<div class="q"><div class="lbl">' + esc(label) + '</div><div class="bar" role="img" aria-label="' + pct(f) + ' percent favorable">' + bars + '</div><div class="fav">' + pct(f) + '%<small>n=' + t + '</small></div></div>';
  }
  function group(g, data) {
    var yn = g.q.length && B.q[g.q[0]].k === 'yn';
    return '<section class="card"><h3>' + esc(g.title) + '</h3><div class="sub"></div>' + (yn ? '<p class="small muted" style="margin-bottom:8px">Share answering “Yes”</p>' : legend()) +
      g.q.map(function (f) { return likertRow(B.q[f].t, data.q[f], B.q[f].k); }).join('') + '</section>';
  }
  function demBlock(title, obj, total) {
    if (Object.keys(obj).every(function (k) { return k === 'Other' || k === 'Suppressed'; })) return '';
    var keys = Object.keys(obj).sort(function (a, b) { return obj[b] - obj[a]; });
    return '<div class="dem"><h3>' + title + '</h3><div class="dbar">' + keys.map(function (k, i) { var w = obj[k] / total * 100; return '<i style="width:' + w + '%;background:' + DEM_COLORS[i % 6] + ';color:' + (i === 3 ? '#1C2906' : '#fff') + '" title="' + esc(k) + ': ' + obj[k] + '">' + (w > 14 ? pct(obj[k] / total) + '%' : '') + '</i>'; }).join('') + '</div><div class="dleg">' +
      keys.map(function (k, i) { return '<span style="--c:' + DEM_COLORS[i % 6] + '">' + esc(k) + ' (' + obj[k] + ')</span>'; }).join('') + '</div></div>';
  }
  function retreatSelect(opts) {
    var sources = B.rx, o = '<option value="_all">All retreats</option>';
    Object.keys(opts).filter(function (k) { return k !== '_small'; }).sort().reverse().forEach(function (k) { o += '<option value="' + esc(k) + '"' + (sel.retreat === k ? ' selected' : '') + '>' + esc(retreatLabel(k)) + ' (n=' + opts[k].n + ')</option>'; });
    if (opts._small) o += '<option value="_small"' + (sel.retreat === '_small' ? ' selected' : '') + '>Smaller retreats, pooled (n=' + opts._small.n + ')</option>';
    return '<select id="sel-retreat" aria-label="Retreat">' + o + '</select>';
  }

  /* ---- views ---- */
  function vOverview() {
    var o = heroOutcome(), rxf = allFields('retreat'), P = pool(B.rx, rxf), ov = P.q[B.groups[0].q[0]];
    var done = B.retreats.length, enrolled = sum(B.retreats.map(function (r) { return r.enrolled; }));
    var headline = o ? 'Of <b>' + o.n_pos + '</b> veterans screening positive for depression before the program, <b>' + o.better + '</b> no longer did afterwards.' : 'Early results from the Heroic Hearts programs.';
    var h = '<section class="hero"><div class="eyebrow">Program snapshot</div><h1>' + headline + '</h1><p>Matched before-and-after screening results, plus what participants told us about their retreat and preparation. Figures are aggregated, and small groups are hidden to protect privacy.</p><div class="stats">' +
      '<div class="stat"><b>' + done + '</b><span>retreats on record</span></div><div class="stat"><b>' + enrolled + '</b><span>participants enrolled</span></div>' +
      '<div class="stat"><b>' + B.meta.counts.rx + '</b><span>retreat surveys</span></div><div class="stat"><b>' + B.meta.n_pairs + '</b><span>matched before/after pairs</span></div>' +
      (ov ? '<div class="stat"><b>' + pct(favorable(ov, 'lk')) + '%</b><span>rate their overall retreat 4–5 of 5</span></div>' : '') + '</div></section>';
    h += '<div class="grid g2">' + outcomesCard() + retreatsCard() + '</div>';
    return h;
  }
  function outcomesCard() {
    var h = '<section class="card"><h2>Before and after</h2><div class="sub">Share of the ' + B.meta.n_pairs + ' matched participants at or past the clinical cutoff.</div>';
    B.outcomes.forEach(function (o) {
      if (o.pos_pre == null) { h += '<div class="out"><h3>' + esc(o.label) + '</h3><div class="muted small">Not enough matched pairs to show.</div></div>'; return; }
      var n = o.pairs, chips = o.better != null ? '<div class="chips"><span class="chip good">' + o.better + ' of ' + o.n_pos + (o.id === 'els' ? ' improved by 2 or more points' : ' improved below the cutoff') + '</span></div>' : '';
      h += '<div class="out"><h3>' + esc(o.label) + '</h3><div class="row"><span>Before</span><div class="track pre"><i style="width:' + o.pos_pre / n * 100 + '%"></i></div><b>' + pct(o.pos_pre / n) + '%</b></div>' +
        '<div class="row"><span>After</span><div class="track post"><i style="width:' + o.pos_post / n * 100 + '%"></i></div><b>' + pct(o.pos_post / n) + '%</b></div>' + chips + '</div>';
    });
    return h + '<p class="small muted" style="margin-top:12px">Pairs are matched by person. Not a controlled study, so change cannot be attributed to the program alone.</p></section>';
  }
  function retreatsCard() {
    var rows = B.retreats.slice().reverse().slice(0, 12).map(function (r) {
      return '<tr><td><b>' + esc(r.code) + '</b><div class="small muted">' + esc(r.start) + (r.tags ? ' · ' + esc(r.tags) : '') + '</div></td><td>' + esc(r.place !== 'Unspecified' ? r.place : (r.site || '')) + (r.place !== 'Unspecified' && r.site ? ' <span class="small muted">' + esc(r.site) + '</span>' : '') + '</td><td>' + esc(r.med || '') + '</td><td class="num">' + r.enrolled + '</td><td class="num">' + (r.rx_n == null ? '–' : r.rx_n) + '</td></tr>';
    }).join('');
    return '<section class="card"><h2>Recent retreats</h2><div class="sub">Survey counts under ' + B.meta.min_cell + ' show as –.</div><div class="tw"><table><thead><tr><th>Retreat</th><th>Location</th><th>Medicine</th><th class="num">Enrolled</th><th class="num">Surveys</th></tr></thead><tbody>' + rows + '</tbody></table></div></section>';
  }

  function vRetreat() {
    var fields = allFields('retreat'), P = pool(B.rx, fields, sel.retreat);
    var h = '<div class="pagehead"><h1 style="font-size:32px">Retreat feedback</h1><p>How participants rated the retreat itself, straight after they returned.</p></div>';
    h += '<div class="controls">' + retreatSelect(B.rx) + '<span class="muted">' + P.n + ' survey' + (P.n === 1 ? '' : 's') + '</span></div>';
    if (sel.retreat !== '_all' && sel.retreat !== '_small' && B.dem[sel.retreat]) {
      var d = B.dem[sel.retreat];
      h += '<section class="card" style="margin-bottom:20px"><h2>Who attended</h2><div class="sub">' + d.n + ' people · ' + d.vets + ' veterans</div><div class="grid g3">' + demBlock('Gender', d.gender, d.n) + demBlock('Age', d.age, d.n) + demBlock('Branch', d.branch, d.n) + '</div></section>';
    }
    h += '<div class="grid g2">' + B.groups.filter(function (g) { return g.view === 'retreat'; }).map(function (g) { return group(g, P); }).join('') + '</div>';
    return h;
  }

  function vProgram() {
    var fields = allFields('program'), P = pool(B.pe, fields, sel.retreat);
    var h = '<div class="pagehead"><h1 style="font-size:32px">Preparation & integration</h1><p>Feedback from the post-program survey: the welcome packet, group coaching, and how supported people felt.</p></div>';
    h += '<div class="controls">' + retreatSelect(B.pe) + '<span class="muted">' + P.n + ' survey' + (P.n === 1 ? '' : 's') + '</span></div>';
    h += '<div class="grid g2">' + B.groups.filter(function (g) { return g.view === 'program'; }).map(function (g) { return group(g, P); }).join('') + '</div>';
    return h;
  }

  function staffTable(rows, items, label) {
    if (!rows.length) return '<div class="empty">No ' + label + ' has ' + B.meta.min_staff + ' or more responses yet, so none are shown.</div>';
    var h = '<div class="tw"><table><thead><tr><th>' + label + '</th><th class="num">Responses</th>' + (rows[0].retreats ? '<th class="num">Retreats</th>' : '') + '<th>Favorable (agree or strongly agree)</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var fs = items.map(function (f) { return favorable(r.q[f], 'lk'); }).filter(function (x) { return x != null; });
      var avg = fs.length ? fs.reduce(function (a, b) { return a + b; }, 0) / fs.length : null;
      h += '<tr><td><b>' + esc(r.name) + '</b></td><td class="num">' + r.n + '</td>' + (r.retreats ? '<td class="num">' + r.retreats + '</td>' : '') +
        '<td>' + (avg == null ? '<span class="muted">–</span>' : '<div class="track post" style="max-width:220px;display:inline-block;width:150px;vertical-align:middle"><i style="width:' + avg * 100 + '%"></i></div> <b>' + pct(avg) + '%</b> <span class="small muted">across ' + fs.length + ' items</span>') + '</td></tr>';
    });
    return h + '</tbody></table></div>';
  }
  function vStaff() {
    return '<div class="pagehead"><h1 style="font-size:32px">Coaches & facilitators</h1><p>Shown only when ' + B.meta.min_staff + ' or more participants responded. Treat as a conversation starter, not a performance rating; a handful of responses is a small sample.</p></div>' +
      '<div class="grid"><section class="card"><h2>Coaches</h2><div class="sub">Average favorable share across the coaching items.</div>' + staffTable(B.coaches, B.coach_items, 'Coach') + '</section>' +
      '<section class="card"><h2>Lead facilitators</h2><div class="sub">Average favorable share across facilitator and ceremony items on the retreat survey.</div>' + staffTable(B.facilitators, B.fac_items, 'Facilitator') + '</section></div>';
  }

  function vExplorer() {
    var qs = Object.keys(B.q); if (!sel.q || !B.q[sel.q]) sel.q = qs[0];
    var f = sel.q, meta = B.q[f], src = meta.s === 'rx' ? B.rx : B.pe, P = pool(src, [f]);
    var opts = B.groups.map(function (g) { return '<optgroup label="' + esc(g.title) + '">' + g.q.map(function (x) { return '<option value="' + esc(x) + '"' + (x === f ? ' selected' : '') + '>' + esc(B.q[x].t.slice(0, 90)) + '</option>'; }).join('') + '</optgroup>'; }).join('');
    var h = '<div class="pagehead"><h1 style="font-size:32px">Survey explorer</h1><p>Pick any question to see how answers are distributed overall and by retreat. Free-text answers are not shown here.</p></div>';
    h += '<div class="controls"><select id="sel-q" aria-label="Question" style="max-width:100%">' + opts + '</select></div>';
    h += '<section class="card" style="margin-bottom:20px"><h2>' + esc(meta.t) + '</h2><div class="sub">' + (meta.s === 'rx' ? 'Retreat survey' : 'Program survey') + '</div>' + (meta.k === 'yn' ? '' : legend()) + likertRow('All retreats', P.q[f], meta.k) + '</section>';
    var rows = Object.keys(src).sort().reverse().map(function (k) { return likertRow(retreatLabel(k), src[k].q[f], meta.k); }).join('');
    h += '<section class="card"><h2>By retreat</h2><div class="sub">Retreats with fewer than ' + B.meta.min_cell + ' answers are pooled or hidden.</div>' + rows + '</section>';
    return h;
  }

  function vSafety() {
    var S = B.safety, mc = B.meta.min_cell;
    var itemRows = Object.keys(S.by_item).map(function (f) { return { f: f, v: S.by_item[f] }; }).sort(function (a, b) { return (b.v || 0) - (a.v || 0); });
    var retRows = []; ['rx', 'pe'].forEach(function (sv) { Object.keys(S.by_retreat[sv]).forEach(function (k) { retRows.push({ sv: sv, k: k, v: S.by_retreat[sv][k], n: (sv === 'rx' ? B.rx : B.pe)[k].n }); }); });
    retRows.sort(function (a, b) { return (b.v || 0) - (a.v || 0); });
    var h = '<div class="pagehead"><h1 style="font-size:32px">Safety & quality</h1><p>Counts of responses where someone rated a safety or care item at the low end. No comments or identities appear in this dashboard. Follow-up happens through a separate, restricted staff review list.</p></div>';
    h += '<div class="note">Counts below ' + mc + ' are hidden (shown as “&lt;' + mc + '”). A zero is a true zero.</div>';
    h += '<div class="grid g3"><section class="card kpi"><span class="muted">Items monitored</span><span class="big">' + S.rated_items + '</span></section>' +
      '<section class="card kpi"><span class="muted">Surveys reviewed (retreat + program)</span><span class="big">' + (B.meta.counts.rx + B.meta.counts.pe) + '</span></section>' +
      '<section class="card kpi"><span class="muted">Comments flagged for staff review</span><span class="big">' + (S.comments_for_review == null ? '&lt;' + mc : S.comments_for_review) + '</span></section></div>';
    h += '<div class="grid g2" style="margin-top:20px"><section class="card"><h2>By question</h2><div class="sub">Responses at or below the flag threshold.</div><div class="tw"><table><tbody>' +
      itemRows.map(function (r) { return '<tr><td>' + esc(B.q[r.f] ? B.q[r.f].t : r.f) + '</td><td class="num"><b>' + (r.v == null ? '&lt;' + mc : r.v) + '</b></td></tr>'; }).join('') + '</tbody></table></div></section>' +
      '<section class="card"><h2>By retreat</h2><div class="sub">Responses with at least one flag.</div><div class="tw"><table><thead><tr><th>Retreat</th><th>Survey</th><th class="num">Responses</th><th class="num">Flagged</th></tr></thead><tbody>' +
      retRows.map(function (r) { return '<tr><td>' + esc(retreatLabel(r.k)) + '</td><td>' + (r.sv === 'rx' ? 'Retreat' : 'Program') + '</td><td class="num">' + r.n + '</td><td class="num"><b>' + (r.v == null ? '&lt;' + mc : r.v) + '</b></td></tr>'; }).join('') + '</tbody></table></div></section></div>';
    return h;
  }


  function vSymptoms() {
    var Y = B.symptoms, tps = Y.timepoints, mc = B.meta.min_cell;
    var POSL = { phq2: 'screening positive for depression', gad2: 'screening positive for anxiety', isi2: 'reporting significant insomnia', ptsd: 'screening positive for PTSD', els: 'reporting low enrichment in life' };
    var h = '<div class="pagehead"><h1 style="font-size:32px">Signs & symptoms</h1><p>What veterans report when they arrive, and how it changes. Share of people at or past the screening cutoff for each measure. These are screening tools, not diagnoses.</p></div>';
    // timeline coverage
    var any = Y.measures[0].tp;
    h += '<section class="card" style="margin-bottom:20px"><h2>Assessments collected</h2><div class="sub">Follow-up points appear here as data comes in. Groups smaller than ' + mc + ' are hidden.</div><div class="chips" style="margin-top:0">' +
      tps.map(function (t) { var n = any[t.id].n; return '<span class="chip' + (n ? ' good' : '') + '">' + esc(t.label) + ': ' + (n ? n + ' assessments' : 'not enough yet') + '</span>'; }).join('') + '</div></section>';
    // measure cards
    h += '<div class="grid g2">' + Y.measures.map(function (m) {
      var rows = tps.filter(function (t) { return m.tp[t.id].n; }).map(function (t) {
        var x = m.tp[t.id], isPre = t.id === 'pre';
        return '<div class="row" style="grid-template-columns:110px 1fr 90px"><span>' + esc(t.label) + '</span><div class="track ' + (isPre ? 'pre' : 'post') + '"><i style="width:' + x.pos / x.n * 100 + '%"></i></div><b style="color:var(--ink)">' + pct(x.pos / x.n) + '% <span class="small muted">n=' + x.n + '</span></b></div>';
      }).join('');
      var items = m.items.length ? '<h3 style="margin:18px 0 4px">Individual symptoms</h3><p class="small muted">' + (m.items[0].rule === 'yes' ? 'Share answering “Yes”' : 'Share bothered more than half the days or more') + '</p>' +
        m.items.map(function (it) {
          return '<div style="padding:8px 0;border-top:1px solid var(--line)"><div style="font-size:13.5px">' + esc(it.label) + '</div>' + tps.filter(function (t) { return it.tp[t.id]; }).map(function (t) {
            var c = it.tp[t.id]; return '<div class="row" style="grid-template-columns:110px 1fr 90px"><span>' + esc(t.label) + '</span><div class="track ' + (t.id === 'pre' ? 'pre' : 'post') + '">' + (c.hit == null ? '' : '<i style="width:' + c.hit / c.n * 100 + '%"></i>') + '</div><b style="color:var(--ink)">' + (c.hit == null ? '&lt;' + mc : pct(c.hit / c.n) + '%') + '</b></div>';
          }).join('') + '</div>';
        }).join('') : '';
      return '<section class="card"><h2>' + esc(m.label) + '</h2><div class="sub">' + (m.dir === '>=' ? 'Score ' + m.cutoff + ' or higher' : 'Score ' + m.cutoff + ' or lower') + ' · share ' + POSL[m.id] + '</div>' + rows + items + '</section>';
    }).join('') + outcomesCard() + '</div>';
    h += '<p class="small muted" style="margin-top:16px">“Before” and “after” groups include everyone who completed each assessment, so they are not always the same people. The matched-pairs card follows the same individuals from before to after.</p>';
    return h;
  }

  var VIEWS = [['overview', 'Overview', vOverview], ['symptoms', 'Signs & symptoms', vSymptoms], ['retreat', 'Retreat feedback', vRetreat], ['program', 'Preparation', vProgram], ['staff', 'Coaches & facilitators', vStaff], ['explorer', 'Survey explorer', vExplorer], ['safety', 'Safety & quality', vSafety]];

  /* ---- shell ---- */
  function render() {
    var doc = root.document; if (!doc) return;
    var cur = VIEWS.filter(function (v) { return v[0] === view; })[0] || VIEWS[0];
    doc.getElementById('nav').innerHTML = VIEWS.map(function (v) { return '<button data-v="' + v[0] + '"' + (v[0] === view ? ' aria-current="page"' : '') + '>' + v[1] + '</button>'; }).join('');
    doc.getElementById('main').innerHTML = cur[2]();
    doc.getElementById('tag').textContent = 'Beta Version';
    doc.getElementById('foot').textContent = 'Aggregated results only · cells under ' + B.meta.min_cell + ' hidden (' + B.meta.min_staff + ' for staff) · data as of ' + B.meta.generated + '.';
  }
  function bind() {
    var doc = root.document;
    doc.getElementById('nav').addEventListener('click', function (e) { var b = e.target.closest && e.target.closest('button'); if (b) { view = b.getAttribute('data-v'); sel.retreat = '_all'; render(); root.scrollTo && root.scrollTo(0, 0); } });
    doc.getElementById('main').addEventListener('change', function (e) {
      if (e.target.id === 'sel-retreat') sel.retreat = e.target.value; else if (e.target.id === 'sel-q') sel.q = e.target.value; else return;
      render();
    });
  }
  function init(bundle) { B = bundle; if (root.document) { bind(); render(); } }
  function start() { fetch('data/bundle.json', { cache: 'no-cache' }).then(function (r) { return r.json(); }).then(init).catch(function (e) { root.document.getElementById('main').innerHTML = '<div class="empty">Could not load data. ' + esc(e.message) + '</div>'; }); }

  var api = { init: init, pool: pool, favorable: favorable, views: function () { return VIEWS; }, setView: function (v) { view = v; }, setSel: function (o) { Object.assign(sel, o); }, html: function (v) { return VIEWS.filter(function (x) { return x[0] === v; })[0][2](); } };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else { root.HHP = api; if (!root.document.getElementById('gate')) start(); }
})(typeof window !== 'undefined' ? window : globalThis);
