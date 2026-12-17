"""The page of one NZGD record."""

import sqlite3

import flask
import numpy as np
import pandas as pd

from . import data, plotting, queries

bp = flask.Blueprint("records", __name__)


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
        "estimates": estimates.to_dict("records"),
    }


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
            cpt_id: plotting.cpt_figure(queries.cpt_readings(conn, cpt_id)).to_html(
                full_html=False,
                include_plotlyjs=False,
                div_id=f"cpt-{cpt_id}-plot",
                config={"responsive": True},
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
                "tests": tests.to_dict("records"),
                "layers": queries.soil_layers(conn, borehole_id).to_dict("records"),
                "vs30": _vs30_part(conn, "borehole", borehole_id, foster),
                "plot": plotting.spt_figure(tests).to_html(
                    full_html=False,
                    include_plotlyjs=False,
                    div_id=f"borehole-{borehole_id}-plot",
                    config={"responsive": True},
                ),
            }
    return flask.render_template(
        "views/record.html",
        record=record,
        soundings=soundings.to_dict("records"),
        plots=plots,
        sounding_vs30=sounding_vs30,
        boreholes=boreholes.to_dict("records"),
        borehole_parts=borehole_parts,
    )
