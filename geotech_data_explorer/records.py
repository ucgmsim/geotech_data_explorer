"""The page of one NZGD record, and the CSV downloads of its tests."""

import sqlite3

import flask
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import data, plotting, queries

bp = flask.Blueprint("records", __name__)

_SHOWN_SPT_COLUMNS = [
    "depth_m",
    "n_value",
    "refusal",
    "main_drive_blows",
    "main_drive_penetration_mm",
]

# A spreadsheet runs a cell that begins with one of these as a formula.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

# How a velocity profile or a dilatometer test was found to belong to its
# record (its column sounding_match), as the record page says it. A test is
# "only" when no other sheet of its file has a test of its kind; one sheet can
# hold several, such as an S and a P column.
_MATCH_WORDS = {
    "matched": "its name agrees with the investigation's name",
    "only": "its name does not say, but no other sheet of its file has such a test",
    "unmatched": "not known",
}
# Shown above the table of a test that is not known to belong to its record.
_UNMATCHED_CAUTION = (
    "Its file holds other tests too, and does not say which is this "
    "investigation's. This one may belong to another investigation."
)
# Shown above the table of a test that may be of improved ground, by its word
# of improved ground (see queries._improvement_sql). The caution of a crosshole
# test begins with what NZGD lists its record as.
_CROSSHOLE_CAUTION = (
    "{listed}, so this is most likely a crosshole test. About half of such "
    "profiles were measured in or beside improved ground, in trials of ground "
    "improvement, and are not velocities of natural ground. The comment in the "
    "file says which; this site does not show it. Read the file on NZGD before "
    "you use this profile."
)
_LISTED_AS_A_BOREHOLE = "NZGD lists this record as a borehole"
_NOT_LISTED_AS_A_SOUNDING = "NZGD does not list this record as a sounding"
_COMMENT_CAUTION = (
    "The file's comment on this test speaks of ground improvement, so the "
    "ground may not be natural. This site does not show the comment. Read the "
    "file on NZGD before you use this test."
)


@bp.app_template_filter("number")
def format_number(value: object, precision: int = 2) -> str:
    """Format a finite number, explicitly labelling absent values."""
    if value is None or pd.isna(value):
        return "Not available"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "Not available"
    return f"{number:.{precision}f}" if np.isfinite(number) else "Not available"


def shown_rows(table: pd.DataFrame) -> list[dict]:
    """Turn a table into the rows a template shows, a missing value being None.

    A missing value in a table is NaN, ``pd.NA`` or ``NaT``. A template would
    print it as a word and take it for true, so every table goes through here.

    Parameters
    ----------
    table : pd.DataFrame
        Any table the record page shows.

    Returns
    -------
    list[dict]
        One dict for each row, in the order of the table.
    """
    return table.astype(object).where(table.notna(), None).to_dict("records")


def _vs30_part(
    conn: sqlite3.Connection, test_kind: str, test_id: int, foster: float | None
) -> dict:
    """Give what the Vs30 part of a test's section shows.

    The rows of each correlation come with the estimated ones first, so that
    they are easy to find among the rows that have no value.
    """
    estimates = queries.vs30_estimates(conn, test_kind, test_id, foster)
    first_seen = list(dict.fromkeys(estimates["vs_method"]))
    estimates["_correlation"] = estimates["vs_method"].map(first_seen.index)
    estimates["_without_value"] = estimates["outcome"] != "estimated"
    estimates = estimates.sort_values(["_correlation", "_without_value"], kind="stable")
    return {
        "input": queries.vs30_input(conn, test_kind, test_id),
        "estimates": shown_rows(estimates),
    }


def _with_cautions(tests: list[dict], record: dict) -> list[dict]:
    """Give each velocity profile or dilatometer test of the page its cautions.

    ``tests`` are the rows of ``shown_rows``. Each gets ``cautions``, the
    paragraphs shown above its table: one where it may be of improved ground,
    one where it may belong to another investigation.
    """
    for test in tests:
        test["cautions"] = []
        if test["improvement"] == "crosshole":
            listed = (
                _LISTED_AS_A_BOREHOLE
                if record["source_type"] == "RC"
                else _NOT_LISTED_AS_A_SOUNDING
            )
            test["cautions"].append(_CROSSHOLE_CAUTION.format(listed=listed))
        elif test["improvement"] == "comment":
            test["cautions"].append(_COMMENT_CAUTION)
        if test["sounding_match"] == "unmatched":
            test["cautions"].append(_UNMATCHED_CAUTION)
    return tests


def _plot_html(figure: go.Figure, div_id: str) -> str:
    """Give the HTML of a figure of the record page, in an element of that id."""
    return figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        div_id=div_id,
        config={"responsive": True},
    )


