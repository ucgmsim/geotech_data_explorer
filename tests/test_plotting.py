"""The figures: the map's markers, sizes and hover text, the histogram, and the
plots of a sounding's trace, of a borehole's SPT tests, of a velocity profile
and of a dilatometer test."""

import json
import sqlite3
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import pytest
from builders import give_cautions_of_improved_ground

from geotech_data_explorer import data, plotting, queries


@pytest.fixture
def map_frame(data_dir: Path) -> pd.DataFrame:
    with data.open_data(data_dir) as conn:
        frame = queries.map_tests(
            conn, "andrus_2007_pleistocene", "brandenberg_2010", "boore_2004"
        )
    frame["test_url"] = "/record"
    return frame


def _others(data_dir: Path) -> pd.DataFrame:
    """The velocity profiles and dilatometer tests with their cautions, as the
    map page joins them, each with an address of its own."""
    with data.open_data(data_dir) as conn:
        frame = queries.other_tests(conn).merge(
            queries.other_test_cautions(conn), on=["test_kind", "test_id"], how="left"
        )
    frame["test_url"] = [f"/test/{test_id}" for test_id in frame["test_id"]]
    return frame


@pytest.fixture
def other_frame(data_dir: Path) -> pd.DataFrame:
    return _others(data_dir)


@pytest.fixture
def no_others(other_frame: pd.DataFrame) -> pd.DataFrame:
    return other_frame.iloc[:0]


STATIONS = pd.DataFrame(columns=["lat", "lon", "name"])
ONE_STATION = pd.DataFrame({"lat": [-41.0], "lon": [174.0], "name": ["Station A"]})
# The correlations of map_frame, for each kind of test.
CORRELATIONS = {"cpt": "andrus_2007_pleistocene", "borehole": "brandenberg_2010"}


def test_unavailable_markers_and_shared_size_scale(
    map_frame: pd.DataFrame, no_others: pd.DataFrame
):
    figure, mapped = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, no_others
    )
    assert mapped == 5
    missing, available = figure.data
    assert len(missing.lat) == 3 and len(available.lat) == 2
    assert all(0 < size <= missing.marker.sizeref for size in missing.marker.size)
    assert missing.marker.sizeref == available.marker.sizeref
    assert missing.marker.sizemin == available.marker.sizemin == 4

    # Filtering to tests without estimates still produces visible minimum
    # markers and avoids zero/NaN size references.
    figure, mapped = plotting.map_figure(
        map_frame.loc[~map_frame.vs30_available],
        "vs30",
        STATIONS,
        CORRELATIONS,
        no_others,
    )
    assert mapped == 3
    assert figure.data[0].marker.sizeref > 0
    assert figure.data[0].marker.sizemin == 4


def _hover(figure: go.Figure) -> dict[str, list]:
    # The white markers beneath the layers have no hover text.
    return {
        row[1]: row
        for trace in figure.data
        if trace.customdata is not None
        for row in trace.customdata.tolist()
    }


def _layers(figure: go.Figure) -> tuple[go.Scattermap, go.Scattermap]:
    """The layers of the dilatometer tests and of the velocity profiles."""
    named = {trace.name: trace for trace in figure.data}
    return named["Dilatometer tests"], named["Velocity profiles"]


def test_the_hover_text_names_the_test_the_correlation_and_the_method(
    map_frame: pd.DataFrame, no_others: pd.DataFrame
):
    figure, _ = plotting.map_figure(
        map_frame, "type_prefix", STATIONS, CORRELATIONS, no_others
    )
    hover = _hover(figure)
    assert hover["Sounding 20000001"][2:5] == [
        "CPT_1001_a.xlsx",
        "15.00 m",
        "200.00 m/s (andrus_2007_pleistocene, boore_2004)",
    ]
    assert (
        hover["Sounding 20000002"][4] == "300.00 m/s (andrus_2007_pleistocene, direct)"
    )
    assert hover["Borehole 30000001"][4] == "Unavailable for selected correlations"
    assert hover["Borehole 30000003"][2] == "BH_1006 &lt;b&gt;.pdf"


