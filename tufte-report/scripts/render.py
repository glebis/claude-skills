#!/usr/bin/env python3
"""Render a ReportData JSON file as a standalone Tufte-style HTML report.

    render.py report.json -o report.html [--theme tufte-theme.css] [--chartjs chart.umd.min.js]
    render.py report.json --check

Errors stop the render (exit 2). Warnings are printed and the page is still written.
Python standard library only.
"""
import argparse
import base64
import html
import json
import math
import mimetypes
import re
import sys
from datetime import date
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
CHARTJS = "https://cdn.jsdelivr.net/npm/chart.js@4.6.3/dist/chart.umd.min.js"
MONASPACE = "https://cdn.jsdelivr.net/gh/githubnext/monaspace@v1.101/fonts/webfonts/MonaspaceArgon-%s.woff2"
GARAMOND = ("https://fonts.googleapis.com/css2?family=EB+Garamond:ital,wght@0,400;0,600;0,700;"
            "1,400&display=swap")

PALETTE = {
    "--ink": "#1a1a1a", "--bg": "#fffff8", "--accent": "#aa0000",
    "--spark-primary": "#c45a28", "--spark-secondary": "#2a7a5a", "--spark-tertiary": "#5a5aaa",
    "--status-red": "#a02a2a", "--status-amber": "#a87400", "--status-green": "#2a7a3a",
    "--status-blue": "#2a508c",
}
# Derived from --ink and --bg unless a theme sets them, so a theme cannot leave them behind.
WARM = {"--hover": "#f1ecdc", "--bg-aside": "#f9f6ee"}  # hand-picked for the default ground
DERIVED = {"--ink-light": .78, "--ink-muted": .66, "--rule": .2, "--hover": .07, "--bg-aside": .035}
COLORS = {
    "primary": "--spark-primary", "secondary": "--spark-secondary", "tertiary": "--spark-tertiary",
    "red": "--status-red", "amber": "--status-amber", "green": "--status-green",
    "blue": "--status-blue", "muted": "--ink-muted",
}
SERIES = ["primary", "secondary", "tertiary"]
STATUS_WORD = {"red": "Alert", "amber": "Watch", "green": "OK"}
CHARTS = {"trend-chart", "control-chart", "small-multiples", "strip-chart", "dot-plot", "heatmap",
          "correlation-matrix"}
FIELDS = {
    "narrative": "content style title", "figure": "src alt",
    "sparkline-row": "label value unit sparkline color trend trend_basis good",
    "kpi-card": "id label value unit sparkline color trend trend_basis good status context detail",
    "trend-chart": "chart_type labels datasets y_label y2_label stacked height",
    "control-chart": "labels values y_label baseline_points color",
    "small-multiples": "labels panels y_label color",
    "strip-chart": "rows max_value value_label color",
    "dot-plot": "rows min max value_label reference_label color",
    "heatmap": "labels series value_label color",
    "correlation-matrix": "variables matrix",
    "data-table": "columns rows hide_on_mobile",
}


class ReportError(Exception):
    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


# ---------- small helpers ----------

def esc(v):
    return html.escape(str(v), quote=True)


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fmt(v):
    """A number for display. Strings pass through, so authors can control precision."""
    if v is None:
        return "no data"
    if not is_num(v):
        return str(v)
    if isinstance(v, float) and not v.is_integer():
        v = round(v, 2) if abs(v) >= 1 else float("%.3g" % v)
    elif isinstance(v, float):
        v = int(v)
    return f"{v:,}".replace("-", "\u2212")


def rich(text):
    """Escape, then allow **bold**, *italic*, `code` and http(s) links."""
    t = esc(text)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"`([^`]+)`", r'<code class="mono">\1</code>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    return re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", t)


def paragraphs(text):
    return "".join(f"<p>{rich(p.strip())}</p>" for p in re.split(r"\n\s*\n", str(text)) if p.strip())


def css_color(name, default="primary"):
    name = name or default
    return f"var({COLORS[name]})" if name in COLORS else name


def valid_color(name):
    return name in COLORS or bool(re.fullmatch(r"#[0-9a-fA-F]{6}", str(name)))


def hex6(value):
    value = value.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{3}", value):
        return "#" + "".join(c * 2 for c in value[1:])
    return value if re.fullmatch(r"#[0-9a-f]{6}", value) else None


def rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def mix(a, b, share):
    return "#" + "".join("%02x" % round(x * share + y * (1 - share)) for x, y in zip(rgb(a), rgb(b)))


