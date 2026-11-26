# -*- coding: utf-8 -*-
"""Build the single-file demo page: C's quota module + D's reveal module, linked.

Inputs, all shipped next to this script: the English module resources
(c_module_en.css / c_module_en.js / c_data_en.json / reveal_module_en.css /
reveal_module_en.js) and the data files (rounds.json, strategy_compare.json,
model_lists.json). Output: ../combined_demo.html - one self-contained page,
double-click to open, works offline.
"""
import json, os, argparse, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))

ap = argparse.ArgumentParser(
    description="Rebuild the single-file demo page from the files shipped beside it.")
ap.add_argument("--out", default=os.path.abspath(os.path.join(HERE, "combined_demo.html")),
                help="where to write the page (default: combined_demo.html in demo/)")
ap.add_argument("--ablation",
                default=os.path.abspath(os.path.join(HERE, "..", "latest_c", "D_metrics_ow.json")),
                help="the ablation numbers used by the table and by the red curve")
ap.add_argument("--two-week",
                default=os.path.abspath(os.path.join(HERE, "..", "latest_c", "D_two_week_ow.json")),
                help="the three contiguous fortnight blocks")
ap.add_argument("--test-metrics",
                default=os.path.abspath(os.path.join(HERE, "..", "latest_c", "D_test_metrics_ow.json")),
                help="the five-view held-out table")
ap.add_argument("--test-buckets",
                default=os.path.abspath(os.path.join(HERE, "..", "latest_c", "D_test_buckets_ow.json")),
                help="the held-out clock and week buckets")
ARGS = ap.parse_args()


def read(fname):
    return open(os.path.join(HERE, fname), encoding="utf-8").read()


c_css = read("c_module_en.css")
c_js = read("c_module_en.js")
c_data = read("c_data_en.json")
my_css = read("reveal_module_en.css")
my_js = read("reveal_module_en.js")
rounds = json.loads(read("rounds.json"))
SCMP = json.loads(read("strategy_compare.json"))
ML = json.loads(read("model_lists.json"))
abl = json.load(open(ARGS.ablation, encoding="utf-8"))

# ---------- D ablation: add the "workload removed" curve into C's chart ----------
WL, NWL = abl["with_workload"]["results"], abl["without_workload"]["results"]
KS = ("5", "10", "20")

# 1) data layer: one more curve for D
obj = json.loads(c_data)
obj["curves"]["C_NO_WL"] = {
    k: {"coverage": NWL[k]["known_late_coverage"],
        "alerts": NWL[k]["alerts"],
        "hits": NWL[k]["identified_late"]} for k in KS
}
c_data = json.dumps(obj, ensure_ascii=False)

def f(n):
    return "{:,}".format(n)

def cell(a, b, fmt, diff):
    return "<td><b>{}</b> <span class='ar'>→</span> <b class='neg'>{}</b><br><em>{}</em></td>".format(
        fmt(a), fmt(b), diff)

rows_html = ""
for k in KS:
    w, n = WL[k], NWL[k]
    dc = (w["known_late_coverage"] - n["known_late_coverage"]) * 100
    dp = (w["known_alert_precision"] - n["known_alert_precision"]) * 100
    dl = w["median_lead_minutes"] - n["median_lead_minutes"]
    rows_html += (
        "<tr><td class='k'>K=" + k + "</td>"
        + cell(w["known_late_coverage"], n["known_late_coverage"], lambda v: "{:.2f}%".format(v * 100),
               "−{:.2f} pp".format(dc))
        + cell(w["known_alert_precision"], n["known_alert_precision"], lambda v: "{:.2f}%".format(v * 100),
               "−{:.2f} pp".format(dp))
        + cell(w["median_lead_minutes"], n["median_lead_minutes"], lambda v: "{:.0f} min".format(v),
               "no change" if dl == 0 else "−{:.0f} min".format(dl))
        + cell(w["identified_late"], n["identified_late"], f,
               "−{} orders".format(f(w["identified_late"] - n["identified_late"])))
        + cell(w["alerts"], n["alerts"], f,
               ("+" if n["alerts"] > w["alerts"] else "−") + "{} alerts".format(f(abs(n["alerts"] - w["alerts"]))))
        + "</tr>")

wl_rows = ""
for r in abl["workload"]["buckets"]["10"]:
    d = r["delta_pp"]
    tone = "neg" if (d is not None and d < 0) else ("pos" if (d is not None and d > 0) else "")
    wl_rows += (
        "<tr><td class='k'>" + r["bucket"].replace("-", "–") + "</td>"
        "<td>" + f(r["rounds"]) + "</td>"
        "<td>" + f(r["known_late_orders"]) + "</td>"
        "<td>{:.2f}%</td><td>{:.2f}%</td>".format(r["with_workload_coverage"] * 100,
                                                  r["without_workload_coverage"] * 100)
        + "<td><b class='" + tone + "'>" + (("{:+.2f} pp".format(d).replace("-", "\u2212")) if d is not None else "n/a") + "</b></td></tr>")

