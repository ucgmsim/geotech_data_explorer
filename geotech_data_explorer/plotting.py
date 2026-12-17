"""The figures of the app.

The map and the histogram, which handle a missing value explicitly, and the
plots of the record page: a sounding's trace, a borehole's SPT tests, a
velocity profile and a dilatometer test.
"""

from html import escape

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

COLOUR_VARIABLES = [
    ("vs30", "Estimated Vs30 (m/s)"),
    ("type_prefix", "Investigation type"),
    ("vs30_log_residual", "Vs30 log residual with Foster (2019)"),
    ("max_depth_m", "Maximum depth (m)"),
    ("vs30_ln_stddev", "Vs30 standard deviation (ln units)"),
    ("foster_2019_vs30", "Foster (2019) Vs30 (m/s)"),
    ("foster_2019_vs30_stddev", "Foster (2019) standard deviation (ln units)"),
    ("min_depth_m", "Minimum depth (m)"),
    ("measured_gwl_m", "Measured groundwater depth (m)"),
    ("westerhoff_2018_gwl", "Westerhoff (2018) groundwater depth (m)"),
    ("nlm_2025_gwl", "NLM (2025) groundwater depth (m)"),
    ("gwl_residual", "Measured groundwater depth minus Westerhoff (2018) (m)"),
]
LABELS = dict(COLOUR_VARIABLES)

# The velocity profiles and the dilatometer tests have no Vs30 estimate. The
# map draws each kind as a layer of its own, never coloured by the chosen
# value, after the soundings and boreholes and in this order: for each kind,
# the name of its layer in the map key, and the colour and the size of its
# markers. White markers of the same points, OUTLINE_PX larger, lie beneath
# both layers (all the white ones are drawn first): green and grey, for
# example, are close for some readers who see colours differently, and the
# white ring sets the layers apart. Where both kinds lie at one position,
# the smaller marker of a profile lies on the larger one of a dilatometer
# test, and both stay in sight: a green dot in a blue ring in a white ring.
OTHER_LAYERS = [
    ("dilatometer", "Dilatometer tests", "#0b4f9e", 13),
    ("velocity_profile", "Velocity profiles", "#008f6b", 8),
]
OUTLINE_PX = 4
# What the hover text calls a test of these layers, by its type_prefix.
OTHER_TEST_NAMES = {
    "VS": "S-wave velocity profile",
    "VP": "P-wave velocity profile",
    "DMT": "Dilatometer test",
}

# Where the plot of the SPT tests draws a refused test.
REFUSED_N = 50

# The intervals of a velocity profile are drawn in the order of their tops. The
# line breaks where an interval does not begin within this distance (in
# metres) of the bottom of the one above it: at a gap, and at an overlap too.
INTERVAL_GAP_M = 0.001

# The colours of the traces that share one panel of the record page: the first
# three of a palette checked for readers who see colours differently.
SERIES_COLOURS = ("#257de0", "#f47230", "#00b894")
# The shapes of their markers, so that the traces differ in more than colour.
SERIES_SYMBOLS = ("circle", "square", "diamond")


def _numeric(series: pd.Series) -> pd.Series:
    return (
        pd.to_numeric(series, errors="coerce")
        .astype(float)
        .replace([np.inf, -np.inf], np.nan)
    )


def _formatted(
    series: pd.Series, missing: str = "Unavailable", unit: str = ""
) -> pd.Series:
    """Write each number with two decimals and ``unit``; a missing one as ``missing``."""
    return _numeric(series).map(
        lambda value: f"{value:.2f}{unit}" if pd.notna(value) else missing
    )


def _with_coordinates(tests: pd.DataFrame) -> pd.DataFrame:
    """Keep the tests whose latitude and longitude can be placed on the map."""
    return tests.loc[
        _numeric(tests["latitude"]).between(-90, 90)
        & _numeric(tests["longitude"]).between(-180, 180)
    ].copy()