def contrast(a, b):
    def lum(h):
        c = [v / 255 for v in rgb(h)]
        c = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def palette(theme_css=""):
    """Default palette with a theme's values on top. Returns (colours, warnings)."""
    known, warn, theme = {**PALETTE, **dict.fromkeys(DERIVED)}, [], {}
    for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", re.sub(r"/\*.*?\*/", "", theme_css, flags=re.S)):
        if name not in known:
            continue
        if hex6(value):
            theme[name] = hex6(value)
        else:
            warn.append(f"theme: {name} is {value.strip()!r}; only hex colours are supported, kept the default")
    colors = {**PALETTE, **theme}
    for name, share in DERIVED.items():
        colors[name] = theme.get(name) or mix(colors["--ink"], colors["--bg"], share)
        if name in WARM and name not in theme and colors["--bg"] == PALETTE["--bg"]:
            colors[name] = WARM[name]
    for name in ("--ink", "--ink-light", "--ink-muted"):
        for ground in ("--bg", "--bg-aside", "--hover"):
            ratio = contrast(colors[name], colors[ground])
            if ratio < 4.5:
                warn.append(f"theme: {name} on {ground} is {ratio:.1f}:1, below 4.5:1 for text")
    for name in COLORS.values():
        ratio = contrast(colors[name], colors["--bg"])
        if ratio < 3:
            warn.append(f"theme: {name} on --bg is {ratio:.1f}:1, below 3:1 for chart marks")
    return colors, warn


def control_limits(values, baseline_points=None):
    """Individuals (XmR) chart: mean and mean moving range / 1.128, at three sigma."""
    base = values[:baseline_points] if baseline_points else values
    present = [v for v in base if v is not None]
    ranges = [abs(b - a) for a, b in zip(base, base[1:]) if a is not None and b is not None]
    if not present or not ranges:
        return None
    center = sum(present) / len(present)
    spread = 3 * (sum(ranges) / len(ranges)) / 1.128
    return center - spread, center, center + spread


# ---------- validation ----------

def block_data(block):
    """Block fields live in `data`. A narrative may also put `content` beside `type`."""
    data = dict(block.get("data") or {})
    for key in ("content", "style", "title"):
        if key in block:
            data.setdefault(key, block[key])
    return data


