"""Closes the chats of earlier runs of an automation that opens a new chat for each run (`--runs-in new`). Without it they pile up.

Usage: nh_finished_chats.py, without arguments, in the chat of a run of this automation. In any other chat it closes nothing and ends with 1.

Which automation it is and which chats its runs had comes from the run history of Orca, not from the titles: any chat can have the title of a
run. It asks Orca to close such a chat only when it still has the title of its run, is neither this chat nor the Home Chat, and its last turn
ended more than an hour ago. So a chat that somebody gave another title stays. Orca itself leaves a chat open that works, waits for an answer
or has an open item or unread mail. A closed chat keeps its history and can be opened again (`orca bot chats open <id>`).

It prints how many are closed and how many Orca left open, and ends with 1 when Orca cannot be read. The command is ORCA_CLI_COMMAND or orca.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import json
import os
import subprocess
import sys
import time

QUIET_SECONDS = 60 * 60
# How many chats one call closes. Orca takes up to 100, but many at once can take longer than its command waits.
AT_ONCE = 20
TIMEOUT_SECONDS = 60


def main(argv: list) -> int:
    if argv:
        sys.stderr.write(__doc__)
        return 2
    try:
        found = finished()
        for start in range(0, len(found), AT_ONCE):
            _close(found[start:start + AT_ONCE])
        # Any that is still open counts, also one that has begun to work again in the meantime.
        left = {chat["id"] for chat in _open_chats()} & set(found) if found else set()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"Could not read the chats from Orca: {exc}\n")
        return 1
    print(f"closed {len(found) - len(left)}, left open by Orca {len(left)}")
    return 0


def finished() -> list:
    """The IDs of the open chats of earlier runs that have been quiet for long enough."""
    chats = _open_chats()
    titles = _titles_of_runs({chat["id"] for chat in chats if chat["self"]})
    before = (time.time() - QUIET_SECONDS) * 1000
    return [chat["id"] for chat in chats
            if chat["id"] in titles and chat.get("title") == titles[chat["id"]] and chat["home"] is False and chat["self"] is False
            and (chat.get("lastTurn") or {}).get("state") == "settled" and chat["lastActivityAt"] < before]


def _open_chats() -> list:
    return [chat for chat in _orca("bot", "chats", "--json")["chats"] if not chat.get("closed")]


def _titles_of_runs(this: set) -> dict:
    """The chat of each run of the automation that this chat belongs to, with the title that Orca gave it."""
    runs = [run for run in _orca("automations", "runs", "--json")["runs"] if run.get("chatSessionId")]
    automations = {run["automationId"] for run in runs if run["chatSessionId"] in this}
    if len(automations) != 1:
        raise ValueError("this chat is not the one of a run of an automation")
    return {run["chatSessionId"]: run["title"] for run in runs if run["automationId"] in automations}


def _close(chats: list) -> None:
    """Orca may go on closing after its command has given up, so only the list tells afterwards what is closed."""
    try:
        _run("bot", "chats", "close", *chats)
    except subprocess.SubprocessError:
        pass


def _orca(*args: str) -> dict:
    return json.loads(_run(*args))["result"]


def _run(*args: str) -> str:
    command = os.environ.get("ORCA_CLI_COMMAND") or "orca"
    return subprocess.run([command, *args], check=True, capture_output=True, text=True, timeout=TIMEOUT_SECONDS).stdout


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
