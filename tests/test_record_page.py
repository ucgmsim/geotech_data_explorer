import re
import sqlite3
from pathlib import Path

import pandas as pd
import pytest
from flask.testing import FlaskClient
from visible_text import printed_missing_words

from geotech_data_explorer import records


def test_a_record_page_shows_the_record(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    for shown in (
        "CPT_1001",
        "Investigation 1001",
        "2020-03-04",
        "Christchurch City",
        "Central City",
        "250.00",
        "listed",
    ):
        assert shown in text, shown


def test_a_record_without_some_values_says_so(client: FlaskClient):
    text = client.get("/record/1003").get_data(as_text=True)
    assert "CPT_1003" in text and "Not available" in text


def test_a_merged_record_leads_to_the_record_that_holds_its_tests(client: FlaskClient):
    response = client.get("/record/1005")
    assert response.status_code == 301 and response.headers["Location"].endswith(
        "/record/1001"
    )


@pytest.mark.parametrize(
    "path",
    [
        "/record/9999",
        "/record/0",
        "/record/abc",
        "/cpt/CPT_1001",
        "/spt/BH_1002",
        "/download_cpt_data/CPT_1001_data.csv",
    ],
)
def test_what_is_not_there_is_not_found(client: FlaskClient, path: str):
    assert client.get(path).status_code == 404


def test_a_number_too_large_for_sqlite_is_not_found(client: FlaskClient):
    assert client.get("/record/99999999999999999999999").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        # Past Python's limit on the digits of an int.
        pytest.param("/record/" + "9" * 5000, id="5000 digits"),
        # A leading zero would give record 1001 a second address.
        pytest.param("/record/01001", id="leading zero"),
        pytest.param("/record/١٠٠١", id="Arabic-Indic digits"),
        # 2**63, one above the largest integer SQLite holds.
        pytest.param("/record/9223372036854775808", id="2**63"),
    ],
)
def test_a_number_not_written_as_an_id_is_not_found(client: FlaskClient, path: str):
    assert client.get(path).status_code == 404


def test_a_record_of_another_kind_has_a_page(client: FlaskClient):
    response = client.get("/record/1007")
    assert response.status_code == 200
    assert (
        "No soundings or boreholes are stored for this record. Other kinds of test "
        "(velocity profiles, dilatometer tests) are not shown yet."
    ) in response.get_data(as_text=True)


# Carried over from the tests of the old app, which checked the filter through its pages.
@pytest.mark.parametrize(
    ("value", "precision", "shown"),
    [
        (250.0, 2, "250.00"),
        (-43.5, 6, "-43.500000"),
        (7, 0, "7"),
        (None, 2, "Not available"),
        (float("nan"), 2, "Not available"),
        (float("inf"), 2, "Not available"),
        (pd.NA, 2, "Not available"),
        ("not a number", 2, "Not available"),
    ],
)
def test_the_number_filter(value: object, precision: int, shown: str):
    assert records.format_number(value, precision) == shown


