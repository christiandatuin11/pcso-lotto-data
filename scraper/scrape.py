"""Daily PCSO 6-number lotto scraper.

Primary source: GMA News daily results page (predictable URL).
Fallbacks:      Philstar, then pcsodraw.com (data from pcso.gov.ph), when GMA has no row for a game
                (check = philstar_only / pcsodraw_only).
Cross-check:    Philstar daily results page (found through its index page).
Output:         data/results.csv (one row per game per draw) and data/etl_log.csv.

Winners are not published by either source. They are inferred from the next
draw's jackpot (a drop means the jackpot was won) and marked in winners_source.
"""
import csv, re, sys, time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "data" / "results.csv"
LOG = ROOT / "data" / "etl_log.csv"
FIELDS = ["game", "draw_date", "combination", "jackpot", "winners", "winners_source", "check"]
LOG_FIELDS = ["run_time", "rows_added", "status", "notes"]
MAXNUM = {"6/58": 58, "6/55": 55, "6/49": 49, "6/45": 45, "6/42": 42}
# Python weekday: Mon=0 .. Sun=6
SCHEDULE = {"6/58": {1, 4, 6}, "6/55": {0, 2, 5}, "6/49": {1, 3, 6}, "6/45": {0, 2, 4}, "6/42": {1, 3, 5}}
NAME_TO_GAME = {"ultra": "6/58", "grand": "6/55", "super": "6/49", "mega": "6/45"}
PH = ZoneInfo("Asia/Manila")
HEADERS = {"User-Agent": "Mozilla/5.0 (personal lotto dashboard; contact via GitHub repo)"}
MAX_LOOKBACK_DAYS = 30


def fetch(url):
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                return r.text
            if r.status_code == 404:
                return None
        except requests.RequestException:
            pass
        time.sleep(3 * (attempt + 1))
    return None


def text_lines(html):
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "nav", "footer"]):
        t.decompose()
    return [l.strip() for l in soup.get_text("\n").splitlines() if l.strip()]


def game_from_header(line):
    """Return game key if the line is a short game header such as 'Ultra Lotto 6/58:'.

    Sentence fragments from the intro paragraph (for example the bold 'Lotto 6/42.')
    end with '.' or ',' and are not headers.
    """
    if len(line) > 40 or line.endswith((".", ",")):
        return None
    m = re.search(r"6/(58|55|49|45|42)", line)
    if m and re.match(r"^(ultra|grand|super|mega)?\s*lotto\b|^(ultra|grand|super|mega)lotto", line, re.I):
        return "6/" + m.group(1)
    return None


def parse_money(s):
    s = s.replace("₱", "P").strip()
    m = re.fullmatch(r"P\s?([\d,]+(?:\.\d+)?)", s)
    return float(m.group(1).replace(",", "")) if m else None


def parse_gma(html):
    """Return {game: (numbers_list, jackpot)}."""
    lines = text_lines(html)
    out = {}
    i = 0
    while i < len(lines):
        g = game_from_header(lines[i])
        if not g:
            i += 1
            continue
        nums, jackpot, j, next_header = [], None, i + 1, False
        while j < len(lines) and j < i + 15:
            if re.fullmatch(r"\d{1,2}(?:\s+\d{1,2})*", lines[j]):
                nums += [int(n) for n in lines[j].split()]
            else:
                jackpot = parse_money(lines[j])
                if jackpot is not None:
                    break
                if game_from_header(lines[j]) or lines[j].endswith(":"):
                    next_header = True  # leave it for the next pass, do not skip it
                    break
            j += 1
        already_complete = g in out and len(out[g][0]) == 6 and out[g][1]
        if (nums or jackpot) and not already_complete:
            out[g] = (nums, jackpot)  # keep partial rows; validation will flag them
        i = j if next_header else j + 1
    return out