@bp.route("/record/<id:nzgd_id>")
def record_page(nzgd_id: int):
    """Show the details of one record.

    A record that NZGD merged into another leads to the page of that one.
    """
    with data.open_data() as conn:
        record = queries.record(conn, nzgd_id)
        if record is None:
            flask.abort(404)
        if record["merged_into_nzgd_id"] is not None:
            return flask.redirect(
                flask.url_for(
                    "records.record_page", nzgd_id=record["merged_into_nzgd_id"]
                ),
                code=301,
            )
        soundings = queries.soundings(conn, record["record_id"])
        # Empty where either depth is missing.
        westerhoff = record["westerhoff_2018_gwl"]
        soundings["gwl_residual"] = soundings["measured_gwl_m"] - (
            np.nan if westerhoff is None else westerhoff
        )
        plots = {
            cpt_id: _plot_html(
                plotting.cpt_figure(queries.cpt_readings(conn, cpt_id)),
                f"cpt-{cpt_id}-plot",
            )
            for cpt_id in map(int, soundings["cpt_id"])
        }
        foster = record["foster_2019_vs30"]
        sounding_vs30 = {
            cpt_id: _vs30_part(conn, "cpt", cpt_id, foster)
            for cpt_id in map(int, soundings["cpt_id"])
        }
        boreholes = queries.boreholes(conn, record["record_id"])
        borehole_parts = {}
        for borehole_id in map(int, boreholes["borehole_id"]):
            tests = queries.spt_tests(conn, borehole_id)
            borehole_parts[borehole_id] = {
                # Only what the page shows: the text of the files stays out of
                # the template and is offered in the download alone.
                "tests": shown_rows(tests[_SHOWN_SPT_COLUMNS]),
                "layers": shown_rows(queries.soil_layers(conn, borehole_id)),
                "vs30": _vs30_part(conn, "borehole", borehole_id, foster),
                "plot": _plot_html(
                    plotting.spt_figure(tests), f"borehole-{borehole_id}-plot"
                ),
            }
        profiles = queries.velocity_profiles(conn, record["record_id"])
        profile_plots = {
            profile_id: _plot_html(
                plotting.velocity_figure(
                    queries.velocity_readings(conn, profile_id), wave_type
                ),
                f"velocity_profile-{profile_id}-plot",
            )
            for profile_id, wave_type in zip(
                map(int, profiles["velocity_profile_id"]),
                profiles["wave_type"],
                strict=True,
            )
        }
        dilatometers = queries.dilatometers(conn, record["record_id"])
        dilatometer_plots = {
            dilatometer_id: _plot_html(
                plotting.dilatometer_figure(
                    queries.dilatometer_readings(conn, dilatometer_id)
                ),
                f"dilatometer-{dilatometer_id}-plot",
            )
            for dilatometer_id in map(int, dilatometers["dilatometer_id"])
        }
    return flask.render_template(
        "views/record.html",
        record=record,
        soundings=shown_rows(soundings),
        plots=plots,
        sounding_vs30=sounding_vs30,
        boreholes=shown_rows(boreholes),
        borehole_parts=borehole_parts,
        velocity_profiles=_with_cautions(shown_rows(profiles), record),
        profile_plots=profile_plots,
        dilatometers=_with_cautions(shown_rows(dilatometers), record),
        dilatometer_plots=dilatometer_plots,
        match_words=_MATCH_WORDS,
    )


