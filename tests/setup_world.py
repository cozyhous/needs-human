"""A GitHub account, an Orca and a Mac in memory for the tests of `nhctl setup`. Nothing leaves the temporary folder.

git is real. The repository on GitHub is a bare one in the temporary folder: `World` sends `git push origin` and `git ls-remote origin` there, but only
when every address of origin is the repository of the instance. git itself may only use local files (GIT_ALLOW_PROTOCOL).

Every write is counted and goes into `journal`. `stop` ends the run at one of them, like a computer that is turned off.
"""

from __future__ import annotations

import atexit
import base64
import copy
import html
import http.client
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from unittest import mock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import tests  # noqa: F401 - prepares the test environment before nhctl is imported
from nhctl import cli, config
from nhctl.errors import NhctlError
from nhctl.github import HttpResponse
from nhctl.setup import board, run
from nhctl.setup.base import Result, Tools

from tests.setup_orca import HOOK_EVENTS, OrcaWorld

OWNER = "alice"
REPOSITORY = "alice/inbox"
BEFORE, AFTER, LOST, LATE = "before", "after", "lost", "late"
_GIT_WRITES = ("init", "add", "commit", "push")


class Killed(BaseException):
    """The computer was turned off at this point."""


class World(OrcaWorld):
    def __init__(self, base: Path):
        self.base = base
        self.home = base / "home"
        self.folder = self.home / "inbox"
        self.journal: list = []
        self.sleeps = 0
        self.time = datetime(2030, 1, 31, 9, 0, tzinfo=timezone.utc)
        # The number of the write at which something happens, and what.
        self.stop: Optional[tuple] = None
        self.writes = 0
        self.login = OWNER
        self.scopes = "gist, project, repo, workflow"
        self.accounts = {OWNER: account(OWNER, 1001), "example-org": account("example-org", 1002, "Organization")}
        self.repositories: dict = {}
        self.boards: dict = {}
        self.programs = {"gh": "/fake/gh", "orca": "/fake/orca", "nhctl": str(self.home / ".local/bin/nhctl")}
        self.reachable = True
        # Runs before the read or write with this text in its command, once.
        self.meanwhile: list = []
        self._late: list = []
        # Apps on GitHub, and the codes for which GitHub gives one of them once.
        self.apps: dict = {}
        self.codes: dict = {}
        self.installations: list = []
        self.tokens: dict = {}
        # (account, service) -> text. `security` answers with an error although it has stored something, or stores nothing.
        self.keychain: dict = {}
        self.security = "works"
        self.terminal = True
        self.browser: Callable[[str], None] = self.make_app
        # Every page of the local server, every command with its arguments, and everything that nobody may see.
        self.pages: list = []
        self.commands: list = []
        self.secrets: set = set()
        # The last number that was given out.
        self.last = {"id": 5000, "mark": 0, "key": 0}
        # Orca: whether it answers, what can start an automation, and what `automations show` says about --results-to chat.
        self.running = True
        self.event_options = copy.deepcopy(HOOK_EVENTS)
        self.results_line = "the bot's Chat"
        self.start()
        (self.home / ".local" / "bin").mkdir(parents=True)
        (self.home / ".local" / "bin" / "nhctl").symlink_to(config.TOOL_DIR / "bin" / "nhctl")
        (self.home / ".gitconfig").write_text("[user]\n\tname = Alice\n\temail = alice@example.com\n", encoding="utf-8")

    def number(self, kind: str = "id") -> int:
        self.last[kind] += 1
        return self.last[kind]

    # What other people do.

    def add_repository(self, name: str = REPOSITORY, **more: Any) -> dict:
        number = self.number()
        bare = self.base / f"github-{number}.git"
        subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(bare)], check=True)
        found = {"id": number, "node_id": f"R_{number}", "full_name": name, "name": name.split("/")[1], "owner": self.accounts.get(name.split("/")[0]), "private": True, "description": None, "created_at": "2030-01-01T00:00:00Z",
                 "pushed_at": None, "size": 0, "open_issues_count": 0, "bare": bare,
                 "labels": [{"id": self.number(), "name": label, "color": "ededed", "description": ""} for label in ("bug", "enhancement", "accessibility")], **more}
        self.repositories[number] = found
        return found

    def add_board(self, title: str, owner: str = OWNER, linked: tuple = (), **more: Any) -> dict:
        number = 1 + sum(item["owner"]["login"] == owner for item in self.boards.values())
        key = f"PVT_{self.number()}"
        fields = [self._field(name, kind) for name, kind in (("Title", "TITLE"), ("Assignees", "ASSIGNEES"), ("Labels", "LABELS"), ("Updated", "UPDATED"))]
        fields.append(self._field("Status", "SINGLE_SELECT", [{"name": name, "color": "GRAY", "description": ""} for name in ("Todo", "In Progress", "Done")]))
        self.boards[key] = {
            "__typename": "ProjectV2", "id": key, "number": number, "title": title, "url": f"https://github.com/users/{owner}/projects/{number}", "createdAt": "2030-01-01T00:00:00Z",
            "closed": False, "public": False, "owner": {"__typename": "User", "login": owner, "databaseId": self.accounts[owner]["id"]},
            "repositories": {"nodes": [{"databaseId": item["id"], "nameWithOwner": item["full_name"]} for item in linked]}, "items": {"totalCount": 0},
            "fields": {"nodes": fields},
            # As on a new board on 2026-12-31.
            "workflows": {"nodes": [{"id": f"PWF_{self.number()}", "name": name, "enabled": on} for name, on in (
                ("Pull request linked to issue", True), ("Auto-add sub-issues to project", True), ("Item closed", False), ("Pull request merged", False),
                ("Auto-close issue", False), ("Item added to project", False))]},
            "views": {"nodes": [self._view(board.FIRST_VIEW, "TABLE_LAYOUT", fields=("Title", "Assignees", "Status"))]}, **more,
        }
        return self.boards[key]

    def sort_views(self) -> None:
        """The owner sorts the views on the page of the board that setup cannot sort."""
        for view in self.the_board()["views"]["nodes"]:
            if view["name"] in ("All", "Decisions"):
                view["sortByFields"]["nodes"] = [{"direction": "DESC", "field": {"name": "Updated"}}]

    def turn_off_workflows(self) -> None:
        """The owner turns off what is on for a new board."""
        for workflow in self.the_board()["workflows"]["nodes"]:
            workflow["enabled"] = False

    def repository(self, name: str = REPOSITORY) -> dict:
        return next(item for item in self.repositories.values() if item["full_name"] == name)

    def the_board(self) -> dict:
        found, = self.boards.values()
        return found

    def options(self, name: str) -> list:
        return next(field for field in self.the_board()["fields"]["nodes"] if field["name"] == name)["options"]

    def main(self, name: str = REPOSITORY) -> Optional[str]:
        """The commit of main on GitHub."""
        done = subprocess.run(["git", "-C", str(self.repository(name)["bare"]), "rev-parse", "--verify", "--quiet", "refs/heads/main"], capture_output=True, text=True, check=False)
        return done.stdout.strip() or None

    def on_github(self, path: str) -> Optional[str]:
        """A file on GitHub."""
        done = subprocess.run(["git", "-C", str(self.repository()["bare"]), "show", f"main:{path}"], capture_output=True, text=True, check=False)
        return done.stdout if done.returncode == 0 else None

    # The App.

    def new_key(self) -> bytes:
        """The next private key in a PEM file. Making one takes a while, so the tests share them."""
        number = self.number("key") - 1
        while len(_KEYS) <= number:
            _KEYS.append(rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        self.secrets.add(_KEYS[number].decode())
        return _KEYS[number]

    def secret(self) -> str:
        made = secrets.token_hex(20)
        self.secrets.add(made)
        return made

    def add_app(self, name: str, owner: str = OWNER, **more: Any) -> dict:
        """An App on GitHub, without a key."""
        number = self.number()
        self.apps[number] = {"id": number, "slug": name.lower().replace(" ", "-"), "name": name, "owner": self.accounts[owner], "html_url": f"https://github.com/apps/{name}",
                             "permissions": {"issues": "write", "metadata": "read"}, "events": ["issues", "issue_comment"], "keys": [], **more}
        return self.apps[number]

    def app_key(self, app: dict) -> bytes:
        """A person clicks "Generate a private key"."""
        app["keys"].append(self.new_key())
        return app["keys"][-1]

    def install(self, app: dict, account_name: str = OWNER, repositories: tuple = (), **more: Any) -> dict:
        found = {"id": self.number(), "app_id": app["id"], "account": self.accounts[account_name], "repository_selection": "selected", "permissions": dict(app["permissions"]),
                 "suspended_at": None, "html_url": "https://github.com/settings/installations/1", "repositories": list(repositories), **more}
        self.installations.append(found)
        return found

    def get(self, url: str, host: Optional[str] = None, method: str = "GET") -> tuple:
        """What a browser on this Mac gets: (status, page, headers)."""
        parts = urllib.parse.urlsplit(url)
        connection = http.client.HTTPConnection("127.0.0.1", parts.port, timeout=10)
        connection.request(method, parts.path + (f"?{parts.query}" if parts.query else ""), headers={"Host": host or parts.netloc})
        answer = connection.getresponse()
        page = answer.read().decode()
        connection.close()
        self.pages += [page, str(answer.headers)]
        return answer.status, page, answer.headers

    def submit(self, url: str, owner: str = OWNER, **more: Any) -> tuple:
        """The owner clicks the button of the local page and the one of GitHub. (App, address that GitHub sends the browser back to)"""
        _status, page, _headers = self.get(url)
        action = html.unescape(re.search(r'action="([^"]+)"', page).group(1))
        manifest = json.loads(html.unescape(re.search(r'name="manifest" value="([^"]+)"', page).group(1)))
        self.form = (action, manifest)
        app = self.add_app(manifest["name"], owner, **{"permissions": dict(manifest["default_permissions"]), "events": list(manifest["default_events"]), **more})
        code = self.secret()
        self.codes[code] = app["id"]
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
        self.secrets.add(state)
        return app, f"{manifest['redirect_url']}?{urllib.parse.urlencode({'code': code, 'state': state})}"

    def make_app(self, url: str, **more: Any) -> None:
        """The browser of the owner, to the end."""
        _app, back = self.submit(url, **more)
        status, _page, headers = self.get(back)
        assert status == 303, status
        self.last_page = self.get(urllib.parse.urljoin(url, headers["Location"]))[1]

    def request(self, method: str, path: str, headers: Any) -> HttpResponse:
        """GitHub as the App sees it."""
        status, data = self._as_app(method, path, headers.get("Authorization", ""))
        return HttpResponse(status, {}, json.dumps(data, default=str).encode())

    def _as_app(self, method: str, path: str, authorization: str) -> tuple:
        path, _sep, _query = path.partition("?")
        parts = path.strip("/").split("/")
        if parts[0] == "app-manifests" and method == "POST":
            number = self.codes.pop(parts[1], None)
            if number is None:
                return 404, {"message": "Not Found"}
            app = self.apps[number]
            return 201, {**{name: value for name, value in app.items() if name != "keys"}, "pem": self.app_key(app).decode(), "client_id": "Iv1.x", "client_secret": self.secret(), "webhook_secret": self.secret()}
        if path == "/installation/repositories":
            found = self.tokens.get(authorization.removeprefix("Bearer "))
            if found is None:
                return 401, {"message": "Bad credentials"}
            there = list(self.repositories.values()) if found["repository_selection"] == "all" else found["repositories"]
            return (200, {"total_count": len(there), "repositories": there}) if there else (404, {"message": "Not Found"})
        app = self._signed_by(authorization.removeprefix("Bearer "))
        if app is None:
            return 401, {"message": "A JSON web token could not be decoded"}
        if path == "/app":
            return 200, {name: value for name, value in app.items() if name != "keys"}
        mine = [item for item in self.installations if item["app_id"] == app["id"]]
        if path == "/app/installations":
            return 200, mine
        if path == "/app/hook/deliveries":
            return 200, self.calls[:100]
        found = next((item for item in mine if parts[:2] == ["app", "installations"] and str(item["id"]) == parts[2]), None)
        if found and parts[3:] == ["access_tokens"] and method == "POST":
            token = self.secret()
            self.tokens[token] = found
            return 201, {"token": token, "expires_at": "2099-01-01T00:00:00Z"}
        return 404, {"message": "Not Found"}

    def _signed_by(self, token: str) -> Optional[dict]:
        try:
            head, payload, signature = token.split(".")
            app = self.apps.get(int(json.loads(_decoded(payload))["iss"]))
        except ValueError:
            return None
        for pem in app["keys"] if app else ():
            try:
                serialization.load_pem_private_key(pem, None).public_key().verify(_decoded(signature), f"{head}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
                return app
            except InvalidSignature:
                pass
        return None

    # The Mac.

    def in_keychain(self, words: list) -> Result:
        """`security` with these arguments."""
        given = dict(zip(words[1::2], words[2::2]))
        place = (given.get("-a"), given.get("-s"))
        if words[0] == "find-generic-password" and words[-1] == "-w":
            return Result(0, self.keychain[place] + "\n", "") if place in self.keychain else Result(44, "", "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.\n")
        assert words[0] == "add-generic-password" and "-U" not in words, "setup never replaces an item"
        error = Result(0, f"security> {' '.join(words)}\n", f"security: SecKeychainItemCreateFromContent: failed {' '.join(words)}\n")
        if place in self.keychain or self.security == "refuses":
            return error
        self.keychain[place] = given["-w"]
        return error if self.security == "complains" else Result(0, "", "")

    def tools(self) -> "FakeTools":
        return FakeTools(self)

    def count(self, what: str, do: Callable[[], Any], lost: Callable[[], Any], in_doubt: bool = True) -> Any:
        """One write. The run ends before or after it, or its answer is lost, or it only takes effect after a while."""
        self.writes += 1
        kind = self.stop[1] if self.stop and self.stop[0] == self.writes else None
        if kind == BEFORE:
            raise Killed(what)
        if kind == LATE and in_doubt:
            self._late.append(lambda: (self.journal.append(what), do()))
            return lost()
        result = do()
        self.journal.append(what)
        if kind in (AFTER, LATE):
            raise Killed(what)
        return lost() if kind == LOST else result

    def pass_time(self) -> None:
        self.sleeps += 1
        self.time += timedelta(seconds=5)
        late, self._late = self._late, []
        for do in late:
            do()

    # GitHub.

    def gh(self, method: str, path: str, body: Any, headers: dict) -> Result:
        if not self.reachable:
            return Result(1, "", "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com")
        query = str(body["query"]).lstrip() if path == "graphql" else ""
        if method == "GET" or (query and not query.startswith("mutation")):
            return self._answer(method, path, body, headers)
        what = f"gh {method} {path}" + (f" {query.split('{', 1)[1].split('(')[0].strip()}" if query else "")
        return self.count(what, lambda: self._answer(method, path, body, headers), lambda: Result(1, "", "error connecting to api.github.com"))

    def _answer(self, method: str, path: str, body: Any, headers: dict) -> Result:
        status, data = self._graphql(body) if path == "graphql" else self._rest(method, path, body, headers)
        reasons = {200: "OK", 201: "Created", 204: "No Content"}
        extra = f"X-Oauth-Scopes: {self.scopes}\n" if path == "user" and self.scopes is not None else ""
        text = f"HTTP/2.0 {status} {reasons.get(status, 'Error')}\nContent-Type: application/json\n{extra}\n" + ("" if data is None else json.dumps(data, default=str))
        return Result(0 if status < 300 else 1, text, "" if status < 300 else f"gh: {(data or {}).get('message')} (HTTP {status})")

    def _rest(self, method: str, path: str, body: Any, headers: dict) -> tuple:
        path, _sep, query = path.partition("?")
        parts = path.split("/")
        asked = dict(urllib.parse.parse_qsl(query))
        if path == "user":
            return 200, self.accounts[self.login]
        if path in ("user/repos", *(f"orgs/{name}/repos" for name in self.accounts)) and method == "POST":
            owner = self.login if parts[0] == "user" else parts[1]
            if self._named(f"{owner}/{body['name']}"):
                return 422, {"message": "Repository creation failed.", "errors": [{"message": "name already exists on this account"}]}
            return 201, self.add_repository(f"{owner}/{body['name']}", private=body["private"], description=body["description"])
        if parts[0] == "users" and len(parts) == 2:
            return (200, self.accounts[parts[1]]) if parts[1] in self.accounts else (404, {"message": "Not Found"})
        if parts[-1] == "views" and method == "POST":
            return self._new_view(parts, body, headers)
        found = self._named("/".join(parts[1:3])) if parts[0] == "repos" else None
        if found is None:
            return 404, {"message": "Not Found"}
        rest = "/".join(parts[3:])
        if not rest:
            if method == "PATCH":
                found.update(body)
            return 200, found
        if rest == "issues":
            wanted = asked.get("state", "open")  # GitHub leaves out closed issues unless it is asked for them
            return 200, [{"number": number} for number, issue in self.issues.items() if wanted in ("all", issue.state)][:1]
        if rest == "commits":
            return (200, [{"sha": self.main(found["full_name"])}]) if self.main(found["full_name"]) else (409, {"message": "Git Repository is empty."})
        if rest.startswith("contents/"):
            blob = subprocess.run(["git", "-C", str(found["bare"]), "rev-parse", "--verify", "--quiet", f"main:{urllib.parse.unquote(rest[9:])}"], capture_output=True, text=True, check=False)
            return (200, {"sha": blob.stdout.strip()}) if blob.returncode == 0 else (404, {"message": "Not Found"})
        if rest == "labels" and method == "GET":
            page, size = int(asked["page"]), int(asked["per_page"])
            return 200, found["labels"][(page - 1) * size: page * size]
        if rest == "labels":
            found["labels"].append({"id": self.number(), **body})
            return 201, found["labels"][-1]
        if rest.startswith("labels/"):
            name = urllib.parse.unquote(rest[7:]).lower()
            label = next((item for item in found["labels"] if item["name"].lower() == name), None)
            if label is None:
                return 404, {"message": "Not Found"}
            if method == "PATCH":
                label.update(name=body["new_name"], color=body["color"], description=body["description"])
            return 200, label
        raise AssertionError(f"the fake GitHub does not know {method} {path}")

    def _named(self, name: str) -> Optional[dict]:
        return next((item for item in self.repositories.values() if item["full_name"].lower() == name.lower()), None)

    def _graphql(self, body: dict) -> tuple:
        query, values = body["query"], body["variables"]
        if "createProjectV2(" in query:
            linked = [item for item in self.repositories.values() if item["node_id"] == values["repository"]]
            owner = next(name for name, item in self.accounts.items() if item["node_id"] == values["owner"])
            return 200, {"data": {"createProjectV2": {"projectV2": self.add_board(values["title"], owner, tuple(linked))}}}
        if "projectsV2(" in query:
            owned = [item for item in self.boards.values() if item["owner"]["login"] == values["login"]]
            start = int(values["cursor"] or 0)
            page = {"nodes": owned[start:start + 1], "pageInfo": {"hasNextPage": start + 1 < len(owned), "endCursor": str(start + 1)}}
            return 200, {"data": {"repositoryOwner": {"projectsV2": page} if values["login"] in self.accounts else None}}
        if "node(id:" in query:
            if values["id"] not in self.boards:
                return 200, {"data": {"node": None}, "errors": [{"type": "NOT_FOUND", "message": f"Could not resolve to a node with the global id of '{values['id']}'"}]}
            return 200, {"data": {"node": self.boards[values["id"]]}}
        found = self.boards.get(values.get("board", ""))
        if "updateProjectV2(" in query:
            found["title"] = values["title"]
            return 200, {"data": {"updateProjectV2": {}}}
        if "createProjectV2Field(" in query:
            if any(field["name"] == values["name"] for field in found["fields"]["nodes"]):
                return 200, {"data": {"createProjectV2Field": None}, "errors": [{"message": "Name has already been taken"}]}
            found["fields"]["nodes"].append(self._field(values["name"], "SINGLE_SELECT", values["options"]))
            return 200, {"data": {"createProjectV2Field": {}}}
        if "updateProjectV2Field(" in query:
            field = next(field for item in self.boards.values() for field in item["fields"]["nodes"] if field["id"] == values["field"])
            field["options"] = self._options(values["options"])
            return 200, {"data": {"updateProjectV2Field": {}}}
        if "deleteProjectV2View(" in query:
            for item in self.boards.values():
                item["views"]["nodes"] = [view for view in item["views"]["nodes"] if view["id"] != values["view"]]
            return 200, {"data": {"deleteProjectV2View": {}}}
        raise AssertionError(f"the fake GitHub does not know this query: {query}")

    def _new_view(self, parts: list, body: dict, headers: dict) -> tuple:
        assert headers["X-GitHub-Api-Version"] == "2026-03-10", headers
        owner = next((name for name, item in self.accounts.items() if parts[:2] == ["orgs" if item["type"] == "Organization" else "users", name]), None)
        if owner is None:  # Also for users/<number of the account>, whatever the documentation says.
            return 404, {"message": "Not Found"}
        found = next(item for item in self.boards.values() if (item["owner"]["login"], str(item["number"])) == (owner, parts[3]))
        names = {field["databaseId"]: field["name"] for field in found["fields"]["nodes"]}
        if any(names[key] == "Updated" for key, _direction in body.get("sort_by", [])):
            return 400, {"message": "unsupported_ids"}
        found["views"]["nodes"].append(self._view(
            body["name"], {"table": "TABLE_LAYOUT", "board": "BOARD_LAYOUT"}[body["layout"]], body.get("filter"), [names[key] for key in body["visible_fields"]],
            [names[key] for key in body.get("group_by", [])], [names[key] for key in body.get("vertical_group_by", [])],
            [(names[key], direction) for key, direction in body.get("sort_by", [])],
        ))
        return 201, {}

    def _view(self, name: str, layout: str, text: Optional[str] = None, fields: list = (), group: list = (), columns: list = (), sort: list = ()) -> dict:
        number = self.number()
        return {"id": f"PVTV_{number}", "name": name, "number": number, "layout": layout, "filter": text, "fields": {"nodes": [{"name": item} for item in fields]},
                "groupByFields": {"nodes": [{"name": item} for item in group]}, "verticalGroupByFields": {"nodes": [{"name": item} for item in columns]},
                "sortByFields": {"nodes": [{"direction": direction.upper(), "field": {"name": item}} for item, direction in sort]}}

    def _field(self, name: str, kind: str, options: Optional[list] = None) -> dict:
        number = self.number()
        return {"id": f"PVTF_{number}", "databaseId": number, "name": name, "dataType": kind, **({"options": self._options(options)} if options is not None else {})}

    def _options(self, options: list) -> list:
        """As GitHub does it: an option that comes without its ID is a new one."""
        return [{"id": item.get("id") or f"{self.number():08x}", "name": item["name"], "color": item["color"], "description": item["description"]} for item in options]


class FakeTools(Tools):
    def __init__(self, world: World):
        super().__init__()
        self.world = world

    @property
    def tool_dir(self) -> Path:
        """Not the real one: tools/check runs the tests in a copy of the tool, and the home folder of the tests lies in it."""
        return self.world.home / "tool"

    def environment(self, plain=False) -> dict:
        return {**super().environment(plain), "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1"}

    def run(self, command, text=None, folder=None, timeout=60.0, plain=False) -> Result:
        name = os.path.basename(command[0])
        for item in [item for item in self.world.meanwhile if item[0] in " ".join(command)]:
            self.world.meanwhile.remove(item)
            item[1]()
        if name == "git":
            return self._git(list(command), text, folder, timeout)
        if name == "gh" and command[1] == "api":
            assert command[2:4] == ["--include", "--method"], command
            headers = dict(command[at + 1].split(": ", 1) for at, word in enumerate(command) if word == "-H")
            return self.world.gh(command[4], command[5], json.loads(text) if "--input" in command else None, headers)
        if name == "gh" and command[1:3] == ["config", "get"]:
            return Result(0, "https\n", "")
        self.world.commands.append(" ".join(command))
        if name == "security":
            assert command[0] == "/usr/bin/security", command
            if command[1:] != ["-i"]:
                return self.world.in_keychain(command[1:])
            assert text.endswith("\n") and text.count("\n") == 1 and len(text) <= 4094
            return self.world.count("security add", lambda: self.world.in_keychain(text.split()), lambda: Result(1, "", text))
        if name == "nhctl":
            assert command[0] in (str(self.world.home / ".local" / "bin" / "nhctl"), str(config.TOOL_DIR / "bin" / "nhctl")), command
            return self.world.run_nhctl(command[1:], folder, self.environment(plain))
        if name == "orca":
            return self.world.orca(list(command[1:]))
        if name == "install.sh":
            do = lambda: Tools.run(self, command, text, folder, timeout, plain)  # noqa: E731
            return do() if "--dry-run" in command else self.world.count("skills/install.sh", do, lambda: Result(1, "", "stopped"), in_doubt=False)
        if name == "xcode-select":
            return Result(0, "/Library/Developer/CommandLineTools\n", "")
        if name == "python3" and command[2] == "-c":
            return Result(0, "1\n", "")
        if name == "python3":
            assert command[:2] == ["/usr/bin/python3", "-I"], command
            scripts = {"nh_decision_impact.py": "decision", "nh_request_watch.py": "request"}
            return self.world.watch(scripts[os.path.basename(command[2])], list(command[3:]))
        raise AssertionError(f"not allowed in tests: {command}")

    def _git(self, command: list, text, folder, timeout) -> Result:
        what = next((word for word in command[1:] if word in (*_GIT_WRITES, "remote", "ls-remote")), "")
        if what in ("push", "ls-remote"):
            addresses = {self.repository_of(line) for args in (["--all"], ["--push", "--all"])
                         for line in Tools.run(self, [*command[:3], "remote", "get-url", *args, "origin"]).out.splitlines()}
            assert len(addresses) == 1 and None not in addresses, f"git {what} would go to {addresses}"
            found = self.world._named(addresses.pop())
            if found is None:
                return Result(128, "", "ERROR: Repository not found.")
            command = [str(found["bare"]) if word == "origin" else word for word in command]
        do = lambda: Tools.run(self, command, text, folder, timeout)  # noqa: E731
        if what in _GIT_WRITES or (what == "remote" and "add" in command):
            return self.world.count(f"git {what}", do, lambda: Result(128, "", "fatal: the connection was closed"), in_doubt=what == "push")
        return do()

    def request(self, method, url, headers, data) -> HttpResponse:
        assert url.startswith(config.API_URL), url
        path = url.removeprefix(config.API_URL)
        if not self.world.reachable:
            raise NhctlError("Could not connect to GitHub: no route")
        do = lambda: self.world.request(method, path, headers)  # noqa: E731
        if not path.startswith("/app-manifests/"):
            return do()

        def lost():
            raise NhctlError("GitHub gave no answer (TimeoutError).")

        return self.world.count("app POST conversions", do, lost, in_doubt=False)

    def open(self, address: str) -> None:
        self.world.thread = threading.Thread(target=self.world.browser, args=(address,), daemon=True)
        self.world.thread.start()

    def has_terminal(self) -> bool:
        return self.world.terminal

    def find(self, name: str) -> Optional[str]:
        return self.world.programs.get(name)

    def write(self, path, content, mode=0o644, new=False) -> None:
        do = lambda: Tools.write(self, path, content, mode, new)  # noqa: E731
        self.world.count(f"write {str(path).replace(str(self.world.home), '~')}", do, do, in_doubt=False)

    def sleep(self, seconds: float) -> None:
        self.world.pass_time()

    def now(self) -> datetime:
        return self.world.time

    def mark(self) -> str:
        return f"needs-human-setup-{self.world.number('mark'):016x}"


def _base() -> Path:
    """The folder that every test of this process starts with empty. It is always the same one, because absolute paths get into files of the instance:
    so a home folder with some steps done can be kept and copied back."""
    if not _FOLDERS:
        parent = Path(os.path.realpath(tempfile.mkdtemp(prefix="nhctl-setup-")))
        atexit.register(shutil.rmtree, parent, ignore_errors=True)
        _FOLDERS.append(parent)
    return _FOLDERS[0] / "base"


_FOLDERS: list = []
# Private keys in PEM files.
_KEYS: list = []
# What `keep` copies of the world.
_STATE = ("repositories", "boards", "last", "time", "apps", "codes", "installations", "tokens", "keychain", "secrets", *OrcaWorld.PARTS)
# (last step, whether with a bot, answers) -> (folder, what the world had then).
_KEPT: dict = {}


def account(login: str, number: int, kind: str = "User") -> dict:
    return {"login": login, "id": number, "node_id": f"U_{number}", "type": kind}


class SetupCase(unittest.TestCase):
    """A home folder with a world around it, and short ways to run the commands."""

    ANSWERS = ("--set", "owner=alice", "--set", "repository=alice/inbox", "--set", "operator.bot=Operator", "--set", "timezone=Europe/Berlin")

    def setUp(self):
        self.base = _base()
        shutil.rmtree(self.base, ignore_errors=True)
        self.base.mkdir()
        kept = {name: os.environ.pop(name, None) for name in (config.INSTANCE_DIR_ENV, config.STATE_DIR_ENV, "HOME")}
        self.addCleanup(lambda: [os.environ.__setitem__(name, value) if value is not None else os.environ.pop(name, None) for name, value in kept.items()])
        known = config.instance() if config._instance is not None else None
        self.addCleanup(config.reset_instance, known)
        self.world = World(self.base)
        # The last step that install_until has done.
        self.installed = None
        os.environ["HOME"] = str(self.world.home)
        self.project_folder = self.world.home / "work" / "app"
        self.project_folder.mkdir(parents=True)
        # Everything that a command has written.
        self.said: list = []
        # The one file in the home folder that may have a key in it.
        self.file = self.world.home / "key.pem"
        self.addCleanup(self.look_for_secrets)

    def nhctl(self, *args: str) -> tuple:
        """(exit code, output, errors)"""
        out, err = io.StringIO(), io.StringIO()
        config.reset_instance()
        try:
            code = cli.main([str(arg) for arg in args], out=out, err=err, cwd=Path("/"), tools=self.world.tools())
        finally:
            self.said += [out.getvalue(), err.getvalue()]
        return code, out.getvalue(), err.getvalue()

    def plan(self, step: str, *options: str) -> tuple:
        """(ID of the plan or None, output)"""
        _code, out, _err = self.nhctl("setup", "plan", step, *options)
        found = [line.split("\t")[1] for line in out.splitlines() if line.startswith("plan\t")]
        return (found[0] if found else None), out

    def apply(self, step: str, *options: str) -> tuple:
        """Plans and applies a step. (exit code, output with errors)"""
        known, out = self.plan(step, *options)
        self.assertIsNotNone(known, out)
        code, out, err = self.nhctl("setup", "apply", step, *options, "--yes", "--plan", known)
        return code, out + err

    def done(self, step: str, *options: str) -> str:
        """Applies a step that has to be done afterwards."""
        code, out = self.apply(step, *options)
        self.assertEqual(code, 0, out)
        return out

    def report(self, step: str) -> dict:
        _code, out, err = self.nhctl("setup", "status", step, "--json")
        self.assertEqual(err, "")
        return json.loads(out)["steps"][0]

    def state(self, step: str) -> str:
        return self.report(step)["state"]

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.world.folder), *args], capture_output=True, text=True, check=True).stdout.strip()

    def other_command(self, text: str, *args: str) -> list:
        """Another command of setup starts right before the program with this text in its command, as from another window. The list gets its (exit code, output, errors)."""
        said: list = []

        def start() -> None:
            kept = config._folder, config._instance
            try:
                said.append(self.nhctl("setup", *args))
            finally:
                config._folder, config._instance = kept

        self.world.meanwhile.append((text, start))
        return said

    def look_for_secrets(self):
        """In everything that was printed, shown in the browser, given to a program or written, also inside the objects of git."""
        thread = getattr(self.world, "thread", None)
        if thread:
            thread.join(20)
        if not self.world.secrets:
            return
        files = {str(path): path.read_bytes() for path in self.world.home.rglob("*") if path.is_file() and not path.is_symlink() and path != self.file}
        objects = subprocess.run(["git", "-C", str(self.world.folder), "cat-file", "--batch-all-objects", "--batch"], capture_output=True, check=True).stdout
        # The address that the browser starts with is random, and so is the state in its form. Only the first page may have that.
        shown = [page for page in self.world.pages if "<form" not in page]
        places = {"output": "\n".join(self.said).encode(), "pages": "\n".join(shown).encode(), "commands": "\n".join(self.world.commands).encode(), "git": objects, **files}
        for secret in self.world.secrets:
            for part in parts_of(secret):
                for place, content in places.items():
                    self.assertNotIn(part, content, f"a part of a secret is in: {place}")

    def assert_refused(self, step, *options, says, unchanged=True):
        before = self.snapshot()
        known, out = self.plan(step, *options)
        self.assertIsNone(known, out)
        self.assertRegex(out, says)
        if unchanged:
            self.assertEqual(self.snapshot(), before)

    def assert_stops(self, step, *options, says, change, late=False):
        """The plan was made, then something changes, then the plan is carried out. late: it changes after the plan was compared, right before
        the first write."""
        known, _out = self.plan(step, *options)
        self.world.journal.clear()

        def compared(*args, real=run.plan_id):
            found = real(*args)
            change()
            return found

        if not late:
            change()
        with mock.patch.object(run, "plan_id", compared if late else run.plan_id):
            code, out, err = self.nhctl("setup", "apply", step, *options, "--yes", "--plan", known)
        self.assertEqual(code, 1)
        self.assertRegex(out + err, says)
        self.assertEqual([what for what in self.world.journal if what.startswith(("gh", "git push", "git commit", "orca", "issue", "skills", "watch"))], [])

    def snapshot(self) -> dict:
        """Every file of the home folder with its content, and the world on GitHub."""
        files = {}
        for path in sorted(self.world.home.rglob("*")):
            name = str(path.relative_to(self.world.home))
            files[name] = os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None
        return {"files": files, **{name: copy.deepcopy(getattr(self.world, name)) for name in ("repositories", "boards", "automations", "issues", "comments")}}

    def settings(self) -> dict:
        import yaml

        return yaml.safe_load((self.world.folder / "config" / "instance.yaml").read_text(encoding="utf-8"))

    def install_until(self, last: str, bot: bool = True) -> None:
        """Every step up to this one, as the owner and the agent do them."""
        steps = ("settings", "repository", "project", "labels", "board", "views", "workflows", "forms", "app", "installation", "watches", "skills",
                 "rules", "bot", "connectors", "webhook", "automations", "trial")
        fresh = not self.world.journal and self.world.last["id"] == 5000
        done = self.installed
        if fresh:
            done = next((step for step in reversed(steps[: steps.index(last) + 1]) if (step, bot, self.ANSWERS) in _KEPT), None)
            if done:
                self.restore(*_KEPT[done, bot, self.ANSWERS])
        self.installed = last
        if done == last:
            return
        answers = self.ANSWERS if bot else (*self.ANSWERS[:4], "--unset", "operator.bot")
        orca = ("--orca-repo", "app", "--terminal-title", "app-main") if bot else ()
        for step, options in (
            ("settings", ("--folder", self.world.folder, *answers)),
            ("repository", ()),
            ("project", ("--key", "app", "--name", "App", "--folder", self.project_folder, *orca)),
            ("labels", ()),
            ("board", ()),
            ("views", ()),
            ("workflows", ()),
            ("forms", ()),
            ("app", ()),
            ("installation", ()),
            ("watches", ()),
            ("skills", ()),
            ("rules", ()),
            ("bot", ()),
            ("webhook", ()),
            ("automations", ("--with", "agent-wait")),
            ("trial", ()),
        ):
            if done and steps.index(step) <= steps.index(done):
                continue
            if step == "workflows":
                self.world.turn_off_workflows()
                self.confirmed("workflows")
            elif step == "views":
                self.apply(step)
                self.world.sort_views()
                self.confirmed("views")
            elif step == "app":
                code, out, err = self.nhctl("setup", "app")
                self.assertEqual(code, 0, out + err)
                self.apply(step)
                self.nhctl("setup", "confirm", "app-private", "--yes")
            elif step == "installation":
                app, = self.world.apps.values()
                self.world.install(app, repositories=(self.world.repository(),))
                self.done(step)
            elif step in ("watches", "bot", "webhook", "automations", "trial") and not bot:
                self.assertEqual(self.state(step), "left out")
                continue
            elif step == "rules":
                self.done("settings", "--set", f"paths.rules_files={self.world.home / '.agents' / 'AGENTS.md'}")
                self.done(step)
            elif step == "bot":
                self.world.add_bot()
                self.done(step)
            elif step == "webhook":
                self.apply(step)
                self.world.connect()
                code, out, err = self.nhctl("setup", "confirm", "webhook", "--yes")
                self.assertEqual(code, 0, out + err)
            elif step == "trial":
                self.pass_trial()
            else:
                self.done(step, *options)
            self.assertEqual(self.state(step), "done", self.report(step))
            if fresh:
                kept = self.base.with_name(f"kept-{len(_KEPT)}")
                _KEPT[step, bot, self.ANSWERS] = kept, self.keep(kept)
            if step == last:
                return

    def confirmed(self, what: str) -> None:
        code, out, err = self.nhctl("setup", "confirm", what, "--yes")
        self.assertEqual(code, 0, out + err)

    def pass_trial(self) -> None:
        """The final check from its start to its end."""
        self.world.add_terminal(self.project_folder)
        self.apply("trial")
        self.world.redeliver()
        self.apply("trial")
        self.world.bot_records(self.world.owner_says())
        code, out, err = self.nhctl("setup", "confirm", "delivery", "--run", self.world.runs[0]["id"], "--yes")
        self.assertEqual(code, 0, out + err)
        self.apply("trial")
        for name in ("hourly", "waiting"):
            self.world.scheduled_run(name)
        self.done("trial")

    def keep(self, folder: Path) -> dict:
        """Copies the home folder and GitHub, and gives what `restore` needs with it."""
        shutil.copytree(self.base, folder, symlinks=True)
        return {name: copy.deepcopy(getattr(self.world, name)) for name in _STATE}

    def restore(self, folder: Path, state: dict) -> None:
        shutil.rmtree(self.base)
        shutil.copytree(folder, self.base, symlinks=True)
        for name, value in copy.deepcopy(state).items():
            setattr(self.world, name, value)
        self.world.journal, self.world.writes, self.world._late, self.world.stop = [], 0, [], None


def _decoded(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def parts_of(secret: str) -> set:
    """What must not be found anywhere: the value, in base64 and in an address, in parts of 20 characters."""
    texts = [secret, urllib.parse.quote(secret, safe=""), *(base64.b64encode(b"x" * shift + secret.encode()).decode()[4:] for shift in range(3))]
    if secret.startswith("-----BEGIN"):
        texts += ["".join(secret.splitlines()[1:-1])]
        texts[0] = "\n".join(secret.splitlines()[1:-1])
        texts[1:5] = [text[80:-80] for text in texts[1:5]]
    return {text[at:at + 20].encode() for text in texts for at in range(0, len(text) - 19, 20)}
