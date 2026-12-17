"""The figures of the app.

The map and the histogram, which handle a missing value explicitly, and the
plots of a sounding's trace and of a borehole's SPT tests on the record page.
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

# Where the plot of the SPT tests draws a refused test.
REFUSED_N = 50


def _numeric(series: pd.Series) -> pd.Series:
    return (
        pd.to_numeric(series, errors="coerce")
        .astype(float)
        .replace([np.inf, -np.inf], np.nan)
    )


def _formatted(series: pd.Series, missing: str = "Unavailable") -> pd.Series:
    return _numeric(series).map(
        lambda value: f"{value:.2f}" if pd.notna(value) else missing
    )


def map_figure(
    tests: pd.DataFrame,
    colour_by: str,
    stations: pd.DataFrame,
    correlations: dict[str, str],
) -> tuple[go.Figure, int]:
    """Plot all tests with coordinates, giving missing colours a neutral trace.

    ``tests`` is a frame of ``queries.map_tests`` with a column ``test_url``,
    the link that a click on the test's marker opens. ``correlations`` gives
    the correlation chosen for each kind of test, ``"cpt"`` and
    ``"borehole"``; the hover text names it beside the Vs30 method.
    """
    frame = tests.loc[
        _numeric(tests["latitude"]).between(-90, 90)
        & _numeric(tests["longitude"]).between(-180, 180)
    ].copy()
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
    frame["_depth"] = _formatted(frame["max_depth_m"])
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
                "<br>Maximum depth: %{customdata[3]} m"
                "<br>Vs30: %{customdata[4]}"
                "<br>Vs30 log residual: %{customdata[5]}"
                f"<br>{LABELS[colour_by]}: %{{customdata[6]}}<extra></extra>"
            ),
        )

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

    centre = (
        {
            "lat": float(frame["latitude"].mean()),
            "lon": float(frame["longitude"].mean()),
        }
        if not frame.empty
        else {"lat": -41.0, "lon": 173.0}
    )
    figure.update_layout(
        map={"style": "carto-positron", "center": centre, "zoom": 4},
        margin={"l": 0, "r": 0, "t": 0, "b": 0},
        legend={"title": "Map key", "itemsizing": "constant", "x": 0.01, "y": 0.99},
        uirevision="nzgd-map",
    )
    if frame.empty:
        figure.add_annotation(
            text="No tests match this selection with available coordinates.",
            x=0.5,
            y=0.95,
            xref="paper",
            yref="paper",
            showarrow=False,
            bgcolor="white",
        )
    return figure, len(frame)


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


def cpt_figure(readings: pd.DataFrame) -> go.Figure:
    """Plot a sounding's trace: three panels side by side, depth downwards.

    ``readings`` is a frame of ``queries.cpt_readings``. A channel with no
    value at all gives an empty panel with the note "Not measured". The line
    breaks where readings are missing.
    """
    figure = make_subplots(
        rows=1,
        cols=len(CPT_CHANNELS),
        shared_yaxes=True,
        subplot_titles=[title for _, title in CPT_CHANNELS],
        horizontal_spacing=0.03,
    )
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
            # Plotly names the first axis "x", not "x1".
            axis = "" if column == 1 else column
            figure.add_annotation(
                text="Not measured",
                xref=f"x{axis} domain",
                yref=f"y{axis} domain",
                x=0.5,
                y=0.5,
                showarrow=False,
            )
    figure.update_yaxes(autorange="reversed", row=1, col=1, title_text="Depth (m)")
    figure.update_layout(margin={"l": 60, "r": 10, "t": 40, "b": 30}, height=500)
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
    figure.update_layout(margin={"l": 60, "r": 10, "t": 20, "b": 40}, height=500)
    return figure