def _outline(tests: pd.DataFrame, kind: str, size: int) -> go.Scattermap:
    """Draw the white markers of a layer of ``OTHER_LAYERS``; ``map_figure``
    draws them beneath every layer.

    They have no entry in the map key and no hover text, and belong to the
    group of their layer, so that a click on the layer's name in the key hides
    or shows both.
    """
    return go.Scattermap(
        lat=tests["latitude"],
        lon=tests["longitude"],
        mode="markers",
        marker={"color": "#ffffff", "size": size + OUTLINE_PX},
        showlegend=False,
        hoverinfo="skip",
        legendgroup=kind,
    )


def _other_layer(
    tests: pd.DataFrame, kind: str, name: str, colour: str, size: int
) -> go.Scattermap:
    """Draw the tests of one kind of ``OTHER_LAYERS`` as one layer of the map.

    The hover text gives the record, what the test is, its file, its maximum
    depth and its number of readings, and ends with the test's caution where
    it has one. The caution is fixed words of the app; the names from the
    databases are escaped.
    """
    custom_data = pd.DataFrame(
        {
            "test_url": tests["test_url"],
            "test": [
                f"{OTHER_TEST_NAMES[prefix]} {test_id}"
                for prefix, test_id in zip(
                    tests["type_prefix"], tests["test_id"], strict=True
                )
            ],
            "source": tests["source_file"].fillna("").map(escape),
            "depth": _formatted(tests["max_depth_m"], unit=" m"),
            "readings": tests["reading_count"].astype(str),
            "caution": tests["caution"].map(
                lambda caution: f"<br>Caution: {caution}" if caution else ""
            ),
        }
    )
    return go.Scattermap(
        lat=tests["latitude"],
        lon=tests["longitude"],
        mode="markers",
        marker={"color": colour, "size": size},
        name=name,
        showlegend=True,
        legendgroup=kind,
        hovertext=tests["record_name"].map(escape),
        customdata=custom_data.to_numpy(),
        hovertemplate=(
            "<b>%{hovertext}</b><br>%{customdata[1]}<br>%{customdata[2]}"
            "<br>Maximum depth: %{customdata[3]}"
            "<br>Readings: %{customdata[4]}%{customdata[5]}<extra></extra>"
        ),
    )


