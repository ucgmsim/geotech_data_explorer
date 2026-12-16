"""The page of one NZGD record."""

import flask
import numpy as np
import pandas as pd

from . import data, queries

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


@bp.route("/record/<int:nzgd_id>")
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
            flask.url_for("records.record_page", nzgd_id=record["merged_into_nzgd_id"]),
            code=301,
        )
    return flask.render_template("views/record.html", record=record)