def test_a_depth_has_its_unit_and_a_missing_depth_has_none(
    map_frame: pd.DataFrame, no_others: pd.DataFrame
):
    map_frame.loc[map_frame["test_id"] == 20000002, "max_depth_m"] = float("nan")
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, no_others
    )
    hover = _hover(figure)
    assert hover["Sounding 20000001"][3] == "15.00 m"
    assert hover["Sounding 20000002"][3] == "Unavailable"
    for trace in figure.data:
        assert "<br>Maximum depth: %{customdata[3]}<br>" in trace.hovertemplate


def test_the_map_is_clear_of_plotlys_buttons(
    map_frame: pd.DataFrame, no_others: pd.DataFrame
):
    # Plotly's buttons lie above the map's top edge, where they cover neither
    # the map nor the title of its colour bar.
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, no_others
    )
    assert figure.layout.margin.t >= 40


def test_the_hover_text_names_the_correlation_of_each_kind(
    data_dir: Path, no_others: pd.DataFrame
):
    with data.open_data(data_dir) as conn:
        frame = queries.map_tests(conn, "mcgann_2015", "kwak_2015", "boore_2004")
    frame["test_url"] = "/record"
    figure, _ = plotting.map_figure(
        frame,
        "vs30",
        STATIONS,
        {"cpt": "mcgann_2015", "borehole": "kwak_2015"},
        no_others,
    )
    hover = _hover(figure)
    assert hover["Sounding 20000001"][4] == "210.00 m/s (mcgann_2015, boore_2004)"
    assert hover["Borehole 30000001"][4] == "190.00 m/s (kwak_2015, boore_2004)"


# Carried over from the tests of the old app: an extreme Vs30 limits the colour
# scale only; the histogram and the hover keep the value as it is.
def test_an_extreme_vs30_limits_only_the_colour_scale(
    map_frame: pd.DataFrame, no_others: pd.DataFrame
):
    map_frame.loc[map_frame["test_id"] == 20000002, "vs30"] = 100000.0
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, no_others
    )
    assert figure.layout.coloraxis.cmax < 100000.0
    assert "100000.00 m/s (andrus_2007_pleistocene, direct)" in [
        row[4] for row in figure.data[1].customdata
    ]
    histogram, missing = plotting.histogram_figure(map_frame, "vs30")
    assert sorted(histogram.data[0].x) == [200.0, 100000.0] and missing == 3


def _notes(figure: go.Figure) -> list[str]:
    return [note.text for note in figure.layout.annotations]


NO_MATCH = "No tests match this selection with available coordinates."


def test_the_other_tests_are_two_layers_of_their_own(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame, no_others: pd.DataFrame
):
    figure, mapped = plotting.map_figure(
        map_frame, "vs30", ONE_STATION, CORRELATIONS, other_frame
    )
    alone, _ = plotting.map_figure(
        map_frame, "vs30", ONE_STATION, CORRELATIONS, no_others
    )
    *before, stations = [trace.name for trace in alone.data]
    assert stations == "GeoNet stations"
    # After the soundings and boreholes, before the stations: first the white
    # markers of both layers, which have no name, then the larger markers of
    # the dilatometer tests and the smaller ones of the profiles on them.
    assert [trace.name for trace in figure.data] == before + [
        None,
        None,
        "Dilatometer tests",
        "Velocity profiles",
        "GeoNet stations",
    ]
    assert mapped == 10
    white_dilatometers, white_profiles, dilatometers, profiles = figure.data[-5:-1]
    assert len(dilatometers.lat) == 2 and len(profiles.lat) == 3
    assert (dilatometers.marker.color, dilatometers.marker.size) == ("#0b4f9e", 13)
    assert (profiles.marker.color, profiles.marker.size) == ("#008f6b", 8)
    assert dilatometers.showlegend and profiles.showlegend
    # The white markers: the same points, 4 pixels larger, without an entry
    # in the key or a hover text, in the group of their layer, so that the
    # key hides both.
    for white, layer in (
        (white_dilatometers, dilatometers),
        (white_profiles, profiles),
    ):
        assert list(white.lat) == list(layer.lat)
        assert list(white.lon) == list(layer.lon)
        assert white.marker.color == "#ffffff"
        assert white.marker.size == layer.marker.size + 4
        assert white.showlegend is False and white.hoverinfo == "skip"
        assert white.legendgroup == layer.legendgroup
    assert dilatometers.legendgroup != profiles.legendgroup


