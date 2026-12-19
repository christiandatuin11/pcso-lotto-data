#!/usr/bin/env python3
"""Lucky Pick generator for the PCSO Lotto Dashboard project.

Rules-based, not random. Implements lucky_pick_spec.md:
latest 30 draws -> Hot/Normal/Cold/Dormant + Overpicked -> one combination per game.
Patterns never guarantee a win; every draw is independent.

Usage:
  python lucky_pick.py --game 6/49 --game 6/58            # as of the latest draw in the file
  python lucky_pick.py --game all --as-of 2026-12-08 --seed 1
  python lucky_pick.py --game 6/58 --append --confirm-placed   # writes Planned rows to the picks workbook
Requires: Python 3.9+, openpyxl.
"""
import argparse, datetime as dt, itertools, json, math, random, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "File Source" / "pcso_lotto_2023_to_present.xlsx"
PICKS = ROOT / "File Source" / "lotto_picks_and_plays.xlsx"
EXPORT = ROOT / "File Source" / "lucky_pick_latest.xlsx"   # read by the Power BI model (factLuckyPick)
RESULTS_URL = "https://raw.githubusercontent.com/christiandatuin11/pcso-lotto-data/main/data/results.csv"  # same as ResultsUrl in the model
WINDOW = 30
# Mirrors dimGame in the semantic model. days: Mon=1..Sun=7
GAMES = {
    "6/58": dict(sheet="Ultra Lotto 6-58", n=58, cutoff=22, days=(2, 5, 7)),
    "6/55": dict(sheet="Grand Lotto 6-55", n=55, cutoff=20, days=(1, 3, 6)),
    "6/49": dict(sheet="Super Lotto 6-49", n=49, cutoff=18, days=(2, 4, 7)),
    "6/45": dict(sheet="Mega Lotto 6-45", n=45, cutoff=17, days=(1, 3, 5)),
    "6/42": dict(sheet="Lotto 6-42", n=42, cutoff=15, days=(2, 4, 6)),
}
DAYNAMES = "Mon Tue Wed Thu Fri Sat Sun".split()
LUCKY = (7, 8)


class DataError(Exception):
    pass


# ---------- loading and validation ----------
def _parse(game, d, combo, where):
    nums = [int(x) for x in str(combo).split("-")]
    if len(nums) != 6 or len(set(nums)) != 6 or not all(1 <= x <= GAMES[game]["n"] for x in nums):
        raise DataError(f"{game} {where} ({d}): invalid combination {combo}")
    return nums


def load_draws(path, game):
    """path: .xlsx (one sheet per game), .csv file or https URL (game,draw_date,combination,...)."""
    out, seen = [], set()
    p = str(path)
    if p.lower().endswith(".csv") or p.startswith("http"):
        import csv, io, urllib.request
        if p.startswith("http"):
            text = urllib.request.urlopen(p, timeout=20).read().decode("utf-8-sig")
        else:
            text = Path(p).read_text(encoding="utf-8-sig")
        for i, r in enumerate(csv.DictReader(io.StringIO(text)), start=2):
            if r["game"] != game or not r["combination"]:
                continue
            d = dt.date.fromisoformat(r["draw_date"])
            if d in seen:
                raise DataError(f"{game}: duplicate draw date {d}")
            seen.add(d)
            out.append((d, _parse(game, d, r["combination"], f"row {i}")))
        return sorted(out)
    import openpyxl
    cfg = GAMES[game]
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if cfg["sheet"] not in wb.sheetnames:
        raise DataError(f"Sheet '{cfg['sheet']}' not found in {path}")
    for i, r in enumerate(wb[cfg["sheet"]].iter_rows(min_row=2, values_only=True), start=2):
        if not r or r[1] is None:
            continue
        d = r[2].date() if isinstance(r[2], dt.datetime) else r[2]
        if d in seen:
            raise DataError(f"{game}: duplicate draw date {d}")
        seen.add(d)
        out.append((d, _parse(game, d, r[1], f"row {i}")))
    return sorted(out)


def resolve_source(arg):
    """'auto' = dashboard CSV URL, falling back to the local workbook when offline."""
    if arg and arg != "auto":
        return arg, None
    try:
        import urllib.request
        urllib.request.urlopen(RESULTS_URL, timeout=15).read(64)
        return RESULTS_URL, None
    except Exception as e:  # offline or blocked
        return str(DATA), f"Could not reach the results CSV ({type(e).__name__}); used {DATA.name} instead."