def validate(report):
    """Return (errors, warnings)."""
    errors, warn = [], []

    def need(ok, message):
        if not ok:
            errors.append(message)
        return ok

    def numbers(values, where, gaps=True, length=None):
        if not need(isinstance(values, list) and values, f"{where}: needs a non-empty list of numbers"):
            return False
        ok = need(all(is_num(v) or (gaps and v is None) for v in values),
                  f"{where}: values must be finite numbers" + (" or null for a missing reading" if gaps else ""))
        ok &= need(any(v is not None for v in values), f"{where}: every value is missing")
        if length is not None:
            ok &= need(len(values) == length, f"{where}: {len(values)} values for {length} labels")
        return bool(ok)

    def color(d, where):
        if d.get("color") is not None:
            need(valid_color(d["color"]), f"{where}: unknown color {d['color']!r}; use {sorted(COLORS)} or #rrggbb")

    def metric(d, where):
        need(d.get("label"), f"{where}: needs label")
        need(d.get("value") is not None, f"{where}: needs value")
        color(d, where)
        spark = d.get("sparkline")
        spark_ok = spark is None or numbers(spark, f"{where}.sparkline")
        trend = d.get("trend")
        if trend is not None and need(is_num(trend), f"{where}: trend must be a fraction, such as -0.13"):
            if not d.get("trend_basis"):
                warn.append(f"{where}: say what the trend compares with in trend_basis")
                present = [v for v in spark or [] if v is not None] if spark_ok else []
                if len(present) > 1 and trend * (present[-1] - present[0]) < 0:
                    errors.append(f"{where}: trend is {trend:+.0%} but the sparkline moves the other way; "
                                  "fix one, or name the comparison in trend_basis")
        need(d.get("good") in (None, "up", "down"), f"{where}: good must be 'up' or 'down'")
        if d.get("status") is not None:
            need(d["status"] in STATUS_WORD, f"{where}: status must be one of {sorted(STATUS_WORD)}")
            need(d.get("context"), f"{where}: a status needs context that states the threshold")

    if not isinstance(report, dict):
        return ["the report must be a JSON object"], []
    meta = report.get("meta") or {}
    for key in ("title", "question", "sources"):
        need(meta.get(key), f"meta: needs {key}")
    need(isinstance(meta.get("sources") or [], list), "meta: sources must be a list")
    if meta.get("image"):
        need(meta["image"].get("src") and meta["image"].get("alt"), "meta.image: needs src and alt")

    ids = set()

    def unique(value, where):
        if need(re.fullmatch(r"[A-Za-z][\w-]*", str(value or "")), f"{where}: needs an id made of letters, digits and -"):
            need(value not in ids, f"{where}: id {value!r} is used twice")
            ids.add(value)

    for i, kpi in enumerate(report.get("kpis") or []):
        metric(kpi, f"kpis[{i}]")
    sections = report.get("sections") or []
    need(sections, "sections: needs at least one")
    need(len(sections) <= 8, f"sections: {len(sections)} is over the limit of 8; combine related ones")

    for section in sections:
        name = section.get("id") or "?"
        unique(section.get("id"), f"section {name}")
        need(section.get("title"), f"section {name}: needs title")
        if not section.get("state_line"):
            warn.append(f"section {name}: no state_line, so a skimming reader gets no takeaway")
        elif len(section["state_line"].split()) > 20:
            warn.append(f"section {name}: state_line is over 20 words")
        blocks = section.get("blocks") or []
        need(blocks, f"section {name}: needs at least one block")
        kinds = {b.get("type") for b in blocks} & CHARTS
        need(len(kinds) <= 2, f"section {name}: {len(kinds)} chart types; use two at most or split the section")
        previous = None
        for n, block in enumerate(blocks):
            kind, where = block.get("type"), f"section {name}, block {n + 1} ({block.get('type')})"
            if not need(kind in FIELDS, f"{where}: unknown type; use one of {sorted(FIELDS)}"):
                previous = None
                continue
            d = block_data(block)
            extra = set(d) - set(FIELDS[kind].split()) - ({"title"} if "title" in block else set())
            extra |= set(block) - {"type", "data", "id", "caption", "content", "style", "title"}
            if extra:
                warn.append(f"{where}: ignored unknown fields {sorted(extra)}")
            if block.get("id"):
                unique(block["id"], where)
            if kind in CHARTS:
                need(block.get("caption"), f"{where}: needs a caption")
                need(previous not in CHARTS, f"{where}: follows another chart; put narrative or a table between them")
            previous = kind
            color(d, where)

            if kind == "narrative":
                need(d.get("content"), f"{where}: needs content")
                need(d.get("style", "body") in ("body", "aside", "flyout"), f"{where}: style must be body, aside or flyout")
            elif kind == "figure":
                need(d.get("src") and d.get("alt"), f"{where}: needs src and alt")
            elif kind in ("sparkline-row", "kpi-card"):
                metric(d, where)
            elif kind == "trend-chart":
                labels, sets = d.get("labels") or [], d.get("datasets") or []
                need(labels, f"{where}: needs labels")
                need(d.get("y_label"), f"{where}: needs y_label with the unit")
                need(1 <= len(sets) <= 3, f"{where}: needs 1 to 3 datasets; use small-multiples for more")
                need(d.get("chart_type", "line") in ("line", "bar"), f"{where}: chart_type must be line or bar")
                for s in sets:
                    at = f"{where}, {s.get('label', '?')}"
                    need(s.get("label"), f"{at}: needs label")
                    need(s.get("kind", "line") in ("line", "bar"), f"{at}: kind must be line or bar")
                    numbers(s.get("values"), at, length=len(labels))
                    color(s, at)
                if any(s.get("axis") == "right" for s in sets):
                    need(d.get("y2_label"), f"{where}: a right axis needs y2_label")
                    warn.append(f"{where}: two y-axes make unrelated scales look comparable; prefer two charts")
                if d.get("stacked"):
                    need(all(is_num(v) and v >= 0 for s in sets for v in s.get("values") or []),
                         f"{where}: stacked bars need complete, non-negative values")
                    need(all(s.get("kind", d.get("chart_type", "line")) == "bar" for s in sets),
                         f"{where}: only bars can be stacked")
            elif kind == "control-chart":
                labels, values = d.get("labels") or [], d.get("values")
                need(d.get("y_label"), f"{where}: needs y_label with the unit")
                points = d.get("baseline_points")
                if numbers(values, where, length=len(labels)):
                    ok = points is None or (type(points) is int and 2 <= points <= len(values))
                    if need(ok, f"{where}: baseline_points must be a whole number from 2 to {len(values)}"):
                        need(control_limits(values, points), f"{where}: needs two consecutive readings to set limits")
                        present = sum(v is not None for v in values[:points])
                        if present < 12:
                            warn.append(f"{where}: limits rest on {present} readings; treat them as provisional")
            elif kind == "small-multiples":
                labels, panels = d.get("labels") or [], d.get("panels") or []
                need(d.get("y_label"), f"{where}: needs y_label with the unit")
                need(len(panels) >= 2, f"{where}: needs at least two panels")
                need(len(labels) >= 2, f"{where}: needs at least two labels")
                for p in panels:
                    need(p.get("title"), f"{where}: every panel needs title")
                    numbers(p.get("values"), f"{where}, {p.get('title', '?')}", length=len(labels))
            elif kind in ("strip-chart", "dot-plot"):
                rows = d.get("rows") or []
                need(rows, f"{where}: needs rows")
                need(d.get("value_label"), f"{where}: needs value_label with the unit")
                need(all(r.get("label") for r in rows), f"{where}: every row needs label")
                shown = [r.get(k) for r in rows for k in ("value", "reference") if r.get(k) is not None]
                if numbers([r.get("value") for r in rows], where) and need(all(map(is_num, shown)), f"{where}: references must be numbers"):
                    if kind == "strip-chart":
                        need(min(shown) >= 0, f"{where}: bars start at zero, so values cannot be negative; use dot-plot")
                        need(is_num(d.get("max_value", 1)) and d.get("max_value", max(shown)) >= max(shown),
                             f"{where}: max_value is below the largest value")
                    else:
                        lo, hi = d.get("min", min(shown)), d.get("max", max(shown))
                        need(is_num(lo) and is_num(hi) and lo <= min(shown) and hi >= max(shown),
                             f"{where}: min and max must contain every value")
                if kind == "dot-plot" and any(r.get("reference") is not None for r in rows):
                    need(d.get("reference_label"), f"{where}: name the hollow marker in reference_label")
            elif kind == "heatmap":
                labels, series = d.get("labels") or [], d.get("series") or []
                need(d.get("value_label"), f"{where}: needs value_label with the unit")
                need(series, f"{where}: needs series")
                for s in series:
                    if numbers(s.get("values"), f"{where}, {s.get('label', '?')}", length=len(labels)):
                        need(all(v is None or v >= 0 for v in s["values"]), f"{where}: values cannot be negative")
                    need(s.get("label"), f"{where}: every series needs label")
            elif kind == "correlation-matrix":
                names, m = d.get("variables") or [], d.get("matrix") or []
                size = len(names)
                if need(size >= 2 and len(m) == size and all(isinstance(r, list) and len(r) == size for r in m),
                        f"{where}: matrix must be square and match variables"):
                    if need(all(is_num(v) and -1 <= v <= 1 for r in m for v in r), f"{where}: correlations run from -1 to 1"):
                        need(all(abs(m[a][b] - m[b][a]) < 1e-6 for a in range(size) for b in range(size)),
                             f"{where}: matrix is not symmetric")
                if not re.search(r"\bn\s*=", block.get("caption") or ""):
                    warn.append(f"{where}: give the sample size in the caption, such as n = 90")
            elif kind == "data-table":
                columns, rows = d.get("columns") or [], d.get("rows") or []
                need(columns and all(c.get("key") and c.get("header") for c in columns), f"{where}: every column needs key and header")
                need(rows, f"{where}: needs rows")
                for c in columns:
                    ctype, key = c.get("type", "text"), c.get("key")
                    need(ctype in ("text", "number", "sparkline", "bar", "status"), f"{where}: unknown column type {ctype!r}")
                    color(c, where)
                    cells = [r.get(key) for r in rows if r.get(key) is not None]
                    if ctype == "sparkline":
                        for cell in cells:
                            numbers(cell, f"{where}, {key}")
                    if ctype == "bar":
                        top = c.get("max")
                        need(is_num(top) and top > 0 and all(is_num(v) and 0 <= v <= top for v in cells),
                             f"{where}: bar column {key!r} needs max, and values from 0 to max")
                    if ctype == "status":
                        need(all(isinstance(v, dict) and v.get("status") in STATUS_WORD for v in cells),
                             f"{where}: status column {key!r} needs cells like {{\"status\": \"red\", \"text\": \"Act now\"}}")
    return errors, warn


