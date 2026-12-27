import unittest

from lightkeeper.control.view import shorten, visible, visible_lines
from lightkeeper.control.words import words


class SafePrinting(unittest.TestCase):
    def test_control_characters_become_escapes(self):
        self.assertEqual(visible("a\x1b[2K\x07\r\n\x9bz"), "a\\x1b[2K\\x07\\x0d\\n\\x9bz")

    def test_characters_that_reorder_or_hide_text_become_escapes(self):
        self.assertEqual(visible("a\u202eb\u2066c\u200fd\ufeffe\u2028"), "a\\u202eb\\u2066c\\u200fd\\ufeffe\\u2028")
        self.assertEqual(visible("x\U000e0041"), "x\\U000e0041")

    def test_half_a_character_becomes_an_escape_and_can_be_written(self):
        visible("\ud800").encode("utf-8")
        self.assertEqual(visible("\ud800"), "\\ud800")

    def test_ordinary_text_in_any_script_is_left_alone(self):
        text = "caf\u00e9 \u65e5\u672c\u8a9e \u0639\u0631\u0628\u064a \U0001f468\u200d\U0001f469"
        self.assertEqual(visible(text), text)

    def test_lines_keep_their_breaks_and_nothing_else(self):
        self.assertEqual(visible_lines("one\ntwo\x1b\r\nthree"), "one\ntwo\\x1b\\x0d\nthree")

    def test_a_long_title_is_cut_with_a_mark(self):
        self.assertEqual(shorten("abcdef", 4), "abc\u2026")
        self.assertEqual(shorten("abcd", 4), "abcd")

    def test_values_in_a_sentence_are_made_safe(self):
        self.assertIn("\\x1b", words("lacks_folder", path="/a\x1b"))