def window_for(draws, as_of=None, size=WINDOW):
    pool = [x for x in draws if as_of is None or x[0] <= as_of]
    if len(pool) < size:
        raise DataError(f"Only {len(pool)} draws available, need {size}")
    return pool[-size:]


def missing_scheduled_draws(win, game):
    """Scheduled weekdays between the first and last window draw that have no draw."""
    have = {d for d, _ in win}
    days, d, miss = GAMES[game]["days"], win[0][0], []
    while d <= win[-1][0]:
        if d.isoweekday() in days and d not in have:
            miss.append(d)
        d += dt.timedelta(days=1)
    return miss


def stale_draws(last_date, game, today):
    """Scheduled draws after the last draw in the data and before today (the data may be behind)."""
    d, out = last_date + dt.timedelta(days=1), []
    while d < today:
        if d.isoweekday() in GAMES[game]["days"]:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


# ---------- statistics ----------
def number_stats(win, game):
    n, cutoff = GAMES[game]["n"], GAMES[game]["cutoff"]
    p = 6 / n
    exp, sd = WINDOW * p, math.sqrt(WINDOW * p * (1 - p))
    cnt = Counter(x for _, nums in win for x in nums)
    last = {}
    for i, (_, nums) in enumerate(win):
        for x in nums:
            last[x] = i
    stats = {}
    for k in range(1, n + 1):
        gap = (len(win) - 1 - last[k]) if k in last else 999
        z = (cnt[k] - exp) / sd
        cat = "Dormant" if gap >= cutoff else "Hot" if z >= 1 else "Cold" if z <= -1 else "Normal"
        stats[k] = dict(count=cnt[k], z=z, gap=gap, category=cat)
    top5 = sorted(stats, key=lambda k: (-stats[k]["count"], stats[k]["gap"]))[:5]
    for k, s in stats.items():
        score = (k <= 31) + (k in LUCKY) + (k in top5)
        s["overpicked"] = score >= 2
    return stats, exp, top5


def consecutive_pairs(nums):
    s = sorted(nums)
    return sum(1 for a, b in zip(s, s[1:]) if b - a == 1)


def consecutive_target(win):
    c = Counter(consecutive_pairs(nums) for _, nums in win)
    return max(c, key=lambda k: (c[k], k)), dict(c)  # tie -> higher value


def pair_counts(win):
    pc = Counter()
    for _, nums in win:
        pc.update(itertools.combinations(sorted(nums), 2))
    return pc


# ---------- picks workbook ----------
def load_picks(path, game, include_planned=False):
    import openpyxl
    if not Path(path).exists():
        return [], []
    ws = openpyxl.load_workbook(path, data_only=True)["fact_pick"]
    rows = list(ws.iter_rows(values_only=True))
    h = rows[0]
    picks = [dict(zip(h, r)) for r in rows[1:] if r and r[0]]
    picks = [p for p in picks if p["game"] == game]
    retired = [tuple(sorted(int(x) for x in p["numbers"].split("-"))) for p in picks
               if str(p["status"]).startswith("Retired")]
    used = [p for p in picks if p.get("first_draw_date") and p.get("top_pair")
            and (include_planned or not str(p["status"]).startswith("Planned"))]
    used.sort(key=lambda p: p["first_draw_date"])
    recent = [tuple(int(x) for x in p["top_pair"].split("-")) for p in used[-2:]]
    return retired, recent


