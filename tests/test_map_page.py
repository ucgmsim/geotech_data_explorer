import html
import re
import sqlite3
from pathlib import Path

import plotly
import pytest
from builders import BUILD_ID, give_cautions_of_improved_ground, make_data_dir
from flask.testing import FlaskClient
from plotly_escapes import undo_plotly_escapes
from visible_text import printed_missing_words

from geotech_data_explorer import create_app, data, filters, plotting


def page(client: FlaskClient, **query: str):
    return client.get("/", query_string=query)


def test_bad_data_stops_the_app_from_starting(tmp_path: Path):
    folder = make_data_dir(tmp_path / "data", curated_schema_version=4)
    with pytest.raises(data.DataError, match="this app reads version 3"):
        create_app(
            {"SECRET_KEY": "x", "DATA_DIR": str(folder)},
            instance_path=str(tmp_path / "instance"),
        )


def test_health_names_the_build(client: FlaskClient):
    assert client.get("/health").get_json() == {
        "status": "ok",
        "build_id": BUILD_ID,
        "built_at": "2026-01-02T03:04:05Z",
        "package_version": "1.0.0",
    }


def test_the_map_page(client: FlaskClient):
    response = page(client)
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Showing 5 soundings and boreholes from 4 NZGD records" in text
    assert (
        "5 soundings and boreholes match your query: 2 with a Vs30 estimate for the selected correlations; 3 without."
        in text
    )
    assert "Database built on 2 January 2026 with geotech_extract 1.0.0" in text
    links = undo_plotly_escapes(text)
    assert (
        "/record/1001#cpt-20000001" in links
        and "/record/1002#borehole-30000001" in links
    )
    assert "hammer" not in text.lower()


OTHER_COUNTS = "Also shown, without a Vs30 estimate: "


def test_the_map_page_counts_the_velocity_profiles_and_dilatometer_tests(
    client: FlaskClient,
):
    text = page(client).get_data(as_text=True)
    assert "Showing 5 soundings and boreholes from 4 NZGD records" in text
    counts = OTHER_COUNTS + "3 velocity profiles and 2 dilatometer tests."
    # Below the counts of the soundings and boreholes that match the query.
    assert text.index("3 without.") < text.index(counts)
    assert (
        "The histogram is of soundings and boreholes only: 2 are in it; "
        "3 have no value for this parameter."
    ) in text


# The paragraph above the map: what is said of every marker, and what is said
# of the velocity profiles and dilatometer tests when there is one.
ABOUT_THE_MARKERS = (
    "Click a marker to open the page of its record at that test. The size of a "
    "sounding's or a borehole's marker follows the absolute Vs30 log residual "
    "with Foster (2019), with a smallest size where there is none. It is grey "
    "where there is no value for the selected colour parameter."
)
ABOUT_THE_OTHER_TESTS = (
    "Velocity profiles (green) and dilatometer tests (dark blue) have no Vs30 "
    "estimate and keep their colour and size. Click their name in the map key to "
    "hide or show them: where a record also holds a sounding, its marker can lie "
    "underneath."
)


@pytest.mark.parametrize(
    ("query", "with_others"),
    [
        ({}, True),
        ({"query": 'type_prefix == "DMT"'}, True),
        ({"query": 'type_prefix == "BH"'}, False),
        ({"vs30_availability": "available"}, False),
        ({"query": "vs30 >"}, False),
    ],
)
def test_the_paragraph_above_the_map_speaks_of_the_other_tests_when_shown(
    client: FlaskClient, query: dict, with_others: bool
):
    text = page(client, **query).get_data(as_text=True)
    assert ABOUT_THE_MARKERS in text
    assert (ABOUT_THE_MARKERS + " " + ABOUT_THE_OTHER_TESTS in text) is with_others
    assert ("Velocity profiles (green)" in text) is with_others


@pytest.mark.parametrize(
    ("query", "status", "shown"),
    [
        (
            {"query": 'type_prefix == "DMT"'},
            200,
            "0 velocity profiles and 2 dilatometer tests.",
        ),
        (
            {"vs30_availability": "available"},
            200,
            "0 velocity profiles and 0 dilatometer tests.",
        ),
        (
            {"vs30_availability": "unavailable"},
            200,
            "3 velocity profiles and 2 dilatometer tests.",
        ),
        ({"query": "vs30 >"}, 400, "0 velocity profiles and 0 dilatometer tests."),
        (
            {"query": "test_id in [40000001, 50000002]"},
            200,
            "1 velocity profile and 1 dilatometer test.",
        ),
    ],
)
def test_the_filter_and_the_availability_choose_the_other_tests_too(
    client: FlaskClient, query: dict, status: int, shown: str
):
    response = page(client, **query)
    assert response.status_code == status
    assert OTHER_COUNTS + shown in response.get_data(as_text=True)


