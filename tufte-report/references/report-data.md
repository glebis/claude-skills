# ReportData fields

`scripts/render.py` checks these rules and names the block that breaks one. See `assets/example.json` for a complete file.

Text fields accept `**bold**`, `*italic*`, `` `code` `` and `[text](https://…)`. HTML is escaped. Titles, labels and headers are plain text.

Colours are `primary`, `secondary`, `tertiary`, `red`, `amber`, `green`, `blue`, `muted`, or a hex value such as `#2a508c`.

## Top level

| Field | Contents |
| --- | --- |
| `meta` | Required: `title`, `question`, `sources` (list). Optional: `subtitle`, `lede` (list of paragraphs), `generated` (date), `lang`, `notice`, `image` |
| `kpis` | Optional list of metrics, shown under the header |
| `sections` | 1 to 8 of `{id, title, state_line, blocks}` |

`meta.notice` prints a visible banner, for example to mark synthetic data. `meta.image` is `{src, alt, caption}`. Local images are embedded in the page; paths are relative to the JSON file. A table of contents appears from three sections up.

## Metrics

Used by `kpis`, `kpi-card` and `sparkline-row`.

| Field | Contents |
| --- | --- |
| `label`, `value` | Required. Pass `value` as a string to keep its formatting, such as `"1.0"` |
| `unit`, `detail` | Optional text (`detail` on cards only) |
| `sparkline`, `color` | List of numbers, with `null` for a missing reading |
| `trend` | Fraction: `-0.13` shows as down 13% |
| `trend_basis` | What the trend compares with, such as "since week 1" |
| `good` | `up` or `down`: which direction is good. Without it the arrow stays neutral |
| `status`, `context` | `red`, `amber` or `green`, with the threshold in `context`. Ask the user for thresholds; do not invent them |

If the trend and the sparkline point in opposite directions, the renderer stops unless `trend_basis` names the comparison.

## Blocks

Each block is `{"type", "data", "caption", "id"}`. Only `type` and `data` are needed for text and tables. Every chart needs a `caption`.

| Type | `data` |
| --- | --- |
| `narrative` | `content`; `style`: `body`, `aside` or `flyout`; optional `title` for the last two |
| `figure` | `src`, `alt` |
| `kpi-card`, `sparkline-row` | A metric. Neighbouring cards share a row |
| `trend-chart` | `labels`, `y_label`, `datasets` (1 to 3 of `{label, values, color, kind, fill, axis}`), `chart_type` (`line` or `bar`), `stacked`, `y2_label`, `height` |
| `control-chart` | `labels`, `values`, `y_label`, `baseline_points` |
| `small-multiples` | `labels`, `y_label`, `panels` of `{title, values}` |
| `strip-chart` | `value_label`, `rows` of `{label, value, note, color}`, `max_value` |
| `dot-plot` | `value_label`, `rows` of `{label, value, reference, note}`, `reference_label`, `min`, `max` |
| `heatmap` | `value_label`, `labels`, `series` of `{label, values}` |
| `correlation-matrix` | `variables`, `matrix` |
| `data-table` | `columns` of `{key, header, type}`, `rows`, `hide_on_mobile` (column keys) |

An `aside` placed straight after a chart or table sits beside it. Elsewhere it runs full width.

Table column types are `text`, `number`, `sparkline`, `bar` (needs `max`) and `status` (cells like `{"status": "amber", "text": "Watch"}`). Set `"highlight": true` on a row to tint it. Use `bar` columns to score several items on several measures.

## From raw data

- **CSV, JSON, SQLite, API:** aggregate in code, not by eye. Check duplicate rows, gaps and units first.
- **Raw numbers in chat:** use the numbers given. Leave out sparklines when there is no series.
- **Percentages:** use fractions for `trend`, and the display value everywhere else.
