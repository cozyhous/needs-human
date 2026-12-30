"""What still depends on the names from the time when the command was called something else.

- The issue repository keeps the marks that were written then, so they are read for good (body.py and the watch scripts).
- Somebody may still set an environment variable by its former name. If one that chooses the repository, a folder, an agent or a
  program, or one that turns something off, were ignored, a command meant for a trial would work on the real issue repository.
  So the run stops before it does anything. Former variables that only set a time limit or the Python of the scripts are ignored.

skills/install.sh checks its own variable, because it runs without Python. Apart from tests, no other file has a former name.

The watch scripts and tools/ run this file on its own, also with Python 3.9: standard library only.
"""

import os
import sys
from typing import Optional

# The first word in the mark.
MARK_NAME = "cpctl"

# Former variable -> the one to use now.
VARIABLES = {
    "CPCTL_INSTANCE": "NHCTL_INSTANCE_DIR",
    "CPCTL_INSTANCE_DIR": "NHCTL_INSTANCE_DIR",
    "CPCTL_NO_BOARD_SYNC": "NHCTL_NO_BOARD_SYNC",
    "CPCTL_NO_UPDATE_CHECK": "NHCTL_NO_UPDATE_CHECK",
    "CPCTL_PYTHON": "NHCTL_PYTHON",
    "CPCTL_STATE_DIR": "NHCTL_STATE_DIR",
}
# Only the scripts of needs-human-operator read these. Another program may use such short names, so nhctl does not look at them.
SCRIPT_VARIABLES = {
    "CP_CPCTL": "NH_NHCTL",
    "CP_HOURLY_DIR": "NH_HOURLY_DIR",
    "CP_OPERATOR_AGENT": "NH_OPERATOR_AGENT",
    "CP_OWNER": "NH_OWNER",
    "CP_PATHS_STATE_DIR": "NH_PATHS_STATE_DIR",
    "CP_REPO": "NH_REPO",
    "CP_REPOSITORY": "NH_REPOSITORY",
    "CP_WATCH_DIR": "NH_WATCH_DIR",
}
# These may name folders of the user, so tools/own_folders.py keeps the checks and the tests out of them.
FOLDER_VARIABLES = tuple(name for name in (*VARIABLES, *SCRIPT_VARIABLES) if name.endswith("_DIR"))


def problem(scripts: bool = False) -> Optional[str]:
    """Why the run has to stop, or None. An empty value counts as set. scripts: the run is one of the scripts of needs-human-operator."""
    for name, now in {**VARIABLES, **(SCRIPT_VARIABLES if scripts else {})}.items():
        if name in os.environ:
            return f"The environment variable {name} is no longer used. Unset it and use {now}."
    return None


if __name__ == "__main__":
    sys.exit(problem(scripts=True))
