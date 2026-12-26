# Interactive HTML Report Presets

Set `preset` to the example filename without the .json suffix.
Lead with a conclusion in `subtitle` and keep illustrative reports marked `demo: true`.
See [fields and defaults](report-fields.md).

## Repo Audit

Use for repository, tool, or plugin reviews.

- `summaryCards`: file count, finding count, verdict, verification state.
- `mainVisual`: `tabs` with `sourceManifest` and `table`.
- `findings`: severity-filtered risks before the source table, linked with evidenceIndex.
- `evidence`: short source snippets or command output.
- Example: `examples/repo-audit.json`.

## Config Preview

Use for proposed edits where source/config files should remain unchanged.

- `mainVisual`: `beforeAfterCode`.
- `evidence`: `sourceManifest` proving which file was inspected.
- `recommendations`: apply/skip/defer guidance.
- Open on the computed diff by default.
- Report source changes only after checking against the starting baseline.
- Example: `examples/config-preview.json`.

## Theme Preview

Use for color themes, statuslines, prompts, terminal bars, tmux bars, Lightline, or lualine.

- `mainVisual`: `statuslinePreview` when segment colors exist.
- For a palette, wrap the preview and `colorSwatches` in tabs.
- Use source snippets only for the assignments that explain the visual.
- Example: `examples/statusline.json`.

## Comparison

Use for option reviews, tool comparisons, benchmark summaries, or decision matrices.

- `mainVisual`: `table`.
- `findings`: key tradeoffs or risks.
- `recommendations`: direct choice with rationale.
- Example: `examples/comparison.json`.

## Workflow Explainer

Use for runbooks, setup flows, incident timelines, or process walkthroughs.

- `mainVisual`: `timeline` in a `tabs` component.
- Add `details` for failure paths or edge cases.
- Include verification commands in `terminal` when useful.
- Example: `examples/workflow-explainer.json`.
