#!/usr/bin/env python3
"""Smoke-test the interactive-html renderer, examples, and template."""

from __future__ import annotations

import argparse
import json
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from render_report import load_template, render_report, validate_report


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "assets" / "sample-report.json"
EXAMPLES = ROOT / "examples"


class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.refs = set()
        self.text = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.append(attributes["id"])
        for key in ("aria-controls", "aria-labelledby"):
            self.refs.update(attributes.get(key, "").split())

    def handle_data(self, text):
        if self.lasttag not in ("script", "style", "title"):
            self.text.append(text)



def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_report(path: Path, template: str, output_dir: Path) -> list[str]:
    errors: list[str] = []
    data = _load_json(path)
    errors.extend(f"{path.name}: {error}" for error in validate_report(data))
    if errors:
        return errors

    html = render_report(data, template)
    parser = Parser()
    parser.feed(html)
    parser.close()
    if len(parser.ids) != len(set(parser.ids)) or parser.refs.difference(parser.ids):
        errors.append(f"{path.name}: duplicate ID or dangling ARIA reference")
    if "rpt-data" in parser.ids:
        errors.append(f"{path.name}: unexpected embedded input")
    for text in [data["title"], "Demo data"] + [f["title"] for f in data.get("findings", [])]:
        if text not in parser.text:
            errors.append(f"{path.name}: missing report text {text}")

    out = output_dir / f"{path.stem}.html"
    out.write_text(html, encoding="utf-8")

    for marker in ("data-section=\"summary\"", "data-section=\"verification\""):
        if marker not in html:
            errors.append(f"{path.name}: missing marker {marker}")
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the interactive-html skill.")
    parser.add_argument("--output-dir", help="Directory for rendered smoke-test HTML files.")
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir) if args.output_dir else Path(tempfile.mkdtemp(prefix="interactive-html-smoke-"))
    output_dir.mkdir(parents=True, exist_ok=True)
    template = load_template()

    report_paths = [SAMPLE]
    if EXAMPLES.exists():
        report_paths.extend(sorted(EXAMPLES.glob("*.json")))

    errors: list[str] = []
    for path in report_paths:
        errors.extend(_check_report(path, template, output_dir))

    if errors:
        for error in errors:
            print(f"smoke error: {error}")
        return 2

    print(f"Smoke test passed: rendered {len(report_paths)} report(s) to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
