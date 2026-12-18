"""验证 Codex 限额记录的窗口集合及其双栏、圆环显示。"""

import datetime
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import usage_widget as widget
from usage_bar import app as app_module

STAMP = "2026-12-18T08:58:47.831Z"
LATER_STAMP = "2026-12-18T08:59:47.831Z"
FIVE = {"used_percent": 12.0, "window_minutes": 300, "resets_at": 1797587927}
WEEKLY = {"used_percent": 0.0, "window_minutes": 10080, "resets_at": 1798177581}
PLUS_WEEKLY = {"used_percent": 36.0, "window_minutes": 10080, "resets_at": 1798177581}


def unix_seconds(timestamp):
    return datetime.datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()


OBSERVED = unix_seconds(STAMP)
NOW = OBSERVED + 120.0


def line_with(limits, timestamp=STAMP):
    return json.dumps({
        "timestamp": timestamp,
        "type": "event_msg",
        "payload": {"type": "token_count", "rate_limits": {"limit_id": "codex", **limits}},
    })


def weekly_line():
    return line_with({"primary": WEEKLY, "secondary": None, "plan_type": "sci"})


def plus_line(timestamp=STAMP):
    return line_with({"primary": FIVE, "secondary": PLUS_WEEKLY, "plan_type": "plus"}, timestamp)


