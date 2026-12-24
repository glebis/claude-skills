# Choosing and reading charts

Use this table when `humane:data-visualisation` is not installed. If it is, that skill decides.

| The reader wants to | Block | Watch for |
| --- | --- | --- |
| Follow change over time | `trend-chart`, line | Use `YYYY-MM-DD` labels so uneven gaps are drawn to scale |
| Compare amounts | `strip-chart`, or `trend-chart` with bars | Bars always start at zero |
| Compare close values, or now with before | `dot-plot` | The axis need not start at zero, so its ends are printed |
| Compare more than three series | `small-multiples` | All panels share one scale |
| Tell a real change from ordinary variation | `control-chart` | Needs a stable baseline, ideally 12 readings or more |
| Spot a weekly or daily pattern | `heatmap` | Good for patterns, poor for exact comparison |
| Scan several relationships | `correlation-matrix` | Correlation is not cause; give the sample size |
| Look up exact values | `data-table` | No chart needed |

## What the renderer does

- A `null` leaves a gap in the line. It is never drawn as zero or bridged.
- Lines are straight between readings. A smoothed curve shows values nobody measured.
- Two or three lines are named at their right-hand end instead of in a legend.
- Every Chart.js figure has a text summary for screen readers and a "Show the data" table. The table opens by itself if the chart library cannot load.
- Sparklines, small multiples, bars, dots and heat maps are plain HTML and SVG. They work without JavaScript.

## Control charts

The renderer computes the limits; do not supply them. It uses an individuals (XmR) chart: the mean, plus and minus three times the average moving range divided by 1.128.

Only readings outside the limits turn red. A reading below the mean but inside the limits is ordinary variation, so do not describe it as a decline. Set `baseline_points` when the first readings are a known stable period.

## Two y-axes

Set `"axis": "right"` on a dataset only when the reader needs both measures at the same moment. The place where the lines cross depends on the scales you picked, not on the data. The renderer warns each time. Two charts are usually clearer.

## Sparklines

Each sparkline has its own scale, so a small wobble can fill the full height. Use one to show shape beside a number, and `small-multiples` to compare sizes.