# ---------- drawing ----------

def line_svg(values, width, height, color, lo=None, hi=None, cls="spark", label=None):
    """A line that breaks at missing values. A lone reading is drawn as a dot."""
    present = [v for v in values if v is not None]
    lo = min(present) if lo is None else lo
    hi = max(present) if hi is None else hi
    pad, last = 4, len(values) - 1

    def at(i, v):
        x = pad + (width - 2 * pad) * (i / last if last else 1)
        y = height / 2 if hi == lo else height - pad - (v - lo) / (hi - lo) * (height - 2 * pad)
        return f"{x:.1f}", f"{y:.1f}"

    parts, run, end = [], [], None
    for i, v in enumerate(list(values) + [None]):
        if v is not None:
            end = at(i, v)
            run.append(end)
        elif run:
            if len(run) > 1:
                parts.append('<polyline points="%s" fill="none" stroke-width="1.5" stroke-linejoin="round"/>'
                             % " ".join(",".join(p) for p in run))
            else:
                parts.append('<circle cx="%s" cy="%s" r="1.6" class="lone"/>' % run[0])
            run = []
    parts.append('<circle cx="%s" cy="%s" r="2.4"/>' % end)
    a11y = f'role="img" aria-label="{esc(label)}"' if label else 'aria-hidden="true"'
    return (f'<svg class="{cls}" viewBox="0 0 {width} {height}" width="{width}" height="{height}" {a11y} '
            f'style="stroke:{color};fill:{color}">{"".join(parts)}</svg>')


def spark_label(values):
    p = [v for v in values if v is not None]
    gaps = len(values) - len(p)
    return (f"{len(p)} readings, first {fmt(p[0])}, last {fmt(p[-1])}, lowest {fmt(min(p))}, highest {fmt(max(p))}"
            + (f", {gaps} missing" if gaps else ""))


def spark(values, color, width=80, height=24):
    return line_svg(values, width, height, css_color(color), label=spark_label(values))


