"""Offline v2 request and response contract checks."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    with patch("shutil.which", return_value=None):
        spec.loader.exec_module(module)
    return module


api = load("api", "firecrawl-api/scripts/firecrawl.py")
research = load("research", "firecrawl-research/scripts/firecrawl_research.py")
wow = load("wow", "wow-digest/scripts/enrich.py")


def reply(body, status=200):
    return Mock(status_code=status, text=str(body), **{"json.return_value": body})


class V2Contracts(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.stdout = io.StringIO()
        stack.enter_context(contextlib.redirect_stdout(self.stdout))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.post = stack.enter_context(patch.object(api.requests, "post"))
        self.get = stack.enter_context(patch.object(api.requests, "get"))

    def test_search_reads_web_results(self):
        rows = [{"url": "https://example.com", "markdown": "Example"}]
        self.post.return_value = reply({"data": {"web": rows, "news": []}})
        self.assertEqual(api.search("example", fmt="json"), rows)
        self.assertEqual(json.loads(self.stdout.getvalue()), rows)
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/search"))
        self.assertEqual(self.post.call_args.kwargs["json"]["limit"], 5)
        self.assertEqual(research.search_firecrawl("example"), rows)
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/search"))

    def test_scrape_and_digest_keep_markdown(self):
        self.post.return_value = reply({"data": {"markdown": "Example"}})
        self.assertEqual(api.scrape("https://example.com", "json")["markdown"], "Example")
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/scrape"))
        with patch.object(wow, "FIRECRAWL_API_KEY", "fake"):
            self.assertEqual(wow.fetch_content("https://example.com"), "Example")
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/scrape"))

    def test_map_returns_strings(self):
        self.post.return_value = reply({"links": [{"url": "https://example.com", "title": "Example"}]})
        self.assertEqual(api.map_site("https://example.com"), ["https://example.com"])
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/map"))

    def test_single_url_uses_json_scrape(self):
        self.post.return_value = reply({"data": {"json": {"result": 1}}})
        self.assertEqual(api.extract("https://example.com", "Find the result"), {"result": 1})
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/scrape"))
        self.assertEqual(self.post.call_args.kwargs["json"]["formats"], [{"type":"json", "prompt":"Find the result"}])
        self.assertFalse(self.post.call_args.kwargs["json"]["onlyMainContent"])
        self.get.assert_not_called()

    def test_multi_url_keeps_one_combined_result(self):
        urls = ["https://example.com/a", "https://example.com/b"]
        self.post.return_value = reply({"id": "test-job"})
        self.get.side_effect = [reply({"status": "processing"}), reply({"status": "completed", "data": {"comparison": [1, 2]}})]
        with patch.object(api.time, "sleep"):
            self.assertEqual(api.extract(urls, "Compare", max_credits=100), {"comparison": [1, 2]})
        self.assertTrue(self.post.call_args.args[0].endswith("/v2/agent"))
        self.assertEqual(self.post.call_args.kwargs["json"]["urls"], urls)
        self.assertEqual(self.post.call_args.kwargs["json"]["maxCredits"], 100)
        self.assertTrue(self.post.call_args.kwargs["json"]["strictConstrainToURLs"])
        self.assertTrue(self.get.call_args.args[0].endswith("/v2/agent/test-job"))

    def test_wildcard_uses_agent_with_scoped_prompt(self):
        self.post.return_value = reply({"id": "test-job"})
        self.get.return_value = reply({"status": "completed", "data": {}})
        self.assertEqual(api.extract(["https://example.com/docs/*"], "Summarize", max_credits=100), {})
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["urls"], ["https://example.com/docs"])
        self.assertIn("https://example.com/docs/*", payload["prompt"])
        self.assertNotIn("strictConstrainToURLs", payload)

    def test_agent_requires_approved_cap(self):
        with self.assertRaises(SystemExit):
            api.extract(["https://example.com/*"], "Find info")
        self.post.assert_not_called()

    def test_failed_agent_does_not_report_success(self):
        self.post.return_value = reply({"id": "test-job"})
        self.get.return_value = reply({"status": "failed", "error": "quota"})
        with self.assertRaises(SystemExit):
            api.extract(["https://example.com/*"], "Find info", max_credits=10)
        self.assertEqual(self.stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
