---
name: tufte-report
description: Render data and narrative as a standalone Tufte-style HTML report with sparklines, charts, tables, KPI strips and side notes. Use when the user wants a data report, activity dashboard, infographic page, health or personal analytics page, or a document that combines text with charts. Triggers on "make a report like Tufte", "create an infographic", "build a dashboard", "visualize my data as a page". Also renders finished findings from other skills, such as weekly-digest or humane:nielsen-heuristics. For choosing or checking one chart, use humane:data-visualisation. For a generated image, use gpt-image-2.
---

# Tufte report

This skill turns a question and its data into one HTML file. You write a JSON file; `scripts/render.py` checks it and draws the page. Do not write the HTML or CSS by hand.

`<skill>` below is the folder that holds this file.

## 1. Settle the question

You need three things: the data, the question the report answers, and the reader. Take them from the request or from the skill that called this one. Ask only for what is missing and would change the report, in one message. State any other assumption and go on.

If another skill hands over finished findings, keep its figures, order and caveats. This skill presents them; it does not analyse them again.

## 2. Choose the comparisons

If `humane:data-visualisation` is installed, use it to settle the calculation and the chart type, then bring the result back here. Otherwise use the table in [references/charts.md](references/charts.md).

Before you draw anything:

- Record the source, period, unit and row count. Keep missing readings as `null`.
- Recompute every headline number from the raw data.
- Compute a correlation before you mention one, and give its sample size. Do not write that one thing caused another unless the data can show it.

## 3. Write the report JSON

Start from [assets/example.json](assets/example.json), which uses most block types. [references/report-data.md](references/report-data.md) lists every field.

Each section answers one part of the question:

- **State line:** one sentence of up to 20 words that gives the conclusion. "Deep sleep is down 23%", not "This section covers sleep".
- **Evidence:** a chart or table with a caption that says what is plotted.
- **Side note:** short paragraphs that open with a bold phrase. Give the fact first, then what it may mean.

The renderer refuses more than 8 sections, more than 2 chart types in a section, more than 3 series in a chart, and two charts in a row. If a request goes past a limit, combine or split the content and tell the user what you did.

If `humane:ux-writing` is installed and the report is for other people, use it on the title, state lines and captions.

## 4. Render

```bash
python3 <skill>/scripts/render.py report.json -o report.html
```

An `error:` line stops the render. Fix the data or the JSON; do not work around the check. Read each `warning:` line and either fix it or tell the user why it stands.

Useful options:

- `--theme tufte-theme.css` applies brand colours. `humane:design-tokens` writes this file. The colours reach the charts as well as the text.
- `--chartjs chart.umd.min.js` embeds the chart library, so the charts need no network. Fonts still load from the web and fall back to Georgia.
- `--check` validates without writing a page.

The HTML opens directly from disk. For a live preview while you edit:

```bash
python3 <skill>/scripts/serve.py report.html
```

## 5. Check the page

Open it in a browser at a desktop width and at about 390 px. Trace one minimum, one maximum and the headline number from the source to the page. Check that each state line matches the chart below it.

For a full design review, use `review-humane` or `humane:review`. They are separate installs; if neither is available, say that the review was not done.

Tell the user where the file is, what the report concludes, and any gap or warning that remains.

## Design principles

- Every mark shows data or helps someone read it.
- Text and graphics share the page: notes sit beside the chart they explain.
- Repeat a small chart to compare many series.
- Colour repeats what the words already say. It never carries meaning alone.
- EB Garamond sets the text and Monaspace Argon sets the numbers.
- No pie, donut or 3D charts, and no decorative animation.
