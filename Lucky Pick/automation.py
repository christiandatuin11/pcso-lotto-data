"""Generate public dashboard picks from verified public draw results only."""
import argparse
import csv
import datetime as dt
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import lucky_pick as lp

ROOT = Path(__file__).resolve().parents[1]
PH = ZoneInfo("Asia/Manila")
OUTPUT_COLUMNS = lp.EXPORT_COLS + ["status", "message"]
PUBLIC_DATA_NOTE = "Uses public draw history only; personal and retired plays are not checked."
DRAW_RESULTS_READY = dt.time(21, 30)


def today_draw_is_due(game, today, now):
    return (
        today.isoweekday() in lp.GAMES[game]["days"]
        and now.date() == today
        and now.time() >= DRAW_RESULTS_READY
    )


def latest_expected_draw(game, today, now):
    draw_days = lp.GAMES[game]["days"]
    expected = today
    if expected.isoweekday() in draw_days and not today_draw_is_due(game, today, now):
        expected -= dt.timedelta(days=1)
    while expected.isoweekday() not in draw_days:
        expected -= dt.timedelta(days=1)
    return expected


def check_for_mismatches(results_path, game, window_dates):
    with Path(results_path).open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            if row["game"] == game and dt.date.fromisoformat(row["draw_date"]) in window_dates:
                if row.get("check", "").startswith("mismatch_numbers:"):
                    raise lp.DataError(
                        f"Sources disagree on {game} draw {row['draw_date']}: {row['check']}"
                    )


def review_row(game, generated, message):
    row = {column: "" for column in lp.EXPORT_COLS}
    row.update(game=game, generated=generated, status="Review", message=message)
    return row


def generate_game(game, results_path, today, now):
    generated = today
    try:
        draws = lp.load_draws(results_path, game)
        window = lp.window_for(draws)
        missing = lp.missing_scheduled_draws(window, game)
        if missing:
            raise lp.DataError(f"Scheduled draw(s) missing in the 30-draw window: {missing}")
        expected = latest_expected_draw(game, today, now)
        if window[-1][0] < expected:
            raise lp.DataError(
                f"Results are current only through {window[-1][0]}; expected a draw on or after {expected}."
            )
        check_for_mismatches(results_path, game, {draw_date for draw_date, _ in window})
        result = lp.generate(window, game, allow_relaxation=False)
        start = today if today_draw_is_due(game, today, now) is False \
            and today.isoweekday() in lp.GAMES[game]["days"] else today + dt.timedelta(days=1)
        dates = lp.next_draw_dates(game, start)
        rows = lp.export_rows(result, dates, price=25, generated=generated)
        for row in rows:
            row["status"] = "Ready"
            row["message"] = PUBLIC_DATA_NOTE
        return rows
    except lp.DataError as error:
        return [review_row(game, generated, str(error))]


def write_output(path, rows):
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", default=str(ROOT / "data" / "results.csv"))
    parser.add_argument("--output", default=str(ROOT / "data" / "lucky_pick.csv"))
    parser.add_argument("--today", type=dt.date.fromisoformat,
                        default=dt.datetime.now(PH).date())
    args = parser.parse_args(argv)

    rows = []
    now = dt.datetime.now(PH)
    for game in lp.GAMES:
        game_rows = generate_game(game, args.results, args.today, now)
        rows.extend(game_rows)
        print(f"{game}: {game_rows[0]['status']} - {game_rows[0]['message'] or 'pick generated'}")
    write_output(args.output, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