def test_the_dilatometer_tests_alone_are_on_the_map(client: FlaskClient):
    text = page(client, query='type_prefix == "DMT"').get_data(as_text=True)
    assert "Showing 0 soundings and boreholes from 0 NZGD records" in text
    assert "No tests match" not in text
    links = undo_plotly_escapes(text)
    assert "/record/1007#dilatometer-50000001" in links
    assert "#velocity_profile-" not in links and "#cpt-" not in links


def test_a_click_on_a_velocity_profile_or_a_dilatometer_test_opens_its_section(
    client: FlaskClient,
):
    links = undo_plotly_escapes(page(client).get_data(as_text=True))
    assert "/record/1007#dilatometer-50000001" in links
    assert "/record/1001#velocity_profile-40000001" in links
    record = client.get("/record/1007").get_data(as_text=True)
    assert 'id="dilatometer-50000001"' in record


def _delete_the_other_tests(data_dir: Path) -> None:
    with sqlite3.connect(data_dir / "curated.db") as writable:
        for table in (
            "velocity_reading",
            "velocity_profile",
            "dilatometer_reading",
            "dilatometer",
        ):
            writable.execute(f"DELETE FROM {table}")


# The id that Plotly makes up for each figure of a page.
FIGURE_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _histogram_and_counts(text: str) -> str:
    """Give the counts and the histogram of the map page.

    The line of the other tests is taken out, and so are Plotly's ids.
    """
    part = text[
        text.index('<div class="record-count">') : text.index(
            '<div class="geonet-upload-section">'
        )
    ]
    part = re.sub(f"<p>{OTHER_COUNTS}[^<]*</p>", "", part)
    return FIGURE_ID.sub("id", part)


@pytest.mark.parametrize("field", list(plotting.LABELS))
def test_the_other_tests_leave_the_histogram_and_the_counts_as_they_are(
    client: FlaskClient, data_dir: Path, field: str
):
    with_others = page(client, colour_by=field, hist_by=field).get_data(as_text=True)
    _delete_the_other_tests(data_dir)
    without = page(client, colour_by=field, hist_by=field).get_data(as_text=True)
    assert OTHER_COUNTS + "3 velocity profiles and 2 dilatometer tests." in with_others
    assert OTHER_COUNTS + "0 velocity profiles and 0 dilatometer tests." in without
    assert "The histogram is of" in _histogram_and_counts(with_others)
    assert _histogram_and_counts(with_others) == _histogram_and_counts(without)


def test_the_tests_without_coordinates_are_counted_of_every_kind(
    client: FlaskClient, data_dir: Path
):
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(
            "UPDATE record SET latitude = NULL, longitude = NULL "
            "WHERE record_id = 10000001"
        )
    text = page(client).get_data(as_text=True)
    # The two soundings of record 1001 and its velocity profile.
    assert "3 tests have no usable coordinates and cannot be placed on the map." in text


@pytest.mark.parametrize(
    ("query", "shown"),
    [
        ({"vs30_correlation": "boore_2011"}, "3 with a Vs30 estimate"),
        (
            {"vs30_availability": "available"},
            "Showing 2 soundings and boreholes from 1 NZGD records",
        ),
        (
            {"vs30_availability": "unavailable"},
            "Showing 3 soundings and boreholes from 3 NZGD records",
        ),
        (
            {"query": 'type_prefix == "BH"'},
            "Showing 2 soundings and boreholes from 2 NZGD records",
        ),
        (
            {"query": "vs30_method == 'direct'"},
            "Showing 1 soundings and boreholes from 1 NZGD records",
        ),
        (
            {"query": "hammer_efficiency_percent > 60"},
            "Showing 1 soundings and boreholes from 1 NZGD records",
        ),
        (
            {"query": 'investigation_date > "2020-01-01"'},
            "Showing 3 soundings and boreholes from 2 NZGD records",
        ),
        (
            {"colour_by": "type_prefix", "hist_by": "max_depth_m"},
            "Showing 5 soundings and boreholes",
        ),
        (
            {"query": "cpt_id > 20000001"},
            "Showing 2 soundings and boreholes from 2 NZGD records",
        ),
        (
            {"query": "borehole_id.isna()"},
            "Showing 3 soundings and boreholes from 2 NZGD records",
        ),
        (
            {"query": "cpt_id != 20000001"},
            "Showing 4 soundings and boreholes from 4 NZGD records",
        ),
    ],
)
def test_choices_and_filters(client: FlaskClient, query: dict, shown: str):
    response = page(client, **query)
    assert response.status_code == 200 and shown in response.get_data(as_text=True)


