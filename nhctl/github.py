"""Authentication as a GitHub App, and REST calls.

The private key of the App is read from the macOS Keychain only while a command runs, and the installation token stays in the
memory of this process. The token never goes to output, logs, files, environment variables or child processes. An error
message holds the HTTP status and GitHub's own message, nothing else.
"""

from __future__ import annotations

import base64
import binascii
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, Optional

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from . import config
from .errors import NhctlError, GitHubError

# A new token is issued when the current one expires within this many seconds.
TOKEN_REFRESH_MARGIN = 300
USER_AGENT = "nhctl"
# A fixed path, so that no other program of that name on PATH is asked for the key.
SECURITY = "/usr/bin/security"


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        if not self.body:
            return None
        try:
            return json.loads(self.body)
        except ValueError:
            return None


@dataclass
class Issue:
    number: int
    node_id: str
    title: str
    state: str
    state_reason: Optional[str]
    labels: list
    body: str
    url: str
    author: str
    assignees: list = field(default_factory=list)
    closed_by: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""
    closed_at: Optional[str] = None
    # The database ID, which the dependency API calls issue_id.
    id: int = 0
    # The repository of the issue (owner/name). A dependency can point to an issue in another repository.
    repository: str = ""

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "Issue":
        closed_by = data.get("closed_by") or {}
        return cls(
            number=int(data["number"]),
            node_id=str(data.get("node_id") or ""),
            title=str(data.get("title") or ""),
            state=str(data.get("state") or ""),
            state_reason=data.get("state_reason"),
            labels=[label["name"] if isinstance(label, dict) else str(label) for label in data.get("labels") or []],
            body=str(data.get("body") or ""),
            url=str(data.get("html_url") or ""),
            author=str((data.get("user") or {}).get("login") or ""),
            assignees=[item.get("login", "") for item in data.get("assignees") or []],
            closed_by=closed_by.get("login"),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            closed_at=data.get("closed_at"),
            id=int(data.get("id") or 0),
            repository=_repository_of(data),
        )