def write_rollout(path, line, mode="w"):
    with path.open(mode, encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


class ParseCodexWindowPresenceTests(unittest.TestCase):
    def test_research_plan_has_only_the_weekly_window(self):
        self.assertEqual(widget.parse_codex_rate_limits(weekly_line()), {
            "five_hour": None,
            "seven_day": widget.Win(0.0, 1798177581.0, OBSERVED),
            "present": ("seven_day",),
        })

    def test_plus_plan_keeps_exactly_the_two_window_keys(self):
        self.assertEqual(widget.parse_codex_rate_limits(plus_line()), {
            "five_hour": widget.Win(12.0, 1797587927.0, OBSERVED),
            "seven_day": widget.Win(36.0, 1798177581.0, OBSERVED),
        })

    def test_five_hour_only_with_missing_or_null_secondary(self):
        for secondary in ({}, {"secondary": None}):
            with self.subTest(secondary=secondary):
                line = line_with({"primary": FIVE, "plan_type": "plus", **secondary})
                self.assertEqual(widget.parse_codex_rate_limits(line), {
                    "five_hour": widget.Win(12.0, 1797587927.0, OBSERVED),
                    "seven_day": None,
                    "present": ("five_hour",),
                })

    def test_unknown_duration_keeps_positional_fallback_without_presence(self):
        base = {"used_percent": 12.0, "resets_at": 1797587927}
        for duration in ({}, {"window_minutes": 15}, {"window_minutes": True}):
            with self.subTest(duration=duration):
                line = line_with({"primary": {**base, **duration}, "secondary": None})
                self.assertEqual(widget.parse_codex_rate_limits(line), {
                    "five_hour": widget.Win(12.0, 1797587927.0, OBSERVED),
                    "seven_day": None,
                })

    def test_invalid_secondary_is_not_treated_as_absent(self):
        invalid = (
            {"window_minutes": 300, "resets_at": 1797587927},
            {**FIVE, "used_percent": -1},
            "x",
            5,
            False,
            0,
            "",
            [],
            {},
        )
        for secondary in invalid:
            with self.subTest(secondary=secondary):
                line = line_with({"primary": WEEKLY, "secondary": secondary})
                self.assertEqual(widget.parse_codex_rate_limits(line), {
                    "five_hour": None,
                    "seven_day": widget.Win(0.0, 1798177581.0, OBSERVED),
                })

    def test_duplicate_weekly_windows_keep_the_secondary_without_presence(self):
        line = line_with({"primary": WEEKLY, "secondary": PLUS_WEEKLY})
        self.assertEqual(widget.parse_codex_rate_limits(line), {
            "five_hour": None,
            "seven_day": widget.Win(36.0, 1798177581.0, OBSERVED),
        })


class CodexWindowPresenceReaderTests(unittest.TestCase):
    def test_newer_record_with_both_windows_clears_presence(self):
        with tempfile.TemporaryDirectory() as home:
            folder = pathlib.Path(home) / "sessions" / "2026" / "12" / "18"
            folder.mkdir(parents=True)
            path = folder / "rollout-window-presence.jsonl"
            write_rollout(path, weekly_line())
            reader = widget.CodexReader(home=home, clock=lambda: NOW)

            self.assertTrue(reader.refresh())
            self.assertEqual(reader.snapshot["present"], ("seven_day",))

            write_rollout(path, plus_line(LATER_STAMP), mode="a")
            self.assertTrue(reader.refresh())
            observed = unix_seconds(LATER_STAMP)
            self.assertEqual(reader.snapshot, {
                "five_hour": widget.Win(12.0, 1797587927.0, observed),
                "seven_day": widget.Win(36.0, 1798177581.0, observed),
            })


class CodexWindowPresenceDisplayTests(unittest.TestCase):
    def setUp(self):
        self.claude = {
            "five_hour": widget.Win(20.0, NOW + 3600.0, NOW),
            "seven_day": widget.Win(18.0, NOW + 86400.0, NOW),
        }

    def dual(self, codex):
        return widget.build_display(
            self.claude, NOW, "dark", 1.0, 40, codex=codex, codex_available=True)

    def rings(self, codex):
        return widget.build_rings_display(
            self.claude, NOW, "dark", 1.0, 40, codex=codex, codex_available=True)

    def test_dual_has_only_the_weekly_codex_row(self):
        display = self.dual(widget.parse_codex_rate_limits(weekly_line()))
        self.assertEqual(display.kind, "dual")
        self.assertEqual([len(block.rows) for block in display.rows], [2, 1])
        row = display.rows[1].rows[0]
        self.assertEqual((row.label, row.pct_text, row.state), ("7d", "100%", "normal"))

    def test_dual_fills_follow_the_three_visible_rows(self):
        display = self.dual(widget.parse_codex_rate_limits(weekly_line()))
        self.assertEqual(app_module._display_fills(display), (80, 82, 100))
        filled = widget.apply_fills(display, (10.0, 20.0, 30.0))
        self.assertEqual([[row.fill for row in block.rows] for block in filled.rows],
                         [[10, 20], [30]])
        self.assertEqual(app_module._display_fills(filled), (10, 20, 30))

    def test_dual_without_presence_keeps_the_unknown_five_hour_row(self):
        codex = {"five_hour": None, "seven_day": widget.Win(0.0, 1798177581.0, OBSERVED)}
        display = self.dual(codex)
        self.assertEqual(display.kind, "dual")
        self.assertEqual([len(block.rows) for block in display.rows], [2, 2])
        row = display.rows[1].rows[0]
        self.assertEqual((row.label, row.pct_text), ("5h", "--"))

    def test_dual_age_ignores_a_hidden_stale_codex_window(self):
        codex = {
            "five_hour": widget.Win(12.0, NOW + 3600.0, NOW - 3 * 3600.0),
            "seven_day": widget.Win(0.0, NOW + 86400.0, NOW),
        }
        weekly = self.dual({**codex, "present": ("seven_day",)})
        both = self.dual(codex)
        self.assertIn(weekly.ages, ((), ("", "")))
        self.assertTrue(both.ages[1])

    def test_one_codex_ring_keeps_the_two_ring_width(self):
        weekly = self.rings(widget.parse_codex_rate_limits(weekly_line()))
        both = self.rings(widget.parse_codex_rate_limits(plus_line()))
        self.assertEqual(weekly.kind, "rings")
        self.assertEqual([len(block.rows) for block in weekly.rows], [2, 1])
        self.assertEqual(weekly.rows[1].rows[0].label, "7d")
        self.assertEqual([len(block.rows) for block in both.rows], [2, 2])
        self.assertEqual(weekly.width, both.width)

    def test_weekly_only_codex_draws_the_outer_ring_but_not_the_inner_ring(self):
        weekly = self.rings(widget.parse_codex_rate_limits(weekly_line()))
        both = self.rings(widget.parse_codex_rate_limits(plus_line()))
        self.assertEqual([row.label for row in weekly.rows[1].rows], ["7d"])

        scale, height = weekly.scale, weekly.height
        metrics = widget.ring_metrics(scale, height)
        # Codex 是第二块，圆心在一块宽度和块间隙之后。
        block_width = widget.ring_display_width(1, scale, height)
        gap = widget.scaled(widget.RING_BLOCK_GAP, scale)
        cy = height / 2
        cx = block_width + gap + cy
        inner = (int(cx - metrics["inner_radius"]), int(cy))
        outer = (int(cx - metrics["outer_radius"]), int(cy))

        weekly_image = widget.render_display(weekly)
        both_image = widget.render_display(both)
        self.assertLessEqual(weekly_image.getpixel(inner)[3], widget.BACKGROUND_ALPHA)
        self.assertGreater(weekly_image.getpixel(outer)[3], widget.BACKGROUND_ALPHA)
        self.assertGreater(both_image.getpixel(inner)[3], widget.BACKGROUND_ALPHA)

    def test_weekly_only_sample_is_last_and_has_one_codex_row(self):
        name = "dual_codex_weekly_only"
        self.assertEqual(widget.ALL_SAMPLE_STATES[-1], name)
        self.assertEqual(widget.EXTRA_SAMPLE_STATES[-1], name)
        self.assertEqual(widget.EXTRA_DUAL_SAMPLE_STATES[-1], name)
        self.assertEqual(widget.ALL_SAMPLE_STATES.index(name) + 1, 30)
        display = widget.sample_display(name, "dark", 1.0)
        self.assertEqual(display.kind, "dual")
        self.assertEqual([len(block.rows) for block in display.rows], [2, 1])
