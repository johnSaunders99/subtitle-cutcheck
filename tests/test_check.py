import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from subtitle_cutcheck.checker import check, milliseconds

ROOT = Path(__file__).resolve().parents[1]


def cue(number, start, end, text="Synthetic caption"):
    return f"{number}\n{start} --> {end}\n{text}\n"


class Timing(unittest.TestCase):
    def test_exact_integer_milliseconds_and_long_hours(self):
        self.assertEqual(milliseconds("00:01:02,003"), 62003)
        self.assertEqual(milliseconds("100:00:00,001"), 360000001)
        for value in ("00:60:00,000", "00:00:60,000", "00:00:01.000", "-1:00:00,000",
                      "00:00:00,1", "0:00:00,000", "00:00:00,000 trailing"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                milliseconds(value)

    def test_valid_bom_crlf_touching_and_end_equality(self):
        text = "\ufeff" + (ROOT / "examples/valid.srt").read_text(encoding="utf-8").replace("\n", "\r\n")
        report = check(text, 8000)
        self.assertTrue(report.passed)
        self.assertEqual((report.cues, report.timed_cues), (3, 3))

    def test_broken_example_has_precise_lines_and_codes(self):
        report = check((ROOT / "examples/broken.srt").read_text(encoding="utf-8"), 8000)
        self.assertEqual([(x.line, x.cue, x.code) for x in report.issues],
                         [(6, 2, "overlap"), (10, 3, "invalid_range"), (14, 4, "past_end")])

    def test_nested_overlap_is_not_missed(self):
        text = "\n".join([cue(1, "00:00:00,000", "00:00:10,000"),
                           cue(2, "00:00:01,000", "00:00:02,000"),
                           cue(3, "00:00:03,000", "00:00:04,000")])
        report = check(text, 10000)
        self.assertEqual([(x.cue, x.related_cue) for x in report.issues], [(2, 1), (3, 1)])

    def test_unordered_cues_still_get_overlap_checks(self):
        text = cue(1, "00:00:02,000", "00:00:04,000") + "\n" + cue(2, "00:00:01,000", "00:00:03,000")
        report = check(text, 5000)
        self.assertEqual({x.code for x in report.issues}, {"out_of_order", "overlap"})

    def test_invalid_blocks_do_not_hide_later_valid_cues(self):
        text = "bad\n00:00:00,000 --> 00:00:01,000\nInvalid index\n\n" + cue(2, "00:00:03,000", "00:00:04,000")
        report = check(text, 5000)
        self.assertEqual((report.cues, report.timed_cues), (2, 1))
        self.assertEqual(report.issues[0].code, "invalid_index")

    def test_invalid_timing_and_timecode_and_empty_text(self):
        cases = [("1\nno arrow\nText", "invalid_timing"),
                 (cue(1, "00:61:00,000", "00:62:00,000"), "invalid_timecode"),
                 ("1\n00:00:01,000 --> 00:00:02,000", "empty_text"),
                 (cue(1, "00:00:01,000", "00:00:01,000"), "invalid_range")]
        for text, code in cases:
            with self.subTest(code=code):
                self.assertEqual(check(text, 5000).issues[0].code, code)

    def test_empty_input_is_not_a_pass_and_duplicate_ids_fail(self):
        self.assertEqual(check("\n  \n", 1000).issues[0].code, "empty_document")
        text = cue(1, "00:00:00,000", "00:00:01,000") + "\n" + cue(1, "00:00:01,000", "00:00:02,000")
        self.assertEqual(check(text, 2000).issues[0].code, "duplicate_index")

    def test_duration_must_be_positive_integer(self):
        for value in (0, -1, 1.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check("", value)

    def test_end_margin_199_200_201_milliseconds(self):
        for gap, passed in ((199, False), (200, True), (201, True)):
            with self.subTest(gap=gap):
                end = f"00:00:07,{1000-gap:03d}"
                report = check(cue(1, "00:00:01,000", end), 8000, end_margin_ms=200)
                self.assertEqual(report.passed, passed)
                self.assertEqual(report.end_margin_ms, 200)
                if not passed:
                    self.assertEqual(report.issues[0].code, "insufficient_end_margin")

    def test_margin_default_and_past_end_remain_distinct(self):
        self.assertTrue(check(cue(1, "00:00:01,000", "00:00:08,000"), 8000).passed)
        report = check(cue(1, "00:00:01,000", "00:00:08,001"), 8000, 200)
        self.assertEqual([x.code for x in report.issues], ["past_end"])
        for margin in (-1, 8001, 0.5, True):
            with self.subTest(margin=margin), self.assertRaises(ValueError):
                check("", 8000, margin)

    def test_missing_blank_separator_does_not_silently_pass(self):
        text = cue(1, "00:00:00,000", "00:00:01,000") + cue(2, "00:00:01,000", "00:00:09,000")
        self.assertEqual(check(text, 8000).issues[0].code, "missing_separator")

    def test_minimum_display_499_500_501_milliseconds(self):
        for length, passed in ((499, False), (500, True), (501, True)):
            with self.subTest(length=length):
                report = check(cue(1, "00:00:01,000", f"00:00:01,{length:03d}"),
                               3000, min_duration_ms=500)
                self.assertEqual(report.passed, passed)
                self.assertEqual(report.min_duration_ms, 500)
                if not passed:
                    self.assertEqual(report.issues[0].code, "too_short")

    def test_minimum_default_and_invalid_range(self):
        text = cue(1, "00:00:01,000", "00:00:01,001")
        self.assertTrue(check(text, 2000).passed)
        self.assertEqual([x.code for x in check(cue(1, "00:00:01,000", "00:00:01,000"),
                                              2000, min_duration_ms=500).issues], ["invalid_range"])
        for value in (-1, 1.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check(text, 2000, min_duration_ms=value)

    def test_minimum_combines_with_end_margin_and_overlap(self):
        text = cue(1, "00:00:00,000", "00:00:02,000") + "\n" + cue(2, "00:00:01,600", "00:00:02,000")
        report = check(text, 2000, end_margin_ms=200, min_duration_ms=500)
        self.assertEqual({x.code for x in report.issues if x.cue == 2},
                         {"too_short", "overlap", "insufficient_end_margin"})

    def test_gap_99_100_101_milliseconds(self):
        for gap, passed in ((99, False), (100, True), (101, True)):
            with self.subTest(gap=gap):
                text = cue(1, "00:00:00,000", "00:00:01,000") + "\n" + cue(2, f"00:00:01,{gap:03d}", "00:00:02,000")
                report = check(text, 3000, min_gap_ms=100)
                self.assertEqual(report.passed, passed)
                if not passed:
                    self.assertEqual((report.issues[0].code, report.issues[0].related_cue), ("gap_too_short", 1))

    def test_gap_default_touching_and_overlap_are_distinct(self):
        text = cue(1, "00:00:00,000", "00:00:01,000") + "\n" + cue(2, "00:00:01,000", "00:00:02,000")
        self.assertTrue(check(text, 3000).passed)
        self.assertEqual(check(text, 3000, min_gap_ms=1).issues[0].code, "gap_too_short")
        text = cue(1, "00:00:00,000", "00:00:03,000") + "\n" + cue(2, "00:00:01,000", "00:00:02,000")
        self.assertEqual([x.code for x in check(text, 4000, min_gap_ms=100).issues], ["overlap"])
        for gap in (-1, 0.5, True):
            with self.subTest(gap=gap), self.assertRaises(ValueError):
                check(text, 4000, min_gap_ms=gap)

    def test_gap_uses_furthest_prior_end_not_previous_nested_cue(self):
        text = "\n".join((cue(1, "00:00:00,000", "00:00:03,000"),
                           cue(2, "00:00:01,000", "00:00:02,000"),
                           cue(3, "00:00:03,099", "00:00:04,000")))
        report = check(text, 5000, min_gap_ms=100)
        self.assertEqual([(x.cue, x.code, x.related_cue) for x in report.issues],
                         [(2, "overlap", 1), (3, "gap_too_short", 1)])


    def test_line_length_counts_unicode_source_text_only(self):
        text = cue(1, "00:00:00,000", "00:00:02,000",
                   "\u4e2d\U0001f642 \ne\u0301\n<i>x</i>")
        report = check(text, 3000, max_line_chars=2)
        self.assertEqual([(i.line, i.code) for i in report.issues],
                         [(3, "line_too_long"), (5, "line_too_long")])
        self.assertTrue(check(text, 3000).passed)
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            check(text, 3000, max_line_chars=True)


    def test_cue_line_limit_is_independent_of_single_line_limit(self):
        text = cue(1, "00:00:00,000", "00:00:02,000", "1234\nok\nok\nok")
        result = check(text, 3000, max_line_chars=3, max_cue_lines=2)
        self.assertEqual([(i.line, i.code) for i in result.issues],
                         [(3, "line_too_long"), (5, "too_many_cue_lines")])
        self.assertIn("4 text lines", result.issues[-1].message)
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            check(text, 3000, max_cue_lines=True)


    def test_reading_speed_counts_source_text_not_line_breaks_or_timing(self):
        text = "\u5b57 \u5165\n<em>x</em>"
        valid = cue(1, "00:00:00,000", "00:00:01,000", text)
        self.assertTrue(check(valid, 2000, max_cps=13).passed)
        issue, = check(valid, 2000, max_cps=12).issues
        self.assertEqual((issue.code, issue.line), ("reading_speed_exceeded", 2))
        self.assertIn("13 characters", issue.message)
        invalid = cue(1, "00:00:00,000", "00:00:00,000", text)
        self.assertEqual([i.code for i in check(invalid, 2000, max_cps=12).issues], ["invalid_range"])
        with self.assertRaisesRegex(ValueError, "nonnegative integer"):
            check(valid, 2000, max_cps=True)


    def test_reading_speed_ignores_only_selected_tags_not_line_length(self):
        for text in ("<B><i><u>x</u></i></b>", "<i>x\n</i>"):
            with self.subTest(text=text):
                plain = cue(1, "00:00:00,000", "00:00:01,000", text)
                self.assertTrue(check(plain, 1000, max_cps=1, cps_ignore_style_tags=True).passed)
                issues = check(plain, 1000, max_cps=1, max_line_chars=1, cps_ignore_style_tags=True).issues
                self.assertTrue(issues)
                self.assertEqual({i.code for i in issues}, {"line_too_long"})
        literal = cue(1, "00:00:00,000", "00:00:01,000", "<x>Z</x> <i q> <I")
        result = check(literal, 1000, max_cps=1, cps_ignore_style_tags=True)
        issue, = result.issues
        self.assertIn("17 characters", issue.message)


class CLI(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "subtitle_cutcheck", *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True)

    def test_line_length_cli_boundary_and_no_rewrite(self):
        file = ROOT / "examples/line-length.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:03,000", "--json")
        result = self.run_cli(*args, "--max-line-chars", "42")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["max_line_chars"], 42)
        self.assertEqual([(i["cue"], i["line"], i["code"]) for i in report["issues"]],
                         [(1, 5, "line_too_long")])
        self.assertIn("43 characters", report["issues"][0]["message"])
        default = self.run_cli(*args)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("max_line_chars", json.loads(default.stdout))
        self.assertEqual(file.read_bytes(), original)
        for bad in ("-1", "1.5"):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_cli(*args, "--max-line-chars", bad).returncode, 2)

    def test_cue_line_limit_ignores_index_timing_separator_and_is_opt_in(self):
        file = ROOT / "examples/cue-lines.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:03,000", "--json")
        limited = self.run_cli(*args, "--max-cue-lines", "2")
        self.assertEqual(limited.returncode, 1, limited.stderr)
        report = json.loads(limited.stdout)
        self.assertEqual(report["max_cue_lines"], 2)
        self.assertEqual([(i["cue"], i["line"], i["code"]) for i in report["issues"]],
                         [(2, 10, "too_many_cue_lines")])
        self.assertEqual(self.run_cli(*args, "--max-cue-lines", "3").returncode, 0)
        default = self.run_cli(*args)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("max_cue_lines", json.loads(default.stdout))
        self.assertEqual(file.read_bytes(), original)
        for bad in ("-1", "1.5"):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_cli(*args, "--max-cue-lines", bad).returncode, 2)

    def test_reading_speed_cli_boundary_and_opt_in(self):
        file = ROOT / "examples/reading-speed.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:04,000", "--json")
        limited = self.run_cli(*args, "--max-cps", "20")
        self.assertEqual(limited.returncode, 1, limited.stderr)
        report = json.loads(limited.stdout)
        self.assertEqual(report["max_cps"], 20)
        self.assertEqual([(i["cue"], i["line"], i["code"]) for i in report["issues"]],
                         [(3, 11, "reading_speed_exceeded")])
        self.assertIn("20 characters in 999 ms", report["issues"][0]["message"])
        self.assertEqual(self.run_cli(*args, "--max-cps", "21").returncode, 0)
        default = self.run_cli(*args)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("max_cps", json.loads(default.stdout))
        self.assertEqual(file.read_bytes(), original)
        for bad in ("-1", "1.5"):
            with self.subTest(bad=bad):
                self.assertEqual(self.run_cli(*args, "--max-cps", bad).returncode, 2)

    def test_styled_reading_speed_is_opt_in_and_keeps_real_violations(self):
        file = ROOT / "examples/reading-speed-styled.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:03,000", "--json")
        default = self.run_cli(*args, "--max-cps", "7")
        self.assertEqual(default.returncode, 1, default.stderr)
        report = json.loads(default.stdout)
        self.assertNotIn("cps_ignore_style_tags", report)
        self.assertEqual([i["cue"] for i in report["issues"]], [2, 3])
        ignored = self.run_cli(*args, "--max-cps", "7", "--cps-ignore-style-tags")
        self.assertEqual(ignored.returncode, 1, ignored.stderr)
        report = json.loads(ignored.stdout)
        self.assertIs(report["cps_ignore_style_tags"], True)
        issue, = report["issues"]
        self.assertEqual((issue["cue"], issue["line"], issue["code"]), (3, 10, "reading_speed_exceeded"))
        self.assertIn("7 characters in 750 ms", issue["message"])
        bad = self.run_cli(*args, "--cps-ignore-style-tags")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("requires a positive max_cps", bad.stderr)
        self.assertEqual(file.read_bytes(), original)

    def test_reading_speed_ranking_uses_exact_rates_and_does_not_gate(self):
        file = ROOT / "examples/cps-ranking.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:04,000")
        raw = self.run_cli(*args, "--top-cps", "2", "--json")
        self.assertEqual(raw.returncode, 0, raw.stderr)
        self.assertEqual([x["cue"] for x in json.loads(raw.stdout)["top_cps"]], [2, 3])
        styled = ("--cps-ignore-style-tags", "--top-cps", "3")
        ranked = self.run_cli(*args, *styled, "--json")
        self.assertEqual(ranked.returncode, 0, ranked.stderr)
        stats = json.loads(ranked.stdout)["top_cps"]
        self.assertEqual([(x["cue"], x["line"], x["cps"]) for x in stats], [(3, 10, 16.0), (1, 2, 10.0), (2, 6, 10.0)])
        self.assertEqual([(x["characters"], x["duration_ms"]) for x in stats[1:]], [(20, 2000), (10, 1000)])
        gated = self.run_cli(*args, *styled, "--max-cps", "15", "--json")
        self.assertEqual(gated.returncode, 1, gated.stderr)
        self.assertEqual(json.loads(gated.stdout)["top_cps"], stats)
        self.assertIn("top_cps | line 10 | cue 3 | 16.000 characters/s", self.run_cli(*args, *styled).stdout)
        self.assertNotIn("top_cps", json.loads(self.run_cli(*args, "--json").stdout))
        self.assertEqual(self.run_cli(*args, "--top-cps", "-1").returncode, 2)
        self.assertEqual(file.read_bytes(), original)

    def test_reading_speed_ranking_retains_precision_before_display_rounding(self):
        text = "\n".join((cue(1, "00:00:00,000", "00:00:10,001", "X"),
                           cue(2, "00:00:10,001", "00:00:20,001", "X"),
                           cue(3, "00:00:20,002", "00:00:20,002", "invalid")))
        report = check(text, 21000, top_cps=1)
        self.assertEqual([x.cue for x in report.top_cps], [2])
        self.assertEqual([i.code for i in report.issues], ["invalid_range"])

    def test_reading_speed_duration_hint_uses_integer_ceiling_and_does_not_edit(self):
        file = ROOT / "examples/cps-duration-hint.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:03,000", "--max-cps", "6", "--cps-ignore-style-tags")
        result = self.run_cli(*args, "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        issue, = json.loads(result.stdout)["issues"]
        self.assertEqual((issue["code"], issue["cue"], issue["line"]), ("reading_speed_exceeded", 1, 2))
        self.assertEqual(issue["required_duration_ms"], 1167)
        text = self.run_cli(*args)
        self.assertEqual(text.returncode, 1, text.stderr)
        self.assertIn("needs at least 1167 ms", text.stdout)
        self.assertEqual(file.read_bytes(), original)
        report = check(cue(1, "00:00:00,000", "00:00:00,999", "1234567"), 1200, max_cps=7)
        self.assertEqual(report.issues[0].required_duration_ms, 1000)

    def test_reading_speed_extension_distinguishes_touching_next_cue_and_video_end(self):
        file = ROOT / "examples/cps-extension.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:02,800", "--max-cps", "7")
        result = self.run_cli(*args, "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        issues = json.loads(result.stdout)["issues"]
        self.assertTrue(all(x["code"] == "reading_speed_exceeded" for x in issues))
        self.assertEqual([(x["cue"], x["required_duration_ms"], x["available_duration_ms"], x["extension_fits"])
                          for x in issues], [(1, 1000, 1000, True), (2, 1000, 900, False), (3, 1000, 900, False)])
        self.assertNotIn("max_characters_in_available_time", issues[0])
        self.assertNotIn("characters_to_remove", issues[0])
        self.assertEqual([x["characters_to_remove"] for x in issues[1:]], [1, 1])
        self.assertEqual([x["characters_to_remove_at_current_duration"] for x in issues], [3, 4, 4])
        self.assertEqual([x["max_characters_in_available_time"] for x in issues[1:]], [6, 6])
        self.assertEqual([x["extension_limits"] for x in issues], [
            [{"kind": "next_cue", "cue": 2, "line": 6}],
            [{"kind": "next_cue", "cue": 3, "line": 10}],
            [{"kind": "video_end", "cue": None, "line": None}],
        ])
        text = self.run_cli(*args)
        self.assertIn("1000 ms available from current start (extension fits)", text.stdout)
        self.assertIn("900 ms available from current start (extension does not fit)", text.stdout)
        self.assertIn("at most 6 characters in that time (minimum removal in Unicode code points: 1)", text.stdout)
        self.assertIn("minimum removal at current duration in Unicode code points: 4", text.stdout)
        self.assertIn("limited by next_cue (cue 3, line 10)", text.stdout)
        self.assertEqual(file.read_bytes(), original)

    def test_reading_speed_extension_respects_required_gap_margin_and_existing_overlap(self):
        # Intentionally out of document order; the next cue is chosen by time.
        text = "\n".join((cue(3, "00:00:02,200", "00:00:02,500", "Read me"),
                           cue(1, "00:00:00,000", "00:00:01,000", "X"),
                           cue(2, "00:00:00,990", "00:00:01,400", "Read me")))
        report = check(text, 3300, min_gap_ms=200, end_margin_ms=100, max_cps=7)
        speed = {x.cue: x for x in report.issues if x.code == "reading_speed_exceeded"}
        self.assertEqual((speed[2].available_duration_ms, speed[2].extension_fits), (0, False))
        self.assertIsNone(speed[2].max_characters_in_available_time)
        self.assertIsNone(speed[2].characters_to_remove)
        self.assertIsNone(speed[2].characters_to_remove_at_current_duration)
        self.assertEqual([(x.kind, x.cue, x.line) for x in speed[2].extension_limits], [("previous_overlap", 1, 6)])
        self.assertEqual((speed[3].available_duration_ms, speed[3].extension_fits), (1000, True))
        self.assertEqual([x.kind for x in speed[3].extension_limits], ["end_margin"])
        self.assertTrue(any(x.code == "overlap" for x in report.issues))
        next_gap = check("\n".join((cue(1, "00:00:00,000", "00:00:00,700", "Read me"),
                                   cue(2, "00:00:01,100", "00:00:02,000", "X"))),
                         2500, min_gap_ms=150, max_cps=7)
        self.assertEqual((next_gap.issues[0].available_duration_ms, next_gap.issues[0].extension_fits), (950, False))
        self.assertEqual(next_gap.issues[0].max_characters_in_available_time, 6)
        self.assertEqual(next_gap.issues[0].extension_limits[0].cue, 2)

    def test_reading_speed_extension_limits_report_ties_and_prior_gap(self):
        tied = check("\n".join((cue(1, "00:00:00,000", "00:00:00,500", "Read me"),
                                cue(2, "00:00:00,950", "00:00:01,000", "X"))),
                     1000, end_margin_ms=100, min_gap_ms=50, max_cps=7)
        first = tied.issues[0]
        self.assertEqual(first.available_duration_ms, 900)
        self.assertEqual([(x.kind, x.cue) for x in first.extension_limits], [("end_margin", None), ("next_cue", 2)])
        tight = check("\n".join((cue(1, "00:00:00,000", "00:00:00,500", "X"),
                                 cue(2, "00:00:00,540", "00:00:00,940", "Read me"))),
                      2000, min_gap_ms=50, max_cps=7)
        second = next(x for x in tight.issues if x.code == "reading_speed_exceeded")
        self.assertEqual(second.available_duration_ms, 0)
        self.assertEqual([(x.kind, x.cue, x.line) for x in second.extension_limits], [("previous_gap", 1, 2)])

    def test_reading_speed_character_budget_does_not_round_up_or_omit_zero(self):
        for characters, over_limit in (("123456", False), ("1234567", True)):
            with self.subTest(characters=characters):
                report = check(cue(1, "00:00:00,000", "00:00:00,900", characters), 900, max_cps=7)
                self.assertEqual(report.passed, not over_limit)
                if over_limit:
                    self.assertEqual(report.issues[0].max_characters_in_available_time, 6)
        report = check(cue(1, "00:00:00,000", "00:00:00,100", "X"), 100, max_cps=7)
        self.assertEqual(report.issues[0].max_characters_in_available_time, 0)
        self.assertEqual(report.issues[0].characters_to_remove, 1)

    def test_reading_speed_character_reduction_counts_unicode_without_style_markup(self):
        for content, expected in (("<b>片尾🙂X</b>", 1), ("<b>片尾🙂</b>", None)):
            with self.subTest(content=content):
                report = check(cue(1, "00:00:00,000", "00:00:00,500", content), 500,
                               max_cps=6, cps_ignore_style_tags=True)
                if expected is None:
                    self.assertTrue(report.passed)
                else:
                    self.assertFalse(report.passed)
                    self.assertEqual(report.issues[0].characters_to_remove, expected)

    def test_combining_mark_is_counted_separately_in_cut_advice(self):
        file = ROOT / "examples/combining-marks.srt"
        original = file.read_bytes()
        args = (file, "--duration", "00:00:02,000", "--max-cps", "1")
        result = self.run_cli(*args, "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        issue, = json.loads(result.stdout)["issues"]
        self.assertEqual((issue["cue"], issue["characters_to_remove_at_current_duration"]), (2, 1))
        self.assertEqual(issue["characters_to_remove"], 1)
        self.assertEqual(issue["character_count_unit"], "unicode_code_point")
        short_video = self.run_cli(file, "--duration", "00:00:01,500", "--json")
        self.assertEqual(short_video.returncode, 1, short_video.stderr)
        timing_issue, = json.loads(short_video.stdout)["issues"]
        self.assertNotIn("character_count_unit", timing_issue)
        self.assertNotIn("characters", timing_issue)
        text = self.run_cli(*args)
        self.assertIn("minimum removal at current duration in Unicode code points: 1", text.stdout)
        self.assertEqual(file.read_bytes(), original)

    def test_reading_speed_counts_multiline_styled_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "multiline.srt"
            file.write_text(cue(1, "00:00:00,000", "00:00:01,000",
                                "<i>e\u0301 x</i>\n<b>y</b>"), encoding="utf-8")
            before = file.read_bytes()
            run = self.run_cli(file, "--duration", "00:00:01,000", "--max-cps", "4",
                               "--top-cps", "1", "--cps-ignore-style-tags", "--json")
            self.assertEqual(run.returncode, 1, run.stderr)
            report = json.loads(run.stdout)
            issue, = report["issues"]
            self.assertEqual((issue["characters"], issue["characters_to_remove"]), (5, 1))
            self.assertEqual(report["top_cps"][0]["characters"], 5)
            self.assertEqual(file.read_bytes(), before)

            run = self.run_cli(file, "--duration", "00:00:01,000", "--max-cps", "5",
                               "--max-line-chars", "10", "--cps-ignore-style-tags", "--json")
            self.assertEqual(run.returncode, 1, run.stderr)
            issue, = json.loads(run.stdout)["issues"]
            self.assertEqual(issue["code"], "line_too_long")
            self.assertEqual(file.read_bytes(), before)

            run = self.run_cli(file, "--duration", "00:00:01,000", "--max-cps", "4",
                               "--max-line-chars", "10", "--cps-ignore-style-tags", "--json")
            self.assertEqual(run.returncode, 1, run.stderr)
            issues = json.loads(run.stdout)["issues"]
            self.assertCountEqual([(issue["code"], issue["line"]) for issue in issues],
                                  [("line_too_long", 3), ("reading_speed_exceeded", 2)])
            self.assertEqual(file.read_bytes(), before)

    def test_styled_combining_mark_counts_match_ranking_and_cut_advice(self):
        file = ROOT / "examples/combining-marks-styled.srt"
        before = file.read_bytes()
        args = (file, "--duration", "00:00:02,000", "--max-cps", "1", "--top-cps", "2", "--json")
        raw = self.run_cli(*args)
        self.assertEqual(raw.returncode, 1, raw.stderr)
        self.assertEqual([(i["cue"], i["characters"]) for i in json.loads(raw.stdout)["issues"]],
                         [(1, 8), (2, 9)])
        ignored = self.run_cli(*args, "--cps-ignore-style-tags")
        self.assertEqual(ignored.returncode, 1, ignored.stderr)
        report = json.loads(ignored.stdout)
        self.assertEqual([(r["cue"], r["characters"]) for r in report["top_cps"]], [(2, 2), (1, 1)])
        issue, = report["issues"]
        self.assertEqual((issue["cue"], issue["characters"], issue["character_count_unit"]),
                         (2, 2, "unicode_code_point"))
        self.assertEqual((issue["characters_to_remove"], issue["characters_to_remove_at_current_duration"]),
                         (1, 1))
        self.assertEqual(file.read_bytes(), before)

    def test_reading_speed_current_duration_omits_advice_when_time_needs_repair(self):
        sample = cue(1, "00:00:00,000", "00:00:00,600", "Read me")
        for duration, options in ((500, {}), (700, {"end_margin_ms": 150}), (1000, {"min_duration_ms": 700})):
            with self.subTest(duration=duration, options=options):
                report = check(sample, duration, max_cps=7, **options)
                issue = next(x for x in report.issues if x.code == "reading_speed_exceeded")
                self.assertIsNone(issue.characters_to_remove_at_current_duration)

    def test_both_examples_and_json_exit_codes(self):
        for file, exit_code, issue_count in [("valid.srt", 0, 0), ("broken.srt", 1, 3)]:
            with self.subTest(file=file):
                result = self.run_cli(ROOT / "examples" / file, "--duration", "00:00:08,000", "--json")
                self.assertEqual(result.returncode, exit_code, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(len(report["issues"]), issue_count)
                self.assertTrue(all(not {"required_duration_ms", "available_duration_ms", "extension_fits"}.intersection(issue)
                                    for issue in report["issues"]))
                self.assertEqual(report["passed"], exit_code == 0)

    def test_read_only_bom_and_multiline_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "captions.srt"
            original = ("\ufeff" + cue(1, "00:00:00,000", "00:00:01,000", "First\nSecond")).encode("utf-8")
            file.write_bytes(original)
            result = self.run_cli(file, "--duration", "00:00:01,000")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(file.read_bytes(), original)
            self.assertEqual(list(Path(tmp).iterdir()), [file])

    def test_margin_cli_and_invalid_margin(self):
        result = self.run_cli("examples/valid.srt", "--duration", "00:00:08,000",
                              "--end-margin-ms", "200", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["issues"][0]["code"], "insufficient_end_margin")
        for margin in ("-1", "8001", "0.5"):
            with self.subTest(margin=margin):
                result = self.run_cli("examples/valid.srt", "--duration", "00:00:08,000",
                                      "--end-margin-ms", margin)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)

    def test_minimum_cli_and_bad_parameter(self):
        result = self.run_cli("examples/brief.srt", "--duration", "00:00:02,000",
                              "--min-duration-ms", "500", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["min_duration_ms"], 500)
        self.assertEqual(report["issues"][0]["code"], "too_short")
        self.assertEqual(self.run_cli("examples/brief.srt", "--duration", "00:00:02,000").returncode, 0)
        for value in ("-1", "1.5"):
            with self.subTest(value=value):
                self.assertEqual(self.run_cli("examples/brief.srt", "--duration", "00:00:02,000",
                                              "--min-duration-ms", value).returncode, 2)

    def test_gap_cli_and_invalid_parameter(self):
        result = self.run_cli("examples/short-gap.srt", "--duration", "00:00:03,000", "--min-gap-ms", "100", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["min_gap_ms"], 100)
        self.assertEqual(json.loads(result.stdout)["issues"][0]["code"], "gap_too_short")
        for value in ("-1", "1.5"):
            with self.subTest(value=value):
                self.assertEqual(self.run_cli("examples/short-gap.srt", "--duration", "00:00:03,000", "--min-gap-ms", value).returncode, 2)

    def test_missing_file_bad_encoding_and_bad_duration_return_two(self):
        result = self.run_cli("examples/missing.srt", "--duration", "00:00:08,000")
        self.assertEqual(result.returncode, 2)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "bad.srt"
            file.write_bytes(b"\xff\xfe\x00")
            self.assertEqual(self.run_cli(file, "--duration", "00:00:08,000").returncode, 2)
        for value in ("00:00:00,000", "8", "00:99:00,000"):
            with self.subTest(value=value):
                result = self.run_cli("examples/valid.srt", "--duration", value)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
