# Report data

Provide one JSON object with a nonempty `title`.
Every other top-level field is optional.
The renderer supplies local generation time and a dark theme with light and system options.

```json
{
  "title": "Example audit",
  "demo": true,
  "preset": "repo-audit",
  "subtitle": "Document the setup command.",
  "sourceScope": "README.md",
  "findings": [{"severity": "low", "title": "Missing setup command", "evidenceIndex": 0}],
  "evidence": [{"label": "README.md", "value": "Run the tool."}],
  "verification": "Example only. No checks performed."
}
```

| Field | Shape and defaults |
| --- | --- |
| `preset` | `default` or a filename stem from examples |
| `demo` | Set true to mark illustrative data visibly |
| `subtitle`, `sourceScope`, `generatedAt` | Plain strings |
| `summaryCards` | List of label and value objects with optional detail and accent (good, warn, bad, info) |
| `mainVisual` | Component, string or list of components |
| `findings` | Objects with title, optional detail, evidence text, zero-based evidenceIndex and severity (critical, high, medium, low, info). Omitted severity means info. |
| `evidence` | Component, string, label/value object or list of these |
| `recommendations` | Strings or objects with text and optional rationale and priority (high, medium, low) |
| `verification` | String or object with status and checks. Checks are strings or named objects with result (pass, fail, warn, info) and optional detail. Use info for unverified work. |

## Component types

| type | Fields |
| --- | --- |
| tabs | tabs with label and content |
| toggles | toggles with label, content and optional on boolean |
| details | items with summary, content and optional open boolean |
| beforeAfter | before and after components, optional beforeLabel and afterLabel |
| beforeAfterCode | before and after strings, optional filename, language, labels and supplied diff. Set initial to diff or before. |
| code | code string, optional filename and language |
| terminal | lines of text or command/output objects with optional prompt |
| text | text string |
| table | rows of objects or arrays, optional columns as names or key/label pairs. Inference uses the first row. |
| sourceManifest | sources with path, url, command or label and optional kind, role, lines, commit, checked, modified, result and detail |
| colorSwatches | swatches with name and hex (3, 4, 6 or 8 digits) |
| statuslinePreview | modes keyed by name with segments, middle and right lists. Each segment can specify text, fg, bg and style. Use sampleLines for real excerpts. |
| timeline | events with title and optional time, detail and status (done, active, pending, fail) |
| html | trusted html string requiring explicit --allow-html |

For example, `{"title":"Test","findings":[null]}` fails at `findings[0]`.
An unknown severity or explicit evidence type also fails.
Unknown top-level metadata is ignored in the displayed report.
The optional `--embed-data` flag includes all metadata.