def test_each_sounding_has_a_section(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    for shown in (
        'id="cpt-20000001"',
        'id="cpt-20000002"',
        "CPT_1001_a.xlsx",
        "1.70",
        "measured",
        "target depth",
        'id="cpt-20000001-plot"',
        'href="#cpt-20000002"',
    ):
        assert shown in text, shown
    assert "No soundings or boreholes are stored for this record." not in text


def test_a_sounding_without_pore_pressure_is_drawn(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    assert 'id="cpt-20000002-plot"' in text and "Not measured" in text


def test_text_that_is_never_shown_is_not_on_the_page(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    assert "Example Street" not in text


def test_a_sounding_without_readings_is_still_shown(
    client: FlaskClient, data_dir: Path
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("DELETE FROM cpt_reading WHERE cpt_id = 20000003")
    response = client.get("/record/1003")
    assert response.status_code == 200
    assert 'id="cpt-20000003-plot"' in response.get_data(as_text=True)


def test_a_borehole_has_a_section(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    for shown in (
        'id="borehole-30000001"',
        "BH_1002.ags",
        "AGS",
        "75.00",
        'id="borehole-30000001-plot"',
        "in the main drive",
        "sand + silt",
        "gravel",
        "2.000",
    ):
        assert shown in text, shown
    assert "No soundings or boreholes are stored for this record." not in text


def test_a_refused_test_is_shown_as_refused(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    assert '"name":"Refused"' in text.replace(" ", "") and "cross at N = 50" in text


def test_what_the_file_writes_of_a_test_is_not_on_the_page(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    assert "50/75mm" not in text and "5/6//7/7/8/8" not in text


def test_a_borehole_without_tests_or_without_layers_says_so(client: FlaskClient):
    assert "No SPT tests are stored for this borehole." in client.get(
        "/record/1004"
    ).get_data(as_text=True)
    text = client.get("/record/1006").get_data(as_text=True)
    assert "No soil layers are stored for this borehole." in text
    assert "BH_1006 &lt;b&gt;.pdf" in text


def test_the_estimates_of_a_sounding_are_listed(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    for shown in (
        "Vs30 estimates",
        "measured or stated",
        "andrus_2007_pleistocene",
        "mcgann_2015",
        "200.00",
        "210.00",
        "300.00",
        "the profile does not reach 30 m",
        "the profile reaches 30 m",
    ):
        assert shown in text, shown


def test_a_test_without_any_estimate_gives_its_reasons(client: FlaskClient):
    text = client.get("/record/1006").get_data(as_text=True)
    assert "fewer than 2 usable readings" in text


def test_a_borehole_that_was_not_estimated_says_so(client: FlaskClient):
    text = client.get("/record/1004").get_data(as_text=True)
    assert "No Vs30 estimate was attempted for this borehole." in text


def test_an_n_value_of_zero_is_shown_as_zero(client: FlaskClient):
    text = client.get("/record/1006").get_data(as_text=True)
    assert "<td>4.00</td><td>0</td>" in text
    assert "<td>4.00</td><td>Not available</td>" not in text


def test_the_row_of_a_refused_test_has_its_words_and_no_n_value(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    assert "<td>3.00</td><td>Not available</td><td>in the main drive</td>" in text


def _section(text: str, anchor: str) -> str:
    """The text of one test's section: from its anchor to the next test's anchor."""
    start = text.index(f'id="{anchor}"')
    following = re.search(r'id="(?:cpt|borehole)-\d+"', text[start + 1 :])
    return text[start : start + 1 + following.start()] if following else text[start:]


def test_within_a_correlation_the_estimated_row_comes_first(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    first = _section(text, "cpt-20000001")
    assert first.index("<td>boore_2004</td><td>200.00") < first.index(
        "<td>andrus_2007_pleistocene</td><td>direct</td>"
    )
    second = _section(text, "cpt-20000002")
    assert second.index("<td>direct</td><td>300.00") < second.index(
        "<td>andrus_2007_pleistocene</td><td>boore_2004</td>"
    )


def test_the_profile_of_an_estimate_is_shown_in_its_columns(client: FlaskClient):
    section = _section(
        client.get("/record/1001").get_data(as_text=True), "cpt-20000001"
    )
    # Profile from, profile to and largest gap, in that order.
    assert (
        "<td>andrus_2007_pleistocene</td><td>boore_2004</td><td>200.00</td>"
        "<td>0.20</td><td>-0.22</td><td>0.02</td><td>15.00</td><td>7.50</td>"
    ) in section


def test_a_borehole_shows_what_the_estimates_took(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    section = _section(text, "borehole-30000001")
    assert (
        "<th>Groundwater depth (m)</th><td>1.50</td>"
        "<th>Where it came from</th><td>model</td>"
    ) in section


def test_a_missing_number_of_the_estimates_says_so(client: FlaskClient):
    text = client.get("/record/1002").get_data(as_text=True)
    section = _section(text, "borehole-30000001")
    assert (
        "<td>kwak_2015</td><td>boore_2004</td><td>190.00</td><td>0.30</td>"
        "<td>-0.27</td><td>Not available</td><td>Not available</td>"
        "<td>Not available</td>"
    ) in section


@pytest.mark.parametrize("nzgd_id", [1001, 1002, 1003, 1004, 1006, 1007])
def test_no_page_prints_the_word_of_a_missing_value(client: FlaskClient, nzgd_id: int):
    # The script and style elements are taken out first; see visible_text.py.
    page = client.get(f"/record/{nzgd_id}").get_data(as_text=True)
    assert printed_missing_words(page) == []


def test_a_missing_groundwater_kind_leaves_no_brackets(client: FlaskClient):
    text = client.get("/record/1001").get_data(as_text=True)
    section = _section(text, "cpt-20000002")
    assert "<td>Not available</td><th>Assumed" in section
    assert "<td>2.00 (assumed)</td>" in section


def test_a_table_is_shown_with_none_for_every_missing_value():
    table = pd.DataFrame(
        {
            "a": [1.5, float("nan")],
            "b": pd.array([3, None], dtype="Int64"),
            "c": pd.Series(["x", None], dtype="str"),
            "d": [None, "y"],
            "e": pd.to_datetime(["2026-01-02", None]),
        }
    )
    rows = records.shown_rows(table)
    assert rows[0] == {
        "a": 1.5,
        "b": 3,
        "c": "x",
        "d": None,
        "e": pd.Timestamp("2026-01-02"),
    }
    assert rows[1] == {"a": None, "b": None, "c": None, "d": "y", "e": None}
    assert str(rows[0]["b"]) == "3"
