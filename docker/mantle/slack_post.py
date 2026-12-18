"""Post one message to a Slack channel.

Run ``python3 -I slack_post.py`` and give it, on standard input, the Slack
address on the first line and the text of the message on all the lines after
it. The last newline of the text is taken off.

It exits 0 when Slack took the message, 1 when it did not, and 2 when the
address cannot be used or there is no message. A failure is told in one line
on standard error. Nothing is written to standard output.

The address is a secret. It is never printed, it is never in the text of an
error, and a redirect is never followed, so that it goes nowhere else. Only the
standard library is used, so the script runs without rights.
"""

import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from typing import IO, Protocol

ADDRESS_PATTERN = re.compile(r"^https://hooks\.slack\.com/services/[A-Za-z0-9/]+$")
TIMEOUT_SECONDS = 10
# The waits before the second and the third try.
WAITS = (5, 30)


class Opener(Protocol):
    """What ``send`` needs of an opener."""

    def open(self, fullurl: urllib.request.Request, *, timeout: float) -> object:
        """Make the request and return a response that can be closed."""


class InputError(Exception):
    """What was given on standard input cannot be used."""


class TellError(Exception):
    """Slack did not take the message. The text has no secret in it."""


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Follow no redirect, so that the address goes nowhere else."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        return None


def read_input(stream: IO[str]) -> tuple[str, str]:
    """Return the address and the text read from a stream.

    The first line is the address. All that follows is the text, with its last
    newline taken off.
    """
    content = stream.read()
    address, _, text = content.partition("\n")
    if not ADDRESS_PATTERN.fullmatch(address):
        raise InputError("The Slack address cannot be used.")
    text = text.removesuffix("\n")
    if not text.strip():
        raise InputError("There is no message.")
    return address, text


def build_opener() -> urllib.request.OpenerDirector:
    """Make an opener that follows no redirect."""
    return urllib.request.build_opener(_RefuseRedirect)


def _try_once(opener: Opener, request: urllib.request.Request) -> tuple[bool, str]:
    """Make one request. Return whether to try again, and what to tell if not."""
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS):
            return False, ""
    except urllib.error.HTTPError as error:
        status = error.code
        retry = status == 429 or 500 <= status <= 599
        return retry, f"HTTP status {status}"
    except Exception as error:  # noqa: BLE001 - only the class is told
        return True, f"a network error, {type(error).__name__}"


def send(
    address: str,
    text: str,
    *,
    opener: Opener | None = None,
    sleep: Callable[[float], None] | None = None,
) -> None:
    """Post the text to the address, trying at most three times.

    A network error, HTTP 429 and a 5xx status are tried again after 5 seconds
    and then after 30. Any other status is not. Raises TellError, with no
    address in it, when Slack did not take the message.
    """
    opener = opener if opener is not None else build_opener()
    sleep = sleep if sleep is not None else time.sleep
    request = urllib.request.Request(
        address,
        data=json.dumps({"text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    told = ""
    for attempt in range(len(WAITS) + 1):
        if attempt:
            sleep(WAITS[attempt - 1])
        retry, told = _try_once(opener, request)
        if not told:
            return
        if not retry:
            break
    raise TellError(f"Slack did not take the message ({told}).") from None


def main(
    stdin: IO[str] | None = None,
    opener: Opener | None = None,
    sleep: Callable[[float], None] | None = None,
) -> int:
    """Read the address and the text, post them, and return the exit status."""
    stdin = stdin if stdin is not None else sys.stdin
    try:
        address, text = read_input(stdin)
    except InputError as error:
        print(error, file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 - only the class is told
        print(
            f"Standard input cannot be read ({type(error).__name__}).", file=sys.stderr
        )
        return 2
    try:
        send(address, text, opener=opener, sleep=sleep)
    except TellError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - only the class is told
        print(
            f"Slack did not take the message (an error, {type(error).__name__}).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
