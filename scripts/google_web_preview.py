"""Serve the built web app on its registered localhost origin, proxying the local API.

Run from the repository root: python scripts/google_web_preview.py
The API must already be running on port 8080. No credentials are injected by this script.
"""
from functools import partial
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1] / "frontend/build/web"
API = os.environ.get("ONESHOT_PREVIEW_API", "http://127.0.0.1:8080")


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        self.proxy()

    def do_GET(self):
        if self.path.startswith("/v1/") or self.path in {"/health", "/ready"}:
            self.proxy()
        else:
            super().do_GET()

    def proxy(self):
        if not (self.path.startswith("/v1/") or self.path in {"/health", "/ready"}):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length > 20 * 1024 * 1024:
            self.send_error(413)
            return
        headers = {key: value for key, value in self.headers.items()
                   if key.lower() not in {"host", "connection", "content-length", "accept-encoding"}}
        request = Request(API + self.path,
                          data=self.rfile.read(length) if self.command == "POST" else None,
                          headers=headers, method=self.command)
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as error:
            response = error
        except URLError:
            self.send_error(502, "Local API unavailable")
            return
        with response:
            body = response.read()
            self.send_response(response.code)
            for key, value in response.headers.items():
                if key.lower() not in {"connection", "transfer-encoding", "content-length"}:
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, format, *args):
        # Do not record query strings, headers, or authentication material.
        pass


if __name__ == "__main__":
    if not (ROOT / "index.html").is_file():
        raise SystemExit("Run flutter build web in frontend first.")
    print("Google login preview: http://localhost:8183", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8183), partial(Handler, directory=str(ROOT))).serve_forever()
