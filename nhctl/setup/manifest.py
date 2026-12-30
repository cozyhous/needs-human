"""A small server on this Mac for the way in which GitHub makes an App from a manifest.

GitHub wants the values of the new App in a form that the browser of the owner sends, and sends the browser back to an address with a
code. With that code the private key is fetched once. So the address is a secret until then, and it stays in the history of the browser:

- The server listens on 127.0.0.1 only, on a free port, for one answer and at most the given time. Its pages are below a random path and
  are given only to requests with its own Host header.
- The answer has to have the random `state` of the form. It is taken once, and the browser goes on at once to a page without a query.
- There is no access log, and all pages are fixed texts.
"""

from __future__ import annotations

import hmac
import html
import http.server
import json
import re
import secrets
import threading
import urllib.parse
from typing import Any, Callable, Mapping, Optional

# Seconds that a browser gets to fetch the last page.
_LAST_PAGE = 5.0
# Seconds after which a connection without a request is closed. Browsers open some in advance.
_IDLE = 5.0
_CODE_RE = re.compile(r"[A-Za-z0-9_-]{1,200}")

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>needs-human</title>
<style>body {{ font: 16px/1.5 -apple-system, sans-serif; max-width: 40em; margin: 4em auto; padding: 0 1em }} button {{ font: inherit; padding: .5em 1em }}</style>
</head><body><h1>needs-human</h1>
{body}
</body></html>
"""
_DO_NOT_COPY = "<p>Do not copy the address of this page and do not paste it into a chat. Look at the terminal: it says how to go on.</p>"
_READY = "<p>The App is ready, and its key is in the Keychain. Go back to the terminal. You can close this page.</p>"
_FAILED = "<p>That did not work to the end.</p>" + _DO_NOT_COPY
_WAITING = "<p>Still working. Look at the terminal.</p>"
_WRONG = "<p>This answer does not belong to the App that is being made here.</p>" + _DO_NOT_COPY
_TAKEN = "<p>No answer is taken any more.</p>" + _DO_NOT_COPY
_NOTHING = "<p>There is nothing here.</p>"
_START = """<p>This makes a GitHub App for the issue repository <b>{repository}</b>. GitHub shows its name, which you can change, and asks for your yes.</p>
<form action="{action}" method="post"><input type="hidden" name="manifest" value="{manifest}"><button>Go on to GitHub</button></form>"""


class LocalServer:
    """`url` is the page to open. `wait` gives the code. `finish` tells the browser how it ended."""

    def __init__(self, action: str, repository: str, manifest: Callable[[str], Mapping[str, Any]]):
        """action: the page of GitHub for a new App. manifest: gives the values of the App for the address to come back to."""
        self._path = f"/{secrets.token_urlsafe(24)}/"
        self._state = secrets.token_urlsafe(32)
        self._lock = threading.Lock()
        self._code: Optional[str] = None
        self._closed = False
        self._good = False
        self._came, self._ended, self._shown = threading.Event(), threading.Event(), threading.Event()
        self._server = _Server(("127.0.0.1", 0), _handler(self))
        self.host = f"127.0.0.1:{self._server.server_address[1]}"
        self.url = f"http://{self.host}{self._path}"
        self._start = _START.format(repository=html.escape(repository), action=html.escape(f"{action}?state={self._state}"),
                                    manifest=html.escape(json.dumps(manifest(f"{self.url}created"))))
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)

    def __repr__(self) -> str:
        return f"LocalServer({self.host})"

    def __enter__(self) -> "LocalServer":
        self._thread.start()
        return self

    def __exit__(self, *_reason: Any) -> None:
        self.finish(False)
        self._server.shutdown()
        self._server.server_close()

    def wait(self, seconds: float) -> Optional[str]:
        """The code that GitHub gave the browser, or None when nobody came back in time. After that no answer is taken any more."""
        self._came.wait(seconds)
        with self._lock:
            self._closed = True
            code, self._code = self._code, None
        return code

    def finish(self, good: bool) -> None:
        """Shows the last page. Only the first call counts."""
        if self._ended.is_set():
            return
        self._good = good
        self._ended.set()
        if self._came.is_set():
            self._shown.wait(_LAST_PAGE)

    def answer(self, host: list, target: str) -> tuple:
        """(status, body, address to go on to) for a GET request."""
        path, _sep, query = target.partition("?")
        if host != [self.host] or not path.startswith(self._path):
            return 404, _NOTHING, None
        name = path[len(self._path):]
        if name == "" and not query:
            return 200, self._start, None
        if name == "created":
            return self._take(query)
        if name == "end" and not query:
            if not self._ended.wait(60):
                return 200, _WAITING, None
            return 200, _READY if self._good else _FAILED, None
        return 404, _NOTHING, None

    def seen(self, target: str) -> None:
        """The answer to this request is on its way to the browser."""
        if target == f"{self._path}end" and self._ended.is_set():
            self._shown.set()

    def _take(self, query: str) -> tuple:
        given = urllib.parse.parse_qs(query, keep_blank_values=True)
        code, state = given.get("code", []), given.get("state", [])
        if len(state) != 1 or not hmac.compare_digest(state[0].encode(), self._state.encode()) or len(code) != 1 or not _CODE_RE.fullmatch(code[0]):
            return 400, _WRONG, None
        with self._lock:
            if self._closed or self._came.is_set():
                return 410, _TAKEN, None
            self._code = code[0]
            self._came.set()
        return 303, "", f"{self._path}end"


class _Server(http.server.ThreadingHTTPServer):
    # The last page is sent before the command ends.
    daemon_threads = False

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Nothing: the text of an error may have the address in it."""


def _handler(server: LocalServer) -> type:
    class Handler(http.server.BaseHTTPRequestHandler):
        timeout = _IDLE

        def do_GET(self) -> None:
            status, body, further = server.answer(self.headers.get_all("Host") or [], self.path)
            self._send(status, body, further)
            server.seen(self.path)

        def send_error(self, code: int, message: Optional[str] = None, explain: Optional[str] = None) -> None:
            """For everything that is no GET request. The usual text would repeat a part of the request."""
            self._send(404, _NOTHING, None)

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def version_string(self) -> str:
            return "needs-human"

        def _send(self, status: int, body: str, further: Optional[str]) -> None:
            data = _PAGE.format(body=body).encode()
            self.close_connection = True
            self.send_response(status)
            if further:
                self.send_header("Location", further)
            for name, value in (
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(data))),
                ("Connection", "close"),
                ("Cache-Control", "no-store"),
                ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'"),
                ("X-Content-Type-Options", "nosniff"),
            ):
                self.send_header(name, value)
            if status != 200 or b"<form" not in data:
                # Not on the first page: its form goes to GitHub with an origin, the usual way.
                self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

    return Handler
