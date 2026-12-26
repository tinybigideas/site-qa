from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

CLEAN_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Example Plumbing Co - Local Plumbers</title>
  <meta name="description" content="Fast, reliable plumbing repairs.">
  <meta property="og:title" content="Example Plumbing Co">
  <meta property="og:description" content="Local plumbers.">
  <meta property="og:image" content="/og.png">
  <link rel="canonical" href="http://127.0.0.1/clean">
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "Plumber",
    "name": "Example Plumbing Co",
    "url": "https://example.com/",
    "telephone": "example-phone",
    "address": {"@type": "PostalAddress", "addressLocality": "Exampletown", "addressCountry": "GB"}
  }
  </script>
</head>
<body>
  <h1>Plumbing repairs</h1>
  <a href="/about">About us</a>
  <a href="#top">Top</a>
  <a href="mailto:hello@example.com">Email</a>
  <img src="/hero.webp" alt="Plumber fixing a sink">
</body>
</html>
"""

BROKEN_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title></title>
  <script type="application/ld+json">{ invalid json</script>
</head>
<body>
  <div style="width: 900px;">Wide fixed container</div>
  <a href="/does-not-exist">Broken link</a>
  <a href="/loop-a">Loop link</a>
  <img src="/photo.jpg">
  <p>REPLACE_BUSINESS_NAME</p>
</body>
</html>
"""

REGRESSED_HTML = CLEAN_HTML.replace(
    '<a href="/about">About us</a>',
    '<a href="/about">About us</a><a href="/missing-page">Oops</a>',
)

PROFESSIONAL_HTML = CLEAN_HTML.replace(
    '"@type": "Plumber"', '"@type": "ProfessionalService"'
).replace('    "telephone": "example-phone",\n', "")


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        routes = {
            "/clean": CLEAN_HTML,
            "/about": "<html><body><h1>About</h1></body></html>",
            "/broken": BROKEN_HTML,
            "/regressed": REGRESSED_HTML,
            "/professional": PROFESSIONAL_HTML,
        }
        if self.path in routes:
            self._send(200, routes[self.path])
        elif self.path == "/redirect":
            self.send_response(301)
            self.send_header("Location", "/clean")
            self.end_headers()
        elif self.path == "/loop-a":
            self.send_response(302)
            self.send_header("Location", "/loop-b")
            self.end_headers()
        elif self.path == "/loop-b":
            self.send_response(302)
            self.send_header("Location", "/loop-a")
            self.end_headers()
        elif self.path == "/server-err":
            self._send(500, "Internal Server Error")
        elif self.path == "/not-found-page":
            self._send(404, "<html><body>missing</body></html>")
        else:
            self._send(404, "Not Found")

    def _send(self, code: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="session")
def local_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()