def short_week(label):
    parts = label.split("..")
    if len(parts) == 2:
        a, b = parts[0], parts[1]
        return a[5:] + " – " + b[5:]
    return parts[0][5:]


wk_rows = ""
for r in abl["weekly"]["buckets"]["10"]:
    d = r["delta_pp"]
    tone = "neg" if (d is not None and d < 0) else ("pos" if (d is not None and d > 0) else "")
    wk_rows += (
        "<tr><td class='k'>" + short_week(r["week"]) + "</td>"
        "<td>" + str(r["days"]) + "</td>"
        "<td>" + f(r["known_late_orders"]) + "</td>"
        "<td>{:.2f}%</td><td>{:.2f}%</td>".format(r["with_workload_coverage"] * 100,
                                                  r["without_workload_coverage"] * 100)
        + "<td><b class='" + tone + "'>" + ("{:+.2f} pp".format(d).replace("-", "\u2212") if d is not None else "n/a")
        + "</b></td></tr>")

tw = abl["weekly"]["two_week_windows"]["10"]
tw_txt = " and ".join("{} ({:+.2f} pp on {} overdue orders)".format(
    w["window"].split("(")[-1].rstrip(")"), w["delta_pp"], f(w["known_late_orders"])).replace("-", "\u2212") for w in tw)

TWO_PATH = ARGS.two_week
two = json.load(open(TWO_PATH, encoding="utf-8")) if os.path.exists(TWO_PATH) else None
tw_rows = ""
if two:
    for r in two["blocks"]["10"][:3]:
        pair = r["block"].split(" (")[0].split("..")
        span = " – ".join(p[5:] for p in pair) if len(pair) == 2 else r["block"].split(" (")[0]
        d = r["delta_pp"]
        tone = "neg" if d < 0 else ("pos" if d > 0 else "")
        tw_rows += ("<tr><td class='k'>{}</td><td>{}</td><td>{}</td>"
                    "<td>{:.2f}%</td><td>{:.2f}%</td><td><b class='{}'>{:+.2f} pp</b></td></tr>").format(
            span, r["days"], f(r["known_late_orders"]),
            r["with_workload_coverage"], r["without_workload_coverage"], tone, d)

abl_html = """
  <div class="divider">D · `courier_open_orders` ablation (same model, one feature dropped)</div>
  <div class="abl">
    <div class="abl-head">
      <div>
        <p class="eyebrow">DS4023 · D · ABLATION</p>
        <h2>What changes when the courier's open-order count is removed</h2>
        <p class="abl-sub">C's order-weighted recipe (240 trees / 0.05 / 31 leaves / seed 42, one row order per
        <code>region_id, snapshot, order_id</code>, per-order equal total training weight);
        only <code>courier_open_orders</code> is dropped from the feature list, then the validation set is replayed under identical rules.</p>
      </div>
      <span class="abl-badge">with-feature row = C's shipped order-weighted model</span>
    </div>
    <table class="abl-table">
      <thead><tr><th>Quota</th><th>Overdue order coverage<br><small>with → without</small></th><th>Alert precision<br><small>with → without</small></th>
      <th>Median lead time<br><small>with → without</small></th><th>Overdue hits<br><small>with → without</small></th>
      <th>Alerts sent<br><small>with → without</small></th></tr></thead>
      <tbody>""" + rows_html + """</tbody>
    </table>
    <h3 class="abl-h3">Where in the region's competition the gain actually sits (K = 10)</h3>
    <p class="abl-sub">Region candidate volume = number of candidate orders competing in that region at that half-hour — a business
    quantity no model consumes, and not the column dropped here (the courier's own open-order count is
    <code>courier_open_orders</code>, a different quantity). Each order is attributed to the half-hour in
    which it first entered the pool, so the four denominators add up to 7,218.</p>
    <table class="abl-table wl">
      <thead><tr><th>Candidates<br><small>in the half-hour</small></th><th>Half-hours<br><small>in this bucket</small></th>
      <th>Overdue orders<br><small>denominator</small></th><th>with</th><th>without</th><th>Δ coverage</th></tr></thead>
      <tbody>""" + wl_rows + """</tbody>
    </table>
    <h3 class="abl-h3">Where in the calendar the gain sits (K = 10)</h3>
    <p class="abl-sub">Same rule as above, on the time axis: each order is attributed to the day it first entered
    the candidate pool, and the numerator and the denominator always use the same orders — the six denominators add up to 7,218.</p>
    <table class="abl-table wl">
      <thead><tr><th>Week</th><th>Days</th><th>Overdue orders<br><small>denominator</small></th><th>with</th><th>without</th><th>Δ coverage</th></tr></thead>
      <tbody>""" + wk_rows + """</tbody>
    </table>
    <p class="abl-source">Two-week windows: """ + tw_txt + """ — the light stretch already pays a little, the middle fortnight and the closing eight days carry the rest.</p>
    <h3 class="abl-h3">Two-week blocks (K = 10): the whole 36 days, in contiguous fortnight slices</h3>
    <p class="abl-sub">The same orders, cut into three consecutive blocks, so nothing is dropped and nothing is
    double counted (14 + 14 + 8 = 36 days, 2,307 + 3,481 + 1,430 = 7,218 overdue orders). The gain is absent in the
    first fortnight, appears in the middle one and holds in the closing eight days.</p>
    <table class="abl-table wl">
      <thead><tr><th>Block</th><th>Days</th><th>Overdue orders</th><th>with</th><th>without</th><th>&Delta; coverage</th></tr></thead>
      <tbody>""" + tw_rows + """</tbody>
    </table>
    <ul class="abl-notes">
      <li><b>The tighter the quota, the more this feature is worth</b>: at K=5 coverage drops 5.44 pp (79.73% → 74.29%),
      i.e. 393 fewer saved out of 5,755; K=10 drops 3.37 pp (95.12% → 91.76%); at K=20 only 0.68 pp — essentially nil.</li>
      <li><b>No accuracy-for-volume trade-off</b>: alerts rise after removal at K=10 and K=20 (+298 and +2,414),
      while precision and lead time both fall — every measure degrades together. At K=5 alerts dip by 1,079 instead,
      and precision still falls.</li>
      <li><b>Worth more than switching models</b>: at the same quota this feature is worth 3.37 pp (K=10), against 1.04 pp gained by switching to ETA regression.</li>
      <li><b>Almost nothing outside congestion, nearly all of it inside</b>: where the half-hour holds no more orders than the quota can follow,
      both models find every overdue order (100.00% each), so the column cannot help; across the 21–100 range it loses a dozen or so orders;
      the whole net +243 is earned in the 101+ bucket (+257 there, −14 everywhere else).</li>
    </ul>
    <p class="abl-source">Curve: the red line above = the same model without courier_open_orders; numbers match latest_c/D_metrics_ow.json.</p>
    <p class="abl-source">Alert precision here = overdue hits ÷ alerts whose outcome is known — the same denominator as A and B
    (the 560 unknown-outcome alerts are excluded). Counting those would read 5.17% / 3.94% / 2.94% instead of 5.20% / 3.95% / 2.95%;
    ratio is not reported on this page, never called precision.</p>
    <p class="abl-source">Region candidate volume split: the same shape reappears under coarser, finer and quartile-based cut-points (check stored in
    latest_c/D_metrics_ow.json and the group cross table); splitting by the dropped column itself reaches +22.52 pp above 30 open orders,
    reported only as a mechanism illustration because that split is self-referential.</p>
  </div>
"""

