"""Making something that has no ID yet, so that a stop at any point leaves one of it at most.

The random mark is noted first and goes out in the same call that makes the thing. When the run stops before the ID is saved, the next one
looks for the mark. When it finds nothing, the request may still be on its way: only a person can say that nothing was made.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional

from ..errors import GitHubError
from .base import Blocked

# How often, and with how many seconds in between, plan and apply look for something that was started. status looks once.
LOOKS = 7
PAUSE = 5.0


@contextmanager
def in_making(setup: Any, what: str, step: str = "", mark: str = "") -> Iterator[str]:
    """Notes a mark, a new one unless it is given, and gives it to the call that makes the thing. The note goes away only when GitHub refused
    the call. step is the one that makes it, when it has another name."""
    mark = mark or setup.tools.mark()
    setup.record.start_making(what, mark, step=step or what)
    try:
        yield mark
    except GitHubError as exc:
        if 400 <= exc.status < 500:
            setup.record.forget_making(what)
        raise


def find_started(setup: Any, what: str, find: Callable[[str], list], where: str) -> Optional[Any]:
    """The thing that setup has started to make and whose ID is not saved. None when it has started nothing."""
    making = setup.record.making(what)
    if making is None:
        return None
    looks = LOOKS if setup.waits else 1
    for number in range(looks):
        found = find(making["mark"])
        if len(found) == 1:
            return found[0]
        if found:
            raise Blocked(f"There is more than one {what} with the mark {making['mark']}. Look at {where} and delete the wrong one.")
        if number + 1 < looks:
            setup.tools.sleep(PAUSE)
            setup.github.kept = None
    raise Blocked(
        f"Setup started to make the {what} at {making['at']} and cannot find it (mark {making['mark']}). The request may still be on its way. "
        f"Look at {where}. Only when it is certainly not there, setup may make it again: {forget(making.get('step', what), making['mark'])}"
    )


def forget(step: str, known: str) -> str:
    """The command that takes back one note, of something that is not there. known: its mark, or the ID that was noted."""
    return f"nhctl setup apply {step} --not-made {known} --yes"
