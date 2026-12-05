"""SerpApi Google Images adapter; preserves the skill's result shape."""

import json
import mimetypes
import re
from typing import Any, Dict, Optional
from urllib import error, parse, request

API_ENDPOINT = "https://serpapi.com/search.json"
IMAGE_TYPES = {"face", "photo", "clipart", "lineart", "animated"}
CC_FILTERS = {
    "cc_publicdomain": {"publicdomain"},
    "cc_attribute": {"by"},
    "cc_sharealike": {"by-sa", "by-nc-sa"},
    "cc_noncommercial": {"by-nc", "by-nc-sa", "by-nc-nd"},
    "cc_nonderived": {"by-nd", "by-nc-nd"},
}
EXTENSIONS = {"jpg", "gif", "png", "bmp", "svg", "webp", "ico", "raw"}


def extract_host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        parts = parse.urlsplit(url)
        return parts.hostname if parts.scheme in {"http", "https"} else None
    except ValueError:
        return None


def build_request_url(*, api_key: str, query: str, img_type=None,
                      rights=None, safe="active", file_type=None, site=None) -> str:
    if img_type and img_type not in IMAGE_TYPES:
        raise ValueError(f"Unsupported image type: {img_type}. Use a supported image_type.")
    if rights and rights not in CC_FILTERS:
        raise ValueError("Unsupported rights filter: use one documented cc_* value.")
    if file_type and file_type not in EXTENSIONS:
        raise ValueError("Unsupported fileType for image search.")
    if site:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*\.[a-zA-Z]{2,63}", site):
            raise ValueError("siteSearch must be a hostname, e.g. example.org.")
        query = f"{query} site:{site}"
    if file_type:
        query = f"{query} filetype:{file_type}"
    if safe not in {"active", "moderate", "off"}:
        raise ValueError("SafeSearch must be active, moderate or off.")
    params = {"engine": "google_images", "q": query, "api_key": api_key}
    if safe != "moderate":  # When omitted, Google blurs explicit images.
        params["safe"] = safe
    if img_type:
        params["image_type"] = img_type
    if rights:
        params["licenses"] = "cl"
    return f"{API_ENDPOINT}?{parse.urlencode(params)}"


def http_get(url: str) -> Dict[str, Any]:
    """Do not surface request URLs or provider bodies, which may contain secrets."""
    try:
        req = request.Request(url, headers={"Accept": "application/json"})
        with request.urlopen(req, timeout=30) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            payload = resp.read().decode(charset)
        data = json.loads(payload)
    except error.HTTPError as exc:
        hint = {
            401: "check SERPAPI_API_KEY", 403: "check access to Google Images",
            429: "check remaining credits or rate limits",
        }.get(exc.code, "check the request or provider status")
        raise RuntimeError(f"SerpApi returned HTTP {exc.code}: {hint}.") from None
    except (error.URLError, TimeoutError):
        raise RuntimeError("Could not reach SerpApi Google Images.") from None
    except (ValueError, UnicodeError):
        raise RuntimeError("SerpApi returned an invalid response.") from None
    if not isinstance(data, dict):
        raise RuntimeError("SerpApi returned an invalid response.")
    if data.get("error"):
        raise RuntimeError("SerpApi could not complete the search. Check its dashboard for details.")
    return data


def _license_kind(url: str) -> Optional[str]:
    if (extract_host(url) or "") not in {"creativecommons.org", "www.creativecommons.org"}:
        return None
    path = parse.urlsplit(url).path.lower()
    if re.match(r"^/publicdomain/(zero|mark)/", path):
        return "publicdomain"
    match = re.match(r"^/licenses/(by(?:-[a-z]+)*)/", path)
    return match.group(1) if match else None


def _ext(url: str) -> str:
    filename = parse.urlsplit(url).path.rsplit("/", 1)[-1].lower()
    ext = filename.rsplit(".", 1)[-1] if "." in filename else ""
    return "jpg" if ext == "jpeg" else ext


def format_result_item(item: Dict[str, Any]) -> Dict[str, Any]:
    link = item.get("original")
    context = item.get("link")
    mime = mimetypes.guess_type(parse.urlsplit(link).path)[0] if link else None
    return {
        "title": item.get("title"),
        "link": link,
        "displayLink": extract_host(context) or extract_host(link),
        "contextLink": context,
        "mime": mime,
        "byteSize": None,
        "height": item.get("original_height"),
        "width": item.get("original_width"),
        "fileFormat": mime,
        "thumbnailLink": item.get("thumbnail"),
        "host": extract_host(link),
    }


def fetch_images_for_entry(*, entry: Dict[str, Any], api_key: str) -> Dict[str, Any]:
    count = max(1, min(int(entry.get("numResults", 5)), 10))
    rights = entry.get("rights")
    file_type = entry.get("fileType")
    site = entry.get("siteSearch")
    data = http_get(build_request_url(
        api_key=api_key, query=entry["query"], img_type=entry.get("imgType"),
        rights=rights, safe=entry.get("safe", "active"), file_type=file_type, site=site,
    ))
    results = []
    for item in data.get("images_results") or []:
        if not isinstance(item, dict):
            continue
        original, context = item.get("original"), item.get("link")
        original_host, page_host = extract_host(original), extract_host(context)
        if not original_host or not page_host:
            continue
        if site and page_host != site.lower() and not page_host.endswith("." + site.lower()):
            continue
        if file_type and _ext(original) != file_type:
            continue
        # The provider's broad CC filter is not a substitute for a requested exact licence.
        if rights and _license_kind(item.get("license_details_url") or "") not in CC_FILTERS[rights]:
            continue
        results.append(format_result_item(item))
        if len(results) >= count:
            break
    return {"entry": entry, "results": results, "searchInformation": data.get("search_information") or {}}


def fetch_images_simple(query: str, api_key: str, num_results: int = 5) -> Dict[str, Any]:
    from config import create_simple_entry
    return fetch_images_for_entry(entry=create_simple_entry(query, num_results=num_results), api_key=api_key)