def map_figure(
    tests: pd.DataFrame,
    colour_by: str,
    stations: pd.DataFrame,
    correlations: dict[str, str],
    others: pd.DataFrame,
) -> tuple[go.Figure, int]:
    """Plot all tests with coordinates, giving missing colours a neutral trace.

    ``tests`` is a frame of ``queries.map_tests`` and ``others`` a frame of
    ``queries.other_tests``, each with a column ``test_url``, the link that a
    click on the test's marker opens; ``others`` also has the column
    ``caution`` of ``queries.other_test_cautions``. The soundings and boreholes
    of ``tests`` are coloured by ``colour_by``; the velocity profiles and
    dilatometer tests of ``others`` are drawn as the layers of
    ``OTHER_LAYERS``, and a kind without a test gets no layer. ``correlations`` gives the correlation
    chosen for each kind of test, ``"cpt"`` and ``"borehole"``; the hover text
    names it beside the Vs30 method.

    Returns the figure and the number of tests of both frames on the map.
    """
    frame = _with_coordinates(tests)
    other_frame = _with_coordinates(others)
    frame["_marker_size"] = _numeric(frame["vs30_log_residual"]).abs().fillna(0)
    # Share the scale across colour traces. In particular, the unavailable
    # trace must not independently scale its small markers up to size_max.
    size_reference = (float(frame["_marker_size"].max()) or 1) / 20**2
    if frame.empty:
        size_reference = 1 / 20**2
    # Plotly suppresses zero-sized points even when sizemin is set. Give zero
    # and unavailable residuals a positive size below the visible minimum.
    frame["_marker_size"] = frame["_marker_size"].clip(lower=size_reference)
    frame["_test_label"] = [
        f"{'Sounding' if kind == 'cpt' else 'Borehole'} {test_id}"
        for kind, test_id in zip(frame["test_kind"], frame["test_id"], strict=True)
    ]
    frame["_source"] = frame["source_file"].fillna("").map(escape)
    frame["_depth"] = _formatted(frame["max_depth_m"], unit=" m")
    frame["_vs30"] = [
        f"{vs30:.2f} m/s ({escape(correlations[kind])}, {escape(method)})"
        if available
        else "Unavailable for selected correlations"
        for vs30, kind, method, available in zip(
            frame["vs30"],
            frame["test_kind"],
            frame["vs30_method"],
            frame["vs30_available"],
            strict=True,
        )
    ]
    frame["_residual"] = _formatted(frame["vs30_log_residual"])
    frame["_colour_value"] = (
        frame["type_prefix"]
        if colour_by == "type_prefix"
        else _formatted(frame[colour_by])
    )
    figure = go.Figure()
    custom_data = [
        "test_url",
        "_test_label",
        "_source",
        "_depth",
        "_vs30",
        "_residual",
        "_colour_value",
    ]

    def points(data: pd.DataFrame, **kwargs) -> go.Figure:
        return px.scatter_map(
            data,
            lat="latitude",
            lon="longitude",
            hover_name="record_name",
            size="_marker_size",
            size_max=20,
            custom_data=custom_data,
            **kwargs,
        )

    if colour_by == "type_prefix":
        if not frame.empty:
            figure = points(
                frame, color="type_prefix", labels={"type_prefix": "Investigation type"}
            )
    else:
        values = _numeric(frame[colour_by])
        if colour_by == "vs30":
            values = values.where(frame["vs30_available"])
        missing = frame.loc[values.isna()]
        if not missing.empty:
            for trace in points(missing, color_discrete_sequence=["#888888"]).data:
                trace.name = "Tests with no value"
                trace.showlegend = True
                figure.add_trace(trace)
        available = frame.loc[values.notna()]
        if not available.empty:
            # Limit only the colour scale. Hover values, filters and histograms
            # continue to use the original estimates, including extremes.
            colour_range = None
            if colour_by == "vs30":
                low, high = values.quantile([0.001, 0.999])
                if low < high:
                    colour_range = (low, high)
            coloured = points(
                available,
                color=colour_by,
                labels={colour_by: LABELS[colour_by]},
                range_color=colour_range,
            )
            for trace in coloured.data:
                figure.add_trace(trace)
            figure.update_layout(coloraxis=coloured.layout.coloraxis)

    for trace in figure.data:
        trace.update(
            marker_sizemin=4,
            marker_sizeref=size_reference,
            hovertemplate=(
                "<b>%{hovertext}</b><br>%{customdata[1]}<br>%{customdata[2]}"
                "<br>Maximum depth: %{customdata[3]}"
                "<br>Vs30: %{customdata[4]}"
                "<br>Vs30 log residual: %{customdata[5]}"
                f"<br>{LABELS[colour_by]}: %{{customdata[6]}}<extra></extra>"
            ),
        )

    layers = [
        (other_frame.loc[other_frame["test_kind"] == kind], kind, name, colour, size)
        for kind, name, colour, size in OTHER_LAYERS
    ]
    layers = [layer for layer in layers if not layer[0].empty]
    # The white markers of both layers first, so that no white marker covers
    # a marker of the other kind at the same position.
    for of_kind, kind, _, _, size in layers:
        figure.add_trace(_outline(of_kind, kind, size))
    for of_kind, kind, name, colour, size in layers:
        figure.add_trace(_other_layer(of_kind, kind, name, colour, size))

    if not stations.empty:
        figure.add_trace(
            go.Scattermap(
                lat=stations["lat"],
                lon=stations["lon"],
                text=stations["name"].fillna("").astype(str).map(escape),
                mode="markers",
                marker={"size": 10, "color": "#d95f02"},
                name="GeoNet stations",
                hovertemplate="%{text}<extra>GeoNet station</extra>",
            )
        )

    # The map is centred on the soundings and boreholes, or on the other
    # tests where there is none.
    placed = frame if not frame.empty else other_frame
    centre = (
        {
            "lat": float(placed["latitude"].mean()),
            "lon": float(placed["longitude"].mean()),
        }
        if not placed.empty
        else {"lat": -41.0, "lon": 173.0}
    )
    figure.update_layout(
        map={"style": "carto-positron", "center": centre, "zoom": 4},
        # The top margin keeps Plotly's buttons above the map, clear of the
        # title of the colour bar.
        margin={"l": 0, "r": 0, "t": 40, "b": 0},
        legend={"title": "Map key", "itemsizing": "constant", "x": 0.01, "y": 0.99},
        uirevision="nzgd-map",
    )
    if placed.empty:
        figure.add_annotation(
            text="No tests match this selection with available coordinates.",
            x=0.5,
            y=0.95,
            xref="paper",
            yref="paper",
            showarrow=False,
            bgcolor="white",
        )
    return figure, len(frame) + len(other_frame)


