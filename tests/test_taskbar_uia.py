import unittest

from usage_bar.uia import button_group_right


class TaskbarBoundsTests(unittest.TestCase):
    def test_tray_icons_do_not_extend_the_button_group(self):
        children = [
            ("StartButton", (916, 1032, 961, 1080)),
            ("SystemTrayIcon", (1675, 1032, 1707, 1080)),
            ("", (961, 1032, 1005, 1080)),
            ("SystemTrayIcon", (1908, 1032, 1920, 1080)),
        ]
        self.assertEqual(button_group_right(children), 1005)

    def test_no_estimate_when_only_tray_and_empty_buttons_remain(self):
        self.assertIsNone(button_group_right([
            ("SystemTrayIcon", (1908, 1032, 1920, 1080)),
            ("StartButton", (916, 1032, 916, 1080)),
        ]))
