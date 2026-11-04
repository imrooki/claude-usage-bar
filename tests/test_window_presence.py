"""Plans without a 5-hour window: the snapshot's optional "present" list and one-row layouts."""

import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import usage_widget as widget
from usage_bar import app as app_module
from usage_bar import data as data_module

NOW = 1791000000.0
FIVE = {"used_percentage": 20.0, "resets_at": NOW + 3600.0, "observed_at": NOW - 60.0}
SEVEN = {"used_percentage": 18.0, "resets_at": NOW + 3 * 86400.0, "observed_at": NOW - 60.0}


def encode(doc):
    return json.dumps(doc).encode("utf-8")


def document(present=None, five=FIVE, seven=SEVEN, windows=None):
    if windows is None:
        windows = {}
        if five is not None:
            windows["five_hour"] = five
        if seven is not None:
            windows["seven_day"] = seven
    doc = {"schema": 1, "written_at": NOW, "windows": windows}
    if present is not None:
        doc["present"] = present
    return doc


def snapshot(present=None):
    five = widget.Win(20.0, NOW + 3600.0, NOW - 60.0) if FIVE else None
    seven = widget.Win(18.0, NOW + 3 * 86400.0, NOW - 60.0)
    result = {"five_hour": five, "seven_day": seven}
    if present is not None:
        result["present"] = present
    return result


class ParsePresentTests(unittest.TestCase):
    def test_valid_list_keeps_canonical_order(self):
        parsed, reason = widget.parse_snapshot(encode(document(present=["seven_day", "five_hour"])))
        self.assertEqual(reason, "")
        self.assertEqual(parsed["present"], ("five_hour", "seven_day"))

    def test_weekly_only_plan(self):
        parsed, _reason = widget.parse_snapshot(encode(document(present=["seven_day"])))
        self.assertEqual(parsed["present"], ("seven_day",))

    def test_absent_field_leaves_the_snapshot_shape_unchanged(self):
        parsed, _reason = widget.parse_snapshot(encode(document()))
        self.assertNotIn("present", parsed)
        self.assertEqual(parsed, {"five_hour": widget.Win(20.0, NOW + 3600.0, NOW - 60.0),
                                  "seven_day": widget.Win(18.0, NOW + 3 * 86400.0, NOW - 60.0)})

    def test_unusable_lists_are_ignored_rather_than_hiding_rows(self):
        for present in ([], ["seven_day", "seven_day"], ["monthly"], ["seven_day", 5],
                        "seven_day", {"seven_day": True}, None):
            with self.subTest(present=present):
                parsed, reason = widget.parse_snapshot(encode(document(present=present)))
                self.assertEqual(reason, "")
                self.assertNotIn("present", parsed)

    def test_present_survives_observed_at_stamping(self):
        stamped = data_module._stamp_observed(snapshot(("seven_day",)), 1234.0)
        self.assertEqual(stamped["present"], ("seven_day",))


class VisibleKindsTests(unittest.TestCase):
    def test_missing_field_shows_both_windows(self):
        self.assertEqual(widget.visible_kinds(None), widget.WINDOW_KINDS)
        self.assertEqual(widget.visible_kinds(snapshot()), widget.WINDOW_KINDS)

    def test_present_field_shrinks_the_set(self):
        self.assertEqual(widget.visible_kinds(snapshot(("seven_day",))), ("seven_day",))
        self.assertEqual(widget.visible_kinds(snapshot(("five_hour",))), ("five_hour",))