def histogram_figure(tests: pd.DataFrame, field: str) -> tuple[go.Figure, int]:
    """Use original values and count the tests excluded for missing values."""
    values = tests["type_prefix"] if field == "type_prefix" else _numeric(tests[field])
    available = values.dropna()
    if field == "vs30":
        available = values.where(tests["vs30_available"]).dropna()
    if available.empty:
        figure = go.Figure()
        figure.add_annotation(
            text="No values available for this histogram.", showarrow=False
        )
        figure.update_layout(xaxis_title=LABELS[field], yaxis_title="Tests")
    else:
        figure = px.histogram(x=available, labels={"x": LABELS[field], "y": "Tests"})
        figure.update_layout(yaxis_title="Tests")
    return figure, len(tests) - len(available)


CPT_CHANNELS = [
    ("qc_mpa", "Cone resistance, qc (MPa)"),
    ("fs_mpa", "Sleeve friction, fs (MPa)"),
    ("u2_mpa", "Pore pressure, u2 (MPa)"),
]


def _panels(titles: list[str]) -> go.Figure:
    """Make panels side by side that share one depth axis, depth downwards.

    Each title is written above its panel; the panels are 500 pixels high.
    """
    figure = make_subplots(
        rows=1,
        cols=len(titles),
        shared_yaxes=True,
        subplot_titles=titles,
        horizontal_spacing=0.03,
    )
    figure.update_yaxes(autorange="reversed", row=1, col=1, title_text="Depth (m)")
    # The top margin keeps the titles clear of Plotly's buttons above them.
    figure.update_layout(margin={"l": 60, "r": 10, "t": 60, "b": 30}, height=500)
    return figure


def _note_on_panel(figure: go.Figure, column: int, text: str) -> None:
    """Write a note in the middle of a panel, numbered from 1.

    The panels are those of ``_panels``; a figure of one plot is panel 1.
    """
    # Plotly names the first axis "x", not "x1".
    axis = "" if column == 1 else column
    figure.add_annotation(
        text=text,
        xref=f"x{axis} domain",
        yref=f"y{axis} domain",
        x=0.5,
        y=0.5,
        showarrow=False,
    )


def cpt_figure(readings: pd.DataFrame) -> go.Figure:
    """Plot a sounding's trace: three panels side by side, depth downwards.

    ``readings`` is a frame of ``queries.cpt_readings``. A channel with no
    value at all gives an empty panel with the note "Not measured". The line
    breaks where readings are missing.
    """
    figure = _panels([title for _, title in CPT_CHANNELS])
    depth = readings["depth_m"]
    for column, (name, title) in enumerate(CPT_CHANNELS, start=1):
        values = _numeric(readings[name])
        measured = values.notna().any()
        figure.add_trace(
            go.Scatter(
                x=values if measured else [],
                y=depth if measured else [],
                mode="lines",
                connectgaps=False,
                name=title,
                showlegend=False,
                hovertemplate="%{x:.3f} MPa at %{y:.2f} m<extra></extra>",
            ),
            row=1,
            col=column,
        )
        if not measured:
            _note_on_panel(figure, column, "Not measured")
    return figure


