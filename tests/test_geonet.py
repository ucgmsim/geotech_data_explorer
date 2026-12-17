"""The GeoNet station overlay: uploads, the default file, and the session."""

import os
import tempfile
import time
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

import pytest
from flask import Flask, template_rendered
from flask.testing import FlaskClient


@contextmanager
def _templates(app: Flask):
    contexts = []

    def capture(sender: Flask, template: object, context: dict, **extra):
        contexts.append(context)

    template_rendered.connect(capture, app)
    try:
        yield contexts
    finally:
        template_rendered.disconnect(capture, app)


def test_geonet_toggle_preserves_selection(client: FlaskClient):
    target = "/?vs30_availability=unavailable&vs30_correlation=boore_2011"
    response = client.post("/toggle_geonet_visibility", data={"return_to": target})
    assert response.headers["Location"] == target
    with client.session_transaction() as session:
        assert session["show_geonet_stations"] == "off"
    assert client.post("/upload_geonet").headers["Location"] == "/"
    assert (
        client.post("/clear_geonet", data={"return_to": "https://example.com"}).headers[
            "Location"
        ]
        == "/"
    )


@pytest.mark.parametrize(
    "route", ["/upload_geonet", "/clear_geonet", "/toggle_geonet_visibility"]
)
@pytest.mark.parametrize(
    "target",
    [
        "/?query=x\r\nSet-Cookie: a=b",
        "/\n",
        "/\r",
        "/?query=\x00",
        "/\t",
        "/\x7f",
        "/\x85",
        # An address that urlsplit raises on.
        "//[",
    ],
)
def test_a_return_address_with_a_control_character_leads_to_the_map(
    client: FlaskClient, route: str, target: str
):
    response = client.post(route, data={"return_to": target})
    assert response.status_code == 302 and response.headers["Location"] == "/"


def test_geonet_upload_replace_clear_and_fallback(
    app: Flask, client: FlaskClient, tmp_path: Path
):
    uploads = tmp_path / "uploads"
    app.config["GEONET_UPLOAD_FOLDER"] = str(uploads)
    default = tmp_path / "default.ll"
    default.write_text("172.6 -43.5 DEFAULT\n")
    app.config["GEONET_STATIONS_PATH"] = str(default)
    target = "/?vs30_availability=unavailable&query=vs30.isna()"

    def upload(content: bytes, filename: str):
        return client.post(
            "/upload_geonet",
            data={"geonet_file": (BytesIO(content), filename), "return_to": target},
        )

    assert upload(b"ignored", "stations.exe").headers["Location"] == target
    with client.session_transaction() as session:
        assert "user_geonet_file" not in session
    assert (
        upload(
            b"lon,lat,name\n172.5,-43.4,CUSTOM\n500,-43,INVALID\n", "stations.csv"
        ).headers["Location"]
        == target
    )
    with client.session_transaction() as session:
        first = uploads / session["user_geonet_file"]
    assert first.is_file()
    response = client.get("/", query_string={"colour_by": "type_prefix"})
    assert response.status_code == 200
    assert '"CUSTOM"' in response.text
    assert '"INVALID"' not in response.text
    assert '"DEFAULT"' not in response.text

    # A replacement removes the old temporary upload. Invalid station contents
    # fall back to the configured file without stopping the map from loading.
    assert upload(b"invalid\n", "replacement.ll").status_code == 302
    assert not first.exists()
    with client.session_transaction() as session:
        second = uploads / session["user_geonet_file"]
    assert second.is_file()
    assert '"DEFAULT"' in client.get("/").text
    assert (
        client.post("/clear_geonet", data={"return_to": target}).headers["Location"]
        == target
    )
    assert not second.exists()
    with client.session_transaction() as session:
        assert "user_geonet_file" not in session


def test_geonet_uploads_are_kept_out_of_the_shared_temporary_directory(
    app: Flask, client: FlaskClient
):
    client.post(
        "/upload_geonet",
        data={"geonet_file": (BytesIO(b"172.5 -43.4 CUSTOM\n"), "stations.ll")},
    )
    with client.session_transaction() as session:
        name = session["user_geonet_file"]
    assert not (Path(tempfile.gettempdir()) / name).exists()
    assert [path.name for path in Path(app.instance_path).rglob(name)] == [name]
    assert '"CUSTOM"' in client.get("/").text


@pytest.mark.parametrize(
    "name",
    [
        "../outside.ll",
        "<absolute>",
        "inside.ll",
        "0123456789abcdef0123456789abcdef_inside.ll",
        "0123456789ABCDEF0123456789ABCDEF.ll",
        "0123456789abcdef0123456789abcde.ll",
        "0123456789abcdef0123456789abcdef.exe",
        "<link>",
    ],
)
def test_forged_geonet_session_cannot_read_or_delete_other_files(
    app: Flask, client: FlaskClient, tmp_path: Path, name: str
):
    # The session is signed, but a leaked key would let anyone choose its value.
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    app.config["GEONET_UPLOAD_FOLDER"] = str(uploads)
    outside = tmp_path / "outside.ll"
    outside.write_text("172.6 -43.5 OUTSIDE\n")
    if name == "<absolute>":
        name = str(outside)
    elif name == "<link>":
        name = "0123456789abcdef0123456789abcdef.ll"
        (uploads / name).symlink_to(outside)
    elif "/" not in name:
        # Present in the folder, but not a name that upload_geonet creates.
        (uploads / name).write_text("172.6 -43.5 OUTSIDE\n")
    files = set(tmp_path.rglob("*"))
    with client.session_transaction() as session:
        session["user_geonet_file"] = name
    assert '"OUTSIDE"' not in client.get("/").text
    client.post("/clear_geonet", data={"return_to": "/"})
    assert set(tmp_path.rglob("*")) == files


def test_oldest_geonet_uploads_are_removed_beyond_the_storage_limit(
    app: Flask, client: FlaskClient, tmp_path: Path
):
    # Requests without a session never replace an earlier upload, so unbounded
    # uploads could fill the server's disk.
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    app.config.update(GEONET_UPLOAD_FOLDER=str(uploads), GEONET_MAX_UPLOADS=2)
    oldest, older = uploads / f"{'1' * 32}.ll", uploads / f"{'2' * 32}.csv"
    for age, path in [(7200, oldest), (3600, older)]:
        path.write_text("172.6 -43.5 OLD\n")
        os.utime(path, (time.time() - age,) * 2)
    client.post(
        "/upload_geonet",
        data={"geonet_file": (BytesIO(b"172.5 -43.4 NEW\n"), "new.ll")},
    )
    with client.session_transaction() as session:
        newest = uploads / session["user_geonet_file"]
    assert set(uploads.iterdir()) == {older, newest}


def test_malformed_optional_station_file_does_not_break_map(
    app: Flask, client: FlaskClient, tmp_path: Path
):
    broken = tmp_path / "broken.csv"
    broken.write_bytes(b"\xff\xfe\x00")
    app.config["GEONET_STATIONS_PATH"] = str(broken)
    with _templates(app) as contexts:
        response = client.get("/")
    assert response.status_code == 200
    assert not contexts[-1]["geonet_stations_available"]