def test_at_a_place_of_both_kinds_the_dilatometer_test_stays_in_sight(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame
):
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, other_frame
    )
    # Record 1007 holds velocity profiles and dilatometer tests at one place.
    place = (-41.30, 174.79)
    drawn = [
        trace
        for trace in figure.data
        if place in zip(trace.lat, trace.lon, strict=True)
    ]
    *beneath, blue, green = drawn
    assert (blue.name, green.name) == ("Dilatometer tests", "Velocity profiles")
    # Nothing drawn after the blue marker is as large: a green dot in a blue
    # ring in a white ring.
    assert green.marker.size < blue.marker.size
    assert [trace.marker.color for trace in beneath] == ["#ffffff", "#ffffff"]
    assert max(trace.marker.size for trace in beneath) > blue.marker.size


def test_the_hover_text_of_a_velocity_profile_and_a_dilatometer_test(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame
):
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, other_frame
    )
    hover = _hover(figure)
    # The address of the test, what it is, its file, its maximum depth, its
    # number of readings and its caution, if it has one.
    assert hover["S-wave velocity profile 40000001"] == [
        "/test/40000001",
        "S-wave velocity profile 40000001",
        "CPT_1001_a.xlsx",
        "15.00 m",
        "3",
        "",
    ]
    assert hover["P-wave velocity profile 40000003"][2] == "DMT_1007 &lt;b&gt;.xlsx"
    assert hover["P-wave velocity profile 40000003"][5] == (
        "<br>Caution: may belong to another investigation"
    )
    assert hover["Dilatometer test 50000001"] == [
        "/test/50000001",
        "Dilatometer test 50000001",
        "DMT_1007.xlsx",
        "2.00 m",
        "2",
        "",
    ]
    dilatometers, profiles = _layers(figure)
    assert list(profiles.hovertext) == ["CPT_1001", "DMT_1007", "DMT_1007"]
    assert list(dilatometers.hovertext) == ["DMT_1007", "DMT_1007"]
    for trace in (dilatometers, profiles):
        assert trace.hovertemplate == (
            "<b>%{hovertext}</b><br>%{customdata[1]}<br>%{customdata[2]}"
            "<br>Maximum depth: %{customdata[3]}"
            "<br>Readings: %{customdata[4]}%{customdata[5]}<extra></extra>"
        )


def test_the_hover_text_ends_with_the_caution_of_a_test(
    data_dir: Path, map_frame: pd.DataFrame
):
    give_cautions_of_improved_ground(data_dir)
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, _others(data_dir)
    )
    cautions = {
        row[1]: row[5]
        for trace in figure.data
        if trace.name in ("Dilatometer tests", "Velocity profiles")
        for row in trace.customdata.tolist()
    }
    improved = "<br>Caution: may be of improved ground"
    assert cautions == {
        "S-wave velocity profile 40000001": improved,
        "S-wave velocity profile 40000002": improved,
        "P-wave velocity profile 40000003": (
            "<br>Caution: may be of improved ground; "
            "may belong to another investigation"
        ),
        "Dilatometer test 50000001": improved,
        "Dilatometer test 50000002": "<br>Caution: may belong to another investigation",
    }
    assert "HIDDENVSCOMMENT" not in figure.to_json()


