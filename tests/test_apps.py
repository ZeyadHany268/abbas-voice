import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import apps  # noqa: E402


class AppLookupTests(unittest.TestCase):
    def test_known_apps(self):
        self.assertEqual(apps.find_app("كروم").key, "chrome")
        self.assertEqual(apps.find_app("جوجل كروم").key, "chrome")
        self.assertEqual(apps.find_app("نوتباد").key, "notepad")
        self.assertEqual(apps.find_app("الحاسبه").key, "calculator")
        self.assertEqual(apps.find_app("في اس كود").key, "vscode")
        self.assertEqual(apps.find_app("التحميلات").key, "downloads")

    def test_unknown_app(self):
        self.assertIsNone(apps.find_app("حاجة مش موجودة خالص"))

    def test_sites(self):
        self.assertEqual(apps.resolve_site("يوتيوب").url, "https://www.youtube.com")
        self.assertEqual(apps.resolve_site("جيت هب").url, "https://github.com")
        self.assertEqual(apps.resolve_site("شات جي بي تي").url, "https://chatgpt.com")
        self.assertIsNone(apps.resolve_site("موقع مش موجود"))

    def test_plan_launch_catalog(self):
        plan = apps.plan_launch("نوتباد", allow_system=False)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.kind, "exe")
        self.assertEqual(plan.command, ("notepad.exe",))

    def test_plan_launch_folder(self):
        plan = apps.plan_launch("التحميلات", allow_system=False)
        self.assertTrue(plan.ok)
        self.assertEqual(plan.kind, "folder")
        self.assertTrue(plan.target.endswith("Downloads"))

    def test_plan_launch_uri(self):
        plan = apps.plan_launch("الاعدادات", allow_system=False)
        self.assertEqual(plan.kind, "uri")
        self.assertEqual(plan.target, "ms-settings:")

    def test_plan_launch_unknown(self):
        plan = apps.plan_launch("برنامج مش موجود", allow_system=False)
        self.assertFalse(plan.ok)
        self.assertIn("مش لاقي", plan.description)

    def test_domains(self):
        self.assertEqual(apps.looks_like_domain("github.com"), "https://github.com")
        self.assertEqual(apps.looks_like_domain("mysite.vercel.app"), "https://mysite.vercel.app")
        self.assertIsNone(apps.looks_like_domain("كلمه"))
        self.assertIsNone(apps.looks_like_domain("no-dot-here"))

    def test_site_search_url(self):
        youtube = apps.resolve_site("يوتيوب")
        url = apps.site_search_url(youtube, "react hooks")
        self.assertIn("search_query=react+hooks", url)

    def test_site_search_falls_back_to_google(self):
        site = apps.SiteSpec("x", ("x",), "https://example.com")
        self.assertIn("google.com/search", apps.site_search_url(site, "test"))


if __name__ == "__main__":
    unittest.main()
