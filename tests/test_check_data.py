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
        == f"ok: build {BUILD_ID}, 5 tests on the map, pages: /, /record/1001, /record/1002"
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


def test_a_map_with_no_sounding_leaves_that_page_out(
    data_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from geotech_data_explorer import queries

    real = queries.map_tests

    def without_soundings(*arguments: str):
        frame = real(*arguments)
        return frame[frame["test_kind"] != "cpt"]

    monkeypatch.setattr(queries, "map_tests", without_soundings)
    assert check_data.main([str(data_dir), "--render"]) == 0
    assert (
        capsys.readouterr().out.strip()
        == f"ok: build {BUILD_ID}, 2 tests on the map, pages: /, /record/1002"
    )