@pytest.mark.parametrize(
    "query",
    [
        {"vs30_correlation": "direct"},
        {"cpt_vs_correlation": "nope"},
        {"spt_vs_correlation": "nope"},
        {"colour_by": "type_number_code"},
        {"hist_by": "nope"},
        {"vs30_availability": "nope"},
    ],
)
def test_an_unknown_choice_is_a_bad_request(client: FlaskClient, query: dict):
    assert page(client, **query).status_code == 400


@pytest.mark.parametrize(
    "old_name",
    ["extracted_gwl", "spt_id", "report_id", "deepest_depth", "model_vs30_foster_2019"],
)
def test_an_old_field_name_is_an_unknown_field(client: FlaskClient, old_name: str):
    response = page(client, query=f"{old_name} > 1")
    assert (
        response.status_code == 400
        and f"Unknown field: {old_name}" in response.get_data(as_text=True)
    )
    assert f"Unknown field: {old_name}" in client.get(
        "/validate", query_string={"query": f"{old_name} > 1"}
    ).get_data(as_text=True)


def test_live_validation_accepts_every_field(client: FlaskClient):
    from geotech_data_explorer import fields

    for field in fields.FIELDS:
        expression = {
            "text": f'{field.name} == "x"',
            "number": f"{field.name} > 1",
            "bool": f"{field.name} == True",
        }[field.kind]
        assert (
            client.get("/validate", query_string={"query": expression}).get_data(
                as_text=True
            )
            == ""
        ), field.name


def test_the_hover_text_names_the_chosen_correlations(client: FlaskClient):
    text = undo_plotly_escapes(
        page(
            client, cpt_vs_correlation="mcgann_2015", spt_vs_correlation="kwak_2015"
        ).get_data(as_text=True)
    )
    assert "210.00 m/s (mcgann_2015, boore_2004)" in text
    assert "190.00 m/s (kwak_2015, boore_2004)" in text


def test_source_text_is_escaped(client: FlaskClient):
    text = page(client).get_data(as_text=True)
    assert "BH_1006 <b>.pdf" not in text
    # Escaped once by html.escape before it went into the figure.
    assert "BH_1006 &lt;b&gt;.pdf" in undo_plotly_escapes(text)


# The tests below are carried over from the tests of the old app.


@pytest.mark.parametrize("choice", ["all", "available", "unavailable"])
def test_the_counts_of_the_query_come_before_the_availability_choice(
    client: FlaskClient, choice: str
):
    text = page(client, vs30_availability=choice).get_data(as_text=True)
    assert (
        "5 soundings and boreholes match your query: 2 with a Vs30 estimate for the selected correlations; 3 without."
        in text
    )
    assert 'id="availability-select"' in text
    assert f'<option value="{choice}" selected>' in text


def test_the_histogram_counts_the_values_it_draws(client: FlaskClient):
    text = page(client, query="vs30 > 250", hist_by="vs30").get_data(as_text=True)
    assert (
        "Showing 1 soundings and boreholes" in text
        and "The histogram is of soundings and boreholes only: 1 are in it; 0 have no value"
        in text
    )


@pytest.mark.parametrize("query", ["nzgd_id < 0", "casing_diameter_mm.notna()"])
def test_an_empty_selection_renders(client: FlaskClient, query: str):
    response = page(client, query=query)
    assert response.status_code == 200
    assert (
        "Showing 0 soundings and boreholes from 0 NZGD records" in response.text
        and "No tests match" in response.text
    )


def test_a_histogram_without_values_renders(client: FlaskClient):
    response = page(client, query="vs30.isna()", colour_by="vs30", hist_by="vs30")
    assert response.status_code == 200
    assert (
        "No values available" in response.text
        and "The histogram is of soundings and boreholes only: 0 are in it; 3 have no value"
        in response.text
    )


@pytest.mark.parametrize("query", ["vs30 >", '@__import__("os").getcwd()'])
def test_a_bad_query_is_a_bad_request(client: FlaskClient, query: str):
    assert page(client, query=query).status_code == 400


@pytest.mark.parametrize(
    "query",
    ["vs30_available / vs30_available > 0", "vs30.isna() / vs30.notna() > 0"],
)
def test_arithmetic_on_true_or_false_is_refused_and_not_an_error_of_the_server(
    client: FlaskClient, query: str
):
    assert page(client, query=query).status_code == 400
    response = client.get("/validate", query_string={"query": query})
    assert response.status_code == 200 and "Unsupported filter syntax" in response.text


