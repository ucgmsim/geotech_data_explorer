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
from builders import insert, make_data_dir
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.serving import make_server
from werkzeug.wrappers import Response

from geotech_data_explorer import create_app, plotting, records, views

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
    assert found.velocity_profiles == 3
    assert found.dilatometers == 2
    assert found.velocity_profile == (1001, 40000001)
    assert found.dilatometer == (1007, 50000001)
    assert found.velocity_readings == 3
    assert found.dilatometer_readings == 2
    assert found.unmatched == ("velocity_profile", 1007, 40000003)
    assert found.on_map == {"velocity_profile": 3, "dilatometer": 2}


def test_the_first_unmatched_test_is_on_a_record_that_is_not_merged(data_dir: Path):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "UPDATE record SET merged_into_record_id = 10000006 "
            "WHERE record_id = 10000007"
        )
    conn.close()
    assert check_preview.expected(data_dir).unmatched is None


def _without_other_tests(folder: Path) -> None:
    """Delete every velocity profile and dilatometer test of ``folder``."""
    with sqlite3.connect(folder / "curated.db") as conn:
        for table in (
            "velocity_reading",
            "velocity_profile",
            "dilatometer_reading",
            "dilatometer",
        ):
            conn.execute(f"DELETE FROM {table}")
    conn.close()


def test_what_to_expect_of_data_without_velocity_profiles_or_dilatometer_tests(
    data_dir: Path,
):
    _without_other_tests(data_dir)
    found = check_preview.expected(data_dir)
    assert (found.velocity_profiles, found.dilatometers) == (0, 0)
    assert (found.velocity_profile, found.dilatometer) == (None, None)
    assert (found.velocity_readings, found.dilatometer_readings) == (0, 0)
    assert found.unmatched is None
    assert found.on_map == {"velocity_profile": 0, "dilatometer": 0}
    assert found.tests == 5 and found.sounding == (1001, 20000001)


def test_the_checks_pass_on_the_app(
    served_origin: str, data_dir: Path, capsys: pytest.CaptureFixture
):
    status = check_preview.main([served_origin, "--data", str(data_dir), "--app-only"])
    output = capsys.readouterr()
    assert status == 0, output.err
    assert output.out.rstrip().endswith(
        f"All preview checks passed for build {check_preview.expected(data_dir).build_id}."
    )


def test_the_checks_pass_on_an_app_without_velocity_profiles_or_dilatometer_tests(
    served_origin: str, data_dir: Path, capsys: pytest.CaptureFixture
):
    # The app reads data_dir at each request, so it serves the data as it is now.
    _without_other_tests(data_dir)
    status = check_preview.main([served_origin, "--data", str(data_dir), "--app-only"])
    output = capsys.readouterr()
    assert status == 0, output.err
    assert "All preview checks passed for build" in output.out


def test_the_checks_pass_on_an_app_where_no_test_is_unmatched(
    served_origin: str, data_dir: Path, capsys: pytest.CaptureFixture
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        for table in ("velocity_profile", "dilatometer"):
            conn.execute(f"UPDATE {table} SET sounding_match = 'matched'")
    conn.close()
    assert check_preview.expected(data_dir).unmatched is None
    status = check_preview.main([served_origin, "--data", str(data_dir), "--app-only"])
    output = capsys.readouterr()
    assert status == 0, output.err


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
    assert "the map shows 5 soundings and boreholes, expected 4" in error
    assert "Traceback" not in error


def _failure(origin: str, folder: Path, capsys: pytest.CaptureFixture) -> str:
    """Run the checks of ``folder`` on ``origin``; give their one line of failure."""
    status = check_preview.main([origin, "--data", str(folder), "--app-only"])
    error = capsys.readouterr().err
    assert status == 1
    assert error.count("\n") == 1 and "Traceback" not in error
    return error.strip()


def test_a_page_with_another_count_of_velocity_profiles_fails_with_a_sentence(
    served_origin: str, data_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture
):
    # The app serves one profile fewer than the folder holds.
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "DELETE FROM velocity_reading WHERE velocity_profile_id = 40000002"
        )
        conn.execute(
            "DELETE FROM velocity_profile WHERE velocity_profile_id = 40000002"
        )
    conn.close()
    other = make_data_dir(tmp_path / "other")
    assert _failure(served_origin, other, capsys) == (
        "FAIL the map shows 2 velocity profiles, expected 3"
    )


