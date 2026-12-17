"""Check that the preview's checks work out what to expect from a data folder."""

import importlib.util
import socket
import sqlite3
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from builders import make_data_dir
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.serving import make_server
from werkzeug.wrappers import Response

from geotech_data_explorer import create_app

SCRIPT = Path(__file__).resolve().parents[1] / "docker/check_preview.py"


def _load_script():
    """Import docker/check_preview.py, which is a script and not in a package."""
    spec = importlib.util.spec_from_file_location("check_preview", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_preview"] = module
    spec.loader.exec_module(module)
    return module


check_preview = _load_script()


@pytest.fixture(autouse=True)
def short_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait 30 seconds for a server that is not there."""
    monkeypatch.setattr(check_preview, "WAIT_TRIES", 2)
    monkeypatch.setattr(check_preview, "WAIT_SECONDS", 0)


@pytest.fixture
def served_origin(data_dir: Path, tmp_path: Path) -> Iterator[str]:
    """Serve the app of ``data_dir`` under /nzgd in a thread, and give its origin."""
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "fixture-session-key",
            "DATA_DIR": str(data_dir),
            "GEONET_STATIONS_PATH": None,
            "SESSION_COOKIE_NAME": "nzgd_session",
            "SESSION_COOKIE_PATH": "/nzgd",
        },
        instance_path=str(tmp_path / "instance"),
    )
    mounted = DispatcherMiddleware(Response("not here", status=404), {"/nzgd": app})
    server = make_server("127.0.0.1", 0, mounted)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()


def test_what_to_expect_of_the_made_up_data(data_dir: Path):
    found = check_preview.expected(data_dir)
    assert found.tests == 5
    assert found.records == 4
    assert found.with_estimate == {"boore_2004": 2, "boore_2011": 3}
    assert found.sounding == (1001, 20000001)
    assert found.borehole == (1002, 30000001)
    assert found.readings == 3
    assert found.spt_tests == 3
    assert found.soil_layers == 2


def test_the_checks_pass_on_the_app(
    served_origin: str, data_dir: Path, capsys: pytest.CaptureFixture
):
    status = check_preview.main([served_origin, "--data", str(data_dir), "--app-only"])
    output = capsys.readouterr()
    assert status == 0, output.err
    assert output.out.rstrip().endswith(
        f"All preview checks passed for build {check_preview.expected(data_dir).build_id}."
    )


def test_data_of_another_build_fails_the_first_check(
    served_origin: str, tmp_path: Path, capsys: pytest.CaptureFixture
):
    other = make_data_dir(
        tmp_path / "other",
        curated_build_id="other-build",
        context_build_id="other-build",
        vs30_build_id="other-build",
        vs30_curated_build_id="other-build",
    )
    status = check_preview.main([served_origin, "--data", str(other), "--app-only"])
    error = capsys.readouterr().err
    assert status == 1
    assert "other-build" in error and "2026-01-02T03:04:05Z-abc1234" in error


def test_a_page_with_another_count_fails_with_a_sentence(
    served_origin: str, tmp_path: Path, capsys: pytest.CaptureFixture
):
    # Same build id, one sounding fewer: the page shows one test more than the
    # folder says.
    other = make_data_dir(tmp_path / "other")
    with sqlite3.connect(other / "curated.db") as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM cpt_reading WHERE cpt_id = 20000003")
        conn.execute("DELETE FROM cpt WHERE cpt_id = 20000003")
    status = check_preview.main([served_origin, "--data", str(other), "--app-only"])
    error = capsys.readouterr().err
    assert status == 1
    assert "the map shows 5 tests, expected 4" in error
    assert "Traceback" not in error


def test_a_server_that_is_not_there_ends_in_one_sentence(
    data_dir: Path, capsys: pytest.CaptureFixture
):
    status = check_preview.main(
        ["http://127.0.0.1:1", "--data", str(data_dir), "--app-only"]
    )
    error = capsys.readouterr().err
    assert status == 1
    assert error.count("\n") == 1 and "Traceback" not in error
    assert "http://127.0.0.1:1" in error


def test_only_a_local_origin_is_checked(data_dir: Path, capsys: pytest.CaptureFixture):
    status = check_preview.main(
        ["http://example.org", "--data", str(data_dir), "--app-only"]
    )
    assert status == 1
    assert "local HTTP origin" in capsys.readouterr().err


def test_a_connection_that_is_accepted_and_dropped_ends_in_one_sentence(
    data_dir: Path, capsys: pytest.CaptureFixture
):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def drop_connections() -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            connection.close()

    thread = threading.Thread(target=drop_connections, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    try:
        status = check_preview.main([origin, "--data", str(data_dir), "--app-only"])
    finally:
        listener.close()
        thread.join(timeout=10)
    error = capsys.readouterr().err
    assert status == 1
    assert error.startswith(f"Cannot reach the preview at {origin}: ")
    assert error.count("\n") == 1 and "Traceback" not in error


def test_a_folder_whose_databases_cannot_be_read_ends_in_one_sentence(
    tmp_path: Path, capsys: pytest.CaptureFixture
):
    folder = tmp_path / "empty_files"
    folder.mkdir()
    for name in ("curated.db", "site_context.db", "vs30_estimates.db"):
        (folder / name).touch()
    status = check_preview.main(["http://127.0.0.1:1", "--data", str(folder)])
    error = capsys.readouterr().err
    assert status == 1
    assert error.count("\n") == 1 and "Traceback" not in error
    assert "data folder" in error


def test_an_answer_that_is_not_json_ends_in_one_sentence(
    data_dir: Path, capsys: pytest.CaptureFixture
):
    class NotJson(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), NotJson)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        status = check_preview.main([origin, "--data", str(data_dir), "--app-only"])
    finally:
        server.shutdown()
        thread.join(timeout=10)
        server.server_close()
    error = capsys.readouterr().err
    assert status == 1
    assert error.startswith("FAIL the preview's answer could not be read")
    assert "/nzgd/health answers the build id" in error
    assert error.count("\n") == 1 and "Traceback" not in error


def test_a_folder_without_a_build_row_ends_in_one_sentence(
    data_dir: Path, capsys: pytest.CaptureFixture
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DELETE FROM build_info")
    status = check_preview.main(["http://127.0.0.1:1", "--data", str(data_dir)])
    error = capsys.readouterr().err
    assert status == 1
    assert "build_info" in error
    assert error.count("\n") == 1 and "Traceback" not in error


def test_the_sounding_to_open_is_the_first_with_readings(data_dir: Path):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DELETE FROM cpt_reading WHERE cpt_id = 20000001")
    found = check_preview.expected(data_dir)
    assert found.sounding[1] != 20000001 and found.readings > 0