@pytest.mark.parametrize("query", ["unknown > 0", '__import__("os").system("id")'])
def test_rejected_query_is_explained_on_map_and_live_validation(
    client: FlaskClient, query: str
):
    with pytest.raises(filters.QueryError) as rejected:
        filters.filter_tests(filters.empty_query_frame(), query)
    message = html.escape(str(rejected.value))
    response = client.get("/", query_string={"query": query})
    assert response.status_code == 400
    assert message in response.text
    assert message in client.get("/validate", query_string={"query": query}).text


def test_the_help_page_lists_the_fields_and_the_place_names(client: FlaskClient):
    response = client.get("/query_help")
    assert response.status_code == 200
    for shown in (
        "<code>investigation_date</code>",
        "<code>hammer_efficiency_percent</code>",
        "<code>North Auckland</code>",
        "<code>Te Aro</code>",
    ):
        assert shown in response.text, shown
    assert "record_created_on" not in response.text


def test_mounted_urls_and_matching_plotly(client: FlaskClient):
    response = client.get("/", environ_overrides={"SCRIPT_NAME": "/nzgd"})
    assert response.status_code == 200
    assert 'hx-get="/nzgd/validate"' in response.text
    assert f"/nzgd/assets/plotly-{plotly.__version__}.min.js" in response.text
    assert "/nzgd/record/1001#cpt-20000001" in undo_plotly_escapes(response.text)
    with client.get(f"/assets/plotly-{plotly.__version__}.min.js") as javascript:
        assert javascript.status_code == 200
        assert javascript.mimetype == "text/javascript"
    assert client.get("/assets/plotly-unknown.min.js").status_code == 404


def test_the_app_reads_its_secret_and_its_data_folder_from_the_environment(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("SECRET_KEY", "environment-test-key")
    monkeypatch.setenv("GEOTECH_DATA_DIR", str(data_dir))
    app = create_app(instance_path=str(tmp_path / "instance"))
    assert app.secret_key == "environment-test-key"
    assert app.config["DATA_DIR"] == str(data_dir)
    assert app.config["BUILD_INFO"].build_id == BUILD_ID


def test_the_data_folder_is_in_the_instance_folder_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("SECRET_KEY", "environment-test-key")
    monkeypatch.delenv("GEOTECH_DATA_DIR", raising=False)
    folder = make_data_dir(tmp_path / "instance" / "data")
    assert create_app(instance_path=str(tmp_path / "instance")).config[
        "DATA_DIR"
    ] == str(folder)


def test_test_config_can_supply_secret(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    app = create_app(
        {"SECRET_KEY": "test-config-key", "DATA_DIR": str(data_dir)},
        instance_path=str(tmp_path),
    )
    assert app.secret_key == "test-config-key"


def test_secret_is_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(instance_path=str(tmp_path))


def test_the_map_page_prints_no_word_of_a_missing_value(client: FlaskClient):
    # The figures' scripts are taken out first; see visible_text.py.
    assert printed_missing_words(page(client).get_data(as_text=True)) == []


def test_the_hover_text_of_the_map_gives_the_caution_of_a_test(
    client: FlaskClient, data_dir: Path
):
    another = "<br>Caution: may belong to another investigation"
    improved = "<br>Caution: may be of improved ground"
    text = undo_plotly_escapes(page(client).get_data(as_text=True))
    assert text.count(another) == 2 and improved not in text
    give_cautions_of_improved_ground(data_dir)
    text = undo_plotly_escapes(page(client).get_data(as_text=True))
    assert text.count(improved) == 4
    assert f"{improved}; may belong to another investigation" in text
    assert "HIDDENVSCOMMENT" not in text
    # The caution is joined after the filter.
    text = undo_plotly_escapes(
        page(client, query="test_id == 40000003").get_data(as_text=True)
    )
    assert f"{improved}; may belong to another investigation" in text


def test_the_caution_is_not_a_field_of_the_filter(client: FlaskClient):
    response = page(client, query='caution == ""')
    assert response.status_code == 400
    assert "Unknown field: caution" in response.get_data(as_text=True)


def test_the_sentence_of_the_histogram_stands_before_its_plot(client: FlaskClient):
    # Plotly draws the plot at the full height of its column, over whatever
    # follows it there.
    text = page(client).get_data(as_text=True)
    column = text[text.index('<div class="histogram-container">') :]
    assert column.index("The histogram is of soundings and boreholes only") < (
        column.index('class="plotly-graph-div"')
    )


def test_the_heading_names_every_kind_of_test(client: FlaskClient):
    text = page(client).get_data(as_text=True)
    assert (
        "<h1>CPT, SPT, velocity and dilatometer data extracted from NZGD records</h1>"
        in text
    )
