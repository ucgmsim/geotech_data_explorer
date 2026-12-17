"""The figures: the map's markers, sizes and hover text, the histogram, and the
plots of a sounding's trace, of a borehole's SPT tests, of a velocity profile
and of a dilatometer test."""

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


def test_a_point_profile_shows_the_bounds_its_file_gives(data_dir: Path):
    with data.open_data(data_dir) as conn:
        readings = queries.velocity_readings(conn, 40000002)
    line, bounds = plotting.velocity_figure(readings, "S").data
    assert list(line.x) == [120, 140, 160] and list(line.y) == [1, 2, 3]
    assert bounds.name == "Bounds given by the file"
    assert list(bounds.x) == [120, 160] and list(bounds.y) == [1, 3]
    assert list(bounds.error_x.array) == [15, 15]
    assert list(bounds.error_x.arrayminus) == [10, 10]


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


def test_a_bound_on_the_wrong_side_gives_no_negative_error_bar():
    readings = pd.DataFrame(
        {
            "top_depth_m": [None],
            "bottom_depth_m": [None],
            "depth_m": [1.0],
            "velocity_m_per_s": [120.0],
            "lower_bound_m_per_s": [130.0],
            "upper_bound_m_per_s": [100.0],
        }
    ).astype(float)
    _, bounds = plotting.velocity_figure(readings, "S").data
    assert list(bounds.error_x.array) == [0] and list(bounds.error_x.arrayminus) == [0]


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