def parse_philstar(html):
    lines = text_lines(html)
    out = {}
    pat = re.compile(r"^(?:6/(\d\d)\s+)?(Ultra Lotto|Grand Lotto|Super Lotto|Mega Lotto|Lotto)(?:\s+6/(\d\d))?\s*-\s*(\d+(?:\s+\d+){5})\s*$", re.I)
    article_started = False
    for k, line in enumerate(lines):
        if re.fullmatch(r"Lotto results for .+, \d{4}", line, re.I):
            if article_started:
                break
            article_started = True
            continue
        m = pat.match(line)
        if not m:
            continue
        num = m.group(1) or m.group(3)
        game = "6/" + num if num else NAME_TO_GAME.get(m.group(2).split()[0].lower(), "6/42")
        jackpot = parse_money(lines[k + 1]) if k + 1 < len(lines) else None
        out[game] = ([int(n) for n in m.group(4).split()], jackpot)
    return out


def gma_url(d):
    return f"https://www.gmanetwork.com/news/lotto/results-{d.strftime('%B').lower()}-{d.day:02d}-{d.year}/"


_philstar_index = None


def philstar_page(d):
    global _philstar_index
    if _philstar_index is None:
        html = fetch("https://www.philstar.com/lotto-results") or ""
        soup = BeautifulSoup(html, "html.parser")
        _philstar_index = [(a.get_text(" ", strip=True), a["href"]) for a in soup.find_all("a", href=True)]
    title = f"Lotto results for {d.strftime('%B')} {d.day}, {d.year}"
    for text, href in _philstar_index:
        if text.lower() == title.lower():
            return fetch(href if href.startswith("http") else "https://www.philstar.com" + href)
    return None


PCSODRAW_SLUG = {"6/58": "ultra-lotto-658", "6/55": "grand-lotto-655", "6/49": "super-lotto-649",
                 "6/45": "mega-lotto-645", "6/42": "lotto-642"}


def pcsodraw_url(game, d):
    return f"https://www.pcsodraw.com/{PCSODRAW_SLUG[game]}/results/{d.day:02d}-{d.strftime('%b').lower()}-{d.year}/"


def parse_pcsodraw(html):
    """Third source (data comes from pcso.gov.ph). Return (numbers, jackpot, jackpot_winners) or None."""
    lines = text_lines(html)
    nums = None
    for k, line in enumerate(lines):
        if line.lower().startswith("winning numbers") and k + 1 < len(lines) \
                and re.fullmatch(r"\d{1,2}(?:\s+\d{1,2}){5}", lines[k + 1]):
            nums = [int(x) for x in lines[k + 1].split()]
            break
    if nums is None:
        return None
    jackpot = winners = None
    for k, line in enumerate(lines):
        if re.fullmatch(r"6/6 correct", line, re.I) and k + 2 < len(lines):
            winners = int(lines[k + 1]) if lines[k + 1].isdigit() else None
            jackpot = parse_money(lines[k + 2])
            break
    return nums, jackpot, winners


def validate(game, nums, jackpot):
    errs = []
    if len(nums) != 6:
        errs.append(f"{game}: expected 6 numbers, got {len(nums)}")
    elif len(set(nums)) != 6:
        errs.append(f"{game}: duplicate numbers {nums}")
    if any(n < 1 or n > MAXNUM[game] for n in nums):
        errs.append(f"{game}: number out of range {nums}")
    if not jackpot or jackpot <= 0:
        errs.append(f"{game}: missing jackpot")
    return errs


def cross_check(game, nums, jackpot, other):
    if other is None or game not in other:
        return "single_source"
    o_nums, o_jp = other[game]
    if sorted(o_nums) != sorted(nums):
        return f"mismatch_numbers:{'-'.join(f'{n:02d}' for n in o_nums)}"
    if o_jp and abs(o_jp - jackpot) > 1:
        return f"mismatch_jackpot:{o_jp:.2f}"
    return "ok"