def trend_html(d):
    trend = d.get("trend")
    if trend is None:
        return ""
    arrow, word = ("\u25b2", "up") if trend > 0 else ("\u25bc", "down") if trend < 0 else ("", "no change")
    tone = ""
    if d.get("good") and trend:
        tone = ' style="--c:var(--status-%s)"' % ("green" if (trend > 0) == (d["good"] == "up") else "red")
    size = f" {abs(trend) * 100:.3g}%" if trend else ""
    basis = f' {esc(d["trend_basis"])}' if d.get("trend_basis") else ""
    return f'<div class="trend"><span class="arrow"{tone} aria-hidden="true">{arrow}</span> {word}{size}{basis}</div>'


def value_html(d):
    unit = f' <span class="unit">{esc(d["unit"])}</span>' if d.get("unit") else ""
    return f"{esc(fmt(d['value']))}{unit}"


def card(d, cls):
    status = ""
    if d.get("status"):
        status = (f'<div class="status-word"><span class="mark" style="--c:var(--status-{d["status"]})"></span>'
                  f'{STATUS_WORD[d["status"]]}</div>')
    line = spark(d["sparkline"], d.get("color")) if d.get("sparkline") else ""
    notes = "".join(f'<div class="detail">{rich(d[k])}</div>' for k in ("context", "detail") if d.get(k))
    return (f'<div class="{cls}"><div class="label">{esc(d["label"])}</div>{status}'
            f'<div class="big-number-row"><div class="big-number">{value_html(d)}</div>{line}</div>{trend_html(d)}{notes}</div>')


def table(headers, rows, cls="", label="Data table"):
    """rows are lists of ready HTML cells; the first is the row header."""
    head = "".join(f'<th scope="col"{" class=num" if i else ""}>{esc(h)}</th>' for i, h in enumerate(headers))
    body = "".join(f'<tr><th scope="row">{r[0]}</th>' + "".join(f'<td class="num">{c}</td>' for c in r[1:]) + "</tr>" for r in rows)
    return (f'<div class="table-wrapper" role="region" tabindex="0" aria-label="{esc(label)}"><table class="{cls}"><thead><tr>{head}</tr></thead>'
            f"<tbody>{body}</tbody></table></div>")


