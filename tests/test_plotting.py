"""The figures: the map's markers, sizes and hover text, the histogram, and the
plots of a sounding's trace and of a borehole's SPT tests."""

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pytest

from geotech_data_explorer import data, plotting, queries


@pytest.fixture
def map_frame(data_dir: Path) -> pd.DataFrame:
    with data.open_data(data_dir) as conn:
        frame = queries.map_tests(
            conn, "andrus_2007_pleistocene", "brandenberg_2010", "boore_2004"
        )
    frame["test_url"] = "/record"
    return frame


STATIONS = pd.DataFrame(columns=["lat", "lon", "name"])
# The correlations of map_frame, for each kind of test.
CORRELATIONS = {"cpt": "andrus_2007_pleistocene", "borehole": "brandenberg_2010"}


def test_unavailable_markers_and_shared_size_scale(map_frame: pd.DataFrame):
    figure, mapped = plotting.map_figure(map_frame, "vs30", STATIONS, CORRELATIONS)
    assert mapped == 5
    missing, available = figure.data
    assert len(missing.lat) == 3 and len(available.lat) == 2
    assert all(0 < size <= missing.marker.sizeref for size in missing.marker.size)
    assert missing.marker.sizeref == available.marker.sizeref
    assert missing.marker.sizemin == available.marker.sizemin == 4

    # Filtering to tests without estimates still produces visible minimum
    # markers and avoids zero/NaN size references.
    figure, mapped = plotting.map_figure(
        map_frame.loc[~map_frame.vs30_available], "vs30", STATIONS, CORRELATIONS
    )
    assert mapped == 3
    assert figure.data[0].marker.sizeref > 0
    assert figure.data[0].marker.sizemin == 4


def _hover(figure: go.Figure) -> dict[str, list]:
    return {row[1]: row for trace in figure.data for row in trace.customdata.tolist()}


def test_the_hover_text_names_the_test_the_correlation_and_the_method(
    map_frame: pd.DataFrame,
):
    figure, _ = plotting.map_figure(map_frame, "type_prefix", STATIONS, CORRELATIONS)
    hover = _hover(figure)
    assert hover["Sounding 20000001"][2:5] == [
        "CPT_1001_a.xlsx",
        "15.00",
        "200.00 m/s (andrus_2007_pleistocene, boore_2004)",
    ]
    assert (
        hover["Sounding 20000002"][4] == "300.00 m/s (andrus_2007_pleistocene, direct)"
    )
    assert hover["Borehole 30000001"][4] == "Unavailable for selected correlations"
    assert hover["Borehole 30000003"][2] == "BH_1006 &lt;b&gt;.pdf"


def test_the_hover_text_names_the_correlation_of_each_kind(data_dir: Path):
    with data.open_data(data_dir) as conn:
        frame = queries.map_tests(conn, "mcgann_2015", "kwak_2015", "boore_2004")
    frame["test_url"] = "/record"
    figure, _ = plotting.map_figure(
        frame,
        "vs30",
        STATIONS,
        {"cpt": "mcgann_2015", "borehole": "kwak_2015"},
    )
    hover = _hover(figure)
    assert hover["Sounding 20000001"][4] == "210.00 m/s (mcgann_2015, boore_2004)"
    assert hover["Borehole 30000001"][4] == "190.00 m/s (kwak_2015, boore_2004)"


# Carried over from the tests of the old app: an extreme Vs30 limits the colour
# scale only; the histogram and the hover keep the value as it is.
def test_an_extreme_vs30_limits_only_the_colour_scale(map_frame: pd.DataFrame):
    map_frame.loc[map_frame["test_id"] == 20000002, "vs30"] = 100000.0
    figure, _ = plotting.map_figure(map_frame, "vs30", STATIONS, CORRELATIONS)
    assert figure.layout.coloraxis.cmax < 100000.0
    assert "100000.00 m/s (andrus_2007_pleistocene, direct)" in [
        row[4] for row in figure.data[1].customdata
    ]
    histogram, missing = plotting.histogram_figure(map_frame, "vs30")
    assert sorted(histogram.data[0].x) == [200.0, 100000.0] and missing == 3


def _notes(figure: go.Figure) -> list[str]:
    return [note.text for note in figure.layout.annotations]