def load_results():
    if not RESULTS.exists():
        return []
    with open(RESULTS, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def infer_winners(rows):
    """For non-official rows: jackpot drop at the next draw means it was won."""
    by_game = {}
    for r in rows:
        by_game.setdefault(r["game"], []).append(r)
    for g, rs in by_game.items():
        rs.sort(key=lambda r: r["draw_date"])
        for k, r in enumerate(rs):
            if r["winners_source"] in ("official", "pcsodraw"):
                continue
            if k + 1 < len(rs):
                r["winners"] = 1 if float(rs[k + 1]["jackpot"]) < float(r["jackpot"]) else 0
                r["winners_source"] = "inferred"
            else:
                r["winners"] = ""
                r["winners_source"] = "pending"


def write_results(rows):
    rows.sort(key=lambda r: (r["game"], r["draw_date"]))
    with open(RESULTS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def write_log(added, status, notes):
    new = not LOG.exists()
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({"run_time": datetime.now(PH).strftime("%Y-%m-%d %H:%M:%S"), "rows_added": added,
                    "status": status, "notes": " | ".join(notes)[:900]})


def run(today=None):
    today = today or datetime.now(PH).date()
    rows = load_results()
    have = {(r["game"], r["draw_date"]) for r in rows}
    last_by_game = {}
    for r in rows:
        last_by_game[r["game"]] = max(last_by_game.get(r["game"], ""), r["draw_date"])
    start = min(date.fromisoformat(v) for v in last_by_game.values()) - timedelta(days=1) if last_by_game else today - timedelta(days=MAX_LOOKBACK_DAYS)
    start = max(start, today - timedelta(days=MAX_LOOKBACK_DAYS))
    added, errors, warnings = 0, [], []
    d = start
    while d <= today:
        html = fetch(gma_url(d))
        draws = parse_gma(html) if html else {}
        ph = philstar_page(d)
        other = parse_philstar(ph) if ph else None
        gma_games = set(draws)
        for game, val in (other or {}).items():
            if game not in draws and game in MAXNUM and val[1]:
                draws[game] = val  # GMA layout problem: use Philstar and say so in the check column
        third = {}  # games filled from the third source: game -> jackpot winners
        for game, days in SCHEDULE.items():
            if d.weekday() in days and game not in draws and (game, d.isoformat()) not in have:
                p = fetch(pcsodraw_url(game, d))
                got = parse_pcsodraw(p) if p else None
                if got and got[1]:
                    draws[game] = (got[0], got[1])
                    third[game] = got[2]
        for game, (nums, jackpot) in draws.items():
            if (game, d.isoformat()) in have:
                continue
            errs = validate(game, nums, jackpot)
            if d.weekday() not in SCHEDULE[game]:
                errs.append(f"{game}: {d} is not a scheduled draw day")
            if errs:
                errors += [f"{d} {e}" for e in errs]
                continue
            if game in third:
                chk = "pcsodraw_only"
            elif game in gma_games:
                chk = cross_check(game, nums, jackpot, other)
            else:
                chk = "philstar_only"
            if chk.startswith("mismatch"):
                warnings.append(f"{d} {game} {chk}")
            w = third.get(game)
            rows.append({"game": game, "draw_date": d.isoformat(),
                         "combination": "-".join(f"{n:02d}" for n in nums), "jackpot": f"{jackpot:.2f}",
                         "winners": "" if w is None else w,
                         "winners_source": "pcsodraw" if w is not None else "pending", "check": chk})
            have.add((game, d.isoformat()))
            added += 1
        for game, days in SCHEDULE.items():
            if d.weekday() in days and d < today and (game, d.isoformat()) not in have:
                warnings.append(f"{d} {game}: scheduled but no result (holiday or missing)")
        d += timedelta(days=1)
    infer_winners(rows)
    write_results(rows)
    status = "error" if errors else ("warning" if warnings else "ok")
    write_log(added, status, errors + warnings or ["clean run"])
    print(f"rows_added={added} status={status}")
    for m in errors + warnings:
        print(" -", m)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(run())
