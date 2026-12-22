import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.text_ar import (  # noqa: E402
    contains_any,
    normalize,
    normalize_token,
    parse_quantity,
    strip_diacritics,
    to_ascii_digits,
    words,
)


class NormalizeTests(unittest.TestCase):
    def test_diacritics_and_tatweel(self):
        self.assertEqual(strip_diacritics("عَبّـاس"), "عباس")

    def test_letter_unification(self):
        self.assertEqual(normalize("أحمد إبراهيم آدم"), "احمد ابراهيم ادم")
        self.assertEqual(normalize("مصطفى"), "مصطفي")
        self.assertEqual(normalize("مدرسة"), "مدرسه")

    def test_punctuation_and_case(self):
        self.assertEqual(normalize("افتح يوتيوب؟"), "افتح يوتيوب")
        self.assertEqual(normalize("Open  Chrome!"), "open chrome")

    def test_arabic_digits(self):
        self.assertEqual(to_ascii_digits("١٢٣"), "123")
        self.assertEqual(normalize("نبهني بعد ٥ دقايق"), "نبهني بعد 5 دقايق")

    def test_words(self):
        self.assertEqual(words("افتح  يوتيوب الآن"), ["افتح", "يوتيوب", "الان"])

    def test_normalize_token(self):
        self.assertEqual(normalize_token("عبّاس،"), "عباس")

    def test_contains_any(self):
        self.assertTrue(contains_any("عايز امسح الملف", ("امسح", "احذف")))
        self.assertFalse(contains_any("عايز افتح الملف", ("امسح", "احذف")))


class QuantityTests(unittest.TestCase):
    def test_digits(self):
        self.assertEqual(parse_quantity("45 ثانية"), 45)
        self.assertEqual(parse_quantity("بعد ١٠ دقايق"), 10)

    def test_word_numbers(self):
        self.assertEqual(parse_quantity("عشر دقايق"), 10)
        self.assertEqual(parse_quantity("خمسه وعشرين دقيقه"), 25)
        self.assertEqual(parse_quantity("تلاتين ثانيه"), 30)

    def test_fractions(self):
        self.assertEqual(parse_quantity("نص ساعه"), 0.5)
        self.assertEqual(parse_quantity("ربع ساعه"), 0.25)

    def test_none(self):
        self.assertIsNone(parse_quantity("مفيش رقم هنا"))


if __name__ == "__main__":
    unittest.main()