def test_a_page_with_another_count_of_dilatometer_tests_fails_with_a_sentence(
    served_origin: str, tmp_path: Path, capsys: pytest.CaptureFixture
):
    # The folder holds one dilatometer test more than the app serves.
    other = make_data_dir(tmp_path / "other")
    with sqlite3.connect(other / "curated.db") as conn:
        insert(
            conn,
            "dilatometer",
            {
                "dilatometer_id": 50000003,
                "record_id": 10000007,
                "sounding_match": "only",
                "source_file": "DMT_1007_c.xlsx",
                "source_kind": "file of the investigation",
            },
        )
    conn.close()
    assert _failure(served_origin, other, capsys) == (
        "FAIL the map shows 2 dilatometer tests, expected 3"
    )


@pytest.mark.parametrize(
    ("table", "column", "test_id"),
    [
        ("velocity_profile", "velocity_profile_id", 40000001),
        ("dilatometer", "dilatometer_id", 50000001),
    ],
)
def test_a_missing_section_fails_with_a_sentence(
    served_origin: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
    table: str,
    column: str,
    test_id: int,
):
    # The folder puts the test on record 1002, whose page on the app lacks it.
    other = make_data_dir(tmp_path / "other")
    with sqlite3.connect(other / "curated.db") as conn:
        conn.execute(
            f"UPDATE {table} SET record_id = 10000002 WHERE {column} = ?", (test_id,)
        )
    conn.close()
    assert _failure(served_origin, other, capsys) == (
        f'FAIL the page of record 1002 has no id="{table}-{test_id}"'
    )


@pytest.mark.parametrize("kind", ["dilatometer", "velocity_profile"])
def test_a_map_without_a_layer_fails_with_a_sentence(
    served_origin: str,
    data_dir: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
):
    # The app gives the layer of this kind another name.
    layers = [
        (layer_kind, "Another layer" if layer_kind == kind else name, colour, size)
        for layer_kind, name, colour, size in plotting.OTHER_LAYERS
    ]
    monkeypatch.setattr(plotting, "OTHER_LAYERS", layers)
    name = {"velocity_profile": "Velocity profiles", "dilatometer": "Dilatometer tests"}
    assert _failure(served_origin, data_dir, capsys) == (
        f"FAIL the map has no layer {name[kind]}"
    )


def test_the_checks_pass_where_no_dilatometer_test_can_be_placed_on_the_map(
    served_origin: str, data_dir: Path, capsys: pytest.CaptureFixture
):
    # Record 1007 holds every dilatometer test; without coordinates the map
    # draws no layer of them, though it counts them.
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "UPDATE record SET latitude = NULL, longitude = NULL "
            "WHERE record_id = 10000007"
        )
    conn.close()
    found = check_preview.expected(data_dir)
    assert found.dilatometers == 2 and found.on_map["dilatometer"] == 0
    status = check_preview.main([served_origin, "--data", str(data_dir), "--app-only"])
    output = capsys.readouterr()
    assert status == 0, output.err


def test_a_layer_of_tests_without_readings_is_still_asked_for(
    served_origin: str,
    data_dir: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
):
    # No dilatometer test has a reading, so none is opened; the map still
    # draws them, and the app here names their layer otherwise.
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DELETE FROM dilatometer_reading")
    conn.close()
    assert check_preview.expected(data_dir).dilatometer is None
    layers = [
        (kind, "Another layer" if kind == "dilatometer" else name, colour, size)
        for kind, name, colour, size in plotting.OTHER_LAYERS
    ]
    monkeypatch.setattr(plotting, "OTHER_LAYERS", layers)
    assert _failure(served_origin, data_dir, capsys) == (
        "FAIL the map has no layer Dilatometer tests"
    )