def _safe_text(value: object) -> object:
    """Put a quote before text that a spreadsheet would run as a formula.

    Anything that is not text (numbers, empty cells) is returned as it is.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_STARTS):
        return "'" + value
    return value


def _csv_response(
    table: pd.DataFrame, leading: dict[str, int], text_columns: list[str], name: str
) -> flask.Response:
    """Answer with a table as a CSV attachment.

    Parameters
    ----------
    table : pd.DataFrame
        The data columns, in the order they are to be written.
    leading : dict[str, int]
        Columns put in front of the data, each holding the one value given.
    text_columns : list[str]
        The columns of ``table`` that hold text from the source files; they are
        guarded against being run as formulas by a spreadsheet.
    name : str
        The file name offered to the browser.
    """
    table = table.copy()
    for column in text_columns:
        table[column] = table[column].map(_safe_text)
    for position, (column, value) in enumerate(leading.items()):
        table.insert(position, column, value)
    return flask.Response(
        table.to_csv(index=False),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _downloadable_record(conn: sqlite3.Connection, nzgd_id: int) -> dict:
    """Give the record, or answer 404 if it is missing or merged into another."""
    record = queries.record(conn, nzgd_id)
    if record is None or record["merged_into_nzgd_id"] is not None:
        flask.abort(404)
    return record


@bp.route("/record/<id:nzgd_id>/cpt/<id:cpt_id>/readings.csv")
def download_cpt_readings(nzgd_id: int, cpt_id: int):
    """Download the readings of one sounding."""
    with data.open_data() as conn:
        record = _downloadable_record(conn, nzgd_id)
        soundings = queries.soundings(conn, record["record_id"])
        held = soundings[soundings["cpt_id"] == cpt_id]
        if held.empty:
            flask.abort(404)
        readings = queries.cpt_readings(conn, cpt_id)
    readings.insert(0, "source_file", held["source_file"].iloc[0])
    return _csv_response(
        readings,
        {"nzgd_id": nzgd_id, "cpt_id": cpt_id},
        ["source_file"],
        f"{record['record_name']}_cpt_{cpt_id}_readings.csv",
    )


def _borehole_row(
    conn: sqlite3.Connection, record: dict, borehole_id: int
) -> pd.Series:
    """Give the row of a borehole of the record, or answer 404."""
    boreholes = queries.boreholes(conn, record["record_id"])
    held = boreholes[boreholes["borehole_id"] == borehole_id]
    if held.empty:
        flask.abort(404)
    return held.iloc[0]


@bp.route("/record/<id:nzgd_id>/borehole/<id:borehole_id>/spt_tests.csv")
def download_spt_tests(nzgd_id: int, borehole_id: int):
    """Download the SPT tests of one borehole, with the text of the file."""
    with data.open_data() as conn:
        record = _downloadable_record(conn, nzgd_id)
        borehole = _borehole_row(conn, record, borehole_id)
        tests = queries.spt_tests(conn, borehole_id)
    tests.insert(0, "spt_source_file", borehole["spt_source_file"])
    columns = [
        "spt_source_file",
        "depth_m",
        "n_value",
        "refusal",
        "main_drive_blows",
        "main_drive_penetration_mm",
        "main_as_written",
        "nval_as_written",
        "reported_as_written",
        "hammer_efficiency_percent",
    ]
    return _csv_response(
        tests[columns],
        {"nzgd_id": nzgd_id, "borehole_id": borehole_id},
        [
            "spt_source_file",
            "refusal",
            "main_as_written",
            "nval_as_written",
            "reported_as_written",
        ],
        f"{record['record_name']}_borehole_{borehole_id}_spt_tests.csv",
    )


@bp.route("/record/<id:nzgd_id>/borehole/<id:borehole_id>/soil_layers.csv")
def download_soil_layers(nzgd_id: int, borehole_id: int):
    """Download the soil layers of one borehole."""
    with data.open_data() as conn:
        record = _downloadable_record(conn, nzgd_id)
        borehole = _borehole_row(conn, record, borehole_id)
        layers = queries.soil_layers(conn, borehole_id)
    layers.insert(0, "soil_source_file", borehole["soil_source_file"])
    columns = [
        "soil_source_file",
        "layer_number",
        "top_depth_m",
        "bottom_depth_m",
        "soil_types",
        "thickness_m",
    ]
    return _csv_response(
        layers[columns],
        {"nzgd_id": nzgd_id, "borehole_id": borehole_id},
        ["soil_source_file", "soil_types"],
        f"{record['record_name']}_borehole_{borehole_id}_soil_layers.csv",
    )


def _test_row(tests: pd.DataFrame, id_column: str, test_id: int) -> pd.Series:
    """Give the row of a test of the record, or answer 404.

    ``tests`` holds the record's tests of one kind; ``id_column`` names the
    column of their ids.
    """
    held = tests[tests[id_column] == test_id]
    if held.empty:
        flask.abort(404)
    return held.iloc[0]


@bp.route("/record/<id:nzgd_id>/velocity_profile/<id:velocity_profile_id>/readings.csv")
def download_velocity_readings(nzgd_id: int, velocity_profile_id: int):
    """Download the readings of one velocity profile."""
    with data.open_data() as conn:
        record = _downloadable_record(conn, nzgd_id)
        profile = _test_row(
            queries.velocity_profiles(conn, record["record_id"]),
            "velocity_profile_id",
            velocity_profile_id,
        )
        readings = queries.velocity_readings(conn, velocity_profile_id)
    # How the profile was matched, and its caution, travel with its readings.
    leading = {
        "source_file": profile["source_file"],
        "wave_type": profile["wave_type"],
        "sounding_match": profile["sounding_match"],
        "caution": queries.caution(profile["improvement"], profile["sounding_match"]),
    }
    for position, (column, value) in enumerate(leading.items()):
        readings.insert(position, column, value)
    return _csv_response(
        readings,
        {"nzgd_id": nzgd_id, "velocity_profile_id": velocity_profile_id},
        ["source_file"],
        f"{record['record_name']}_velocity_profile_{velocity_profile_id}_readings.csv",
    )


@bp.route("/record/<id:nzgd_id>/dilatometer/<id:dilatometer_id>/readings.csv")
def download_dilatometer_readings(nzgd_id: int, dilatometer_id: int):
    """Download the readings of one dilatometer test."""
    with data.open_data() as conn:
        record = _downloadable_record(conn, nzgd_id)
        test = _test_row(
            queries.dilatometers(conn, record["record_id"]),
            "dilatometer_id",
            dilatometer_id,
        )
        readings = queries.dilatometer_readings(conn, dilatometer_id)
    # How the test was matched, and its caution, travel with its readings.
    leading = {
        "source_file": test["source_file"],
        "sounding_match": test["sounding_match"],
        "caution": queries.caution(test["improvement"], test["sounding_match"]),
    }
    for position, (column, value) in enumerate(leading.items()):
        readings.insert(position, column, value)
    return _csv_response(
        readings,
        {"nzgd_id": nzgd_id, "dilatometer_id": dilatometer_id},
        ["source_file"],
        f"{record['record_name']}_dilatometer_{dilatometer_id}_readings.csv",
    )