class Renderer:
    def __init__(self, report, base):
        self.report, self.base, self.charts, self.count = report, base, [], 0

    def image(self, src, alt):
        if re.match(r"https?://", src):
            return f'<img src="{esc(src)}" alt="{esc(alt)}">'
        path = (self.base / src).resolve()
        kind = mimetypes.guess_type(path.name)[0] or ""
        if not path.is_file() or not kind.startswith("image/"):
            raise ReportError([f"image not found or not an image: {src}"])
        return f'<img src="data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}" alt="{esc(alt)}">'

    def figure(self, block, inner):
        caption = f'<figcaption>{rich(block["caption"])}</figcaption>' if block.get("caption") else ""
        ident = f' id="{esc(block["id"])}"' if block.get("id") else ""
        return f"<figure{ident}>{inner}{caption}</figure>"

    def canvas(self, block, spec, alt, height=300):
        self.count += 1
        spec["id"] = f"report-canvas-{self.count}"
        spec["dated"] = all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(l)) for l in spec["labels"]) and len(spec["labels"]) > 1
        if spec["dated"]:
            try:
                days = [date.fromisoformat(l) for l in spec["labels"]]
            except ValueError as e:
                raise ReportError([f"{alt}: {e}"])
            if any(b <= a for a, b in zip(days, days[1:])):
                raise ReportError([f"{alt}: dates must be in order, without repeats"])
        self.charts.append(spec)
        rows = [[esc(l)] + [esc(fmt(s["values"][i])) for s in spec["datasets"]] for i, l in enumerate(spec["labels"])]
        summary = ". ".join(f'{s["label"]}: {spark_label(s["values"])}' for s in spec["datasets"] if not s.get("dash"))
        return self.figure(block, (
            f'<div class="canvas-box" style="height:{int(height)}px"><canvas id="{spec["id"]}" role="img" aria-label="{esc(alt)}. {esc(summary)}"></canvas></div>'
            f'<details class="chart-data"><summary>Show the data</summary>{table([""] + [s["label"] for s in spec["datasets"]], rows)}</details>'))

    # Each method below draws one block type.

    def narrative(self, b, d):
        text, style = paragraphs(d["content"]), d.get("style", "body")
        if style == "flyout":
            title = f'<div class="flyout-title">{esc(d["title"])}</div>' if d.get("title") else ""
            return f'<div class="flyout">{title}{text}</div>'
        if style == "aside":
            title = f'<h3>{esc(d["title"])}</h3>' if d.get("title") else ""
            return f'<div class="aside">{title}{text}</div>'
        return text

    def picture(self, b, d):
        return self.figure(b, self.image(d["src"], d["alt"]))

    def sparkline_row(self, b, d):
        line = spark(d["sparkline"], d.get("color")) if d.get("sparkline") else ""
        return (f'<div class="sparkline-row"><span class="label">{esc(d["label"])}</span>'
                f'<span class="mono">{value_html(d)}</span>{line}{trend_html(d)}</div>')

    def trend_chart(self, b, d):
        default = d.get("chart_type", "line")
        sets = [{"label": s["label"], "values": s["values"], "kind": s.get("kind", default),
                 "color": COLORS.get(s.get("color") or SERIES[i], s.get("color")),
                 "fill": bool(s.get("fill")) and len(d["datasets"]) == 1, "right": s.get("axis") == "right"}
                for i, s in enumerate(d["datasets"])]
        spec = {"labels": d["labels"], "datasets": sets, "yLabel": d["y_label"], "y2Label": d.get("y2_label"),
                "stacked": bool(d.get("stacked")), "zero": any(s["fill"] for s in sets)}
        return self.canvas(b, spec, b["caption"], d.get("height", 300))

    def control_chart(self, b, d):
        values = d["values"]
        low, center, high = control_limits(values, d.get("baseline_points"))
        base = COLORS.get(d.get("color") or "primary", d.get("color"))

        def flat(label, v):
            return {"label": label, "values": [v] * len(values), "kind": "line", "color": "--ink-muted", "dash": [5, 4]}
        spec = {"labels": d["labels"], "yLabel": d["y_label"], "datasets": [
            {"label": "Reading", "values": values, "kind": "line", "color": base,
             "pointColors": ["--status-red" if v is not None and not low <= v <= high else base for v in values]},
            flat("Upper limit", high), flat("Mean", center), flat("Lower limit", low)]}
        outside = [f"{l} ({fmt(v)})" for l, v in zip(d["labels"], values) if v is not None and not low <= v <= high]
        note = "Outside the limits: " + ", ".join(outside) if outside else "No reading is outside the limits"
        return self.canvas(b, spec, b["caption"]) + f'<p class="axis-note">{esc(note)}.</p>'

    def small_multiples(self, b, d):
        every = [v for p in d["panels"] for v in p["values"] if v is not None]
        lo, hi = min(every), max(every)
        panels = "".join(
            f'<div><h3>{esc(p["title"])}</h3>'
            + line_svg(p["values"], 220, 90, css_color(p.get("color") or d.get("color")), lo, hi, "panel", spark_label(p["values"]))
            + f'<div class="axis-note">last <span class="mono">{esc(fmt([v for v in p["values"] if v is not None][-1]))}</span></div></div>'
            for p in d["panels"])
        note = (f'<p class="axis-note">{esc(d["y_label"])}. Every panel runs from {esc(fmt(lo))} to {esc(fmt(hi))}, '
                f'{esc(d["labels"][0])} to {esc(d["labels"][-1])}.</p>')
        return self.figure(b, f'<div class="multiples">{panels}</div>{note}')

    def strip_chart(self, b, d):
        top = d.get("max_value") or max(r["value"] or 0 for r in d["rows"]) or 1
        rows = "".join(
            f'<div class="strip-row"><span>{esc(r["label"])}</span><span class="num">{esc(fmt(r["value"]))}</span>'
            + (f'<span><span class="bar" style="width:{r["value"] / top * 100:.2f}%;--c:{css_color(r.get("color") or d.get("color"))}"></span></span>'
               if r["value"] is not None else "<span></span>")
            + f'<span class="detail">{rich(r.get("note", ""))}</span></div>' for r in d["rows"])
        return self.figure(b, f'<p class="axis-note">{esc(d["value_label"])}, bars start at 0 and full width is {esc(fmt(top))}</p>{rows}')

    def dot_plot(self, b, d):
        shown = [r[k] for r in d["rows"] for k in ("value", "reference") if r.get(k) is not None]
        lo, hi = d.get("min", min(shown)), d.get("max", max(shown))

        def pos(v):
            return f"left:{((v - lo) / (hi - lo) * 100) if hi > lo else 50:.2f}%"
        rows = ""
        for r in d["rows"]:
            ref, value = r.get("reference"), r["value"]
            marks = f'<span class="ref" style="{pos(ref)}"></span>' if ref is not None else ""
            if value is not None:
                marks += f'<span class="dot" style="{pos(value)};--c:{css_color(r.get("color") or d.get("color"))}"></span>'
            says = f'{esc(d["reference_label"])}: {esc(fmt(ref))}. ' if ref is not None else ""
            rows += (f'<div class="dot-row"><span>{esc(r["label"])}</span><span class="num">{esc(fmt(value))}</span>'
                     f'<span class="dot-track" aria-hidden="true">{marks}</span><span class="detail">{says}{rich(r.get("note", ""))}</span></div>')
        key = f'. Hollow marker: {esc(d["reference_label"])}' if d.get("reference_label") else ""
        return self.figure(b, f'<p class="axis-note">{esc(d["value_label"])}, axis from {esc(fmt(lo))} to {esc(fmt(hi))}{key}</p>{rows}')

    def heatmap(self, b, d):
        top = max(v for s in d["series"] for v in s["values"] if v is not None) or 1
        color = css_color(d.get("color"))

        def cell(v):
            if v is None:
                return '<td><span aria-hidden="true">\u00b7</span><span class="vh">no data</span></td>'
            # Tint stops at 45% so the ink-coloured number stays readable.
            return f'<td style="background:color-mix(in srgb,{color} {v / top * 45:.0f}%,var(--bg))">{esc(fmt(v))}</td>'
        head = "".join(f'<th scope="col" class="num">{esc(l)}</th>' for l in d["labels"])
        rows = "".join(f'<tr><th scope="row">{esc(s["label"])}</th>{"".join(map(cell, s["values"]))}</tr>' for s in d["series"])
        return self.figure(b, f'<p class="axis-note">{esc(d["value_label"])}, darker is higher</p><div class="table-wrapper" role="region" tabindex="0" '
                              f'aria-label="{esc(b["caption"])}"><table class="heat"><thead><tr><td></td>{head}</tr></thead><tbody>{rows}</tbody></table></div>')

    def correlation_matrix(self, b, d):
        names = d["variables"]

        def cell(i, j, v):
            tint = 0 if i == j else abs(v) * 40
            tone = "blue" if v >= 0 else "red"
            return f'<td style="background:color-mix(in srgb,var(--status-{tone}) {tint:.0f}%,var(--bg))">{v:.2f}</td>'.replace(">-", ">\u2212")
        head = "".join(f'<th scope="col" class="num">{esc(n)}</th>' for n in names)
        rows = "".join(f'<tr><th scope="row">{esc(n)}</th>{"".join(cell(i, j, v) for j, v in enumerate(d["matrix"][i]))}</tr>' for i, n in enumerate(names))
        return self.figure(b, '<p class="axis-note">Correlation from \u22121 to 1. Blue is positive, red is negative.</p><div class="table-wrapper" role="region" tabindex="0" '
                              f'aria-label="{esc(b["caption"])}"><table class="corr"><thead><tr><td></td>{head}</tr></thead><tbody>{rows}</tbody></table></div>')

    def data_table(self, b, d):
        hidden = set(d.get("hide_on_mobile") or [])

        def attrs(c, header=False):
            cls = [k for k, on in (("num", c.get("type") == "number"), ("bar-cell", c.get("type") == "bar"),
                                   ("hide-mobile", c["key"] in hidden)) if on]
            return f' class="{" ".join(cls)}"' if cls else ""

        def cell(c, v):
            kind = c.get("type", "text")
            if v is None:
                return "\u2013" + '<span class="vh">no data</span>'
            if kind == "number":
                return esc(fmt(v))
            if kind == "sparkline":
                return spark(v, c.get("color"), 70, 20)
            if kind == "bar":
                return (f'<span class="mono">{esc(fmt(v))}</span><span class="bar" style="width:{v / c["max"] * 100:.1f}%;'
                        f'--c:{css_color(c.get("color"))}"></span>')
            if kind == "status":
                return f'<span class="mark" style="--c:var(--status-{v["status"]})"></span>{rich(v.get("text") or STATUS_WORD[v["status"]])}'
            return rich(v)
        cols = d["columns"]
        head = "".join(f'<th scope="col"{attrs(c)}>{esc(c["header"])}</th>' for c in cols)
        rows = ""
        for r in d["rows"]:
            cells = "".join(
                f'<th scope="row"{attrs(c)}>{cell(c, r.get(c["key"]))}</th>' if i == 0 else f'<td{attrs(c)}>{cell(c, r.get(c["key"]))}</td>'
                for i, c in enumerate(cols))
            rows += f'<tr{" class=highlight-row" if r.get("highlight") else ""}>{cells}</tr>'
        label = esc(b.get("caption") or "Data table")
        return self.figure(b, f'<div class="table-wrapper" role="region" tabindex="0" aria-label="{label}"><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')

    def section(self, s):
        out, blocks, i = [], s["blocks"], 0
        while i < len(blocks):
            b = blocks[i]
            kind, d = b["type"], block_data(b)
            if kind == "kpi-card":
                cards = ""
                while i < len(blocks) and blocks[i]["type"] == "kpi-card":
                    cards += card(block_data(blocks[i]), "summary-card")
                    i += 1
                out.append(f'<div class="summary-row">{cards}</div>')
                continue
            method = "picture" if kind == "figure" else kind.replace("-", "_")
            inner = getattr(self, method)(b, d)
            follows = blocks[i + 1] if i + 1 < len(blocks) else {}
            if kind != "narrative" and follows.get("type") == "narrative" and block_data(follows).get("style") == "aside":
                inner = f'<div class="aside-container"><div>{inner}</div>{self.narrative(follows, block_data(follows))}</div>'
                i += 1
            out.append(inner)
            i += 1
        state = f'<p class="state-line">{rich(s["state_line"])}</p>' if s.get("state_line") else ""
        return (f'<div class="ornament" aria-hidden="true">:::</div><section id="{s["id"]}"><h2>{esc(s["title"])} '
                f'<a class="back-to-top" href="#top" aria-label="Back to top">\u2191</a></h2>{state}{"".join(out)}</section>')

    def page(self, colors, chartjs=None):
        r, meta = self.report, self.report["meta"]
        sections = "".join(self.section(s) for s in r["sections"])
        kpis = r.get("kpis") or []
        strip = ""
        if kpis:
            has_status = any(k.get("status") for k in kpis)
            strip = (f'<div class="{"status-strip" if has_status else "summary-row"}">'
                     + "".join(card(k, "status-cell" if has_status else "summary-card") for k in kpis) + "</div>")
        lede = meta.get("lede") or []
        lede = "".join(map(paragraphs, [lede] if isinstance(lede, str) else lede))
        if len(r["sections"]) >= 3:
            links = "".join(f'<a href="#{s["id"]}">{esc(s["title"])}</a>' for s in r["sections"])
            lede = f'<div class="toc-layout"><div>{lede}</div><nav class="toc" aria-label="Contents"><div class="toc-title">Contents</div>{links}</nav></div>'
        hero = ""
        if meta.get("image"):
            image = meta["image"]
            hero = self.figure(image, self.image(image["src"], image["alt"])).replace("<figure", '<figure class="hero"', 1)
        scripts = ""
        if self.charts:
            data = json.dumps(self.charts, ensure_ascii=False).replace("<", "\\u003c")
            library = f'<script src="{CHARTJS}"></script>'
            if chartjs:
                library = "<script>" + chartjs.replace("</script", "<\\/script") + "</script>"
            scripts = (f'<script type="application/json" id="report-charts">{data}</script>{library}'
                       f'<script>{(ASSETS / "charts.js").read_text(encoding="utf-8")}</script>')
        root = "".join(f"{k}:{v};" for k, v in colors.items())
        faces = "".join(f"@font-face{{font-family:'Monaspace Argon';src:url('{MONASPACE % name}') format('woff2');font-weight:{weight};font-display:swap}}"
                        for name, weight in (("Regular", 400), ("Bold", 700)))
        notice = f'<p class="notice">{rich(meta["notice"])}</p>' if meta.get("notice") else ""
        subtitle = f'<p class="subtitle">{esc(meta["subtitle"])}</p>' if meta.get("subtitle") else ""
        made = str(meta.get("generated") or date.today().isoformat())[:10]
        return f"""<!DOCTYPE html>
<html lang="{esc(meta.get("lang", "en"))}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(meta["title"])}</title>
<link rel="stylesheet" href="{esc(GARAMOND)}">
<style>
{faces}
:root{{{root}--serif:'EB Garamond',Georgia,serif;--mono:'Monaspace Argon',ui-monospace,Menlo,monospace}}
{(ASSETS / "report.css").read_text(encoding="utf-8")}</style></head>
<body id="top">
<header>{notice}<h1>{esc(meta["title"])}</h1>{subtitle}
<div class="tags">{"".join(f"<span>{esc(s)}</span>" for s in meta["sources"])}</div>{hero}
<p class="question">{rich(meta["question"])}</p></header>
<main>{strip}{lede}{sections}</main>
<footer>Generated {esc(made)}. Sources: {esc(", ".join(map(str, meta["sources"])))}.</footer>
{scripts}
</body></html>
"""


def render(report, base=".", theme_css="", chartjs=None):
    """Return (html, warnings). Raises ReportError when the report is not valid."""
    errors, warnings = validate(report)
    if errors:
        raise ReportError(errors)
    colors, theme_warnings = palette(theme_css)
    return Renderer(report, Path(base)).page(colors, chartjs), warnings + theme_warnings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="HTML file to write (default: beside the JSON)")
    ap.add_argument("--theme", type=Path, help="CSS file with :root colours, such as humane's tufte-theme.css")
    ap.add_argument("--chartjs", type=Path, help="local Chart.js UMD file to embed instead of the CDN link")
    ap.add_argument("--check", action="store_true", help="validate only")
    args = ap.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        page, warnings = render(report, args.report.resolve().parent,
                                args.theme.read_text(encoding="utf-8") if args.theme else "",
                                args.chartjs.read_text(encoding="utf-8") if args.chartjs else None)
    except ReportError as e:
        for line in e.errors:
            print("error:", line, file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print("error:", e, file=sys.stderr)
        return 2
    for line in warnings:
        print("warning:", line, file=sys.stderr)
    if not args.check:
        out = args.out or args.report.with_suffix(".html")
        out.write_text(page, encoding="utf-8")
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