# ---------- generation ----------
def generate(win, game, retired=(), recent_pairs=(), exclude=(), sum_tol=10, seed=None,
             allow_relaxation=True):
    stats, exp, top5 = number_stats(win, game)
    cfg = GAMES[game]
    half = cfg["n"] // 2
    avg = sum(sum(nums) for _, nums in win) / len(win)
    want_cons, cons_dist = consecutive_target(win)
    pc = pair_counts(win)
    rng = random.Random(seed) if seed is not None else None
    pool = {c: [k for k, s in stats.items() if s["category"] == c and not s["overpicked"] and k not in exclude]
            for c in ("Hot", "Normal", "Cold", "Dormant")}
    attempts = [("strict", (3, 1), sum_tol)]
    if allow_relaxation:
        attempts += [("2 Hot + 2 Normal", (2, 2), sum_tol),
                     ("2 Hot + 2 Normal, wider sum", (2, 2), 15)]
    for label, (nh, nn), tol in attempts:
        found = []
        for hot in itertools.combinations(pool["Hot"], nh):
            for norm in itertools.combinations(pool["Normal"], nn):
                for cold in pool["Cold"]:
                    for dorm in pool["Dormant"]:
                        s = tuple(sorted(hot + norm + (cold, dorm)))
                        if sum(x % 2 for x in s) != 3 or sum(x <= half for x in s) != 3:
                            continue
                        if abs(sum(s) - avg) > tol or consecutive_pairs(s) != want_cons or s in retired:
                            continue
                        best = max(pc[p] for p in itertools.combinations(s, 2))
                        pairs = [p for p in itertools.combinations(s, 2) if pc[p] == best]
                        pair = next((p for p in pairs if p not in recent_pairs), pairs[0])
                        rot = 1 if pair in recent_pairs else 0
                        key = (-best, rot, round(abs(sum(s) - avg), 6), rng.random() if rng else s)
                        found.append((key, s, pair, best))
        if found:
            found.sort(key=lambda t: t[0])
            _, s, pair, best = found[0]
            return dict(game=game, numbers=list(s), sum=sum(s), avg_sum=round(avg, 1), pair=list(pair),
                        pair_count=best, consecutive_target=want_cons, consecutive_dist=cons_dist,
                        relaxation=None if label == "strict" else label, candidates=len(found),
                        stats={k: stats[k] for k in s}, expected=round(exp, 2),
                        top5=top5, window=[str(win[0][0]), str(win[-1][0])],
                        categories=Counter(stats[k]["category"] for k in s))
    if allow_relaxation:
        detail = "even after relaxing. Check the pools (Hot/Normal/Cold/Dormant) and exclusions."
    else:
        detail = "under the strict agreed rules. Manual review is required."
    raise DataError(f"{game}: no combination satisfies the rules {detail}")


def next_draw_dates(game, start, k=4):
    out, d = [], start
    while len(out) < k:
        if d.isoweekday() in GAMES[game]["days"]:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def explain(k, s, exp, game):
    c = s["category"]
    if c == "Dormant":
        return f"Dormant: not drawn in the last {min(s['gap'], WINDOW)} draws (cutoff {GAMES[game]['cutoff']})."
    if c == "Hot":
        return f"Hot: drawn {s['count']} times in {WINDOW} draws (expected {exp:.1f})."
    if c == "Cold":
        return f"Cold: drawn {s['count']} time(s) in {WINDOW} draws (expected {exp:.1f})."
    return f"Normal: drawn {s['count']} times in {WINDOW} draws (expected {exp:.1f})."