@pytest.mark.parametrize(
    ("kind", "link"),
    [
        ("velocity_profile", "/record/1001#velocity_profile-40000001"),
        ("dilatometer", "/record/1007#dilatometer-50000001"),
    ],
)
def test_a_map_without_the_link_of_a_test_fails_with_a_sentence(
    served_origin: str,
    data_dir: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    link: str,
):
    # The app's markers of this kind open the record page at no section.
    urls = views._test_urls
    monkeypatch.setattr(
        views,
        "_test_urls",
        lambda tests: [url.replace(f"#{kind}-", "#elsewhere-") for url in urls(tests)],
    )
    assert _failure(served_origin, data_dir, capsys) == (
        f"FAIL the map has no link {link}"
    )


@pytest.mark.parametrize(
    ("kind", "nzgd_id", "test_id"),
    [
        ("cpt", 1001, 20000001),
        ("borehole", 1002, 30000001),
        ("velocity_profile", 1001, 40000001),
        ("dilatometer", 1007, 50000001),
    ],
)
def test_a_record_page_without_a_plot_fails_with_a_sentence(
    served_origin: str,
    data_dir: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    nzgd_id: int,
    test_id: int,
):
    # The app gives the plots of this kind another id.
    plot_html = records._plot_html
    monkeypatch.setattr(
        records,
        "_plot_html",
        lambda figure, div_id: plot_html(
            figure, div_id.replace(f"{kind}-", "other-", 1)
        ),
    )
    assert _failure(served_origin, data_dir, capsys) == (
        f'FAIL the page of record {nzgd_id} has no id="{kind}-{test_id}-plot"'
    )


def test_an_unmatched_test_without_its_caution_fails_with_a_sentence(
    served_origin: str, tmp_path: Path, capsys: pytest.CaptureFixture
):
    # The folder says that profile 40000002 is unmatched; the app's page has
    # no caution for it.
    other = make_data_dir(tmp_path / "other")
    with sqlite3.connect(other / "curated.db") as conn:
        conn.execute(
            "UPDATE velocity_profile SET sounding_match = 'unmatched' "
            "WHERE velocity_profile_id = 40000002"
        )
    conn.close()
    assert _failure(served_origin, other, capsys) == (
        "FAIL the section velocity_profile-40000002 of record 1007 has no caution"
    )


@pytest.mark.parametrize(
    ("name", "path"),
    [
        (
            "VELOCITY_READINGS_HEADER",
            "/nzgd/record/1001/velocity_profile/40000001/readings.csv",
        ),
        (
            "DILATOMETER_READINGS_HEADER",
            "/nzgd/record/1007/dilatometer/50000001/readings.csv",
        ),
    ],
    ids=["velocity profile", "dilatometer test"],
)
def test_a_download_with_another_header_fails_with_a_sentence(
    served_origin: str,
    data_dir: Path,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    path: str,
):
    monkeypatch.setattr(check_preview, name, "nzgd_id,another_header")
    assert _failure(served_origin, data_dir, capsys).startswith(
        f"FAIL {path} starts with ["
    )


@pytest.mark.parametrize(
    ("table", "reading", "path", "rows"),
    [
        (
            "velocity_reading",
            {
                "velocity_profile_id": 40000001,
                "reading_number": 4,
                "top_depth_m": 15.0,
                "bottom_depth_m": 20.0,
                "velocity_m_per_s": 300.0,
            },
            "/nzgd/record/1001/velocity_profile/40000001/readings.csv",
            3,
        ),
        (
            "dilatometer_reading",
            {
                "dilatometer_id": 50000001,
                "reading_number": 3,
                "depth_m": 3.0,
                "p0_kpa": 140.0,
            },
            "/nzgd/record/1007/dilatometer/50000001/readings.csv",
            2,
        ),
    ],
    ids=["velocity profile", "dilatometer test"],
)
def test_a_download_with_a_missing_row_fails_with_a_sentence(
    served_origin: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture,
    table: str,
    reading: dict,
    path: str,
    rows: int,
):
    # The folder holds one reading more than the app serves.
    other = make_data_dir(tmp_path / "other")
    with sqlite3.connect(other / "curated.db") as conn:
        insert(conn, table, reading)
    conn.close()
    assert _failure(served_origin, other, capsys) == (
        f"FAIL {path} has {rows} rows, expected {rows + 1}"
    )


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
