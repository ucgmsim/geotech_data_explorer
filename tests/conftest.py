"""The made-up databases, and an app and a client that read them."""

from pathlib import Path

import pytest
from builders import make_data_dir
from flask import Flask
from flask.testing import FlaskClient

from geotech_data_explorer import create_app


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """A folder with the three made-up databases of the new shape."""
    return make_data_dir(tmp_path / "data")


@pytest.fixture
def app(data_dir: Path, tmp_path: Path) -> Flask:
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "fixture-session-key",
            "DATA_DIR": str(data_dir),
            "GEONET_STATIONS_PATH": None,
        },
        instance_path=str(tmp_path),
    )


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()
