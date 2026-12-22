import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.config import Config  # noqa: E402
from abbas.config import Config  # noqa: E402
from abbas.wake import WakeMatcher, match  # noqa: E402

SHOULD_FIRE = (
    "عباس",
    "عباس؟",
    "عبّاس",
    "يا عباس",
    "يا عبّاس",
    "امم عباس",
    "عباسه",
    "abbas",
    "عباس افتح يوتيوب",
    "يا عباس افتح يوتيوب",
    "عباس شغل كروم",
    "عباس نبهني بعد عشر دقايق",
    "عباس علي الصوت",
    "عباس خد سكرين شوت",
    "عباس الساعه كام",
    "عباس اسكت",
    "عباس ايه الاخبار",
    "عباس اعمل مؤقت خمس دقايق",
    "عباس اكتبلي رسالة",
    "عباس وريني الوقت",
    "عباس ممكن تفتح يوتيوب",
)

SHOULD_NOT_FIRE = (
    "",
    "   ",
    "رحت مع عباس امبارح",
    "النهارده قابلت عباس",
    "عباس صاحبي راح",
    "عباس مش هنا",
    "يا جماعه عباس مش هنا",
    "امتحان عباس كان صعب",
    "حبيبي عباس",
    "الجو حلو النهارده",
    "عايز اشتري لابتوب",
    "افتح يوتيوب",
    "عباس معايا في الشغل",
    "عباس في الكلية النهارده",
)


class PhraseTests(unittest.TestCase):
    def test_every_phrase_in_the_list_wakes_him(self):
        for phrase in ("عباس", "يا عباس", "فوق يا عباس", "بت يا بوسي"):
            with self.subTest(phrase=phrase):
                self.assertTrue(match(phrase).matched)

    def test_a_phrase_can_carry_a_command(self):
        result = match("بت يا بوسي افتح يوتيوب")
        self.assertTrue(result.matched)
        self.assertEqual(result.command, "افتح يوتيوب")

    def test_a_misheard_word_inside_the_phrase_still_works(self):
        # what the model actually wrote when the recording was played back
        self.assertTrue(match("فوق يا عبست").matched)
        self.assertTrue(match("بت يا بوسي").matched)

    def test_ordinary_talk_with_a_phrase_inside_stays_asleep(self):
        for phrase in ("امبارح فوق يا عباس كنا بنتكلم", "قلت لبت يا بوسي حاجة"):
            with self.subTest(phrase=phrase):
                self.assertFalse(match(phrase).matched)

    def test_the_list_can_be_replaced_from_config(self):
        config = Config({"wake": {"phrases": "يا صاحبي|يلا يا عباس"}})
        matcher = WakeMatcher(config)
        self.assertTrue(matcher.check("يا صاحبي افتح يوتيوب").matched)
        self.assertTrue(matcher.check("يلا يا عباس").matched)
        self.assertFalse(matcher.check("فوق يا عباس").matched)


class WakeMatchTests(unittest.TestCase):
    def test_fires_on_the_name(self):
        for phrase in SHOULD_FIRE:
            with self.subTest(phrase=phrase):
                self.assertTrue(match(phrase).matched, f"مفروض يصحى على: {phrase}")

    def test_ignores_ordinary_talk(self):
        for phrase in SHOULD_NOT_FIRE:
            with self.subTest(phrase=phrase):
                self.assertFalse(match(phrase).matched, f"مفروض ميصحصش على: {phrase}")

    def test_name_alone_has_no_command(self):
        result = match("يا عباس")
        self.assertTrue(result.matched)
        self.assertEqual(result.command, "")

    def test_command_is_kept_without_the_name(self):
        result = match("يا عباس افتح يوتيوب")
        self.assertTrue(result.matched)
        self.assertEqual(result.command, "افتح يوتيوب")

    def test_name_mid_sentence_is_ignored(self):
        result = match("امبارح عباس افتح يوتيوب")
        self.assertFalse(result.matched)

    def test_asr_variant_of_the_name(self):
        # شكل الكلمة اللي الموديل الصغير سمعه فعلاً من صوت عربي حقيقي
        self.assertTrue(match("أبس").matched)
        self.assertTrue(match("عباص").matched)

    def test_name_first_flags_ambiguous_utterances(self):
        matcher = WakeMatcher()
        self.assertTrue(matcher.name_first("يا عباس في تخيوتيو"))
        self.assertFalse(matcher.check("يا عباس في تخيوتيو").matched)
        self.assertFalse(matcher.name_first("امبارح عباس جه"))

    def test_matcher_uses_config_forms(self):
        cfg = Config({"wake": {"name_forms": ["ظاظا"]}})
        matcher = WakeMatcher(cfg)
        self.assertTrue(matcher.check("ظاظا").matched)
        self.assertTrue(matcher.check("عباس").matched)  # defaults stay in the list


if __name__ == "__main__":
    unittest.main()
