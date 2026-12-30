"""GitHub with the login of the owner. gh keeps the token, setup never sees it."""

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from ..errors import GitHubError, NhctlError
from .base import Blocked, Tools, Uncertain, cleaned

# The version of the REST API that has all settings of a view.
VIEW_API_VERSION = "2026-03-10"
API_VERSION = "2022-11-28"
SCOPES = ("repo", "project")


@dataclass(frozen=True)
class Answer:
    status: int
    headers: Mapping[str, str]
    data: Any


class GitHub:
    """Calls through `gh api`. A repository, board or other thing that is missing is None and no error."""

    def __init__(self, tools: Tools):
        self._tools = tools
        self._user: Optional[Answer] = None
        # Why GitHub did not answer. The steps after that do not try again.
        self._down: Optional[str] = None
        # Answers that are used again while a status or a plan is made. None: ask every time.
        self.kept: Optional[dict] = None

    def call(self, method: str, path: str, body: Any = None, version: str = API_VERSION) -> Answer:
        """One call. GitHubError for a status that is no success. Uncertain when a write was sent and no answer came."""
        reads = method == "GET" or (path == "graphql" and not str(body["query"]).lstrip().startswith("mutation"))
        key = json.dumps([method, path, body])
        if reads and self.kept is not None and key in self.kept:
            return self.kept[key]
        answer = self._call(method, path, body, version)
        if reads and self.kept is not None:
            self.kept[key] = answer
        return answer

    def get(self, path: str) -> Any:
        """The content, or None when there is nothing."""
        try:
            return self.call("GET", path).data
        except GitHubError as exc:
            if exc.status in (404, 410):
                return None
            raise

    def pages(self, path: str) -> list:
        """All entries of a list."""
        found: list = []
        page = 1
        while True:
            mark = "&" if "?" in path else "?"
            data = self.call("GET", f"{path}{mark}per_page=100&page={page}").data
            if not isinstance(data, list):
                raise NhctlError(f"GitHub did not answer with a list: {path}")
            found += data
            if len(data) < 100:
                return found
            page += 1

    def graphql(self, query: str, variables: Mapping[str, Any]) -> Mapping[str, Any]:
        """A query or a mutation. Uncertain when a mutation got no answer."""
        writes = query.lstrip().startswith("mutation")
        try:
            data = self.call("POST", "graphql", {"query": query, "variables": dict(variables)}).data
        except NhctlError as exc:
            if writes and not isinstance(exc, GitHubError):
                self._down = None
                raise Uncertain(f"GitHub gave no answer to a change of the board: {exc}") from None
            raise
        errors = data.get("errors") if isinstance(data, dict) else None
        if errors or not isinstance(data, dict) or not isinstance(data.get("data"), dict):
            text = "; ".join(str(item.get("message", "")) for item in errors or [] if isinstance(item, dict))
            raise NhctlError(f"GitHub refused a query of the board: {cleaned(text) or 'no data'}")
        return data["data"]

    def login(self) -> str:
        return str(self._me().data["login"])

    def scopes(self) -> Optional[list]:
        """The scopes of the login. None when GitHub does not name them, as for a fine-grained token."""
        named = self._me().headers.get("x-oauth-scopes")
        return [scope.strip() for scope in named.split(",") if scope.strip()] if named is not None else None

    def repository(self, name: str) -> Optional[Mapping[str, Any]]:
        """A repository under exactly this name. A renamed one answers under its former name, and does not count."""
        data = self.get(f"repos/{name}")
        return data if data and str(data["full_name"]).lower() == name.lower() else None

    def has_commits(self, name: str, branch: str) -> bool:
        try:
            return bool(self.get(f"repos/{name}/commits?per_page=1&sha={branch}"))
        except GitHubError as exc:
            if exc.status == 409:  # "Git Repository is empty."
                return False
            raise

    def file_blob(self, repository: str, path: str, branch: str) -> Optional[str]:
        data = self.get(f"repos/{repository}/contents/{urllib.parse.quote(path)}?ref={branch}")
        return data.get("sha") if isinstance(data, dict) else None

    def account(self, login: str) -> Mapping[str, Any]:
        """A user or an organization."""
        data = self.get(f"users/{login}")
        if data is None:
            raise Blocked(f"There is no account {login} on GitHub.")
        return data

    def _call(self, method: str, path: str, body: Any, version: str) -> Answer:
        if self._down:
            raise NhctlError(self._down)
        command = ["gh", "api", "--include", "--method", method, path, "-H", "Accept: application/vnd.github+json", "-H", f"X-GitHub-Api-Version: {version}"]
        text = None
        if body is not None:
            command += ["--input", "-"]
            text = json.dumps(body)
        result = self._tools.run(command, text=text)
        answer = _parse(result.out)
        if answer is None:
            reason = cleaned(result.err) or f"exit code {result.code}"
            if method != "GET" and path != "graphql":
                raise Uncertain(f"GitHub gave no answer to {method} {path}: {reason}")
            self._down = f"GitHub did not answer through gh: {reason}"
            raise NhctlError(self._down)
        if answer.status >= 300:
            message = answer.data.get("message") if isinstance(answer.data, dict) else None
            errors = answer.data.get("errors") if isinstance(answer.data, dict) else None
            detail = "; ".join(str(item.get("message") or item.get("code") or "") for item in errors if isinstance(item, dict)) if isinstance(errors, list) else ""
            text = cleaned(" ".join(filter(None, (str(message or ""), detail))))
            raise GitHubError(f"GitHub API {method} {path} failed: HTTP {answer.status} {text}".rstrip(), answer.status)
        return answer

    def _me(self) -> Answer:
        if self._user is None:
            self._user = self.call("GET", "user")
        return self._user


def _parse(text: str) -> Optional[Answer]:
    """The answer in the output of `gh api --include`: status line, headers, an empty line, content."""
    head, _sep, body = text.replace("\r\n", "\n").partition("\n\n")
    lines = head.split("\n")
    found = re.match(r"HTTP/[\d.]+ (\d{3})\b", lines[0])
    if not found:
        return None
    headers = {name.strip().lower(): value.strip() for name, _colon, value in (line.partition(":") for line in lines[1:])}
    try:
        data = json.loads(body) if body.strip() else None
    except ValueError:
        return None
    return Answer(int(found.group(1)), headers, data)
