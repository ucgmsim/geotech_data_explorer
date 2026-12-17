import re
from pathlib import Path

from flask.testing import FlaskClient

ROOT = Path(__file__).resolve().parents[1]


def test_the_pages_link_the_stylesheet_at_a_fixed_version_with_a_hash(
    client: FlaskClient,
) -> None:
    for path in ("/", "/query_help", "/record/1001"):
        text = client.get(path).get_data(as_text=True)
        assert "@latest" not in text, path
        link = re.search(r"<link[^>]*almond\.css@[^>]*>", text)
        assert link, path
        assert "almond.css@1.2.2/" in link.group(0), path
        assert 'integrity="sha384-' in link.group(0), path
        assert 'crossorigin="anonymous"' in link.group(0), path


def test_the_stylesheet_is_linked_and_not_copied() -> None:
    copies = [p.name for p in (ROOT / "geotech_data_explorer/static").glob("*almond*")]
    assert copies == []


def test_what_was_tidied_stays_tidied() -> None:
    assert (
        (ROOT / "LICENSE")
        .read_text()
        .startswith("MIT License\n\nCopyright (c) 2026 ucgmsim")
    )
    for gone in (
        "geotech_data_explorer/static/plotly.min.js.gz",
        "geotech_data_explorer/working_map_example.py",
        ".github/workflows/coverage.yml",
        ".github/workflows/wiki.yml",
        "docs/schema-migration.md",
    ):
        assert not (ROOT / gone).exists(), gone
