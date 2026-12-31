"""Closes the chats of earlier runs of an automation that opens a new chat for each run (`--runs-in new`). Without it they pile up.

Usage: nh_finished_chats.py "<name of the automation>", in a chat of the bot whose automation it is. Orca calls the chat of a run
"<name of the automation> run <number>".

It asks Orca to close a chat only when it has such a title, is neither this chat nor the Home Chat, and its last turn ended more than an hour
ago. Orca itself leaves a chat open that works, waits for an answer or has an open item or unread mail. A closed chat keeps its history and can
be opened again (`orca bot chats open <id>`).

It prints how many are closed and how many Orca left open, and ends with 1 when Orca cannot be read. The command is ORCA_CLI_COMMAND or orca.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

import json
import os
import re
import subprocess
import sys
import time

QUIET_SECONDS = 60 * 60
# How many chats one call closes. Orca takes up to 100, but many at once can take longer than its command waits.
AT_ONCE = 20
TIMEOUT_SECONDS = 60


def main(argv: list) -> int:
    if len(argv) != 1 or not argv[0].strip():
        sys.stderr.write(__doc__)
        return 2
    try:
        found = finished(argv[0])
        for start in range(0, len(found), AT_ONCE):
            _close(found[start:start + AT_ONCE])
        left = set(finished(argv[0])) & set(found) if found else set()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"Could not read the chats from Orca: {exc}\n")
        return 1
    print(f"closed {len(found) - len(left)}, left open by Orca {len(left)}")
    return 0


def finished(automation: str) -> list:
    """The IDs of the open chats of earlier runs that have been quiet for long enough."""
    title = re.compile(re.escape(automation) + r" run [0-9]+")
    before = (time.time() - QUIET_SECONDS) * 1000
    chats = json.loads(_orca("--json"))["result"]["chats"]
    return [chat["id"] for chat in chats
            if title.fullmatch(chat.get("title") or "") and chat["home"] is False and chat["self"] is False and not chat.get("closed")
            and (chat.get("lastTurn") or {}).get("state") == "settled" and chat["lastActivityAt"] < before]


def _close(chats: list) -> None:
    """Orca may go on closing after its command has given up, so only the list tells afterwards what is closed."""
    try:
        _orca("close", *chats)
    except subprocess.SubprocessError:
        pass


def _orca(*args: str) -> str:
    command = os.environ.get("ORCA_CLI_COMMAND") or "orca"
    return subprocess.run([command, "bot", "chats", *args], check=True, capture_output=True, text=True, timeout=TIMEOUT_SECONDS).stdout


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