def test_the_hover_text_of_tests_whose_readings_were_deleted(
    data_dir: Path, map_frame: pd.DataFrame
):
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(
            "DELETE FROM velocity_reading WHERE velocity_profile_id = 40000003"
        )
        writable.execute(
            "DELETE FROM dilatometer_reading WHERE dilatometer_id = 50000002"
        )
    figure, _ = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, _others(data_dir)
    )
    hover = _hover(figure)
    # Maximum depth: Unavailable, and Readings: 0.
    assert hover["P-wave velocity profile 40000003"][3:5] == ["Unavailable", "0"]
    assert hover["Dilatometer test 50000002"][3:5] == ["Unavailable", "0"]
    assert hover["S-wave velocity profile 40000002"][3:5] == ["3.00 m", "3"]


@pytest.mark.parametrize("colour_by", list(plotting.LABELS))
def test_the_other_tests_are_never_coloured_by_the_chosen_value(
    map_frame: pd.DataFrame,
    other_frame: pd.DataFrame,
    no_others: pd.DataFrame,
    colour_by: str,
):
    figure, _ = plotting.map_figure(
        map_frame, colour_by, STATIONS, CORRELATIONS, other_frame
    )
    alone, _ = plotting.map_figure(
        map_frame, colour_by, STATIONS, CORRELATIONS, no_others
    )
    dilatometers, profiles = _layers(figure)
    assert (dilatometers.marker.color, profiles.marker.color) == ("#0b4f9e", "#008f6b")
    # The soundings and boreholes, their colour scale and their marker sizes
    # are as they are without the other tests (two layers, each with its
    # white markers).
    shown, shown_alone = json.loads(figure.to_json()), json.loads(alone.to_json())
    assert shown["data"][:-4] == shown_alone["data"]
    assert shown["layout"] == shown_alone["layout"]


def test_a_kind_without_tests_gets_no_layer(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame, no_others: pd.DataFrame
):
    dilatometers = other_frame[other_frame["test_kind"] == "dilatometer"]
    figure, mapped = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, dilatometers
    )
    names = [trace.name for trace in figure.data]
    assert names[-1] == "Dilatometer tests" and "Velocity profiles" not in names
    assert mapped == 7
    figure, mapped = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, no_others
    )
    names = [trace.name for trace in figure.data]
    assert "Dilatometer tests" not in names and "Velocity profiles" not in names
    assert mapped == 5


def test_an_other_test_without_coordinates_is_not_on_the_map(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame
):
    other_frame.loc[other_frame["test_id"] == 40000001, "latitude"] = float("nan")
    figure, mapped = plotting.map_figure(
        map_frame, "vs30", STATIONS, CORRELATIONS, other_frame
    )
    assert mapped == 9
    assert len(figure.data[-1].lat) == 2


def test_the_other_tests_alone_are_put_on_the_map(
    map_frame: pd.DataFrame, other_frame: pd.DataFrame, no_others: pd.DataFrame
):
    figure, mapped = plotting.map_figure(
        map_frame.iloc[:0], "vs30", STATIONS, CORRELATIONS, other_frame
    )
    assert mapped == 5
    assert NO_MATCH not in _notes(figure)
    assert figure.layout.map.center.lat == pytest.approx(other_frame["latitude"].mean())
    assert figure.layout.map.center.lon == pytest.approx(
        other_frame["longitude"].mean()
    )
    figure, mapped = plotting.map_figure(
        map_frame.iloc[:0], "vs30", STATIONS, CORRELATIONS, no_others
    )
    assert mapped == 0 and _notes(figure) == [NO_MATCH]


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


