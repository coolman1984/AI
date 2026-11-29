"""Arabic / English: the dictionary file is built from tools/i18n/ar_*.txt and up to date, every
screen code in tcodes.json has an Arabic title, the page loads the language files before the
shell, and the shell runs every text through the translator (English stays the fallback)."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "i18n"))


class Arabic(unittest.TestCase):
    def test_dictionary_is_built_and_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "i18n", "build_ar.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_every_screen_has_an_arabic_title_and_texts_are_arabic(self):
        import build_ar
        text, n, m = build_ar.build()
        data = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
        codes = json.load(open(os.path.join(ROOT, "web", "static", "tcodes.json"), encoding="utf-8"))
        self.assertEqual(sorted(set(codes) - set(data["tc"])), [])
        self.assertGreater(n, 2500)
        for en, ar in list(data["t"].items()) + list(data["tc"].items()):
            self.assertRegex(ar, "[؀-ۿ]|^[A-Za-z0-9 ./()&+-]+$", en)

    def test_page_loads_the_translator_before_the_shell(self):
        html = open(os.path.join(ROOT, "web", "static", "index.html"), encoding="utf-8").read()
        self.assertLess(html.index("/i18n_ar.js"), html.index("/i18n.js"))
        self.assertLess(html.index("/i18n.js"), html.index("/core.js"))
        self.assertIn('id="lang-btn"', html)
        core = open(os.path.join(ROOT, "web", "static", "core.js"), encoding="utf-8").read()
        self.assertIn("I18N.t(kid)", core)
        self.assertIn("I18N.title(tcode", core)


if __name__ == "__main__":
    unittest.main()
