"""The installation token of the App and the REST calls, with a test key and a fake transport instead of the real key and network."""

from __future__ import annotations

import base64
import http.server
import json
import os
import subprocess
import threading
import unittest
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import config
from nhctl.errors import NhctlError, GitHubError
from nhctl.github import AppAuth, GitHubRest, HttpResponse, load_app_key, urllib_transport

SECRET = "ghs_TESTTOKEN_should_never_leak"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def b64decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


class FakeTransport:
    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []

    def __call__(self, method, url, headers, data):
        self.calls.append((method, url, dict(headers), data))
        if url.endswith("/access_tokens"):
            return HttpResponse(201, {}, json.dumps({"token": SECRET, "expires_at": "2099-01-01T00:00:00Z"}).encode())
        for (route_method, fragment), response in self.routes.items():
            if method == route_method and fragment in url:
                return response(url) if callable(response) else response
        return HttpResponse(404, {}, b'{"message": "Not Found"}')


class AppAuthTest(unittest.TestCase):
    def test_jwt_is_signed_rs256_for_app(self):
        transport = FakeTransport()
        auth = AppAuth(transport=transport, key_loader=lambda: KEY, clock=lambda: 1_000_000)
        auth.token()
        method, url, headers, _data = transport.calls[0]
        self.assertEqual(method, "POST")
        self.assertTrue(url.endswith(f"/app/installations/{config.INSTALLATION_ID}/access_tokens"))
        jwt = headers["Authorization"].split(" ", 1)[1]
        header, payload, signature = jwt.split(".")
        self.assertEqual(json.loads(b64decode(header)), {"alg": "RS256", "typ": "JWT"})
        claims = json.loads(b64decode(payload))
        self.assertEqual(claims["iss"], config.APP_ID)
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)
        KEY.public_key().verify(b64decode(signature), f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())

    def test_token_cached_in_memory_and_refreshed_near_expiry(self):
        now = [1_000_000.0]
        transport = FakeTransport()
        auth = AppAuth(transport=transport, key_loader=lambda: KEY, clock=lambda: now[0])
        auth._AppAuth__expires_at = 0  # none at first
        first = auth.token()
        second = auth.token()
        self.assertEqual(first, second)
        self.assertEqual(len(transport.calls), 1)
        now[0] = 4_070_908_800 - 10  # just before 2099-01-01
        auth.token()
        self.assertEqual(len(transport.calls), 2)

    def test_token_not_exposed(self):
        auth = AppAuth(transport=FakeTransport(), key_loader=lambda: KEY)
        auth.token()
        self.assertNotIn(SECRET, repr(auth))
        self.assertNotIn(SECRET, str(vars(auth).get("_token", "")))
        self.assertNotIn(SECRET, json.dumps(dict(os.environ)))
        rest = GitHubRest(auth, transport=FakeTransport())
        self.assertNotIn(SECRET, repr(rest))

    def test_mint_failure_message_has_no_secrets(self):
        def transport(method, url, headers, data):
            return HttpResponse(401, {}, b'{"message": "A JSON web token could not be decoded"}')

        auth = AppAuth(transport=transport, key_loader=lambda: KEY)
        with self.assertRaises(NhctlError) as caught:
            auth.token()
        message = str(caught.exception)
        self.assertIn("HTTP 401", message)
        self.assertNotIn("eyJ", message)

    def test_rest_error_message_has_no_token(self):
        transport = FakeTransport()
        rest = GitHubRest(AppAuth(transport=transport, key_loader=lambda: KEY), transport=transport)
        with self.assertRaises(NhctlError) as caught:
            rest.get_issue(99)
        message = str(caught.exception)
        self.assertIn("404", message)
        self.assertIn("/issues/99", message)
        self.assertNotIn(SECRET, message)
        method, _url, headers, _data = transport.calls[-1]
        self.assertEqual(headers["Authorization"], f"token {SECRET}")


