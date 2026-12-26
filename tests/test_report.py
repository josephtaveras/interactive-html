import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "interactive-html"
sys.path.insert(0, str(ROOT / "scripts"))
import render_report as r


class ReportTests(unittest.TestCase):
    def test_bad_inputs(self):
        for data, path in [
            ({"findings": [None]}, "findings[0]"),
            ({"findings": [{"title":"x", "severity":"hgh"}]}, "severity"),
            ({"summaryCards": [1]}, "summaryCards[0]"),
            ({"verification": True}, "verification"),
            ({"verification": {"checks": [None]}}, "checks[0]"),
            ({"evidence": [{"type":"tabel"}]}, "evidence[0]"),
            ({"mainVisual":{"type":"details","items":["s"]}}, "items[0]"),
            ({"mainVisual":{"type":"terminal","lines":[False]}}, "lines[0]"),
            ({"mainVisual":{"type":"statuslinePreview","modes":None}}, "modes"),
            ({"mainVisual":{"type":"colorSwatches","swatches":[{"hex":"#aaaaa"}]}}, "hex"),
        ]:
            with self.subTest(data=data):
                self.assertIn(path, str(r.validate_report({"title":"T", **data})))

    def test_export(self):
        data = {"title":"<T> {{ title }}", "note":"INTERNAL", "summaryCards":[
            {"label":"item", "value":i} for i in range(7)]}
        page = r.render_report(data, r.load_template())
        self.assertIn("&lt;T&gt; {{ title }}", page)
        self.assertNotIn("INTERNAL", page)
        self.assertNotIn("rpt-data", page)
        self.assertEqual(page.count('class="rpt-card-value"'), 7)
        self.assertIn("INTERNAL", r.render_report(data, r.load_template(), embed_data=True))

    def test_trust(self):
        data = {"title":"T","mainVisual":[{"type":"details","items":[
            {"content":{"type":"html","html":"<b>demo</b>"}}]}]}
        with self.assertRaises(r.ReportValidationError):
            r.render_report(data, r.load_template())
        self.assertIn("<b>demo</b>", r.render_report(data, r.load_template(), allow_html=True))

    def test_diff(self):
        for after in ["x\n","x\r\n"]:
            self.assertNotIn("No textual changes", r._diff_html("x", after, "A", "B"))

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "test.json"
            for data in [{"title":"T","findings":[None]}, {"title":"T"}]:
                source.write_text(json.dumps(data))
                result = subprocess.run([sys.executable, ROOT / "scripts/render_report.py",
                                         source, "-o", source], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(json.loads(source.read_text()), data)

    def test_indices_and_presets(self):
        data = {"title":"T", "preset":"repo-audit", "mainVisual":"Example",
                "findings":[{"title":"F", "evidenceIndex":0}]}
        self.assertIn("evidenceIndex", str(r.validate_report(data)))
        data["evidence"] = ["example"]
        page = r.render_report(data, r.load_template())
        self.assertLess(page.index('data-section="findings"'), page.index('data-section="visual"'))
        self.assertIn('id="evidence-0"', page)

    def test_render_cli_invalid(self):
        for options in [[], ["--validate"], ["--validate-only"]]:
            result = subprocess.run([sys.executable, ROOT / "scripts/render_report.py", *options, "-"],
                                    input='{"title":"T","findings":[null]}', capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("findings[0]", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_embedded_text(self):
        data = {"title":"Example", "mainVisual":"</script> & {{ title }}"}
        page = r.render_report(data, r.load_template(), embed_data=True)
        self.assertIn("&lt;/script&gt; &amp; {{ title }}", page)
        self.assertIn(r"\u003c/script\u003e", page)