class SingleRowDisplayTests(unittest.TestCase):
    def test_weekly_only_plan_builds_one_row(self):
        display = widget.build_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        self.assertEqual(display.kind, "data")
        self.assertEqual([row.label for row in display.rows], ["7d"])
        self.assertEqual(display.rows[0].pct_text, "82%")
        self.assertEqual(display.rows[0].state, "normal")

    def test_five_hour_only_plan_keeps_the_clock_reset_format(self):
        display = widget.build_display(snapshot(("five_hour",)), NOW, "dark", 1.0, 40)
        self.assertEqual([row.label for row in display.rows], ["5h"])
        self.assertRegex(display.rows[0].reset_text, r"^\d\d:\d\d$")

    def test_width_does_not_change_with_the_row_count(self):
        """The columns are fixed, so dropping a row must not resize the bar."""
        both = widget.build_display(snapshot(), NOW, "dark", 1.0, 40)
        single = widget.build_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        self.assertEqual(both.width, single.width)

    def test_plan_with_one_window_and_no_reading_is_still_no_data(self):
        display = widget.build_display(
            {"five_hour": None, "seven_day": None, "present": ("seven_day",)},
            NOW, "dark", 1.0, 40)
        self.assertEqual(display.kind, "nodata")

    def test_row_is_vertically_centred(self):
        """A single bar sits on the widget's mid-line, not in the upper row slot."""
        display = widget.build_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        image = widget.render_display(display)
        left, right = widget.pixel_columns(1.0)["bar"]
        filled = [y for y in range(image.height)
                  if image.getpixel(((left + right) // 2, y))[3] > 1]
        self.assertTrue(filled)
        centre = (min(filled) + max(filled)) / 2.0
        self.assertAlmostEqual(centre, image.height / 2.0, delta=2.0)


class DualRowCountTests(unittest.TestCase):
    def codex(self):
        return {"five_hour": widget.Win(30.0, NOW + 3600.0, NOW),
                "seven_day": widget.Win(55.0, NOW + 86400.0, NOW)}

    def test_claude_keeps_one_row_next_to_two_codex_rows(self):
        display = widget.build_display(
            snapshot(("seven_day",)), NOW, "dark", 1.0, 40,
            codex=self.codex(), codex_available=True)
        self.assertEqual(display.kind, "dual")
        self.assertEqual([len(block.rows) for block in display.rows], [1, 2])

    def test_fills_follow_the_actual_row_counts(self):
        display = widget.build_display(
            snapshot(("seven_day",)), NOW, "dark", 1.0, 40,
            codex=self.codex(), codex_available=True)
        filled = widget.apply_fills(display, (10.0, 20.0, 30.0))
        self.assertEqual([row.fill for row in filled.rows[0].rows], [10])
        self.assertEqual([row.fill for row in filled.rows[1].rows], [20, 30])

    def test_display_fills_flatten_in_block_order(self):
        display = widget.build_display(
            snapshot(("seven_day",)), NOW, "dark", 1.0, 40,
            codex=self.codex(), codex_available=True)
        self.assertEqual(len(app_module._display_fills(display)), 3)


class SingleRingTests(unittest.TestCase):
    def test_weekly_only_plan_builds_one_ring_block(self):
        display = widget.build_rings_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        self.assertEqual(display.kind, "rings")
        self.assertEqual([len(block.rows) for block in display.rows], [1])
        self.assertEqual(display.rows[0].rows[0].label, "7d")

    def test_ring_width_matches_the_two_ring_block(self):
        both = widget.build_rings_display(snapshot(), NOW, "dark", 1.0, 40)
        single = widget.build_rings_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        self.assertEqual(both.width, single.width)

    def test_single_ring_draws_only_the_outer_band(self):
        """The inner-ring radius stays empty, so a one-window plan is one clean ring."""
        display = widget.build_rings_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40)
        image = widget.render_display(display)
        metrics = widget.ring_metrics(1.0, 40)
        cx = cy = 20
        inner = image.getpixel((int(cx - metrics["inner_radius"]), int(cy)))
        outer = image.getpixel((int(cx - metrics["outer_radius"]), int(cy)))
        self.assertLessEqual(inner[3], widget.BACKGROUND_ALPHA)
        self.assertGreater(outer[3], widget.BACKGROUND_ALPHA)

    def test_two_ring_block_still_draws_both_bands(self):
        display = widget.build_rings_display(snapshot(), NOW, "dark", 1.0, 40)
        image = widget.render_display(display)
        metrics = widget.ring_metrics(1.0, 40)
        inner = image.getpixel((20 - int(metrics["inner_radius"]), 20))
        self.assertGreater(inner[3], widget.BACKGROUND_ALPHA)


class SnapshotReaderMemoryTests(unittest.TestCase):
    """A write from an older plugin must not make the widget forget the account's windows."""

    def write(self, path, present=None):
        doc = document(present=present)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(doc, handle)

    def test_a_snapshot_without_present_inherits_the_last_known_set(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "usage.json")
            self.write(path, present=["seven_day"])
            reader = widget.SnapshotReader(path)
            self.assertTrue(reader.refresh(force=True))
            self.assertEqual(reader.snapshot["present"], ("seven_day",))
            self.write(path)  # an older plugin rewrites the file without present
            reader.refresh(force=True)
            self.assertEqual(reader.snapshot["present"], ("seven_day",))

    def test_an_explicit_set_still_replaces_the_remembered_one(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "usage.json")
            self.write(path, present=["seven_day"])
            reader = widget.SnapshotReader(path)
            reader.refresh(force=True)
            self.write(path, present=["five_hour", "seven_day"])
            reader.refresh(force=True)
            self.assertEqual(reader.snapshot["present"], ("five_hour", "seven_day"))

    def test_without_a_previous_value_nothing_is_invented(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "usage.json")
            self.write(path)
            reader = widget.SnapshotReader(path)
            reader.refresh(force=True)
            self.assertNotIn("present", reader.snapshot)


class SoloMetricsTests(unittest.TestCase):
    """One-window blocks keep the two-row width but draw a larger font and bar."""

    def bar_thickness(self, image, x):
        """Thickest contiguous run of non-background pixels at column x: one bar's height."""
        best = current = 0
        for y in range(image.height):
            if image.getpixel((x, y))[3] > 1:
                current += 1
                best = max(best, current)
            else:
                current = 0
        return best

    def test_single_row_bar_is_thicker_than_a_two_row_bar(self):
        single = widget.render_display(
            widget.build_display(snapshot(("seven_day",)), NOW, "dark", 1.0, 40))
        both = widget.render_display(widget.build_display(snapshot(), NOW, "dark", 1.0, 40))
        left, right = widget.pixel_columns(1.0)["bar"]
        x = (left + right) // 2
        self.assertGreater(self.bar_thickness(single, x), self.bar_thickness(both, x))

    def test_solo_metrics_shrink_on_a_short_taskbar(self):
        short = widget.solo_render_metrics(1.0, 20)
        full = widget.solo_render_metrics(1.0, 40)
        self.assertLess(short["vscale"], full["vscale"])
        self.assertLess(short["bar_height"], full["bar_height"])

    def test_solo_header_is_larger_than_the_two_row_header(self):
        solo = widget.solo_render_metrics(1.0, 40)
        dual = widget.dual_render_metrics(1.0, 40)
        self.assertGreater(solo["header_font_px"], dual["header_font_px"])

    def test_solo_row_sits_below_the_middle_of_the_block(self):
        display = widget.build_display(
            snapshot(("seven_day",)), NOW, "dark", 1.0, 40,
            codex={"five_hour": widget.Win(30.0, NOW + 3600.0, NOW),
                   "seven_day": widget.Win(55.0, NOW + 86400.0, NOW)},
            codex_available=True)
        image = widget.render_display(display)
        left, right = widget.dual_pixel_columns(1.0)[0]["bar"]
        x = (left + right) // 2
        header = widget.dual_render_metrics(1.0, 40)["header_height"]
        # 页眉文字也画在这一列上，只看页眉带以下的像素。
        ys = [y for y in range(header, image.height) if image.getpixel((x, y))[3] > 1]
        centre = (min(ys) + max(ys)) / 2.0
        middle = header + (image.height - header) / 2.0
        self.assertGreater(centre, middle)

    def test_dual_solo_block_has_the_taller_bar(self):
        display = widget.build_display(
            snapshot(("seven_day",)), NOW, "dark", 1.0, 40,
            codex={"five_hour": widget.Win(30.0, NOW + 3600.0, NOW),
                   "seven_day": widget.Win(55.0, NOW + 86400.0, NOW)},
            codex_available=True)
        image = widget.render_display(display)
        thickness = []
        for edges in widget.dual_pixel_columns(1.0):
            left, right = edges["bar"]
            thickness.append(self.bar_thickness(image, (left + right) // 2))
        self.assertGreater(thickness[0], thickness[1])


if __name__ == "__main__":
    unittest.main()