class RedirectTest(unittest.TestCase):
    """Redirects are not followed. The old number of a transferred issue and a renamed repository answer like that."""

    def setUp(self):
        seen = self.seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self):
                seen.append((self.command, self.path))
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                moved = self.path.startswith("/moved/")
                body = b'{"number": 1, "id": 1}' if not moved else b'{"message": "Moved Permanently"}'
                self.send_response(int(self.path.rsplit("/", 1)[1]) if moved else 200)
                if moved:
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/target")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _answer

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def test_no_method_follows_a_redirect(self):
        for method in ("GET", "POST", "PATCH", "PUT", "DELETE"):
            for status in (301, 302, 303, 307, 308):
                with self.subTest(method=method, status=status):
                    self.seen.clear()
                    data = None if method == "GET" else b"{}"
                    response = urllib_transport(method, f"{self.base}/moved/{status}", {}, data)
                    self.assertEqual(response.status, status)
                    self.assertEqual(self.seen, [(method, f"/moved/{status}")])

    def test_redirect_is_a_failure(self):
        transport = FakeTransport({(method, "/issues/7"): HttpResponse(301, {}, b'{"message": "Moved Permanently"}') for method in ("GET", "POST", "PATCH")})
        rest = GitHubRest(AppAuth(transport=transport, key_loader=lambda: KEY), transport=transport)
        for name, call in (("get", lambda: rest.get_issue(7)), ("list", lambda: rest.list_comments(7)),
                           ("comment", lambda: rest.create_comment(7, "Text")), ("update", lambda: rest.update_issue(7, state="closed"))):
            with self.subTest(name), self.assertRaises(GitHubError) as caught:
                call()
            self.assertEqual(caught.exception.status, 301)
            self.assertIn("HTTP 301", str(caught.exception))


class KeychainTest(unittest.TestCase):
    def test_key_is_asked_from_the_system_command(self):
        """An executable of the same name on PATH is never asked."""
        failed = subprocess.CompletedProcess(args=[], returncode=44, stdout="", stderr="")
        with mock.patch("nhctl.github.subprocess.run", return_value=failed) as run, self.assertRaises(NhctlError):
            load_app_key()
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/security")

    def test_missing_key(self):
        failed = subprocess.CompletedProcess(args=[], returncode=44, stdout="", stderr="not found")
        with mock.patch("nhctl.github.subprocess.run", return_value=failed):
            with self.assertRaises(NhctlError) as caught:
                load_app_key()
        self.assertIn("44", str(caught.exception))

    def test_bad_key_content_not_echoed(self):
        garbage = "bm90LWEta2V5LXNlY3JldC12YWx1ZQ=="
        result = subprocess.CompletedProcess(args=[], returncode=0, stdout=garbage + "\n", stderr="")
        with mock.patch("nhctl.github.subprocess.run", return_value=result):
            with self.assertRaises(NhctlError) as caught:
                load_app_key()
        self.assertNotIn(garbage, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)


class RestTest(unittest.TestCase):
    def test_pagination_and_pull_requests_skipped(self):
        page1 = [{"number": 3, "title": "a", "state": "open", "labels": [{"name": "status:open"}]},
                 {"number": 2, "title": "pr", "state": "open", "labels": [], "pull_request": {"url": "x"}}]
        page2 = [{"number": 1, "title": "b", "state": "closed", "state_reason": "not_planned", "labels": []}]

        def issues(url):
            if "page=2" in url:
                return HttpResponse(200, {}, json.dumps(page2).encode())
            return HttpResponse(200, {"Link": '<https://api.github.com/repositories/1/issues?page=2>; rel="next"'}, json.dumps(page1).encode())

        transport = FakeTransport({("GET", "/issues"): issues})
        rest = GitHubRest(AppAuth(transport=transport, key_loader=lambda: KEY), transport=transport)
        result = rest.list_issues(state="all")
        self.assertEqual([issue.number for issue in result], [3, 1])
        self.assertEqual(result[0].labels, ["status:open"])
        self.assertEqual(result[1].state_reason, "not_planned")

    def test_get_issue_rejects_pull_request(self):
        pr = HttpResponse(200, {}, json.dumps({"number": 5, "pull_request": {}}).encode())
        transport = FakeTransport({("GET", "/issues/5"): pr})
        rest = GitHubRest(AppAuth(transport=transport, key_loader=lambda: KEY), transport=transport)
        with self.assertRaises(NhctlError):
            rest.get_issue(5)

    def test_writes_send_json(self):
        created = HttpResponse(201, {}, json.dumps({"id": 1, "body": "x", "user": {"login": config.APP_BOT_LOGIN}}).encode())
        transport = FakeTransport({("POST", "/issues/7/comments"): created})
        rest = GitHubRest(AppAuth(transport=transport, key_loader=lambda: KEY), transport=transport)
        comment = rest.create_comment(7, "Text")
        self.assertEqual(comment.author, config.APP_BOT_LOGIN)
        _method, url, headers, data = transport.calls[-1]
        self.assertIn(f"/repos/{config.REPO_FULL_NAME}/issues/7/comments", url)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(json.loads(data), {"body": "Text"})


if __name__ == "__main__":
    unittest.main()