def render(res, dates, price, warnings=()):
    g, nums = res["game"], res["numbers"]
    n = GAMES[g]["n"]
    out = [f"## {g}: {'-'.join(f'{x:02d}' for x in nums)}", ""]
    out.append(f"Data window: {res['window'][0]} to {res['window'][1]} ({WINDOW} draws). "
               f"Hold for 4 draws: {', '.join(d.strftime('%a %b %d') for d in dates)}. "
               f"Cost: PHP {price * len(dates)} (PHP {price} x {len(dates)}).")
    if res["relaxation"]:
        out.append(f"**Rule relaxed: {res['relaxation']}.** Confirm before using.")
    for w in warnings:
        out.append(f"**Warning: {w}**")
    out += ["", "| Number | Category | Why |", "|---|---|---|"]
    for k in nums:
        s = res["stats"][k]
        out.append(f"| {k:02d} | {s['category']} | {explain(k, s, res['expected'], g)} |")
    odd = sum(x % 2 for x in nums); low = sum(x <= n // 2 for x in nums)
    out += ["", f"- Odd/even: {odd}/{6 - odd}. Low/high (low = 1 to {n // 2}): {low}/{6 - low}.",
            f"- Sum {res['sum']} vs window average {res['avg_sum']}.",
            f"- Consecutive pairs: {consecutive_pairs(nums)} (window pattern: {res['consecutive_target']}; "
            f"distribution {res['consecutive_dist']}).",
            f"- Most repeated pair used: {res['pair'][0]:02d}-{res['pair'][1]:02d} "
            f"({res['pair_count']} times in the window).",
            f"- No Overpicked numbers. {res['candidates']} valid candidates were ranked.", ""]
    return "\n".join(out)


def append_rows(path, res, dates):
    import openpyxl
    wb = openpyxl.load_workbook(path)
    fp, pn = wb["fact_pick"], wb["pick_number"]
    ids = [int(r[0][1:]) for r in fp.iter_rows(min_row=2, values_only=True) if r[0] and str(r[0]).startswith("P")]
    pid = f"P{max(ids) + 1:02d}"
    nums = res["numbers"]
    mix = ", ".join(f"{res['categories'][c]} {c}" for c in ("Hot", "Normal", "Cold", "Dormant") if res["categories"][c])
    cons = [f"{a:02d}-{b:02d}" for a, b in zip(nums, nums[1:]) if b - a == 1]
    row = {"pick_id": pid, "game": res["game"], "numbers": "-".join(f"{x:02d}" for x in nums),
           **{f"n{i + 1}": x for i, x in enumerate(nums)}, "first_draw_date": dates[0], "planned_draws": 4,
           "status": f"Planned (generated {dt.date.today()})", "category_mix": mix,
           "data_window": f"{res['window'][0]} to {res['window'][1]}",
           "top_pair": f"{res['pair'][0]}-{res['pair'][1]}", "consecutive_pair": ", ".join(cons),
           "notes": "Generated by lucky_pick.py" + (f"; rule relaxed: {res['relaxation']}" if res["relaxation"] else "")}
    head = [c.value for c in fp[1]]
    fp.append([row.get(h) for h in head])
    fp.cell(row=fp.max_row, column=head.index("first_draw_date") + 1).number_format = "yyyy-mm-dd"
    for k in nums:
        pn.append([pid, res["game"], k, res["stats"][k]["category"], "No"])
    wb.save(path)
    return pid


EXPORT_COLS = ["game", "generated", "as_of", "window_start", "window_end", "position", "number", "category",
               "overpicked", "times_drawn", "expected", "draws_since_seen", "why", "sum_total", "avg_sum",
               "top_pair", "top_pair_count", "consecutive_pairs", "relaxation", "draw_dates", "cost_php"]


def export_rows(res, dates, price, generated):
    w0, w1 = (dt.date.fromisoformat(x) for x in res["window"])
    nums = res["numbers"]
    common = dict(game=res["game"], generated=generated, as_of=w1, window_start=w0, window_end=w1,
                  sum_total=res["sum"], avg_sum=res["avg_sum"], top_pair=f"{res['pair'][0]:02d}-{res['pair'][1]:02d}",
                  top_pair_count=res["pair_count"], consecutive_pairs=consecutive_pairs(nums),
                  relaxation=res["relaxation"] or "", draw_dates=", ".join(d.strftime("%a %b %d") for d in dates),
                  cost_php=price * len(dates))
    rows = []
    for pos, k in enumerate(nums, 1):
        s = res["stats"][k]
        rows.append({**common, "position": pos, "number": k, "category": s["category"], "overpicked": "No",
                     "times_drawn": s["count"], "expected": round(res["expected"], 2),
                     "draws_since_seen": min(s["gap"], WINDOW), "why": explain(k, s, res["expected"], res["game"])})
    return rows


def export_xlsx(path, new_rows):
    """Write the sheet 'lucky_pick' that the Power BI model reads. Keeps rows of games not in this run."""
    import openpyxl
    from openpyxl.styles import Font
    path = Path(path)
    games_new = {r["game"] for r in new_rows}
    keep = []
    if path.exists():
        ws0 = openpyxl.load_workbook(path, data_only=True)["lucky_pick"]
        rows0 = list(ws0.iter_rows(values_only=True))
        for r in rows0[1:]:
            d = dict(zip(rows0[0], r))
            if d.get("game") and d["game"] not in games_new:
                keep.append({k: (v.date() if isinstance(v, dt.datetime) else v) for k, v in d.items()})
    allrows = sorted(keep + new_rows, key=lambda r: (list(GAMES).index(r["game"]), r["position"]))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "lucky_pick"
    ws.append(EXPORT_COLS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in allrows:
        ws.append([r.get(c) for c in EXPORT_COLS])
    for col in ("B", "C", "D", "E"):
        for cell in ws[col][1:]:
            cell.number_format = "yyyy-mm-dd"
    ws.freeze_panes = "A2"
    for i, w in enumerate([7, 12, 12, 12, 12, 9, 8, 10, 11, 11, 9, 16, 70, 10, 9, 9, 15, 17, 28, 42, 9], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return len(allrows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", action="append", help="6/58, 6/55, 6/49, 6/45, 6/42 or all (repeatable)")
    ap.add_argument("--as-of", type=dt.date.fromisoformat, help="use draws up to this date (default: latest)")
    ap.add_argument("--start", type=dt.date.fromisoformat, help="first possible draw date (default: today or the day after the last draw)")
    ap.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today(), help=argparse.SUPPRESS)
    ap.add_argument("--data", default="auto", help="'auto' (dashboard CSV, falls back to the workbook), a .csv/.xlsx path or an https URL")
    ap.add_argument("--picks", default=PICKS)
    ap.add_argument("--export", default=str(EXPORT), help="file the Power BI model reads (factLuckyPick)")
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parent / "output"))
    ap.add_argument("--exclude", type=int, nargs="*", default=[], help="numbers to avoid (data discrepancies)")
    ap.add_argument("--sum-tol", type=float, default=10); ap.add_argument("--seed", type=int)
    ap.add_argument("--price", type=int, default=25); ap.add_argument("--allow-gaps", action="store_true")
    ap.add_argument("--include-planned", action="store_true", help="count Planned sets in pair rotation")
    ap.add_argument("--append", action="store_true"); ap.add_argument("--confirm-placed", action="store_true")
    a = ap.parse_args(argv)
    if a.append and not a.confirm_placed:
        ap.error("--append needs --confirm-placed (only add sets you actually placed)")
    games = list(GAMES) if not a.game or "all" in a.game else a.game
    source, note = resolve_source(a.data)
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    report, payload, rows, code = [], {}, [], 0
    if note:
        report.append(f"_{note}_\n")
    for g in games:
        try:
            draws = load_draws(source, g)
            win = window_for(draws, a.as_of)
            miss = missing_scheduled_draws(win, g)
            if miss and not a.allow_gaps:
                raise DataError(f"{g}: scheduled draws missing in the window: {[str(m) for m in miss]} "
                                "(use --allow-gaps if these were cancelled draws)")
            retired, recent = load_picks(a.picks, g, a.include_planned)
            res = generate(win, g, retired, recent, a.exclude, a.sum_tol, a.seed)
            at_end = a.as_of is None or a.as_of >= draws[-1][0]
            stale = stale_draws(win[-1][0], g, a.today) if at_end else []
            warns = [f"data may be behind. No result yet for scheduled draw(s) on {', '.join(str(d) for d in stale)}. "
                     "Re-run after the data updates, since a new draw changes the window."] if stale else []
            start = a.start or (max(win[-1][0] + dt.timedelta(days=1), a.today) if at_end else win[-1][0] + dt.timedelta(days=1))
            dates = next_draw_dates(g, start)
            report.append(render(res, dates, a.price, warns))
            rows += export_rows(res, dates, a.price, a.today)
            payload[g] = {**{k: v for k, v in res.items() if k != "categories"}, "categories": dict(res["categories"]),
                          "draw_dates": [str(d) for d in dates], "cost_php": a.price * 4, "warnings": warns}
            if a.append:
                print(f"{g}: appended as {append_rows(a.picks, res, dates)}")
        except DataError as e:
            report.append(f"## {g}\n\nERROR: {e}\n"); code = 2
    tag = (a.as_of or a.today).isoformat()
    text = f"# Lucky Pick ({tag})\n\n" + "\n".join(report) + \
        "\nPatterns do not guarantee future results. Every draw is independent.\n"
    (Path(a.out_dir) / f"lucky_pick_{tag}.md").write_text(text, encoding="utf-8")
    (Path(a.out_dir) / f"lucky_pick_{tag}.json").write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    if rows and not a.no_export:
        n = export_xlsx(a.export, rows)
        text += f"\nExported {len(rows)} rows ({n} in the file) to {a.export}. Refresh the Power BI report to see them.\n"
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