def test_the_key_of_the_spt_tests_is_clear_of_plotlys_buttons(data_dir: Path):
    # The key lies at the top right, where Plotly puts its buttons over the
    # figure; the top margin of the velocity profile's figure leaves it room.
    with data.open_data(data_dir) as conn:
        figure = plotting.spt_figure(queries.spt_tests(conn, 30000001))
    assert figure.layout.margin.t >= 40


def test_the_words_of_a_refusal_are_escaped_in_the_hover_text():
    tests = pd.DataFrame(
        {"depth_m": [1.0], "n_value": [pd.NA], "refusal": ["<b>x</b>"]}
    ).astype({"n_value": "Int64"})
    figure = plotting.spt_figure(tests)
    assert "<b>" not in figure.data[0].hovertext[0]


def _intervals(*rows: tuple[float, float, float]) -> pd.DataFrame:
    """Readings over intervals: the top, the bottom and the velocity of each."""
    return pd.DataFrame(
        {
            "top_depth_m": [top for top, _, _ in rows],
            "bottom_depth_m": [bottom for _, bottom, _ in rows],
            "depth_m": [None] * len(rows),
            "velocity_m_per_s": [velocity for _, _, velocity in rows],
            "lower_bound_m_per_s": [None] * len(rows),
            "upper_bound_m_per_s": [None] * len(rows),
        }
    ).astype(float)


def _steps(readings: pd.DataFrame) -> tuple[list, list]:
    """The velocities and the depths of the line, None where it breaks."""
    (line,) = plotting.velocity_figure(readings, "S").data
    return (
        [None if pd.isna(x) else x for x in line.x],
        [None if pd.isna(y) else y for y in line.y],
    )


@pytest.mark.parametrize(
    ("rows", "steps"),
    [
        # Listed upwards: drawn from the top down, without a break.
        (
            [(10.0, 15.0, 260.0), (5.0, 10.0, 200.0), (0.0, 5.0, 150.0)],
            (
                [150.0, 150.0, 200.0, 200.0, 260.0, 260.0],
                [0.0, 5.0, 5.0, 10.0, 10.0, 15.0],
            ),
        ),
        # Within 0.001 m of the bottom above: joined.
        (
            [(0.0, 5.0, 150.0), (5.0009, 10.0, 200.0)],
            ([150.0, 150.0, 200.0, 200.0], [0.0, 5.0, 5.0009, 10.0]),
        ),
        # Just over 0.001 m below it: broken.
        (
            [(0.0, 5.0, 150.0), (5.0011, 10.0, 200.0)],
            ([150.0, 150.0, None, 200.0, 200.0], [0.0, 5.0, None, 5.0011, 10.0]),
        ),
        # Overlapping: broken.
        (
            [(0.0, 5.0, 150.0), (4.0, 10.0, 200.0)],
            ([150.0, 150.0, None, 200.0, 200.0], [0.0, 5.0, None, 4.0, 10.0]),
        ),
        # One interval alone.
        ([(2.0, 6.0, 180.0)], ([180.0, 180.0], [2.0, 6.0])),
    ],
    ids=["upwards", "touching", "a gap", "overlapping", "alone"],
)
def test_the_steps_of_intervals(rows: list, steps: tuple[list, list]):
    readings = _intervals(*rows)
    assert _steps(readings) == steps
    # The readings themselves keep their order.
    assert readings["top_depth_m"].tolist() == [top for top, _, _ in rows]


def test_an_interval_profile_is_drawn_as_steps_with_a_break(data_dir: Path):
    with data.open_data(data_dir) as conn:
        figure = plotting.velocity_figure(
            queries.velocity_readings(conn, 40000001), "S"
        )
    (line,) = figure.data
    assert line.name == "Velocity" and not line.connectgaps
    assert [None if pd.isna(x) else x for x in line.x] == [
        150,
        150,
        200,
        200,
        None,
        260,
        260,
    ]
    assert [None if pd.isna(y) else y for y in line.y] == [0, 5, 5, 10, None, 12, 15]
    assert figure.layout.xaxis.title.text == "S-wave velocity (m/s)"
    assert figure.layout.yaxis.autorange == "reversed"