def spt_figure(tests: pd.DataFrame) -> go.Figure:
    """Plot the SPT tests of a borehole: N against depth, depth downwards.

    ``tests`` is a frame of ``queries.spt_tests``. The tests with an N value
    are joined by steps: each value holds until half-way to the next test. A
    refused test has no N value, so a cross at N = 50 marks its depth. A kind that has no test gets no trace.
    """
    figure = go.Figure()
    depth = _numeric(tests["depth_m"])
    n_value = _numeric(tests["n_value"])
    has_n = n_value.notna()
    if has_n.any():
        figure.add_trace(
            go.Scatter(
                x=n_value[has_n],
                y=depth[has_n],
                mode="lines+markers",
                line_shape="vhv",
                name="N value",
                hovertemplate="N = %{x:.0f} at %{y:.2f} m<extra></extra>",
            )
        )
    refused = tests["refusal"].notna()
    if refused.any():
        figure.add_trace(
            go.Scatter(
                x=[REFUSED_N] * int(refused.sum()),
                y=depth[refused],
                mode="markers",
                marker={"symbol": "x", "size": 10},
                name="Refused",
                hovertext=[
                    f"Refused {escape(str(how))} at {at:.2f} m"
                    for how, at in zip(tests["refusal"][refused], depth[refused])
                ],
                hoverinfo="text",
            )
        )
    figure.update_xaxes(title_text="N value")
    figure.update_yaxes(autorange="reversed", title_text="Depth (m)")
    # The top margin keeps the key clear of Plotly's buttons above it.
    figure.update_layout(margin={"l": 60, "r": 10, "t": 40, "b": 40}, height=500)
    return figure


def velocity_figure(readings: pd.DataFrame, wave_type: str) -> go.Figure:
    """Plot a velocity profile: velocity against depth, depth downwards.

    ``readings`` is a frame of ``queries.velocity_readings``; ``wave_type`` is
    ``"S"`` or ``"P"``. The readings of a profile are all of one kind. Readings
    over an interval are drawn as steps, each velocity holding from the top of
    its interval to the bottom, in the order of their tops; the line breaks
    where one interval does not begin where the one above it ended. Readings
    at one depth each are joined by straight lines. Where a reading has both a
    lower and an upper bound, a second trace marks it with a bar from the one
    to the other, at its depth or at the middle of its interval. A profile
    without readings has the note "Not given".
    """
    top = _numeric(readings["top_depth_m"])
    bottom = _numeric(readings["bottom_depth_m"])
    velocity = _numeric(readings["velocity_m_per_s"])
    over_interval = top.notna() & bottom.notna()
    if over_interval.any():
        # Sorted for the drawing only; the readings keep the file's order.
        drawn = top[over_interval].sort_values(kind="stable").index
        x, y = [], []
        for start, end, value in zip(top[drawn], bottom[drawn], velocity[drawn]):
            # A missing point breaks the line between two intervals apart.
            if y and abs(start - y[-1]) > INTERVAL_GAP_M:
                x.append(None)
                y.append(None)
            x += [value, value]
            y += [start, end]
        mode = "lines"
    else:
        x, y = velocity, _numeric(readings["depth_m"])
        mode = "lines+markers"
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode=mode,
            connectgaps=False,
            name="Velocity",
            line={"color": SERIES_COLOURS[0]},
            marker={"size": 8},
            hovertemplate="%{x:.0f} m/s at %{y:.2f} m<extra></extra>",
        )
    )
    if velocity.isna().all():
        _note_on_panel(figure, 1, "Not given")
    lower = _numeric(readings["lower_bound_m_per_s"])
    upper = _numeric(readings["upper_bound_m_per_s"])
    bounded = lower.notna() & upper.notna()
    if bounded.any():
        depth = _numeric(readings["depth_m"]).fillna((top + bottom) / 2)
        # The bar goes from the one bound to the other, and only there: it
        # stands at their middle, half their distance on each side. Where both
        # bounds lie on one side of the velocity, it does not reach it.
        middle = (lower[bounded] + upper[bounded]) / 2
        half = (upper[bounded] - lower[bounded]).abs() / 2
        figure.add_trace(
            go.Scatter(
                x=middle,
                y=depth[bounded],
                mode="markers",
                name="Bounds given by the file",
                # Nothing but the bar stands between the bounds: a mark at
                # their middle could be read as a second velocity. The marker
                # is a stroke along the bar, 1 pixel long; the key draws it
                # at a size of its own (itemsizing below).
                marker={
                    "symbol": "line-ew",
                    "size": 1,
                    "line": {"color": SERIES_COLOURS[1], "width": 2},
                },
                error_x={
                    "type": "data",
                    "symmetric": True,
                    "array": half,
                    "color": SERIES_COLOURS[1],
                },
                customdata=np.column_stack([lower[bounded], upper[bounded]]),
                hovertemplate=(
                    "Bounds given by the file: %{customdata[0]:.0f} to "
                    "%{customdata[1]:.0f} m/s at %{y:.2f} m<extra></extra>"
                ),
            )
        )
    # Lines alone get no room at the ends of the axis, where a step at the
    # least or the greatest velocity would lie on the edge of the plot.
    known = velocity.dropna()
    if not known.empty:
        room = 0.05 * ((known.max() - known.min()) or abs(known.max()) or 1)
        figure.update_xaxes(
            autorangeoptions_include=[known.min() - room, known.max() + room]
        )
    figure.update_xaxes(title_text=f"{wave_type}-wave velocity (m/s)")
    figure.update_yaxes(autorange="reversed", title_text="Depth (m)")
    # The top margin keeps the key clear of Plotly's buttons above it. The key
    # draws each symbol at a size of its own, so that the 1-pixel marker of
    # the bounds shows there as a stroke of the bar's colour.
    figure.update_layout(
        margin={"l": 60, "r": 10, "t": 40, "b": 40},
        height=500,
        legend={"itemsizing": "constant"},
    )
    return figure


