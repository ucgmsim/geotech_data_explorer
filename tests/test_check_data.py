import errno
import logging
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from builders import BUILD_ID, make_data_dir

from geotech_data_explorer import check_data


def test_good_data_is_ok(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check_data.main([str(data_dir)]) == 0
    assert capsys.readouterr().out.strip() == f"ok: build {BUILD_ID}"


def test_the_pages_can_be_made(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert (
        capsys.readouterr().out.strip()
        == f"ok: build {BUILD_ID}, 5 soundings and boreholes on the map, "
        "pages: /, /record/1001, /record/1002, /record/1007"
    )


# Each emptying leaves the made-up data with fewer velocity profiles or
# dilatometer tests, and the pages that the check then asks for.
@pytest.mark.parametrize(
    ("emptied", "pages"),
    [
        (
            [
                "DELETE FROM velocity_reading",
                "DELETE FROM velocity_profile",
                "DELETE FROM dilatometer_reading",
                "DELETE FROM dilatometer",
            ],
            "/, /record/1001, /record/1002",
        ),
        # The first velocity profile is then on record 1007.
        (
            [
                "DELETE FROM velocity_reading WHERE velocity_profile_id = 40000001",
                "DELETE FROM velocity_profile WHERE velocity_profile_id = 40000001",
                "DELETE FROM dilatometer_reading",
                "DELETE FROM dilatometer",
            ],
            "/, /record/1001, /record/1002, /record/1007",
        ),
        (
            ["DELETE FROM velocity_reading", "DELETE FROM velocity_profile"],
            "/, /record/1001, /record/1002, /record/1007",
        ),
    ],
    ids=["neither", "a velocity profile of 1007 only", "dilatometer tests only"],
)
def test_data_without_some_velocity_profiles_or_dilatometer_tests_is_accepted(
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    emptied: list[str],
    pages: str,
) -> None:
    for sql in emptied:
        _change(data_dir / "curated.db", sql)
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert capsys.readouterr().out.strip() == (
        f"ok: build {BUILD_ID}, 5 soundings and boreholes on the map, pages: {pages}"
    )


# A record merged into another answers 301, so the check asks for the first
# test of each kind on a record that is not merged.
@pytest.mark.parametrize(
    ("merged", "into", "pages"),
    [
        # Every dilatometer test is on 1007, so none is asked for.
        ("10000007", "10000006", "/, /record/1001, /record/1002"),
        # The first sounding and the first velocity profile are on 1001; the
        # next ones are on 1003 and 1007.
        ("10000001", "10000003", "/, /record/1003, /record/1002, /record/1007"),
    ],
    ids=["1007 into 1006", "1001 into 1003"],
)
def test_the_tests_of_a_merged_record_are_not_asked_for(
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    merged: str,
    into: str,
    pages: str,
) -> None:
    _change(
        data_dir / "curated.db",
        "UPDATE record SET merged_into_record_id = ? WHERE record_id = ?",
        into,
        merged,
    )
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert capsys.readouterr().out.strip() == (
        f"ok: build {BUILD_ID}, 5 soundings and boreholes on the map, pages: {pages}"
    )


def test_data_whose_soundings_are_all_on_merged_records_is_refused(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _change(data_dir / "curated.db", "DELETE FROM cpt_reading WHERE cpt_id = 20000003")
    _change(data_dir / "curated.db", "DELETE FROM cpt WHERE cpt_id = 20000003")
    _change(
        data_dir / "curated.db",
        "UPDATE record SET merged_into_record_id = 10000003 WHERE record_id = 10000001",
    )
    assert _refused(data_dir, capsys, "--render") == (
        "refused: the databases hold no sounding"
    )


def test_a_page_of_a_dilatometer_test_that_fails_is_refused(
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from geotech_data_explorer import queries

    monkeypatch.setattr(queries, "dilatometer_readings", lambda *arguments: 1 / 0)
    assert _refused(data_dir, capsys, "--render") == (
        "refused: the page /record/1007 answered 500"
    )


def test_bad_data_is_refused_in_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_data_dir(tmp_path / "data", vs30_shape_version=3)
    assert check_data.main([str(folder), "--render"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("refused: ")
    assert "this app reads version 2" in captured.err


def test_a_page_that_fails_is_refused(
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from geotech_data_explorer import queries

    monkeypatch.setattr(queries, "soundings", lambda *arguments: 1 / 0)
    assert check_data.main([str(data_dir), "--render"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert "refused: the page /record/1001 answered 500" in captured.err


def test_it_runs_as_a_module(data_dir: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "geotech_data_explorer.check_data", str(data_dir)],
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[1],
    )
    assert (done.returncode, done.stdout.strip()) == (0, f"ok: build {BUILD_ID}")


def test_a_folder_that_does_not_exist_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_data.main([str(tmp_path / "nowhere"), "--render"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("refused: ")


def test_a_read_only_folder_is_not_written_to(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def listing() -> dict[str, tuple[int, int]]:
        return {
            path.name: (path.stat().st_size, path.stat().st_mtime_ns)
            for path in data_dir.iterdir()
        }

    before = listing()
    data_dir.chmod(stat.S_IRUSR | stat.S_IXUSR)
    for path in data_dir.iterdir():
        path.chmod(stat.S_IRUSR)
    try:
        assert check_data.main([str(data_dir), "--render"]) == 0
    finally:
        data_dir.chmod(stat.S_IRWXU)
        for path in data_dir.iterdir():
            path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert listing() == before
    assert capsys.readouterr().out.startswith("ok: build ")


def test_no_instance_folder_is_left_behind(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from geotech_data_explorer import queries

    temporary = tmp_path / "temporary"
    temporary.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary))
    monkeypatch.setattr("tempfile.tempdir", None)
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert os.listdir(temporary) == []
    monkeypatch.setattr(queries, "soundings", lambda *arguments: 1 / 0)
    assert check_data.main([str(data_dir), "--render"]) == 1
    assert os.listdir(temporary) == []


@pytest.fixture
def known_logger(monkeypatch: pytest.MonkeyPatch) -> logging.Logger:
    """The app's logger, enabled, with one handler that writes to standard error."""
    logger = logging.getLogger("geotech_data_explorer")
    monkeypatch.setattr(logger, "disabled", False)
    monkeypatch.setattr(logger, "propagate", False)
    monkeypatch.setattr(logger, "handlers", [logging.StreamHandler()])
    return logger


def _logger_state(logger: logging.Logger) -> tuple[bool, bool, list[logging.Handler]]:
    return logger.disabled, logger.propagate, logger.handlers[:]


def test_the_logger_is_as_it_was_after_a_success(
    data_dir: Path, known_logger: logging.Logger
) -> None:
    before = _logger_state(known_logger)
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert _logger_state(known_logger) == before


def test_the_logger_is_quiet_and_as_it_was_after_a_refused_page(
    data_dir: Path,
    known_logger: logging.Logger,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from geotech_data_explorer import queries

    monkeypatch.setattr(queries, "soundings", lambda *arguments: 1 / 0)
    before = _logger_state(known_logger)
    assert check_data.main([str(data_dir), "--render"]) == 1
    assert _logger_state(known_logger) == before
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "Traceback" not in err


def test_the_logger_is_as_it_was_after_another_exception(
    data_dir: Path, known_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch
) -> None:
    from geotech_data_explorer import queries

    monkeypatch.setattr(queries, "map_tests", lambda *arguments: 1 / 0)
    before = _logger_state(known_logger)
    with pytest.raises(ZeroDivisionError):
        check_data.main([str(data_dir), "--render"])
    assert _logger_state(known_logger) == before


def test_a_failing_page_is_one_line_when_run_as_a_module_in_a_child_process(
    data_dir: Path,
) -> None:
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DROP TABLE cpt_reading")
    conn.close()
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "geotech_data_explorer.check_data",
            str(data_dir),
            "--render",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[1],
    )
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.count("\n") == 1
    assert done.stderr.startswith("refused: the page /record/1001 answered 500")


def test_databases_that_cannot_be_read_are_refused_in_one_line(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DROP TABLE spt_test")
    conn.close()
    assert check_data.main([str(data_dir), "--render"]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("refused: the databases could not be read: ")


def _change(path: Path, sql: str, *params: str) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute(sql, params)
    conn.close()


def _refused(folder: Path, capsys: pytest.CaptureFixture[str], *options: str) -> str:
    """Run the check, and give what it printed, which must be one refusal."""
    assert check_data.main([str(folder), *options]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("refused: ") and "Traceback" not in captured.err
    return captured.err.strip()


@pytest.mark.parametrize(
    ("emptied", "message"),
    [
        ("DELETE FROM cpt", "the databases hold no sounding"),
        ("DELETE FROM spt_test", "the databases hold no borehole with an SPT test"),
    ],
)
def test_data_without_a_sounding_or_an_spt_test_is_refused(
    data_dir: Path, capsys: pytest.CaptureFixture[str], emptied: str, message: str
) -> None:
    _change(data_dir / "curated.db", emptied)
    assert _refused(data_dir, capsys, "--render") == f"refused: {message}"


@pytest.mark.parametrize("method", ["andrus_2007_pleistocene", "brandenberg_2010"])
def test_a_default_correlation_the_databases_do_not_hold_is_refused(
    data_dir: Path, capsys: pytest.CaptureFixture[str], method: str
) -> None:
    _change(
        data_dir / "vs30_estimates.db",
        "DELETE FROM vs30_method WHERE method = ?",
        method,
    )
    assert _refused(data_dir, capsys, "--render") == (
        f"refused: the databases do not hold the default correlation {method}"
    )


# The root account reads whatever the permissions say.
needs_permissions = pytest.mark.skipif(
    os.geteuid() == 0, reason="permissions do not bind the root account"
)


@needs_permissions
def test_a_folder_that_cannot_be_entered_is_refused_in_one_line(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir.chmod(stat.S_IRUSR | stat.S_IWUSR)
    try:
        said = _refused(data_dir, capsys)
    finally:
        data_dir.chmod(stat.S_IRWXU)
    assert said == f"refused: {data_dir} cannot be read by this account"


@needs_permissions
def test_a_file_that_cannot_be_read_is_refused_in_one_line(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = data_dir / "curated.db"
    path.chmod(stat.S_IWUSR)
    try:
        said = _refused(data_dir, capsys, "--render")
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert said == f"refused: {path} cannot be read by this account"


def test_an_error_of_the_system_is_refused_in_one_line(
    data_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A link to itself: the system cannot say whether a file is there.
    path = data_dir / "curated.db"
    path.unlink()
    path.symlink_to(path.name)
    assert _refused(data_dir, capsys).startswith(f"refused: [Errno {errno.ELOOP}]")