def _bars(bounds: go.Scatter) -> list[tuple[float, float]]:
    """The left and the right end of each bar of the trace of the bounds."""
    assert bounds.error_x.symmetric
    return [
        (x - half, x + half)
        for x, half in zip(bounds.x, bounds.error_x.array, strict=True)
    ]


def test_a_point_profile_shows_the_bounds_its_file_gives(data_dir: Path):
    with data.open_data(data_dir) as conn:
        readings = queries.velocity_readings(conn, 40000002)
    line, bounds = plotting.velocity_figure(readings, "S").data
    assert list(line.x) == [120, 140, 160] and list(line.y) == [1, 2, 3]
    assert bounds.name == "Bounds given by the file"
    # Each bar goes from the lower to the upper bound, and only there.
    assert list(bounds.y) == [1, 3]
    assert _bars(bounds) == [(110, 135), (150, 175)]
    assert bounds.customdata.tolist() == [[110, 135], [150, 175]]


def test_a_dilatometer_test_is_drawn_in_two_panels(data_dir: Path):
    with data.open_data(data_dir) as conn:
        full = plotting.dilatometer_figure(queries.dilatometer_readings(conn, 50000001))
        without = plotting.dilatometer_figure(
            queries.dilatometer_readings(conn, 50000002)
        )
    assert [t.name for t in full.data] == ["p0", "p1", "A", "B"]
    # Only the traces with points: the empty panel holds an empty trace, as
    # Plotly draws no panel without one.
    assert [t.name for t in without.data if len(t.x)] == ["p0", "p1"]
    assert (
        _notes(without).count("Not given") == 1 and _notes(full).count("Not given") == 0
    )


def test_the_velocity_and_the_depth_axis_of_each_wave_are_named(data_dir: Path):
    with data.open_data(data_dir) as conn:
        figure = plotting.velocity_figure(
            queries.velocity_readings(conn, 40000003), "P"
        )
    (line,) = figure.data
    assert line.mode == "lines+markers"
    assert figure.layout.xaxis.title.text == "P-wave velocity (m/s)"
    assert figure.layout.yaxis.title.text == "Depth (m)"
    assert figure.layout.height == 500


def test_the_hover_text_gives_the_value_its_unit_and_the_depth(data_dir: Path):
    with data.open_data(data_dir) as conn:
        line, bounds = plotting.velocity_figure(
            queries.velocity_readings(conn, 40000002), "S"
        ).data
        p0, *_ = plotting.dilatometer_figure(
            queries.dilatometer_readings(conn, 50000001)
        ).data
    assert line.hovertemplate == "%{x:.0f} m/s at %{y:.2f} m<extra></extra>"
    # The bounds share the axis and the unit of the velocity: their hover text
    # says what they are.
    assert bounds.hovertemplate.startswith("Bounds given by the file: ")
    assert bounds.hovertemplate.endswith(" m/s at %{y:.2f} m<extra></extra>")
    assert p0.hovertemplate == "p0 = %{x:.1f} kPa at %{y:.2f} m<extra></extra>"


def test_nothing_but_the_bar_stands_between_the_bounds(data_dir: Path):
    with data.open_data(data_dir) as conn:
        readings = queries.velocity_readings(conn, 40000002)
    figure = plotting.velocity_figure(readings, "S")
    _, bounds = figure.data
    # A mark at the middle of the bounds could be read as a second velocity:
    # the marker is a stroke along the bar, no wider than 2 pixels.
    assert bounds.marker.symbol == "line-ew"
    assert bounds.marker.size <= 2
    assert bounds.marker.line.color == bounds.error_x.color
    # The key draws its symbols at a size of their own, so that it still
    # shows a stroke of the bar's colour.
    assert figure.layout.legend.itemsizing == "constant"


