"""Tests of docker/mantle/slack_post.py, which posts one message to Slack.

No test reaches the network: each gives its own opener, or checks a path that
makes no request.
"""

import importlib.util
import io
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Self

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "docker" / "mantle" / "slack_post.py"
ADDRESS = "https://hooks.slack.com/services/T0000/B0000/xxxxxxxxxxxxxxxx"

_spec = importlib.util.spec_from_file_location("slack_post", SCRIPT)
slack_post = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(slack_post)


class FakeResponse:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class FakeOpener:
    """Answers each request from a list: an exception is raised, else it is a 200."""

    def __init__(self, *answers: Exception | None) -> None:
        self.answers = list(answers)
        self.requests = []
        self.timeouts = []

    def open(
        self, request: urllib.request.Request, timeout: float | None = None
    ) -> FakeResponse:
        self.requests.append(request)
        self.timeouts.append(timeout)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse()


def http_error(status: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(ADDRESS, status, "x", {}, None)


def run(
    opener: FakeOpener, text: str = "hello", address: str = ADDRESS
) -> tuple[int, list[float]]:
    sleeps: list[float] = []
    code = slack_post.main(io.StringIO(f"{address}\n{text}\n"), opener, sleeps.append)
    return code, sleeps


def test_a_message_is_posted_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    opener = FakeOpener(None)
    code, sleeps = run(opener, "line one\nline two")
    assert code == 0
    assert sleeps == []
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.full_url == ADDRESS
    assert request.get_method() == "POST"
    assert json.loads(request.data) == {"text": "line one\nline two"}
    assert request.get_header("Content-type") == "application/json"
    assert opener.timeouts == [10]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_a_server_error_is_tried_three_times() -> None:
    opener = FakeOpener(http_error(503), http_error(503), None)
    code, sleeps = run(opener)
    assert code == 0
    assert len(opener.requests) == 3
    assert sleeps == [5, 30]


def test_three_failures_give_status_1(capsys: pytest.CaptureFixture[str]) -> None:
    opener = FakeOpener(http_error(503), http_error(503), http_error(503))
    code, sleeps = run(opener)
    assert code == 1
    assert sleeps == [5, 30]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Slack did not take the message (HTTP status 503).\n"


def test_a_refusal_of_slack_is_not_tried_again(
    capsys: pytest.CaptureFixture[str],
) -> None:
    opener = FakeOpener(http_error(404))
    code, sleeps = run(opener)
    assert code == 1
    assert len(opener.requests) == 1
    assert sleeps == []
    assert "HTTP status 404" in capsys.readouterr().err


def test_too_many_requests_is_tried_again() -> None:
    opener = FakeOpener(http_error(429), None)
    code, sleeps = run(opener)
    assert code == 0
    assert sleeps == [5]


def test_a_network_error_names_its_class_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    error = urllib.error.URLError(f"cannot reach {ADDRESS}")
    opener = FakeOpener(error, error, error)
    code, _ = run(opener)
    assert code == 1
    err = capsys.readouterr().err
    assert err == "Slack did not take the message (a network error, URLError).\n"
    for part in (ADDRESS, "T0000", "B0000", "xxxxxxxxxxxxxxxx"):
        assert part not in err


def test_an_unexpected_error_names_its_class_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class OddError(Exception):
        pass

    # A failure outside the request, such as one in the sleep, ends in main.
    def bad_sleep(_: float) -> None:
        raise OddError(ADDRESS)

    opener = FakeOpener(http_error(503))
    code = slack_post.main(io.StringIO(f"{ADDRESS}\nhi\n"), opener, bad_sleep)
    assert code == 1
    err = capsys.readouterr().err
    assert err == "Slack did not take the message (an error, OddError).\n"
    assert ADDRESS not in err


def test_no_redirect_is_followed() -> None:
    opener = slack_post.build_opener()
    handlers = [
        h for h in opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler)
    ]
    assert len(handlers) == 1
    request = urllib.request.Request(ADDRESS, data=b"{}", method="POST")
    redirected = handlers[0].redirect_request(
        request, None, 302, "Found", {}, "https://example.org/"
    )
    assert redirected is None


@pytest.mark.parametrize(
    "address",
    [
        "",
        "http://hooks.slack.com/services/T/B/x",
        "https://example.org/services/T/B/x",
        ADDRESS + "?a=b",
        ADDRESS + " x",
    ],
)
def test_another_address_is_refused(
    address: str, capsys: pytest.CaptureFixture[str]
) -> None:
    opener = FakeOpener()
    code, _ = run(opener, address=address)
    assert code == 2
    assert opener.requests == []
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "The Slack address cannot be used.\n"


@pytest.mark.parametrize(
    "stdin", [f"{ADDRESS}\n", f"{ADDRESS}\n\n", ADDRESS, f"{ADDRESS}\n  \n"]
)
def test_an_empty_message_is_refused(
    stdin: str, capsys: pytest.CaptureFixture[str]
) -> None:
    opener = FakeOpener()
    code = slack_post.main(io.StringIO(stdin), opener, lambda _: None)
    assert code == 2
    assert opener.requests == []
    assert capsys.readouterr().err == "There is no message.\n"


def test_only_the_last_newline_of_the_text_is_taken_off() -> None:
    assert slack_post.read_input(io.StringIO(f"{ADDRESS}\na\n\nb\n\n")) == (
        ADDRESS,
        "a\n\nb\n",
    )


def test_the_script_runs_isolated(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        input="not an address\nhello\n",
        capture_output=True,
        text=True,
        cwd=tmp_path,
        check=False,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == "The Slack address cannot be used.\n"