# ---------- same-round comparison: what each of the four models catches (hits / missed / lead time) ----------

cmp_html = """
  <div class="divider">D · Same-round comparison: which model catches the risky orders first</div>
  <div class="cmp">
    <div class="cmp-head">
      <div>
        <p class="eyebrow">DS4023 · same round · same quota</p>
        <h2>How many true overdue orders each model's list catches this round</h2>
        <p class="cmp-sub">Follows the round and K above. Each list holds only K entries: hits are entries that truly turned overdue,
        missed are known-overdue orders in this round's pool the quota could not reach.</p>
      </div>
      <span class="cmp-badge" id="cmp-round">—</span>
    </div>
    <table class="cmp-table">
      <thead><tr><th>Model</th><th>Hits</th><th>Missed</th><th>Median lead time</th><th>List precision</th></tr></thead>
      <tbody id="cmp-body"></tbody>
    </table>
    <p class="cmp-note">Replay rules: one alert per order, alerted orders leave the pool; coverage denominator = 7,218 known-overdue orders.
    A/B/C numbers match my independent replay digit for digit (75.88 / 77.50 / 80.02 / 77.94 …); the D row is the "without" row of the ablation table above.
    Single-round counts fluctuate — judge rankings by the full-period chart above.</p>
  </div>
"""

# ---------- independent Test set: the same ablation on orders never seen in training ----------

TEST_PATH = ARGS.test_metrics
tst = json.load(open(TEST_PATH, encoding="utf-8")) if os.path.exists(TEST_PATH) else None
BUCKET_PATH = ARGS.test_buckets
bkt = json.load(open(BUCKET_PATH, encoding="utf-8")) if os.path.exists(BUCKET_PATH) else None

