"""Check unavailable values and comparable marker sizes across map layers."""

from pathlib import Path

import pandas as pd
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


def test_unavailable_markers_and_shared_size_scale(map_frame: pd.DataFrame):
    figure, mapped = plotting.map_figure(map_frame, "vs30", STATIONS)
    assert mapped == 5
    missing, available = figure.data
    assert len(missing.lat) == 3 and len(available.lat) == 2
    assert all(0 < size <= missing.marker.sizeref for size in missing.marker.size)
    assert missing.marker.sizeref == available.marker.sizeref
    assert missing.marker.sizemin == available.marker.sizemin == 4

    # Filtering to tests without estimates still produces visible minimum
    # markers and avoids zero/NaN size references.
    figure, mapped = plotting.map_figure(
        map_frame.loc[~map_frame.vs30_available], "vs30", STATIONS
    )
    assert mapped == 3
    assert figure.data[0].marker.sizeref > 0
    assert figure.data[0].marker.sizemin == 4


def test_the_hover_text_names_the_test_and_the_method(map_frame: pd.DataFrame):
    figure, _ = plotting.map_figure(map_frame, "type_prefix", STATIONS)
    hover = {row[1]: row for trace in figure.data for row in trace.customdata.tolist()}
    assert hover["Sounding 20000001"][2:5] == [
        "CPT_1001_a.xlsx",
        "15.00",
        "200.00 m/s (boore_2004)",
    ]
    assert hover["Sounding 20000002"][4] == "300.00 m/s (direct)"
    assert hover["Borehole 30000001"][4] == "Unavailable for selected correlations"
    assert hover["Borehole 30000003"][2] == "BH_1006 &lt;b&gt;.pdf"


# Carried over from the tests of the old app: an extreme Vs30 limits the colour
# scale only; the histogram and the hover keep the value as it is.
def test_an_extreme_vs30_limits_only_the_colour_scale(map_frame: pd.DataFrame):
    map_frame.loc[map_frame["test_id"] == 20000002, "vs30"] = 100000.0
    figure, _ = plotting.map_figure(map_frame, "vs30", STATIONS)
    assert figure.layout.coloraxis.cmax < 100000.0
    assert "100000.00 m/s (direct)" in [row[4] for row in figure.data[1].customdata]
    histogram, missing = plotting.histogram_figure(map_frame, "vs30")
    assert sorted(histogram.data[0].x) == [200.0, 100000.0] and missing == 3


def test_a_sounding_is_drawn_in_three_panels(data_dir: Path):
    with data.open_data(data_dir) as conn:
        full = plotting.cpt_figure(queries.cpt_readings(conn, 20000001))
        no_pressure = plotting.cpt_figure(queries.cpt_readings(conn, 20000002))
    assert [len(trace.y) for trace in full.data] == [3, 3, 3]
    assert not full.layout.annotations or all(
        note.text != "Not measured" for note in full.layout.annotations
    )
    assert [len(trace.y) for trace in no_pressure.data] == [3, 3, 0]
    assert "Not measured" in [note.text for note in no_pressure.layout.annotations]
