"""Run the installer's real inline application check without Docker or sudo."""

import shlex
from pathlib import Path

import pytest

from geotech_data_explorer import create_app, views

INSTALLER = Path(__file__).resolve().parents[1] / "docker/mantle/install-public.sh"


@pytest.mark.parametrize("has_stations", [True, False])
def test_installer_checks_default_stations_in_a_request_context(
    data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    has_stations: bool,
):
    station_file = tmp_path / "default-stations.ll"
    station_file.write_text("172.63 -43.53 DEPLOYMENT_TEST\n" if has_stations else "")
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "deployment-test-only",
            "DATA_DIR": str(data_dir),
            "GEONET_STATIONS_PATH": str(station_file),
            "SESSION_COOKIE_SECURE": True,
        },
        instance_path=str(tmp_path / "instance"),
    )
    monkeypatch.setattr("geotech_data_explorer.create_app", lambda: app)
    # Execute the actual Python passed to the diagnostic container, so shell
    # edits cannot silently bypass or duplicate the application check in tests.
    command = INSTALLER.read_text().split(
        '--entrypoint python "$NZGD_MAP_IMAGE_ID" -c ', 1
    )[1]
    arguments = shlex.shlex(command, posix=True)
    arguments.whitespace_split = True
    code = compile(next(arguments), str(INSTALLER), "exec")
    if has_stations:
        exec(code, {})  # noqa: S102 - execute the repository-owned diagnostic verbatim.
        assert "1 GeoNet stations loaded" in capsys.readouterr().out
    else:
        with pytest.raises(AssertionError):
            exec(code, {})  # noqa: S102 - execute the repository-owned diagnostic verbatim.


def test_the_repository_holds_the_station_file_of_the_newest_release(
    tmp_path: Path, data_dir: Path
):
    """A new base needs the file, so it must be here and the app must read it."""
    mantle = Path(__file__).resolve().parents[1] / "docker/mantle"
    newest = max((mantle / "releases").iterdir()) / "deployment.env"
    (name,) = [
        line.partition("=")[2]
        for line in newest.read_text().splitlines()
        if line.startswith("NZGD_MAP_STATIONS_NAME=")
    ]
    app = create_app(
        {
            "SECRET_KEY": "test",
            "DATA_DIR": str(data_dir),
            "GEONET_STATIONS_PATH": str(mantle / name),
        },
        instance_path=str(tmp_path / "instance"),
    )
    with app.test_request_context():
        stations = views.load_geonet_stations()
    assert len(stations) == 872
    assert not stations.isna().any(axis=None)
