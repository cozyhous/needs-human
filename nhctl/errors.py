"""The errors of nhctl.

The user sees the message as it is. Tokens, JWTs, the content of keys and HTTP headers never go into it.
"""

from __future__ import annotations


class NhctlError(Exception):
    """Stops the command and shows only the message."""

    exit_code = 1


class PolicyError(NhctlError):
    """Something that the rules do not allow an agent to do."""

    exit_code = 3


class GitHubError(NhctlError):
    """GitHub answered with something other than success. With a 4xx status the request certainly had no effect. With 3xx and
    5xx that is not certain."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status