test_html = ""
if tst:
    SC = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
    SC_HEAD = {
        "clean": "clean",
        "noise_only": "noise only<br><small>waiting ±5 min</small>",
        "missing_only": "missing only<br><small>10% of rows</small>",
        "outage_only": "outage only<br><small>60 min</small>",
        "mixed": "mixed<br><small>20/10/10</small>",
    }
    TEST_ROWS = (("B0", "B0 · B's ETA regressor<br><small>reference</small>"),
                 ("D_with", "D with <code>courier_open_orders</code><br><small>= C's classifier</small>"),
                 ("D_without", "D without <code>courier_open_orders</code>"))
    def cov(sc, name):
        return round(tst["results"][sc][name]["10"]["known_late_coverage"] * 100, 2)

    test_rows = ""
    for name, label in TEST_ROWS:
        cells = "".join(
            "<td>{:.2f}%<br><small>{} hits</small></td>".format(
                cov(sc, name), f(tst["results"][sc][name]["10"]["identified_late"]))
            for sc in SC)
        test_rows += "<tr><td class='k'>" + label + "</td>" + cells + "</tr>"
    gap_cells = "".join(
        "<td><b class='pos'>{:+.2f} pp</b></td>".format(cov(sc, "D_with") - cov(sc, "D_without"))
        for sc in SC)
    drop_txt = ", ".join(
        "{} {:+.2f} / {:+.2f} pp".format(sc.replace("_", " "),
                                         cov(sc, "D_with") - cov("clean", "D_with"),
                                         cov(sc, "D_without") - cov("clean", "D_without"))
        for sc in SC[1:])

    gaps = {sc: cov(sc, "D_with") - cov(sc, "D_without") for sc in SC}
    worst = min(gaps, key=lambda k: gaps[k])
    notes_html = """
    <ul class="abl-notes">
      <li><b>The claim survives the held-out period.</b> At K=10 the feature is worth {:+.2f} pp on clean Test orders
      ({} vs {} hits) - the same direction as the validation set's +3.37 pp - and it stays positive on all five views,
      never falling below {:+.2f} pp.</li>
      <li><b>The feature that carries the signal is also the fragile one.</b> Under corruption, movement against each
      view's own clean row: {} (with / without). The column buys most of the value and all of the fragility.</li>
      <li><b>Nothing reverses, but the margin shrinks under full corruption.</b> The gap runs from {:+.2f} pp on clean
      to {:+.2f} pp on the mixed view ({} fewer hits, {} fewer alerts than the model without the column), so dropping
      the column is still the losing move when the data is dirty.</li>
      <li><b>Same footing as B and C.</b> B0's row is quoted from B's own report on these same five views (95.25% clean,
      94.90% mixed); D with the column is C's order-weighted model retrained from his recipe, and it reproduces C's
      published rows to the digit (94.05% clean, 93.65% mixed); and every D row comes out of A's grader with --split test.</li>
    </ul>
    <p class="abl-source">Inputs are member A's shipped DS4023_test_A: five views that share the same 2,600,831 candidate
    keys and the same outcomes and differ only in waiting and courier_open_orders. Scores: region_id, snapshot,
    order_id, score, one row per candidate, frozen models only. K=5 and K=20 are in
    latest_c/D_test_metrics_ow.json.</p>
""".format(
        cov("clean", "D_with") - cov("clean", "D_without"),
        f(tst["results"]["clean"]["D_with"]["10"]["identified_late"]),
        f(tst["results"]["clean"]["D_without"]["10"]["identified_late"]),
        min(gaps.values()),
        drop_txt,
        gaps["clean"], gaps[worst],
        f(tst["results"][worst]["D_with"]["10"]["identified_late"] - tst["results"][worst]["D_without"]["10"]["identified_late"]),
        f(tst["results"][worst]["D_with"]["10"]["alerts"] - tst["results"][worst]["D_without"]["10"]["alerts"]),
    )

    bucket_html = ""
    if bkt and "clean" in bkt.get("views", {}):
        def cell(view, model, key, name, field):
            return next(x[field] for x in view[model][key] if x["bucket"] == name)

        def delta(view, key, name):
            return next(x for x in view["delta"][key] if x["bucket"] == name)

        def sgn(value):
            cls = "pos" if value > 0 else ("neg" if value < 0 else "")
            return "<b class='{}'>{:+.2f} pp</b>".format(cls, value)

        clean_v, mixed_v = bkt["views"]["clean"], bkt["views"]["mixed"]
        wl_rows = ""
        for name in ("1-20", "21-50", "51-100", "101+"):
            wl_rows += ("<tr><td class='k'>{}<small>{}</small></td><td>{}</td><td>{:.2f}%</td>"
                        "<td>{:.2f}%</td><td>{}</td><td>{}</td></tr>").format(
                name, " crowded" if name == "101+" else "",
                f(cell(clean_v, "D_with", "workload", name, "known_late_orders")),
                cell(clean_v, "D_with", "workload", name, "coverage"),
                cell(clean_v, "D_without", "workload", name, "coverage"),
                sgn(delta(clean_v, "workload", name)["gap_pp"] or 0.0),
                sgn(delta(mixed_v, "workload", name)["gap_pp"] or 0.0))
        wk_rows = ""
        last_day = dt.date.fromisoformat(bkt["period"]["end"]) - dt.timedelta(days=1)
        for name in bkt["weeks"]:
            start = dt.date.fromisoformat(name)
            end = min(start + dt.timedelta(days=6), last_day)
            wk_rows += ("<tr><td class='k'>{} \u2013 {}<br><small>{} days</small></td><td>{}</td><td>{:.2f}%</td><td>{:.2f}%</td><td>{}</td></tr>").format(
                "{:%m-%d}".format(start), "{:%m-%d}".format(end), (end - start).days + 1,
                f(cell(clean_v, "D_with", "week", name, "known_late_orders")),
                cell(clean_v, "D_with", "week", name, "coverage"),
                cell(clean_v, "D_without", "week", name, "coverage"),
                sgn(delta(clean_v, "week", name)["gap_pp"] or 0.0))
        clk_rows = ""
        for name in bkt["clock_buckets"]:
            d_clean = delta(clean_v, "clock", name)["gap_pp"]
            d_mixed = delta(mixed_v, "clock", name)["gap_pp"]
            denom = cell(clean_v, "D_with", "clock", name, "known_late_orders")
            if not denom:
                clk_rows += ("<tr><td class='k'>{}</td><td>0</td><td colspan='4'><em>"
                             "no overdue order enters the pool in this window on Test</em></td></tr>").format(name)
                continue
            clk_rows += ("<tr><td class='k'>{}</td><td>{}</td><td>{:.2f}%</td><td>{:.2f}%</td>"
                         "<td>{}</td><td>{}</td></tr>").format(
                name, f(denom),
                cell(clean_v, "D_with", "clock", name, "coverage"),
                cell(clean_v, "D_without", "clock", name, "coverage"),
                sgn(d_clean) if d_clean is not None else "n/a",
                sgn(d_mixed) if d_mixed is not None else "n/a")
        evening_clean = delta(clean_v, "clock", "18-22 evening")["gap_pp"]
        evening_mixed = delta(mixed_v, "clock", "18-22 evening")["gap_pp"]
        evening_denom = cell(clean_v, "D_with", "clock", "18-22 evening", "known_late_orders")
        crowded_clean = delta(clean_v, "workload", "101+")["gap_pp"]
        crowded_mixed = delta(mixed_v, "workload", "101+")["gap_pp"]
        crowded_denom = cell(clean_v, "D_with", "workload", "101+", "known_late_orders")

        bucket_html = """
    <table class="abl-table wl">
      <thead><tr><th>Where it sits · region candidate volume<br><small>candidates in the order's first half-hour</small></th>
      <th>known late</th><th>with</th><th>without</th><th>gap clean</th><th>gap mixed</th></tr></thead>
      <tbody>""" + wl_rows + """</tbody>
    </table>
    <table class="abl-table wl">
      <thead><tr><th>Where it sits · clock<br><small>local hour the order enters the pool</small></th>
      <th>known late</th><th>with</th><th>without</th><th>gap clean</th><th>gap mixed</th></tr></thead>
      <tbody>""" + clk_rows + """</tbody>
    </table>
    <table class="abl-table wl">
      <thead><tr><th>Where it sits · week<br><small>by the order's first eligible week</small></th>
      <th>known late</th><th>with</th><th>without</th><th>gap</th></tr></thead>
      <tbody>""" + wk_rows + """</tbody>
    </table>
    <p class="abl-source">Replayed with A's own <code>select_alerts</code> on A's five views; the replay returns the
    grader's ten figures exactly (7,601 / 7,434 / 7,597 / 7,434 / 7,600 / 7,445 / 7,598 / 7,431 / 7,549 / 7,454).
    Coverage is attributed to the cohort, so no bucket exceeds 100%: <b>{}</b> of the 8,170 known late orders start
    in a half-hour holding more than 100 candidates, and that bucket alone is worth <b>{:+.2f} pp</b> clean and
    <b>{:+.2f} pp</b> under mixed - the middle buckets are slightly negative because there the quota is not binding.
    By clock the gain is an evening effect: 18-22 carries {} late orders and <b>{:+.2f} pp</b> clean,
    <b>{:+.2f} pp</b> mixed. Every bucket, both models, all five views: <code>test_results/D_test_buckets.json</code>.</p>
    <p class="abl-source">Bucket definitions follow C's, not D's own: the week axis uses C's six week groups
    (<code>start_inclusive</code> / <code>end_exclusive</code>, Sunday to Saturday, last group two days) and attributes each
    order to the week its first eligible snapshot falls in - the same fields as <code>C_metrics.json</code>, and
    D_with reproduces C's six published values 94.84 / 97.36 / 92.97 / 90.11 / 89.93 / 95.76. The clock and region-candidate-volume axes
    are D's declared extension for the "different time periods / different workload" item: same orders, same replay,
    same denominators, never compared with a B or C number because neither publishes these two cuts.</p>
""".format(f(crowded_denom), crowded_clean, crowded_mixed, f(evening_denom), evening_clean, evening_mixed)

    test_html = """
  <div class="divider">D · Independent Test set (2022-09-25 00:00 → 2022-11-01 00:00, end exclusive, never seen in training or tuning)</div>
  <div class="abl">
    <div class="abl-head">
      <div>
        <p class="eyebrow">DS4023 · D · TEST</p>
        <h2>The same ablation on orders the models never saw</h2>
        <p class="abl-sub">Member A's shipped <code>DS4023_test_A</code>: five views over the same 2,600,831 candidate
        rows, 332,319 orders and 8,170 known overdue orders, differing only in <code>waiting</code> and
        <code>courier_open_orders</code>. Both D models were scored once, frozen, and graded with A's own
        <code>pickup_benchmark.py score ... --split test</code>.</p>
      </div>
      <span class="abl-badge">B0 = B's published row · D with = C's classifier</span>
    </div>
    <table class="abl-table wl">
      <thead><tr><th>Model (K = 10)</th>""" + "".join("<th>" + SC_HEAD[sc] + "</th>" for sc in SC) + """</tr></thead>
      <tbody>""" + test_rows + """</tbody>
    </table>
    <table class="abl-table wl">
      <thead><tr><th>Gap (with − without)</th>""" + "".join("<th>" + SC_HEAD[sc].split("<br>")[0] + "</th>" for sc in SC) + """</tr></thead>
      <tbody><tr><td class='k'>overdue coverage</td>""" + gap_cells + """</tr></tbody>
    </table>
    """ + notes_html + bucket_html + """
  </div>
"""

