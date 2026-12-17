"""Map, health check, filter help, JavaScript assets, and the GeoNet overlay."""

import datetime
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import flask
import pandas as pd
import plotly

from . import constants, data, fields, filters, plotting, queries

bp = flask.Blueprint("views", __name__)
ALLOWED_EXTENSIONS = {"txt", "ll", "csv"}
# upload_geonet stores station files only under generated names of this form.
UPLOAD_NAME = re.compile(r"[0-9a-f]{32}\.(?:txt|ll|csv)")
# The control characters of ASCII and of Latin-1.
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f\x7f-\x9f]")
AVAILABILITY_OPTIONS = [
    ("all", "All tests"),
    ("available", "With a Vs30 estimate for the selected correlations"),
    ("unavailable", "Without a Vs30 estimate for the selected correlations"),
]


def allowed_file(filename: str) -> bool:
    """Check whether an uploaded station file has a supported extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _upload_folder() -> Path:
    return Path(flask.current_app.config["GEONET_UPLOAD_FOLDER"])


def _remove_oldest_uploads(folder: Path):
    """Bound disk use: uploads without a session never replace earlier ones."""
    uploads = []
    for path in folder.iterdir():
        if UPLOAD_NAME.fullmatch(path.name):
            try:
                uploads.append((path.stat().st_mtime_ns, path))
            except FileNotFoundError:  # Removed meanwhile by another worker.
                continue
    excess = len(uploads) - flask.current_app.config["GEONET_MAX_UPLOADS"]
    for _, path in sorted(uploads)[: max(excess, 0)]:
        path.unlink(missing_ok=True)


def get_user_geonet_file_path() -> Path | None:
    """Find this session's upload, accepting only names that upload_geonet creates."""
    filename = flask.session.get("user_geonet_file")
    if not isinstance(filename, str) or not UPLOAD_NAME.fullmatch(filename):
        return None
    folder = _upload_folder().resolve()
    path = folder / filename
    # A link would let a valid name refer to a file outside the folder.
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder:
        return None
    return path


def load_geonet_stations() -> pd.DataFrame:
    """Load uploaded or default stations, allowing an absent optional overlay."""
    configured_path = flask.current_app.config["GEONET_STATIONS_PATH"]
    paths = [
        get_user_geonet_file_path(),
        Path(configured_path) if configured_path else None,
    ]
    for path in paths:
        if path is None or not path.is_file():
            continue
        try:
            stations = pd.read_csv(
                path,
                sep=r"[\s,]+",
                engine="python",
                header=None,
                names=["lon", "lat", "name"],
                comment="/",
            )
            for column in ("lon", "lat"):
                stations[column] = pd.to_numeric(stations[column], errors="coerce")
            stations = stations.loc[
                stations["lon"].between(-180, 180) & stations["lat"].between(-90, 90)
            ]
            if not stations.empty:
                return stations
        except (OSError, ValueError, pd.errors.ParserError) as error:
            flask.current_app.logger.warning(
                "Could not read GeoNet file %s: %s", path, error
            )
    return pd.DataFrame(columns=["lon", "lat", "name"])


@bp.app_context_processor
def plotly_context() -> dict:
    """Point every page at the JavaScript bundled with the installed Plotly."""
    return {"plotly_version": plotly.__version__}


@bp.route("/assets/plotly-<version>.min.js")
def plotly_js(version: str):
    """Serve the matching Plotly JavaScript with a versioned cache URL."""
    if version != plotly.__version__:
        flask.abort(404)
    return flask.send_file(
        Path(plotly.__file__).parent / "package_data" / "plotly.min.js",
        mimetype="text/javascript",
        max_age=31536000,
    )


def _with_availability(tests: pd.DataFrame, availability: str) -> pd.DataFrame:
    """Keep the tests that the "Tests to include" choice asks for."""
    if availability == "available":
        return tests.loc[tests["vs30_available"]].copy()
    if availability == "unavailable":
        return tests.loc[~tests["vs30_available"]].copy()
    return tests


def _test_urls(tests: pd.DataFrame) -> list[str]:
    """Give the address of each test: its record's page, at the test's section."""
    return [
        flask.url_for(
            "records.record_page", nzgd_id=int(nzgd_id), _anchor=f"{kind}-{test_id}"
        )
        for nzgd_id, kind, test_id in zip(
            tests["nzgd_id"], tests["test_kind"], tests["test_id"], strict=True
        )
    ]


