# interactive-html

A portable agent skill/instruction package for creating source-grounded standalone interactive HTML reports from local files, configs, logs, command output, source code, or repo state.

The package ships with a small Python standard-library renderer, reusable HTML/CSS/JS template, report JSON validator, examples, smoke tests, and harness entrypoints for Codex/OpenAI-style skills, Claude Code, Gemini-style agents, Hermes Agent, and generic `AGENTS.md` consumers. Generated reports are self-contained `.html` files with no CDN, server, or package-install requirement.

## Install

Clone this repository:

```sh
git clone https://github.com/josephtaveras/interactive-html.git
cd interactive-html
```

### Codex/OpenAI Skill

For a new installation, choose one method below.
For an existing install, first inspect the destination with `ls -ld`.
A symlink follows the checkout automatically.
For a copy, compare with `diff -qr -x __pycache__ interactive-html "${CODEX_HOME:-$HOME/.codex}/skills/interactive-html"`, preserve local edits and back up the directory before replacing it.
Repeating the copy command into an existing directory can create a nested skill.

Create a symlink from a fresh destination:

```sh
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -s "$PWD/interactive-html" "${CODEX_HOME:-$HOME/.codex}/skills/interactive-html"
```

If you prefer a copy instead of a symlink:

```sh
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
cp -R "$PWD/interactive-html" "${CODEX_HOME:-$HOME/.codex}/skills/interactive-html"
```

Restart Codex after installing so the skill list refreshes.

### Generic Agent Harness

Point your agent at this repository root and use the root instruction file that your harness recognizes:

- `AGENTS.md` for generic agent harnesses, Codex repo instructions, OpenCode-style agents, and other tools that read agent instruction files.
- `CLAUDE.md` for Claude Code-style harnesses.
- `GEMINI.md` for Gemini-style harnesses.
- `HERMES.md` for Hermes Agent-style harnesses.

If your harness does not auto-load one of those files, paste or attach `AGENTS.md` as project instructions.

When running scripts directly from the repository root, use:

```sh
export INTERACTIVE_HTML_SKILL_DIR="$PWD/interactive-html"
python3 "$INTERACTIVE_HTML_SKILL_DIR/scripts/smoke_test.py" --output-dir /tmp/interactive-html-smoke
```

## Use

Ask your agent for a standalone interactive HTML report, for example:

```text
$interactive-html review this repo and create a source-grounded HTML report
$interactive-html show how this config change would look, but do not modify the config
$interactive-html compare these two tools in an interactive report
Use interactive-html to create a validated standalone report from these logs
```

The renderer validates automatically and produces a single offline file.
Use dark, light or system mode, filter findings and print all panels regardless of the active filter.
See [fields and defaults](interactive-html/references/report-fields.md) and [presets](interactive-html/references/report-presets.md).

### Upgrading existing reports

- Supply a nonempty title and correct any reported field paths.
  Unknown severity values and component types now fail validation.
- Full JSON embedding is opt-in with `--embed-data`.
  This includes unused and private fields, so review the complete input first.
  Custom templates can use `{{ data_script }}` and `{{ overview }}` for the optional data block and ordered sections.
- Raw markup requires `--allow-html`.
  Use only trusted templates and reviewed markup.
  Hidden content remains part of the shared file.
- Existing `--validate` commands still work.
  A single dash reads stdin.
  Choose a new output path because an existing report can be overwritten.
  Generated HTML is ignored by Git except for the bundled template.

## Validate

Run the smoke test from the repository root:

```sh
python3 interactive-html/scripts/smoke_test.py --output-dir /tmp/interactive-html-smoke
```

Validate a specific report JSON file:

```sh
python3 interactive-html/scripts/validate_report.py interactive-html/assets/sample-report.json
```

Render a report:

```sh
python3 interactive-html/scripts/render_report.py interactive-html/assets/sample-report.json -o /tmp/interactive-html-sample.html
```

Run regression tests from the repository root.

```sh
python3 -m unittest discover -s tests
```

For the optional Chromium checks, use a temporary directory for test dependencies and output.

```sh
work="$(mktemp -d)"
python3 interactive-html/scripts/smoke_test.py --output-dir "$work/output"
npm install --prefix "$work" --ignore-scripts playwright@1.56.1
"$work/node_modules/.bin/playwright" install chromium
NODE_PATH="$work/node_modules" node tests/browser.cjs "$work/output"
```

Set `CHROME` to an existing Chrome executable to skip downloading Chromium.
Set `SCREENSHOTS=1` to save viewport images with the test output.

## Components

The renderer supports reusable components including:

- tabs
- toggles
- details
- code panes
- terminal mocks
- tables
- source manifests
- color swatches
- statusline previews
- before/after code diffs
- timelines
- findings filters

See `interactive-html/examples/` and `interactive-html/references/report-presets.md` for report shapes.

## Requirements

- Python 3.10 or newer recommended.
- No third-party Python packages required for the renderer or smoke tests.

## License

MIT. See `LICENSE`.
