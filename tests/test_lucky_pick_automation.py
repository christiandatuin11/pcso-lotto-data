import csv
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Lucky Pick"))
import automation
import lucky_pick


class LuckyPickAutomationTests(unittest.TestCase):
    def test_latest_expected_draw_uses_game_schedule(self):
        today = dt.date(2026, 12, 20)
        before_sunday_draw = dt.datetime(2026, 12, 20, 0, 30, tzinfo=automation.PH)
        after_sunday_draw = dt.datetime(2026, 12, 20, 23, 30, tzinfo=automation.PH)
        self.assertEqual(automation.latest_expected_draw("6/49", today, before_sunday_draw), dt.date(2026, 12, 17))
        self.assertEqual(automation.latest_expected_draw("6/49", today, after_sunday_draw), today)
        self.assertEqual(automation.latest_expected_draw("6/55", today, before_sunday_draw), dt.date(2026, 12, 19))
        self.assertFalse(automation.today_draw_is_due("6/58", today, before_sunday_draw))
        self.assertTrue(automation.today_draw_is_due("6/58", today, after_sunday_draw))

    def test_mismatch_in_window_requires_review(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            results = Path(temp_dir) / "results.csv"
            results.write_text(
                "game,draw_date,combination,check\n"
                "6/49,2026-12-08,01-02-03-04-05-06,mismatch_numbers:01-02-03-04-05-07\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(lucky_pick.DataError, "Sources disagree"):
                automation.check_for_mismatches(results, "6/49", {dt.date(2026, 12, 8)})

    def test_jackpot_mismatch_does_not_block_number_pick(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            results = Path(temp_dir) / "results.csv"
            results.write_text(
                "game,draw_date,combination,check\n"
                "6/45,2026-12-09,38-02-29-23-32-28,mismatch_jackpot:20561384.00\n",
                encoding="utf-8",
            )
            automation.check_for_mismatches(
                results, "6/45", {dt.date(2026, 12, 9)}
            )

    @patch("automation.lp.load_draws")
    def test_stale_results_create_review_instead_of_a_pick(self, load_draws):
        start = dt.date(2026, 11, 19)
        draws = [(start + dt.timedelta(days=i), [1, 7, 10, 20, 30, 40]) for i in range(30)]
        load_draws.return_value = draws

        now = dt.datetime(2026, 12, 20, 23, 30, tzinfo=automation.PH)
        row = automation.generate_game("6/49", Path("unused.csv"), dt.date(2026, 12, 20), now)[0]

        self.assertEqual(row["status"], "Review")
        self.assertIn("Results are current only through", row["message"])

    def test_review_row_contains_no_number_pick(self):
        row = automation.review_row("6/58", dt.date(2026, 12, 20), "Data is stale")
        self.assertEqual(row["status"], "Review")
        self.assertEqual(row["message"], "Data is stale")
        self.assertEqual(row["number"], "")

    def test_write_output_records_manual_review_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "lucky_pick.csv"
            row = automation.review_row("6/58", dt.date(2026, 12, 20), "No strict pick")
            automation.write_output(output, [row])
            with output.open(newline="", encoding="utf-8") as source:
                saved = next(csv.DictReader(source))
            self.assertEqual(saved["status"], "Review")
            self.assertEqual(saved["message"], "No strict pick")

    @patch("lucky_pick.number_stats")
    def test_automation_can_reject_unapproved_category_fallback(self, number_stats):
        numbers = [1, 7, 10, 30, 39, 40]
        categories = ["Hot", "Hot", "Normal", "Normal", "Cold", "Dormant"]
        stats = {
            number: {
                "count": 1,
                "z": 0.0,
                "gap": 0,
                "category": "Normal",
                "overpicked": False,
            }
            for number in range(1, 59)
        }
        for number, category in zip(numbers, categories):
            stats[number]["category"] = category
        win = [(dt.date(2026, 1, 1) + dt.timedelta(days=i), numbers) for i in range(30)]
        number_stats.return_value = (stats, 3.0, [])

        with self.assertRaisesRegex(lucky_pick.DataError, "strict agreed rules"):
            lucky_pick.generate(win, "6/58", allow_relaxation=False)

        result = lucky_pick.generate(win, "6/58")
        self.assertEqual(result["relaxation"], "2 Hot + 2 Normal")


if __name__ == "__main__":
    unittest.main()
