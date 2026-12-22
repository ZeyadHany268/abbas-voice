import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import nlu  # noqa: E402

CASES = (
    ("افتح يوتيوب", "open_site"),
    ("شغل كروم", "open_app"),
    ("افتح جيت هب", "open_site"),
    ("افتح github.com", "open_site"),
    ("افتح الملفات", "open_app"),
    ("ابحث عن اسعار اللابتوبات", "search_web"),
    ("دور على احسن لابتوب", "search_web"),
    ("ابحث في يوتيوب عن react", "search_site"),
    ("اكتب صباح الخير", "type_text"),
    ("اكتبلي كود بسيط", "type_text"),
    ("نفذ dir", "run_command"),
    ("علي الصوت", "volume"),
    ("وطي الصوت", "volume"),
    ("كتم الصوت", "volume"),
    ("شغل الصوت", "volume"),
    ("خلي الصوت 40", "volume"),
    ("خد سكرين شوت", "screenshot"),
    ("صور الشاشة", "screenshot"),
    ("نبهني بعد عشر دقايق", "timer"),
    ("اعمل مؤقت 45 ثانيه", "timer"),
    ("نبهني بعد دقيقتين", "timer"),
    ("الساعه كام", "time"),
    ("الوقت ايه", "time"),
    ("التاريخ", "date"),
    ("النهارده كام", "date"),
    ("اقفل الكمبيوتر", "shutdown"),
    ("اعمل ريستارت", "restart"),
    ("اقفل الشاشه", "lock"),
    ("امسح ملف الداونلود", "delete"),
    ("شغل الموسيقي", "media"),
    ("وقف الموسيقي", "media"),
    ("اسكت", "stop"),
    ("نام", "stop"),
    ("ازيك", "greeting"),
    ("بتعمل ايه", "help"),
    ("قول تاني", "repeat"),
    ("اشرحلي ال event loop", "ask"),
    ("الجو حلو النهارده", "ask"),
    ("افتح", "ask"),
)


class ParseTests(unittest.TestCase):
    def test_intent_table(self):
        for text, expected in CASES:
            with self.subTest(text=text):
                self.assertEqual(nlu.parse(text).kind, expected)

    def test_site_url_is_filled(self):
        intent = nlu.parse("افتح يوتيوب")
        self.assertEqual(intent.extra["url"], "https://www.youtube.com")

    def test_domain_is_kept(self):
        intent = nlu.parse("افتح github.com")
        self.assertEqual(intent.extra["url"], "https://github.com")

    def test_volume_level(self):
        intent = nlu.parse("خلي الصوت 40")
        self.assertEqual(intent.number, 40)
        self.assertEqual(intent.extra["action"], "set")

    def test_volume_directions(self):
        self.assertEqual(nlu.parse("علي الصوت").extra["action"], "up")
        self.assertEqual(nlu.parse("وطي الصوت").extra["action"], "down")
        self.assertEqual(nlu.parse("كتم الصوت").extra["action"], "mute")
        self.assertEqual(nlu.parse("شغل الصوت").extra["action"], "unmute")

    def test_timer_seconds(self):
        self.assertEqual(nlu.parse("نبهني بعد عشر دقايق").number, 600)
        self.assertEqual(nlu.parse("نبهني بعد دقيقتين").number, 120)
        self.assertEqual(nlu.parse("اعمل مؤقت 45 ثانيه").number, 45)
        self.assertEqual(nlu.parse("نبهني بعد نص ساعه").number, 1800)

    def test_type_text_keeps_the_original_letters(self):
        intent = nlu.parse("اكتب رسالة لأحمد")
        self.assertIn("أحمد", intent.arg)

    def test_run_command_keeps_the_command(self):
        intent = nlu.parse("نفذ git status")
        self.assertEqual(intent.arg, "git status")

    def test_delete_target(self):
        intent = nlu.parse("امسح ملف الداونلود")
        self.assertEqual(intent.target, "الداونلود")

    def test_search_site_query(self):
        intent = nlu.parse("ابحث في يوتيوب عن react hooks")
        self.assertEqual(intent.target, "youtube")
        self.assertEqual(intent.arg, "react hooks")

    def test_describe_never_raises(self):
        for text, _ in CASES:
            nlu.parse(text).describe()


if __name__ == "__main__":
    unittest.main()