# The panels of a dilatometer test, and the columns each one draws.
DILATOMETER_PANELS = [
    (
        "Corrected pressures (kPa)",
        [("p0_kpa", "p0"), ("p1_kpa", "p1"), ("p2_kpa", "p2")],
    ),
    ("Readings (kPa)", [("a_kpa", "A"), ("b_kpa", "B"), ("c_kpa", "C")]),
]


def dilatometer_figure(readings: pd.DataFrame) -> go.Figure:
    """Plot a dilatometer test: two panels side by side, depth downwards.

    ``readings`` is a frame of ``queries.dilatometer_readings``. The first
    panel draws the corrected pressures p0, p1 and p2, the second the readings
    A, B and C they were corrected from; a pressure and its reading share a
    colour. A column with no value at all gets no trace, and a panel with no
    such trace has the note "Not given" (and an empty trace, without which
    Plotly would not draw it). The line breaks where readings are missing.
    """
    figure = _panels([title for title, _ in DILATOMETER_PANELS])
    depth = _numeric(readings["depth_m"])
    for column, (title, channels) in enumerate(DILATOMETER_PANELS, start=1):
        drawn = False
        for (name, label), colour, symbol in zip(
            channels, SERIES_COLOURS, SERIES_SYMBOLS, strict=True
        ):
            values = _numeric(readings[name])
            if values.isna().all():
                continue
            figure.add_trace(
                go.Scatter(
                    x=values,
                    y=depth,
                    mode="lines+markers",
                    connectgaps=False,
                    name=label,
                    line={"color": colour},
                    marker={"symbol": symbol, "size": 8},
                    # The key lists the traces of each panel under its title.
                    legendgroup=title,
                    legendgrouptitle_text=title,
                    hovertemplate=f"{label} = %{{x:.1f}} kPa at %{{y:.2f}} m<extra></extra>",
                ),
                row=1,
                col=column,
            )
            drawn = True
        if not drawn:
            # Plotly draws no panel that holds no trace, and would then put
            # the note in the first panel: an empty trace keeps the panel.
            figure.add_trace(
                go.Scatter(x=[], y=[], showlegend=False, hoverinfo="skip"),
                row=1,
                col=column,
            )
            _note_on_panel(figure, column, "Not given")
    # A click on a name in the key hides that trace alone, not its panel.
    figure.update_layout(legend={"groupclick": "toggleitem"})
    return figure
