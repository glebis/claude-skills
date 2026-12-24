"""Run with: python3 -m unittest discover -s tufte-report/tests"""
import copy
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import render as r  # noqa: E402
import serve  # noqa: E402

EXAMPLE = json.loads((ROOT / "assets/example.json").read_text(encoding="utf-8"))


def one(block, **meta):
    return {"meta": {"title": "T", "question": "Q?", "sources": ["S"], **meta},
            "sections": [{"id": "a", "title": "A", "state_line": "x", "blocks": [block]}]}


def errors(report):
    return " | ".join(r.validate(report)[0])


def trend(**data):
    return {"type": "trend-chart", "caption": "c", "data": {"labels": ["a", "b"], "y_label": "h", "datasets": [{"label": "S", "values": [1, 2]}], **data}}


class Validation(unittest.TestCase):
    def test_example_is_valid_and_renders(self):
        page, _ = r.render(EXAMPLE, ROOT / "assets")
        self.assertNotIn("NaN", page.split('<script type="application/json"')[0])

    def test_trend_against_sparkline(self):
        k = {"label": "HRV", "value": 42, "trend": -0.13, "sparkline": [38, 43]}
        self.assertIn("other way", errors({**one(trend()), "kpis": [k]}))
        self.assertEqual("", errors({**one(trend()), "kpis": [{**k, "trend_basis": "vs last quarter"}]}))

    def test_structure_rules(self):
        report = one(trend())
        report["sections"][0]["blocks"].append(trend())
        self.assertIn("follows another chart", errors(report))
        nine = copy.deepcopy(EXAMPLE)
        nine["sections"] = [{**EXAMPLE["sections"][0], "id": f"s{i}"} for i in range(9)]
        self.assertIn("limit of 8", errors(nine))
        self.assertIn("unknown type", errors(one({"type": "pie"})))

    def test_bad_numbers(self):
        self.assertIn("1 values for 2 labels", errors(one(trend(datasets=[{"label": "S", "values": [1]}]))))
        self.assertIn("finite", errors(one(trend(datasets=[{"label": "S", "values": [1, float("nan")]}]))))
        self.assertIn("finite", errors(one(trend(datasets=[{"label": "S", "values": ["1", 2]}]))))
        self.assertIn("threshold", errors({**one(trend()), "kpis": [{"label": "a", "value": 1, "status": "red"}]}))

    def test_dates_must_be_ordered(self):
        with self.assertRaises(r.ReportError):
            r.render(one(trend(labels=["2026-01-02", "2026-01-01"])))


class Drawing(unittest.TestCase):
    def test_single_point_and_flat_lines(self):
        for values in ([5], [5, 5, 5], [None, 5, None]):
            self.assertNotRegex(r.line_svg(values, 80, 24, "#000000"), "nan|inf")

    def test_gap_breaks_the_line(self):
        self.assertEqual(2, r.line_svg([1, 2, None, 3, 4], 80, 24, "#000000").count("<polyline"))

    def test_control_limits(self):
        low, mean, high = r.control_limits([10, 12, 10, 12])
        self.assertEqual(11, mean)
        self.assertAlmostEqual(11 + 3 * 2 / 1.128, high)
        self.assertAlmostEqual(11 - 3 * 2 / 1.128, low)

    def test_only_points_outside_limits_are_red(self):
        block = EXAMPLE["sections"][1]["blocks"][0]
        renderer = r.Renderer(one(block), Path("."))
        renderer.control_chart(block, block["data"])
        colors = renderer.charts[0]["datasets"][0]["pointColors"]
        self.assertEqual([8], [i for i, c in enumerate(colors) if c == "--status-red"])

    def test_text_is_escaped(self):
        page, _ = r.render(one({"type": "narrative", "data": {"content": "<img src=x> **b** [l](javascript:x)"}}, title="</script><b>"))
        self.assertNotIn("<img src=x>", page)
        self.assertNotIn("</script><b>", page)
        self.assertNotIn('href="javascript', page)
        self.assertIn("<strong>b</strong>", page)

    def test_chart_data_cannot_close_the_script(self):
        page, _ = r.render(one(trend(labels=["</script>", "b"])))
        payload = page.split('id="report-charts">')[1].split("</script>")[0]
        self.assertEqual("</script>", json.loads(payload)[0]["labels"][0])


class Theme(unittest.TestCase):
    def test_default_palette_has_no_warnings(self):
        self.assertEqual([], r.palette()[1])

    def test_theme_reaches_page_and_low_contrast_warns(self):
        colors, warnings = r.palette(":root{--spark-primary:#0E7C7B; /* note */ --ink:#aaa;}")
        self.assertEqual("#0e7c7b", colors["--spark-primary"])
        self.assertTrue(any("--ink on --bg" in w for w in warnings))


class Preview(unittest.TestCase):
    def test_serves_report_without_listing_the_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "r.html"
            report.write_text("<body>\u0416</body>", encoding="utf-8")
            (Path(folder) / "sub").mkdir()
            server = serve.make_server(report, 0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"

            def get(path):
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + path) as reply:
                    return reply.read().decode()
            try:
                self.assertIn("\u0416", get("/"))
                self.assertIn("__version", get("/"))
                before = get("/__version")
                report.write_text("<body>changed</body>", encoding="utf-8")
                self.assertNotEqual(before, get("/__version"))
                with self.assertRaises(urllib.error.HTTPError):
                    get("/sub/")
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
