#!/usr/bin/env python3
"""Live-reload preview for a Tufte report. Python standard library only.

    serve.py report.html [--port 8042] [--no-open]
"""
import argparse
import http.server
import os
import sys
import webbrowser
from functools import partial
from pathlib import Path

RELOAD = b"""<script>
(function () {
  var seen = null, key = "_tufte_scroll", y = sessionStorage.getItem(key);
  if (y) { addEventListener("load", function () { scrollTo(0, +y); }); sessionStorage.removeItem(key); }
  setInterval(function () {
    fetch("/__version", { cache: "no-store" }).then(function (r) { return r.ok ? r.text() : null; }).then(function (v) {
      if (v && seen && v !== seen) { sessionStorage.setItem(key, scrollY); location.reload(); }
      seen = v || seen;
    }).catch(function () {});  // server stopped: leave the page as it is
  }, 700);
})();
</script>"""


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, report, **kwargs):
        self.report = report
        super().__init__(*args, directory=str(report.parent), **kwargs)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/__version":
                stat = self.report.stat()
                return self.reply(f"{stat.st_mtime_ns}-{stat.st_size}".encode(), "text/plain")
            if path == "/":
                return self.reply(self.report.read_bytes().replace(b"</body>", RELOAD + b"</body>"), "text/html; charset=utf-8")
        except FileNotFoundError:  # mid-save
            return self.send_error(503)
        super().do_GET()

    def list_directory(self, path):
        self.send_error(404)

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def make_server(report, port):
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, report=Path(report).resolve()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", type=Path)
    ap.add_argument("--port", type=int, default=int(os.environ.get("TUFTE_PORT", 8042)))
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    if not args.report.is_file():
        sys.exit(f"Not found: {args.report}")
    try:
        server = make_server(args.report, args.port)
    except OSError as e:
        sys.exit(f"Cannot use port {args.port}: {e}. Try --port.")
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Serving {args.report.name} on {url} (Ctrl+C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
