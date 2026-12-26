"""Public presentation assets and the English-first language contract."""
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

from repotopo import i18n, server

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Branding(unittest.TestCase):
    def test_artwork_is_static_local_svg_and_not_a_report(self):
        svg = (ROOT / "repotopo/site/hero.svg").read_text(encoding="utf-8")
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(root.attrib["viewBox"], "0 0 1200 500")
        self.assertIn("not a measured repository report", svg)
        for tag in root.iter():
            self.assertNotIn(tag.tag.rsplit("}", 1)[-1], {"script", "image", "foreignObject"})
            for attr, val in tag.attrib.items():
                self.assertFalse(attr.lower().startswith("on"))
                if attr.endswith("href"):
                    self.assertTrue(val.startswith("#"))
        self.assertNotIn("http://github.com", svg)
        self.assertGreater(len(list(root.iter("{http://www.w3.org/2000/svg}circle"))), 20)

    def test_real_shell_contains_the_packaged_art_and_keeps_actions(self):
        page = server.shell_page()
        self.assertIn('class="hero-art"', page)
        self.assertIn('id="topo-title"', page)
        self.assertNotIn("<!--HERO_ART-->", page)
        self.assertIn('data-i18n="ui.shell.languages"', page)
        self.assertIn('data-i18n="ui.shell.eyebrow"', page)
        for id_ in ("langSel", "repo", "f", "weeks", "force", "go", "cards", "view", "fc"):
            self.assertEqual(len(re.findall(r'id="' + id_ + '"', page)), 1, id_)
        self.assertIn('<html lang="en">', page)

    def test_installer_and_language_catalogs_are_english_first(self):
        self.assertEqual(i18n.DEFAULT, "en")
        self.assertEqual(i18n.LANGS, ("en", "fr", "ja", "ko"))
        for lang in i18n.LANGS:
            self.assertTrue(i18n.catalog(lang)["ui.shell.languages"])
            self.assertTrue(i18n.catalog(lang)["ui.shell.eyebrow"])
        iss = (ROOT / "packaging/windows/repotopo.iss").read_text(encoding="utf-8")
        self.assertIn("LanguageDetectionMethod=none", iss)
        self.assertTrue(iss.split("[Languages]\n", 1)[1].startswith('Name: "en"'))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("Japanese, Japan", readme)
        self.assertIn("Korean, South Korea", readme)
        self.assertEqual(readme.count("https://github.com/Memorithm/repotopo/releases/latest/download/RepoTopo-Setup.exe"), 1)
        self.assertIn("Planned languages (not released)", readme)
        roadmap = (ROOT / "docs/LANGUAGES.md").read_text(encoding="utf-8")
        for code in ("ar", "ur", "hi"):
            self.assertIn(f"`{code}`", roadmap)
            self.assertNotIn(code, i18n.LANGS)


if __name__ == "__main__":
    unittest.main()