def _day(timestamp: str) -> str:
    """Write the day of a time such as ``2026-01-02T03:04:05Z`` as 2 January 2026."""
    day = datetime.date.fromisoformat(timestamp[:10])
    return f"{day.day} {day:%B %Y}"


@bp.route("/")
def index():
    """Show the tests on a map, with correlation, availability and filter choices."""
    vs30_correlation = flask.request.args.get(
        "vs30_correlation", constants.default_vs_to_vs30_correlation
    )
    cpt_vs_correlation = flask.request.args.get(
        "cpt_vs_correlation", constants.default_cpt_to_vs_correlation
    )
    spt_vs_correlation = flask.request.args.get(
        "spt_vs_correlation", constants.default_spt_to_vs_correlation
    )
    colour_by = flask.request.args.get("colour_by", "vs30")
    hist_by = flask.request.args.get("hist_by", "vs30_log_residual")
    availability = flask.request.args.get("vs30_availability", "all")
    if colour_by not in plotting.LABELS or hist_by not in plotting.LABELS:
        flask.abort(400, description="Unknown map colour or histogram field.")
    if availability not in dict(AVAILABILITY_OPTIONS):
        flask.abort(400, description="Unknown Vs30 availability option.")
    query = flask.request.args.get("query", "")

    with data.open_data() as conn:
        cpt_correlations = queries.vs30_methods(conn, "cpt to vs")
        spt_correlations = queries.vs30_methods(conn, "spt to vs")
        for choice, allowed in (
            (cpt_vs_correlation, cpt_correlations),
            (spt_vs_correlation, spt_correlations),
            (vs30_correlation, queries.BOORE_METHODS),
        ):
            if choice not in allowed:
                flask.abort(400, description=f"Unknown option: {choice}")
        frame = queries.map_tests(
            conn, cpt_vs_correlation, spt_vs_correlation, vs30_correlation
        )
        # The velocity profiles and dilatometer tests, which have no Vs30
        # estimate: a frame of their own, so that the counts and the histogram
        # of the soundings and boreholes stay as they are.
        others = queries.other_tests(conn)
        cautions = queries.other_test_cautions(conn)
    error = None
    try:
        frame = filters.filter_tests(frame, query)
        others = filters.filter_tests(others, query)
    except filters.QueryError as invalid:
        error = str(invalid)
        frame = frame.iloc[:0].copy()
        others = others.iloc[:0].copy()
    matching_tests = len(frame)
    available_tests = int(frame["vs30_available"].sum())
    unavailable_tests = matching_tests - available_tests
    frame = _with_availability(frame, availability)
    others = _with_availability(others, availability)
    # The caution of each test, for its hover text, is joined after the
    # filter: it is not a field of the map.
    others = others.merge(cautions, on=["test_kind", "test_id"], how="left")
    frame["test_url"] = _test_urls(frame)
    others["test_url"] = _test_urls(others)
    stations = load_geonet_stations()
    visibility = flask.session.get("show_geonet_stations", "on")
    map_plot, mapped_tests = plotting.map_figure(
        frame,
        colour_by,
        stations if visibility == "on" else stations.iloc[:0],
        {"cpt": cpt_vs_correlation, "borehole": spt_vs_correlation},
        others,
    )
    histogram, histogram_missing = plotting.histogram_figure(frame, hist_by)
    build = flask.current_app.config["BUILD_INFO"]

    return flask.render_template(
        "views/index.html",
        built_on=_day(build.built_at),
        package_version=build.package_version,
        selected_vs30_correlation=vs30_correlation,
        selected_cpt_vs_correlation=cpt_vs_correlation,
        selected_spt_vs_correlation=spt_vs_correlation,
        vs30_correlations=queries.BOORE_METHODS,
        cpt_vs_correlations=cpt_correlations,
        spt_vs_correlations=spt_correlations,
        availability_options=AVAILABILITY_OPTIONS,
        selected_availability=availability,
        colour_variables=plotting.COLOUR_VARIABLES,
        colour_by=colour_by,
        hist_by=hist_by,
        query=query,
        error=error,
        num_records=frame["nzgd_id"].nunique(),
        num_tests=len(frame),
        matching_tests=matching_tests,
        available_tests=available_tests,
        unavailable_tests=unavailable_tests,
        velocity_profiles=int((others["test_kind"] == "velocity_profile").sum()),
        dilatometers=int((others["test_kind"] == "dilatometer").sum()),
        unmapped_tests=len(frame) + len(others) - mapped_tests,
        histogram_missing=histogram_missing,
        histogram_count=len(frame) - histogram_missing,
        map=map_plot.to_html(
            full_html=False,
            include_plotlyjs=False,
            default_height="75vh",
            config={"responsive": True},
        ),
        hist_plot=histogram.to_html(
            full_html=False,
            include_plotlyjs=False,
            config={"responsive": True},
        ),
        show_geonet_visibility=visibility,
        geonet_stations_available=not stations.empty,
        return_to=flask.request.script_root + flask.request.full_path.rstrip("?"),
    ), 400 if error else 200