@dataclass
class Comment:
    id: int
    author: str
    body: str
    created_at: str
    url: str
    # The issue that the comment belongs to. Used with the list of all comments in the repository.
    issue_number: Optional[int] = None
    updated_at: str = ""

    @property
    def version(self) -> str:
        """When the comment was last edited. Defaults to created_at if it has never been edited."""
        return self.updated_at or self.created_at

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> "Comment":
        issue_url = str(data.get("issue_url") or "")
        tail = issue_url.rsplit("/", 1)[-1]
        return cls(
            id=int(data["id"]),
            author=str((data.get("user") or {}).get("login") or ""),
            body=str(data.get("body") or ""),
            created_at=str(data.get("created_at") or ""),
            url=str(data.get("html_url") or ""),
            issue_number=int(tail) if tail.isdigit() else None,
            updated_at=str(data.get("updated_at") or ""),
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Returns a redirect (3xx) as it is instead of following it.

    The old number of a transferred issue and a renamed repository answer like that. Following it would turn a POST into a
    GET, and the command would report success without having written anything.
    """

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)

Transport = Callable[[str, str, Mapping[str, str], Optional[bytes]], HttpResponse]


def urllib_transport(method: str, url: str, headers: Mapping[str, str], data: Optional[bytes]) -> HttpResponse:
    """The real network call. Tests pass a fake with the same signature."""
    request = urllib.request.Request(url, data=data, method=method, headers=dict(headers))
    try:
        with _OPENER.open(request, timeout=30) as response:
            return HttpResponse(response.status, dict(response.headers.items()), response.read())
    except urllib.error.HTTPError as exc:
        with exc:
            body = exc.read() if exc.fp else b""
            return HttpResponse(exc.code, dict((exc.headers or {}).items()), body)
    except urllib.error.URLError as exc:
        raise NhctlError(f"Could not connect to GitHub: {exc.reason}") from None


def load_app_key() -> Any:
    """Reads the private key of the App (PEM in base64) from the Keychain. No error message holds any of it."""
    try:
        result = subprocess.run(
            [
                SECURITY,
                "find-generic-password",
                "-a",
                config.KEYCHAIN_ACCOUNT,
                "-s",
                config.KEYCHAIN_SERVICE,
                "-w",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        raise NhctlError("Could not run the macOS command security.") from None
    if result.returncode != 0:
        raise NhctlError(
            f"Could not read the App key ({config.KEYCHAIN_SERVICE}) from the Keychain (exit code {result.returncode})."
        )
    return parse_app_key(result.stdout)


def parse_app_key(stored: str) -> Any:
    """The private key from the text in the Keychain. No error message holds any of it."""
    try:
        pem = base64.b64decode(stored.strip(), validate=True)
        return serialization.load_pem_private_key(pem, password=None)
    except (binascii.Error, ValueError, TypeError):
        raise NhctlError("The App key in the Keychain has the wrong format. It must be a PEM file encoded in base64.") from None


def app_jwt(app_id: str, key: Any, now: float) -> str:
    """The token with which the App itself asks GitHub, for the next nine minutes. It needs no installation."""
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = _b64url(json.dumps({"iat": int(now) - 60, "exp": int(now) + 540, "iss": app_id}).encode())
    signature = key.sign(f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64url(signature)}"


def api_headers(authorization: str = "") -> dict:
    return {
        **({"Authorization": authorization} if authorization else {}),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }


def describe(response: HttpResponse) -> str:
    """What went wrong: the status code and GitHub's message, nothing else."""
    data = response.json()
    message = data.get("message") if isinstance(data, dict) else None
    hint = " (moved: the issue may have been transferred or the repository renamed)" if 300 <= response.status < 400 else ""
    return f"HTTP {response.status}" + (f" {message}" if message else "") + hint


class AppAuth:
    """Issues installation tokens with a JWT of the App and keeps them in memory only."""

    def __init__(
        self,
        transport: Transport = urllib_transport,
        key_loader: Callable[[], Any] = load_app_key,
        clock: Callable[[], float] = time.time,
        app_id: Optional[str] = None,
        installation_id: Optional[str] = None,
    ):
        self._transport = transport
        self._key_loader = key_loader
        self._clock = clock
        self._app_id = app_id or config.APP_ID
        self._installation_id = installation_id or config.INSTALLATION_ID
        self._key: Any = None
        self.__token: Optional[str] = None
        self.__expires_at = 0.0

    def __repr__(self) -> str:
        return "AppAuth(<redacted>)"

    def token(self) -> str:
        """A valid installation token. A new one is issued when there is none or it expires soon."""
        if self.__token is None or self.__expires_at - self._clock() < TOKEN_REFRESH_MARGIN:
            self._mint()
        assert self.__token is not None
        return self.__token

    def _jwt(self) -> str:
        if self._key is None:
            self._key = self._key_loader()
        return app_jwt(self._app_id, self._key, self._clock())

    def _mint(self) -> None:
        path = f"/app/installations/{self._installation_id}/access_tokens"
        response = self._transport(
            "POST",
            config.API_URL + path,
            api_headers(f"Bearer {self._jwt()}"),
            None,
        )
        data = response.json()
        if response.status != 201 or not isinstance(data, dict) or "token" not in data:
            raise NhctlError(f"Could not get an installation token for the App: {describe(response)}")
        self.__token = str(data["token"])
        self.__expires_at = _parse_time(data.get("expires_at")) or self._clock() + 3000


class GitHubRest:
    """REST calls to the issue repository. The installation token of the App is the only way it authenticates."""

    def __init__(self, auth: AppAuth, transport: Transport = urllib_transport, repo: Optional[str] = None):
        self._auth = auth
        self._transport = transport
        self._repo = repo or config.REPO_FULL_NAME

    def __repr__(self) -> str:
        return f"GitHubRest({self._repo})"

    def request(self, method: str, path: str, body: Any = None, params: Optional[Mapping[str, Any]] = None) -> Any:
        response = self._send(method, self._url(path, params), body)
        return response.json()

    def paginate(self, path: str, params: Optional[Mapping[str, Any]] = None, limit: Optional[int] = None) -> list:
        url: Optional[str] = self._url(path, dict(params or {}, per_page=100))
        results: list = []
        while url:
            response = self._send("GET", url, None)
            page = response.json() or []
            if not isinstance(page, list):
                raise NhctlError(f"GitHub did not answer with a list: GET {path}")
            results.extend(page)
            if limit is not None and len(results) >= limit:
                return results[:limit]
            url = _next_link(response.headers)
        return results

    def get_issue(self, number: int) -> Issue:
        data = self.request("GET", f"/repos/{self._repo}/issues/{number}")
        if not isinstance(data, dict) or "number" not in data:
            raise NhctlError(f"Could not read issue #{number}.")
        if "pull_request" in data:
            raise NhctlError(f"#{number} is a pull request, not an issue.")
        return Issue.from_api(data)

    def list_issues(
        self,
        state: str = "all",
        labels: Iterable[str] = (),
        limit: Optional[int] = None,
    ) -> list[Issue]:
        params: dict[str, Any] = {"state": state, "sort": "created", "direction": "desc"}
        label_list = list(labels)
        if label_list:
            params["labels"] = ",".join(label_list)
        issues = []
        for data in self.paginate(f"/repos/{self._repo}/issues", params):
            if "pull_request" in data:
                continue
            issues.append(Issue.from_api(data))
            if limit is not None and len(issues) >= limit:
                break
        return issues

    def create_issue(self, title: str, body: str, labels: list, assignees: list) -> Issue:
        payload: dict[str, Any] = {"title": title, "body": body, "labels": labels}
        if assignees:
            payload["assignees"] = assignees
        data = self.request("POST", f"/repos/{self._repo}/issues", payload)
        return Issue.from_api(data)

    def update_issue(self, number: int, **fields: Any) -> Issue:
        data = self.request("PATCH", f"/repos/{self._repo}/issues/{number}", fields)
        return Issue.from_api(data)

    def set_labels(self, number: int, labels: list) -> None:
        self.request("PUT", f"/repos/{self._repo}/issues/{number}/labels", {"labels": labels})

    def list_comments(self, number: int) -> list[Comment]:
        return [Comment.from_api(item) for item in self.paginate(f"/repos/{self._repo}/issues/{number}/comments")]

    def get_comment(self, comment_id: int) -> Mapping[str, Any]:
        data = self.request("GET", f"/repos/{self._repo}/issues/comments/{comment_id}")
        if not isinstance(data, dict):
            raise NhctlError(f"Could not read comment {comment_id}.")
        return data

    def list_events(self, number: int) -> list:
        """The events of an issue (labeled, unlabeled, closed and so on). They hold the history of its labels."""
        return self.paginate(f"/repos/{self._repo}/issues/{number}/events")

    def create_comment(self, number: int, body: str) -> Comment:
        data = self.request("POST", f"/repos/{self._repo}/issues/{number}/comments", {"body": body})
        return Comment.from_api(data)

    def list_repo_comments(self) -> list[Comment]:
        """Every comment in the repository, those on pull requests included. issue_number says where each one belongs."""
        return [Comment.from_api(item) for item in self.paginate(f"/repos/{self._repo}/issues/comments")]

    def list_dependencies(self, number: int, kind: str) -> list[Issue]:
        """kind is blocked_by (issues that block this one) or blocking (issues that this one blocks)."""
        if kind not in ("blocked_by", "blocking"):
            raise ValueError(kind)
        return [Issue.from_api(item) for item in self.paginate(f"/repos/{self._repo}/issues/{number}/dependencies/{kind}")]

    def add_blocked_by(self, number: int, issue_id: int) -> None:
        self.request("POST", f"/repos/{self._repo}/issues/{number}/dependencies/blocked_by", {"issue_id": issue_id})

    def remove_blocked_by(self, number: int, issue_id: int) -> None:
        self.request("DELETE", f"/repos/{self._repo}/issues/{number}/dependencies/blocked_by/{issue_id}")

    def _url(self, path: str, params: Optional[Mapping[str, Any]] = None) -> str:
        url = config.API_URL + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return url

    def _send(self, method: str, url: str, body: Any) -> HttpResponse:
        data = json.dumps(body).encode() if body is not None else None
        headers = api_headers(f"token {self._auth.token()}")
        if data is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport(method, url, headers, data)
        if response.status >= 300:
            path = urllib.parse.urlsplit(url).path
            raise GitHubError(f"GitHub API {method} {path} failed: {describe(response)}", response.status)
        return response


def _repository_of(data: Mapping[str, Any]) -> str:
    """owner/name out of repository_url (https://api.github.com/repos/owner/name)."""
    url = str(data.get("repository_url") or "")
    marker = "/repos/"
    return url.split(marker, 1)[1] if marker in url else ""


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _next_link(headers: Mapping[str, str]) -> Optional[str]:
    link = None
    for key, value in headers.items():
        if key.lower() == "link":
            link = value
    if not link:
        return None
    for part in link.split(","):
        section = part.split(";")
        if len(section) < 2:
            continue
        if any(item.strip() == 'rel="next"' for item in section[1:]):
            return section[0].strip().strip("<>")
    return None


def _parse_time(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
