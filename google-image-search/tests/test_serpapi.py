import io
import json
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch
from urllib import error, parse

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import api
from config import resolve_credentials

ITEM = {
    "title": "Field recording microphone",
    "link": "https://example.org/article",
    "original": "https://media.example.org/image.jpg",
    "thumbnail": "https://example.org/thumb.png",
    "original_height": 900,
    "original_width": 1200,
    "license_details_url": "https://creativecommons.org/licenses/by/4.0/",
}


class SerpApiTest(unittest.TestCase):
    def test_request_filters(self):
        url = api.build_request_url(
            api_key="fixture-key", query="field microphone", safe="active",
            img_type="photo", rights="cc_attribute", file_type="jpg", site="example.org",
        )
        self.assertEqual(parse.urlsplit(url).netloc, "serpapi.com")
        self.assertEqual(parse.parse_qs(parse.urlsplit(url).query), {
            "engine": ["google_images"], "q": ["field microphone site:example.org filetype:jpg"],
            "api_key": ["fixture-key"], "safe": ["active"], "image_type": ["photo"], "licenses": ["cl"],
        })

    @patch.object(api, "http_get")
    def test_mapping_and_fail_closed_rights(self, get):
        get.return_value = {"images_results": [
            dict(ITEM, license_details_url=None),
            dict(ITEM, license_details_url="https://creativecommons.org/licenses/by-nc/4.0/"),
            dict(ITEM, link="https://example.org.fake.org/wrong"),
            ITEM,
        ]}
        bundle = api.fetch_images_for_entry(
            entry={"query": "mic", "rights": "cc_attribute", "siteSearch": "example.org",
                   "fileType": "jpg", "numResults": 10},
            api_key="fixture-key",
        )
        self.assertEqual(len(bundle["results"]), 1)
        self.assertEqual(bundle["results"][0], {
            "title": ITEM["title"], "link": ITEM["original"], "displayLink": "example.org",
            "contextLink": ITEM["link"], "mime": "image/jpeg", "byteSize": None,
            "height": 900, "width": 1200, "fileFormat": "image/jpeg",
            "thumbnailLink": ITEM["thumbnail"], "host": "media.example.org",
        })

    def test_legacy_key_is_not_reused(self):
        with patch.dict(os.environ, {"GOOGLE_CUSTOM_SEARCH_API_KEY": "legacy"}, clear=True):
            self.assertEqual(resolve_credentials(env_file=Path("/not-a-file"))["api_key"], "")

    def test_http_does_not_log_key_or_raw_body(self):
        url = api.build_request_url(api_key="secret", query="private notes")
        with patch.object(api.request, "urlopen", side_effect=error.HTTPError(url,401,"secret",None,None)):
            with self.assertRaises(RuntimeError) as exc:
                api.http_get(url)
        self.assertNotIn("secret", str(exc.exception))
        self.assertNotIn("private", str(exc.exception))

    def test_existing_cli_urls_only(self):
        with patch.object(api, "http_get", return_value={"images_results": [ITEM]}), \
             patch.object(sys, "argv", ["google_image_search.py", "--query", "field microphone",
                 "--urls-only", "--no-llm-select", "--api-key", "fixture-key"]), \
             patch("sys.stdout", new_callable=io.StringIO) as stdout:
            runpy.run_path(str(SCRIPTS / "google_image_search.py"), run_name="__main__")
        self.assertIn(ITEM["original"], stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