@pytest.mark.parametrize(
    ("lower", "upper", "bar"),
    [
        # Both bounds above the value: the bar does not reach the value.
        (130.0, 150.0, (130.0, 150.0)),
        # Both below.
        (90.0, 100.0, (90.0, 100.0)),
        # The bounds the wrong way round.
        (130.0, 100.0, (100.0, 130.0)),
    ],
)
def test_a_bar_of_bounds_on_one_side_of_the_value_lies_between_them(
    lower: float, upper: float, bar: tuple[float, float]
):
    readings = pd.DataFrame(
        {
            "top_depth_m": [None],
            "bottom_depth_m": [None],
            "depth_m": [1.0],
            "velocity_m_per_s": [120.0],
            "lower_bound_m_per_s": [lower],
            "upper_bound_m_per_s": [upper],
        }
    ).astype(float)
    _, bounds = plotting.velocity_figure(readings, "S").data
    assert _bars(bounds) == [bar]
    # The hover text gives the bounds as the file gives them.
    assert bounds.customdata.tolist() == [[lower, upper]]


def test_the_bounds_of_an_interval_are_drawn_at_its_middle():
    readings = pd.DataFrame(
        {
            "top_depth_m": [2.0],
            "bottom_depth_m": [4.0],
            "depth_m": [None],
            "velocity_m_per_s": [200.0],
            "lower_bound_m_per_s": [180.0],
            "upper_bound_m_per_s": [230.0],
        }
    ).astype(float)
    _, bounds = plotting.velocity_figure(readings, "S").data
    assert list(bounds.y) == [3.0]


def test_the_figures_are_made_from_tests_without_readings(data_dir: Path):
    with data.open_data(data_dir) as conn:
        velocity = queries.velocity_readings(conn, 40000001).iloc[0:0]
        dilatometer = queries.dilatometer_readings(conn, 50000001).iloc[0:0]
    figure = plotting.velocity_figure(velocity, "S")
    (line,) = figure.data
    assert line.name == "Velocity" and len(line.x) == 0
    assert _notes(figure) == ["Not given"]
    figure = plotting.dilatometer_figure(dilatometer)
    assert [len(trace.x) for trace in figure.data] == [0, 0]
    assert _notes(figure).count("Not given") == 2


def test_the_note_of_a_dilatometer_panel_is_placed_in_that_panel(data_dir: Path):
    with data.open_data(data_dir) as conn:
        figure = plotting.dilatometer_figure(
            queries.dilatometer_readings(conn, 50000002)
        )
    (note,) = [n for n in figure.layout.annotations if n.text == "Not given"]
    assert (note.xref, note.yref, note.x, note.y) == (
        "x2 domain",
        "y2 domain",
        0.5,
        0.5,
    )
    # Plotly draws a panel only if a trace is on it; without one, the note
    # would be drawn in the first panel.
    (empty,) = [trace for trace in figure.data if trace.xaxis == "x2"]
    assert len(empty.x) == 0 and empty.name is None and empty.showlegend is False
    assert [n.text for n in figure.layout.annotations][:2] == [
        "Corrected pressures (kPa)",
        "Readings (kPa)",
    ]
    drawn = [trace for trace in figure.data if len(trace.x)]
    assert all(trace.mode == "lines+markers" for trace in drawn)
    assert not any(trace.connectgaps for trace in drawn)


def test_a_profile_with_readings_has_no_note(data_dir: Path):
    with data.open_data(data_dir) as conn:
        figure = plotting.velocity_figure(
            queries.velocity_readings(conn, 40000001), "S"
        )
    assert _notes(figure) == []


def test_the_steps_at_the_least_and_greatest_velocity_are_off_the_edges(
    data_dir: Path,
):
    with data.open_data(data_dir) as conn:
        figure = plotting.velocity_figure(
            queries.velocity_readings(conn, 40000001), "S"
        )
    low, high = figure.layout.xaxis.autorangeoptions.include
    assert low < 150 and high > 260
