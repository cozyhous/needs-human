"""Runs nhctl against a fake GitHub that several processes share. Only for the tests with simultaneous runs.

    python -m tests.file_github <data file> <state folder> <arguments of nhctl...>

One data file is the server. Like a server it handles one request at a time, but another process can come in between two
requests. After each read it waits a little, so that the races between reading and writing really happen.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

from nhctl import cli, config
from nhctl.github import Comment, Issue

from tests.helpers import BOT, FakeRest, sample_registry

READ_PAUSE = 0.15


class FileRest(FakeRest):
    def __init__(self, path: Path):
        super().__init__()
        self._path = path

    def get_issue(self, number):
        with self._server():
            return super().get_issue(number)

    def list_issues(self, state="all", labels=(), limit=None):
        with self._server():
            return super().list_issues(state, labels, limit)

    def list_comments(self, number):
        with self._server():
            found = super().list_comments(number)
        time.sleep(READ_PAUSE)
        return found

    def list_repo_comments(self):
        with self._server():
            return super().list_repo_comments()

    def get_comment(self, comment_id):
        with self._server():
            return super().get_comment(comment_id)

    def create_comment(self, number, body):
        with self._server(write=True):
            now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            comment = Comment(id=self._next_comment + 1, author=BOT, body=body, created_at=now, url=f"u/{self._next_comment + 1}")
            self.comments.setdefault(number, []).append(comment)
            return comment

    def set_labels(self, number, labels):
        with self._server(write=True):
            super().set_labels(number, labels)

    def update_issue(self, number, **fields):
        with self._server(write=True):
            return super().update_issue(number, **fields)

    @contextlib.contextmanager
    def _server(self, write: bool = False):
        with open(self._path.with_suffix(".server"), "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.issues = {item["number"]: Issue(**item) for item in data["issues"]}
            self.comments = {int(number): [Comment(**item) for item in items] for number, items in data["comments"].items()}
            self._next_comment = 9000 + sum(len(items) for items in self.comments.values())
            yield
            if write:
                save(self._path, self.issues.values(), self.comments)


def save(path: Path, issues, comments: dict) -> None:
    data = {"issues": [asdict(issue) for issue in issues],
            "comments": {number: [asdict(comment) for comment in items] for number, items in comments.items()}}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    store = FileRest(Path(sys.argv[1]))
    # The tests package makes a new state folder for each process. The given one replaces it, so that all use the same lock.
    os.environ["NHCTL_STATE_DIR"] = sys.argv[2]
    # The same for the instance: without TEST_INSTANCE_DIR, it is the one of the tests, with the sample Registry.
    folder = os.environ.get("TEST_INSTANCE_DIR")
    if folder:
        os.environ["NHCTL_INSTANCE_DIR"] = folder
        config.reset_instance()
    sys.exit(cli.main(sys.argv[3:], cwd=Path("/"), registry=None if folder else sample_registry(), rest_factory=lambda: store))
