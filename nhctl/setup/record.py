"""What setup remembers on this Mac: <state_dir>/setup/record.json.

- ids: the ID of each thing that setup made or that a person adopted. The IDs of the repository and of the board are in the settings
  too. Bot and automations are of this Mac, so they are only here.
- making: what setup has started to make, with the random mark that the thing carries until its ID is saved.
- confirmed: what a person has seen on a screen, with the IDs that it is about. It does not count for another ID.
- values: settings that `setup app` or `import-key` wrote into the file of the instance and that no commit has yet.
- publish: a change of files of the instance that is not on GitHub yet (files.py).
- app: the last try to make a GitHub App, and the ID of the App in the settings that it is to replace.
- untried: what setup has written and has to try out before anything relies on it.
- rules: the files that have or had the section for the agents, or may have it. The settings may name others by now.

It holds no secrets.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Optional

from .. import config
from ..errors import NhctlError
from .base import Tools

FOLDER_NAME = "setup"
FILE_NAME = "record.json"
_PARTS = ("ids", "making", "confirmed", "values", "untried", "rules")


class Record:
    """Reading writes nothing. The first write notes in the state folder which repository it belongs to."""

    def __init__(self, tools: Tools, state_dir: Path, repository: str):
        self.folder = state_dir / FOLDER_NAME
        self.path = self.folder / FILE_NAME
        self._tools = tools
        self._state_dir = state_dir
        self._repository = repository
        self._data = self._read()

    def now(self) -> "Record":
        """The same notes, read again. Another command may have written to them since."""
        return Record(self._tools, self._state_dir, self._repository)

    def id(self, what: str) -> Optional[str]:
        return self._data["ids"].get(what)

    def making(self, what: str) -> Optional[Mapping[str, str]]:
        """The mark of a thing that setup has started to make, and when."""
        return self._data["making"].get(what)

    def started_by(self, step: str) -> list:
        """What this step has started to make."""
        return [what for what, noted in self._data["making"].items() if noted.get("step", what) == step]

    def confirmed(self, what: str) -> Optional[Mapping[str, str]]:
        return self._data["confirmed"].get(what)

    @property
    def values(self) -> Mapping[str, Mapping[str, Any]]:
        """Key -> {"before", "after"}."""
        return self._data["values"]

    @property
    def publish(self) -> Optional[Mapping[str, Any]]:
        return self._data.get("publish")

    @property
    def app(self) -> Optional[Mapping[str, str]]:
        return self._data.get("app")

    def untried(self, what: str) -> bool:
        return what in self._data["untried"]

    def set_untried(self, what: str, value: bool) -> None:
        self._change("untried", what, self._now() if value else None)

    @property
    def rules(self) -> list:
        """Every file that got the section at some time."""
        return list(self._data["rules"])

    def note_rules(self, path: Path) -> None:
        self._change("rules", str(path), self._now())

    def start_making(self, what: str, mark: str, **more: str) -> None:
        self._change("making", what, {"mark": mark, "at": self._now(), **more})

    def forget_making(self, what: str) -> None:
        self._change("making", what, None)

    def save_id(self, what: str, value: Optional[str]) -> None:
        self._change("ids", what, value)

    def confirm(self, what: str, **about: str) -> None:
        self._change("confirmed", what, {"at": self._now(), **about})

    def note_value(self, key: str, before: Any, after: Any) -> None:
        self._change("values", key, {"before": before, "after": after})

    def forget_values(self) -> None:
        self._data["values"] = {}
        self._save()

    def set_publish(self, value: Optional[Mapping[str, Any]]) -> None:
        self._set("publish", value)

    def set_app(self, name: str, instead_of: Optional[str] = None) -> None:
        self._set("app", {"name": name, "at": self._now(), **({"instead_of": instead_of} if instead_of else {})})

    def _set(self, part: str, value: Any) -> None:
        if value is None:
            self._data.pop(part, None)
        else:
            self._data[part] = value
        self._save()

    def _change(self, part: str, name: str, value: Any) -> None:
        if value is None:
            self._data[part].pop(name, None)
        else:
            self._data[part][name] = value
        self._save()

    def _now(self) -> str:
        return self._tools.now().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _read(self) -> dict:
        config.check_folder_owner(self._state_dir, self._repository)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {"version": 1}
        except (OSError, ValueError):
            raise NhctlError(f"Could not read what setup has noted: {self.path}") from None
        if not isinstance(data, dict) or data.get("version") != 1 or not all(isinstance(data.get(part, {}), dict) for part in _PARTS):
            raise NhctlError(f"The notes of setup have the wrong format: {self.path}")
        for part in _PARTS:
            data.setdefault(part, {})
        return data

    def _save(self) -> None:
        config.claim_folder(self._state_dir, self._repository)
        self._tools.write(self.path, (json.dumps(self._data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(), mode=0o600)