def test_a_sounding_is_drawn_in_three_panels(data_dir: Path):
    with data.open_data(data_dir) as conn:
        full = plotting.cpt_figure(queries.cpt_readings(conn, 20000001))
        no_pressure = plotting.cpt_figure(queries.cpt_readings(conn, 20000002))
    assert [len(trace.y) for trace in full.data] == [3, 3, 3]
    assert _notes(full).count("Not measured") == 0
    assert [len(trace.y) for trace in no_pressure.data] == [3, 3, 0]
    assert _notes(no_pressure).count("Not measured") == 1


def test_a_sounding_without_cone_resistance_is_drawn():
    readings = pd.DataFrame(
        {
            "depth_m": [1.0, 2.0],
            "qc_mpa": [None, None],
            "fs_mpa": [0.1, 0.2],
            "u2_mpa": [0.0, 0.1],
        }
    )
    figure = plotting.cpt_figure(readings)
    assert [len(trace.y) for trace in figure.data] == [0, 2, 2]
    assert _notes(figure).count("Not measured") == 1
    (note,) = [n for n in figure.layout.annotations if n.text == "Not measured"]
    assert (note.xref, note.yref) == ("x domain", "y domain")


def test_a_sounding_without_readings_has_three_notes():
    readings = pd.DataFrame(columns=["depth_m", "qc_mpa", "fs_mpa", "u2_mpa"])
    figure = plotting.cpt_figure(readings)
    assert [len(trace.y) for trace in figure.data] == [0, 0, 0]
    assert _notes(figure).count("Not measured") == 3


def test_the_line_of_a_sounding_breaks_where_readings_are_missing():
    readings = pd.DataFrame(
        {
            "depth_m": [1.0, 2.0, 3.0],
            "qc_mpa": [1.0, 2.0, 3.0],
            "fs_mpa": [0.1, None, 0.3],
            "u2_mpa": [0.0, 0.1, 0.2],
        }
    )
    figure = plotting.cpt_figure(readings)
    # The missing reading stays in the trace, as a gap: without it, the line
    # would run on from 1 m to 3 m as if it had been measured there.
    assert [list(pd.isna(trace.x)) for trace in figure.data] == [
        [False, False, False],
        [False, True, False],
        [False, False, False],
    ]
    assert [list(trace.y) for trace in figure.data] == [[1.0, 2.0, 3.0]] * 3
    assert not any(trace.connectgaps for trace in figure.data)
    assert _notes(figure).count("Not measured") == 0


def test_the_spt_tests_of_a_borehole_are_drawn(data_dir: Path):
    with data.open_data(data_dir) as conn:
        both = plotting.spt_figure(queries.spt_tests(conn, 30000001))
        zero = plotting.spt_figure(queries.spt_tests(conn, 30000003))
    assert [trace.name for trace in both.data] == ["N value", "Refused"]
    assert list(both.data[0].x) == [12, 30] and list(both.data[0].y) == [1.5, 4.5]
    # Steps that change half-way between two tests, never a slanted line.
    assert both.data[0].line.shape == "vhv"
    assert list(both.data[1].x) == [50] and list(both.data[1].y) == [3.0]
    assert both.data[1].marker.symbol == "x"
    assert "in the main drive" in both.data[1].hovertext[0]
    assert [trace.name for trace in zero.data] == ["N value"]
    assert list(zero.data[0].x) == [5, 0]


def test_the_spt_figure_is_made_for_every_shape_of_tests(data_dir: Path):
    with data.open_data(data_dir) as conn:
        full = queries.spt_tests(conn, 30000001)
        empty = queries.spt_tests(conn, 30000002)
    refused_only = full[full["refusal"].notna()]
    assert [t.name for t in plotting.spt_figure(refused_only).data] == ["Refused"]
    assert [
        t.name for t in plotting.spt_figure(full[full["n_value"].notna()]).data
    ] == ["N value"]
    assert plotting.spt_figure(empty).data == ()


def test_the_words_of_a_refusal_are_escaped_in_the_hover_text():
    tests = pd.DataFrame(
        {"depth_m": [1.0], "n_value": [pd.NA], "refusal": ["<b>x</b>"]}
    ).astype({"n_value": "Int64"})
    figure = plotting.spt_figure(tests)
    assert "<b>" not in figure.data[0].hovertext[0]