html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DS4023 · LaDe-P · Pickup Overdue Alert · Quota Control + Result Reveal</title>
<style>
/* ===== C module styles, embedded as delivered ===== */
{c_css}
/* ===== D module styles, embedded as delivered ===== */
{my_css}
/* ===== page skeleton ===== */
body{{margin:0;background:#0a1928;color:#e5f2f4;font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif}}
.page{{max-width:1100px;margin:auto;padding:30px}}
.page *{{box-sizing:border-box}}
.divider{{display:flex;align-items:center;gap:14px;margin:34px 0 22px;color:#7d95a3;font-size:12px;letter-spacing:.16em}}
.divider::before,.divider::after{{content:"";flex:1;height:1px;background:#294257}}
.linkbar{{margin:-6px 0 18px;padding:12px 16px;border:1px solid #294257;background:#122637;border-radius:10px;font-size:12px;color:#9fb4c1}}
.linkbar b{{color:#48d9bc}}
/* ===== D ablation table ===== */
.abl{{margin:0 0 8px;padding:26px 26px 18px;border:1px solid #294257;background:#122637;border-radius:14px}}
.abl-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:18px}}
.abl-head h2{{margin:4px 0 8px;font-size:21px;color:#e5f2f4}}
.abl-sub{{margin:0;font-size:13px;line-height:1.7;color:#9fb4c1;max-width:720px}}
.abl-sub code{{padding:1px 6px;border-radius:4px;background:#0a1928;color:#ef6a52;font-size:12px}}
.abl-badge{{flex:none;padding:7px 12px;border:1px solid #27b29b;border-radius:999px;color:#48d9bc;font-size:12px}}
.abl-table{{width:100%;border-collapse:collapse;font-size:13px}}
.abl-table th{{padding:10px 12px;text-align:left;color:#8fa6b4;font-weight:600;border-bottom:1px solid #294257}}
.abl-table th small{{display:block;font-weight:400;font-size:11px;color:#6d8391}}
.abl-table td{{padding:12px;border-bottom:1px solid #1d3145;vertical-align:top;color:#dbe9ee}}
.abl-table td.k{{font-weight:700;color:#e5f2f4}}
.abl-table .ar{{color:#6d8391;padding:0 2px}}
.abl-table .neg{{color:#ef6a52}}
.abl-table em{{font-style:normal;font-size:11px;color:#8fa6b4}}
.abl-h3{{margin:24px 0 6px;font-size:14px;color:#e5f2f4;font-weight:600}}
.abl-table.wl{{margin-top:12px}}
.abl-table.wl td{{padding:8px 12px;color:#dbe9ee}}
.abl-table .pos{{color:#48d9bc}}
.abl-notes{{margin:16px 0 0;padding-left:18px;font-size:13px;line-height:1.85;color:#9fb4c1}}
.abl-notes b{{color:#e5f2f4}}
.abl-source{{margin:12px 0 0;font-size:11px;color:#6d8391}}
/* ===== D same-round comparison ===== */
.cmp{{margin:0 0 8px;padding:26px;border:1px solid #294257;background:#122637;border-radius:14px}}
/* ===== quota x three metrics, inline in C's chart ===== */
.mtx-inline{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px}}
.mtx-inline h2{{margin:0}}
.mtx-tabs{{display:flex;gap:6px;flex:none}}
.mtx-tabs button{{cursor:pointer;font:inherit;font-size:12px;padding:6px 13px;border-radius:7px;
  border:1px solid #416071;background:#0f2135;color:#bcd2dd;line-height:1.2}}
.mtx-tabs button:hover{{border-color:#27b29b;color:#e5f2f4}}
.mtx-tabs button[aria-pressed=true]{{background:#27b29b;border-color:#27b29b;color:#082825;font-weight:700}}
.mtx-hint{{margin:8px 0 0;font-size:11px;line-height:1.7;color:#6d8391}}
/* ===== model dropdown in the header (A/B/C/D) ===== */
.mdl{{position:relative;flex:none}}
.mdl-btn{{display:flex;align-items:center;gap:8px;cursor:pointer;font:inherit;font-size:12px;padding:8px 13px;
  border-radius:999px;border:1px solid #27b29b;background:#0f2135;color:#48d9bc;line-height:1.2}}
.mdl-btn:hover{{background:#133045}}
.mdl-btn i,.mdl-list i{{display:inline-block;width:8px;height:8px;border-radius:50%;flex:none}}
.mdl-caret{{font-size:12px;color:#7fa9a0;margin-left:2px}}
.mdl-list{{position:absolute;right:0;top:calc(100% + 6px);min-width:262px;padding:6px;border:1px solid #294257;
  border-radius:10px;background:#0f2135;box-shadow:0 10px 26px rgba(0,0,0,.5);display:none;z-index:20}}
.mdl.open .mdl-list{{display:block}}
.mdl-list button{{display:flex;align-items:center;gap:8px;width:100%;text-align:left;cursor:pointer;font:inherit;
  font-size:12px;padding:8px 10px;border:0;border-radius:7px;background:transparent;color:#bcd2dd}}
.mdl-list button:hover{{background:#152c40;color:#e5f2f4}}
.mdl-list button[aria-selected=true]{{background:#134034;color:#e5f2f4}}
.mdl-list em{{margin-left:auto;font-style:normal;font-size:11px;color:#48d9bc}}
.cmp-table .hitbar{{display:inline-block;width:74px;height:6px;border-radius:3px;background:#1d3145;
  margin-right:8px;vertical-align:middle;overflow:hidden}}
.cmp-table .hitbar i{{display:block;height:100%;background:#27b29b}}
.cmp-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;margin-bottom:16px}}
.cmp-head h2{{margin:4px 0 8px;font-size:21px;color:#e5f2f4}}
.cmp-sub{{margin:0;font-size:13px;line-height:1.7;color:#9fb4c1;max-width:760px}}
.cmp-badge{{flex:none;padding:7px 12px;border:1px solid #294257;border-radius:999px;color:#9fb4c1;font-size:12px}}
.cmp-table{{width:100%;border-collapse:collapse;font-size:13px}}
.cmp-table th{{padding:9px 12px;text-align:left;color:#8fa6b4;font-weight:600;border-bottom:1px solid #294257}}
.cmp-table td{{padding:10px 12px;border-bottom:1px solid #1d3145;color:#dbe9ee}}
.cmp-table em{{font-style:normal;font-size:11px;color:#6d8391}}
.cmp-table tr.s-c td:first-child{{color:#48d9bc}}
.cmp-table tr.s-d-no-wl td:first-child{{color:#ef6a52}}
.cmp-table tr.s-c{{background:rgba(39,178,155,.06)}}
.cmp-table tr.s-d-no-wl{{background:rgba(239,106,82,.06)}}
.cmp-table tr.sel td{{background:rgba(72,217,188,.16);border-top:1px solid #2f6d61;border-bottom:1px solid #2f6d61}}
.cmp-table tr.sel td:first-child::after{{content:" ↑ selected";font-size:11px;color:#48d9bc}}
.cmp-table .best{{color:#48d9bc;font-weight:700}}
.cmp-h3{{margin:26px 0 10px;font-size:14px;color:#9fb4c1;font-weight:600}}
.cmp-table.small td{{padding:8px 12px}}
.cmp-note{{margin:14px 0 0;font-size:11px;line-height:1.8;color:#6d8391}}
</style>
</head>
<body>
<div class="page">

  <main id="c-root"></main>

  {abl_html}

  {test_html}

  <div class="divider">D · Result reveal (follows the round and quota above)</div>

  <div class="linkbar">
    Above is C's quota control, below is D's reveal. Change the <b>snapshot</b>, change <b>K</b>, switch the <b>model (A/B/C/D)</b> at the top right,
    or press C's <b>reveal</b> button — this block stays in sync with the same round, quota, model and reveal state. Both read one candidate pool.
  </div>

  <main id="d-root"></main>

  {cmp_html}

</div>

<script>window.C_QUOTA_DEMO_DATA = {c_data};</script>
<script>window.ROUNDS = {json.dumps(rounds, ensure_ascii=False)};</script>
<script>window.SCMP = {json.dumps(SCMP, ensure_ascii=False)};</script>
<script>window.MLISTS = {json.dumps(ML, ensure_ascii=False)};</script>
<script>/* ===== C module, embedded as delivered ===== */
{c_js}
</script>
<script>/* ===== D module, embedded as delivered ===== */
{my_js}
</script>
<script>
  window.__MTX = {{ metric: "coverage" }};
  window.__MODEL = "C";
  window.__MDL_OPEN = false;
  var MODEL_META = {{
    A: {{ label: "A · Logistic regression", col: "Overdue prob." }},
    B: {{ label: "B · LightGBM ETA regression", col: "Expected overshoot" }},
    C: {{ label: "C · LightGBM classifier (with courier_open_orders)", col: "Overdue prob." }},
    D: {{ label: "D · LightGBM classifier (without courier_open_orders)", col: "Overdue prob." }}
  }};
  var cRoot = document.getElementById("c-root");
  var dRoot = document.getElementById("d-root");
  mountCQuotaModule(cRoot, window.C_QUOTA_DEMO_DATA);

  // C round -> D round index (aligned by region + snapshot string)
  function mapRound(cRound) {{
    var i = window.ROUNDS.findIndex(function (r) {{
      return String(r.meta.region) === String(cRound.region_id) &&
             String(r.meta.time_label) === String(cRound.snapshot);
    }});
    return i >= 0 ? i : window.ROUNDS.length - 1;
  }}

  // pick the reveal data for this round and quota under the current model (list, pool, outside are all in here)
  function modelData(cRound, model, k) {{
    var L = window.MLISTS;
    if (L && L.rounds) {{
      for (var i = 0; i < L.rounds.length; i++) {{
        var r = L.rounds[i];
        if (String(r.region) === String(cRound.region_id) && String(r.snapshot) === String(cRound.snapshot)) {{
          var rows = (r.models[model] || {{}})[String(k)] || [];
          var lists = {{}}; lists[String(k)] = rows;
          var m = MODEL_META[model] || MODEL_META.C;
          return {{ meta: {{ region: r.region, time_label: r.snapshot, strategy: m.label, col_label: m.col }},
                   pool: {{ size: r.pool, known_late: r.pool_late }},
                   out_of_pool_late: r.out_of_pool_late, lists: lists }};
        }}
      }}
    }}
    return window.ROUNDS[mapRound(cRound)];
  }}

  function sync() {{
    var sel = cRoot.querySelector("#c-round");
    var cIdx = sel ? Number(sel.value) : 0;
    var cRound = window.C_QUOTA_DEMO_DATA.rounds[cIdx];

    var pressed = cRoot.querySelector('[data-budget][aria-pressed="true"]');
    var k = pressed ? Number(pressed.dataset.budget) : 10;

    var btn = cRoot.querySelector("#c-reveal");
    var revealed = btn ? btn.textContent.indexOf("Hide") >= 0 : false;

    var model = window.__MODEL || "C";
    DReveal.render(dRoot, modelData(cRound, model, k), k, revealed);
    renderCmp(window.ROUNDS[mapRound(cRound)], k, model);
  }}

  // same-round comparison: hits / missed / lead time of the four models for this round
  var S_ORDER = ["EDF", "LOGIT", "ETA", "C", "D_NO_WL"];
  var MODEL_STRAT = {{ A: "LOGIT", B: "ETA", C: "C", D: "D_NO_WL" }};
  function renderCmp(round, k, model) {{
    var body = document.getElementById("cmp-body");
    if (!body || !round) return;
    var rec = (window.SCMP.rounds || []).filter(function (r) {{
      return String(r.region) === String(round.meta.region) &&
             String(r.time_label) === String(round.meta.time_label);
    }})[0];
    document.getElementById("cmp-round").textContent =
      round.meta.time_label + " · Region " + round.meta.region + " · K=" + k +
      (rec ? " · " + rec.pool + " orders pending in the pool, " + rec.pool_late + " of them overdue" : "");
    if (!rec) {{ body.innerHTML = "<tr><td colspan=5>No comparison data for this round</td></tr>"; return; }}

    var rows = rec.k[String(k)] || {{}};
    var maxHit = Math.max.apply(null, S_ORDER.map(function (n) {{ return (rows[n] || {{hits: 0}}).hits; }}));
    var html = S_ORDER.map(function (name) {{
      var r = rows[name];
      if (!r) return "";
      var rate = r.hits ? (r.hits / k * 100).toFixed(1) + "%" : "—";
      var lead = (r.med_lead == null) ? "—" : Math.round(r.med_lead) + " min";
      var cls = name === "C" ? "s-c" : (name === "D_NO_WL" ? "s-d-no-wl" : "");
      if (name === (MODEL_STRAT[model] || "C")) cls += " sel";
      var best = (r.hits === maxHit && maxHit > 0) ? " best" : "";
      return "<tr class='" + cls + "'><td>" + window.SCMP.strategies[name] + "</td>" +
             "<td class='hit" + best + "'><span class='hitbar'><i style='width:" +
             Math.round(r.hits / k * 100) + "%'></i></span>" + r.hits + " hits</td>" +
             "<td>" + r.missed + " missed</td>" +
             "<td>" + lead + "</td><td>" + rate + "</td></tr>";
    }}).join("");
    body.innerHTML = html;
  }}

  // C redraws its whole block through innerHTML, so watching subtree changes is enough to follow it
  new MutationObserver(function () {{ sync(); }}).observe(cRoot, {{ childList: true, subtree: true }});
  sync();

  // metric switch: clicking C's three buttons redraws that chart
  cRoot.addEventListener("click", function (e) {{
    var b = e.target && e.target.closest ? e.target.closest("[data-metric]") : null;
    if (!b || !cRoot.contains(b)) return;
    window.__MTX.metric = b.dataset.metric;
    if (window.__C_RERENDER) window.__C_RERENDER();
  }});

  // clicking empty page space closes the model menu
  document.addEventListener("click", function () {{
    if (window.__MDL_OPEN) {{
      window.__MDL_OPEN = false;
      if (window.__C_RERENDER) window.__C_RERENDER();
    }}
  }});
</script>
</body>
</html>
"""


open(ARGS.out, "w", encoding="utf-8").write(html)
print("written:", ARGS.out, "|", len(html), "chars")