@bp.route("/health")
def health() -> dict:
    """Say that the app is up, and which build of the databases it reads."""
    build = flask.current_app.config["BUILD_INFO"]
    return {
        "status": "ok",
        "build_id": build.build_id,
        "built_at": build.built_at,
        "package_version": build.package_version,
    }


@bp.route("/query_help")
def query_help():
    """Explain the fields, the filter syntax, the words and the Vs30 methods."""
    with data.open_data() as conn:
        place_names = queries.place_names(conn)
        words = [
            (column, queries.vocabulary(conn, table, column))
            for table, column in (
                ("cpt", "termination_class"),
                ("cpt", "measured_gwl_kind"),
                ("cpt", "assumed_gwl_kind"),
            )
        ]
        methods = queries.vs30_method_table(conn)
    return flask.render_template(
        "views/query_help.html",
        fields=fields.FIELDS,
        words=words,
        methods=methods,
        place_names=place_names,
    )


@bp.route("/validate")
def validate():
    """Check a filter's syntax and field names as the map does, with no data.

    A comparison of a text field with a number, such as
    ``investigation_date > 2020``, passes here; the map refuses it, with a
    message, when the filter is applied to the tests.
    """
    try:
        filters.filter_tests(
            filters.empty_query_frame(), flask.request.args.get("query", "")
        )
    except filters.QueryError as error:
        return flask.render_template("error.html", error=error)
    return ""


def _is_local_address(target: str) -> bool:
    """Say whether ``target`` is an address of this site, safe to redirect to.

    A control character, such as a line break, has no place in an address and
    cannot be put in the header of the answer. The text is checked before
    urlsplit reads it, as urlsplit raises on some addresses that begin with //.
    """
    if (
        not target.startswith("/")
        or target.startswith("//")
        or "\\" in target
        or CONTROL_CHARACTER.search(target)
    ):
        return False
    parts = urlsplit(target)
    return not (parts.scheme or parts.netloc)


def _return_to_map():
    target = flask.request.form.get("return_to", "")
    if not _is_local_address(target):
        target = flask.url_for("views.index")
    return flask.redirect(target)


@bp.route("/upload_geonet", methods=["POST"])
def upload_geonet():
    """Save a station file for this session and preserve the map selection."""
    file = flask.request.files.get("geonet_file")
    if file and file.filename and allowed_file(file.filename):
        previous = get_user_geonet_file_path()
        extension = file.filename.rsplit(".", 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{extension}"
        folder = _upload_folder()
        folder.mkdir(parents=True, exist_ok=True)
        file.save(folder / filename)
        flask.session["user_geonet_file"] = filename
        if previous:
            previous.unlink(missing_ok=True)
        _remove_oldest_uploads(folder)
    return _return_to_map()


@bp.route("/clear_geonet", methods=["POST"])
def clear_geonet():
    """Remove the session's uploaded station file and use the default overlay."""
    path = get_user_geonet_file_path()
    if path:
        path.unlink(missing_ok=True)
    flask.session.pop("user_geonet_file", None)
    return _return_to_map()


@bp.route("/toggle_geonet_visibility", methods=["POST"])
def toggle_geonet_visibility():
    """Toggle the station overlay while preserving correlation and filter choices."""
    current = flask.session.get("show_geonet_stations", "on")
    flask.session["show_geonet_stations"] = "off" if current == "on" else "on"
    return _return_to_map()
