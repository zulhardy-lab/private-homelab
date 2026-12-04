"""The dashboard must work from its own files only (no remote URLs at runtime)."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class StaticFiles(unittest.TestCase):
    def assert_local_file(self, ref):
        self.assertNotRegex(ref, r"^([a-z]+:|//)", f"remote reference: {ref}")
        self.assertTrue((STATIC / ref).is_file(), f"missing file: {ref}")

    def test_page_references_are_local_files(self):
        refs = re.findall(r'<(?:script|link|img)\b[^>]*?\b(?:src|href)="([^"]+)"', read("index.html"))
        self.assertTrue(refs)
        for ref in refs:
            self.assert_local_file(ref)

    def test_stylesheet_references_are_local_files(self):
        css = read("app.css")
        self.assertNotIn("@import", css)
        refs = re.findall(r"url\(\s*['\"]?([^'\")]+)", css)
        self.assertTrue(refs)
        for ref in refs:
            self.assert_local_file(ref)

    def test_content_security_policy_allows_own_files_only(self):
        self.assertIn("content=\"default-src 'self'; base-uri 'none'; form-action 'none'\"", read("index.html"))

    def test_script_fetches_only_its_own_api_and_injects_no_markup(self):
        code = read("app.js")
        targets = re.findall(r'\bfetch\(\s*["`]([^"`?]*)', code)
        self.assertEqual(["api/graph", "api/state"], sorted(targets))
        self.assertEqual(2, len(re.findall(r"\bfetch\(", code)))
        for banned in (r"XMLHttpRequest", r"WebSocket", r"\.innerHTML\b", r"\beval\("):
            self.assertNotRegex(code, banned)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_script_has_no_syntax_errors(self):
        result = subprocess.run(["node", "--check", str(STATIC / "app.js")], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_every_id_the_script_uses_exists(self):
        html = read("index.html")
        ids = set(re.findall(r'\$\("([\w-]+)"\)', read("app.js")))
        self.assertTrue(ids)
        for name in ids:
            self.assertIn(f'id="{name}"', html)

    def test_clock_starts_in_12_hour_format(self):
        self.assertRegex(read("index.html"), r'data-clock="12" aria-pressed="true"')
        self.assertRegex(read("app.js"), r"let hour12 = true;")

    def test_open_tab_survives_a_refresh(self):
        code = read("app.js")
        self.assertIn("location.hash", code)
        self.assertIn("history.replaceState", code)

    def test_fonts_have_licences(self):
        for name in ("jetbrainsmono", "orbitron", "rajdhani"):
            self.assertIn("SIL Open Font License", read(f"fonts/OFL-{name}.txt"))


if __name__ == "__main__":
    unittest.main()
