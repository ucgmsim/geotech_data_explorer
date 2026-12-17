"""Check a folder of databases the way the app reads it.

Run ``python -m geotech_data_explorer.check_data <folder> [--render]``.

Without ``--render`` it checks that the three databases are the ones this app
reads and belong to one build. With ``--render`` it also makes the app on the
folder and asks for the map, the health page and the record pages of the first
sounding, the first borehole with an SPT test, and the first velocity profile
and the first dilatometer test where there are any. Each is the first of its
kind on a record that NZGD did not merge into another, whose page would lead
elsewhere. A record page is asked for once, even if it holds more than one of
these. So a page that cannot be made is found before the folder is served.
Data that lacks a default correlation, or a sounding or a borehole with an SPT
test on a record that is not merged, is refused; data without a velocity
profile or a dilatometer test is not.

It writes nothing into the folder. A problem it knows is printed as one line
beginning ``refused: `` on standard error, with exit status 1.
"""

import argparse
import contextlib
import logging
import secrets
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

from geotech_data_explorer import constants, create_app, data, queries


@contextlib.contextmanager
def _quiet(logger: logging.Logger) -> Iterator[None]:
    """Keep the app's logger from printing, and put it back as it was on leaving.

    Flask logs a traceback when a page fails. The command reports that in one
    line instead. The logger is shared by every app of the process, so its
    state is restored whatever happens.
    """
    disabled, propagate, handlers = (
        logger.disabled,
        logger.propagate,
        logger.handlers[:],
    )
    logger.disabled = True
    try:
        yield
    finally:
        logger.disabled = disabled
        logger.propagate = propagate
        logger.handlers[:] = handlers


def _nzgd_id_of_first_test(
    tests: pd.DataFrame, kind: str, merged: set[int]
) -> int | None:
    """Give the ``nzgd_id`` of the test of ``kind`` with the smallest ``test_id``
    whose record is not one of ``merged``, or None if ``tests`` holds no such
    test."""
    of_kind = tests[(tests["test_kind"] == kind) & ~tests["record_id"].isin(merged)]
    if of_kind.empty:
        return None
    return int(of_kind.sort_values("test_id").iloc[0]["nzgd_id"])


def _render(folder: Path, build: data.BuildInfo) -> str:
    """Ask the app for its pages and give the line to print when all answer 200.

    Raises
    ------
    data.DataError
        If the app cannot be made, the databases lack a default correlation,
        or a sounding or a borehole with an SPT test on a record that is not
        merged, or a page does not answer 200.
    """
    with tempfile.TemporaryDirectory() as instance_folder:
        app = create_app(
            {
                "SECRET_KEY": secrets.token_hex(16),
                "DATA_DIR": str(folder),
                "GEONET_STATIONS_PATH": None,
                "TESTING": False,
                "PROPAGATE_EXCEPTIONS": False,
            },
            instance_path=instance_folder,
        )
        with data.open_data(folder) as conn:
            for default, kind in (
                (constants.default_cpt_to_vs_correlation, "cpt to vs"),
                (constants.default_spt_to_vs_correlation, "spt to vs"),
            ):
                if default not in queries.vs30_methods(conn, kind):
                    raise data.DataError(
                        f"the databases do not hold the default correlation {default}"
                    )
            tests = queries.map_tests(
                conn,
                constants.default_cpt_to_vs_correlation,
                constants.default_spt_to_vs_correlation,
                constants.default_vs_to_vs30_correlation,
            )
            others = queries.other_tests(conn)
            merged = queries.merged_records(conn)
        paths = ["/", "/health"]
        for kind, held in (
            ("cpt", "sounding"),
            ("borehole", "borehole with an SPT test"),
        ):
            nzgd_id = _nzgd_id_of_first_test(tests, kind, merged)
            if nzgd_id is None:
                raise data.DataError(f"the databases hold no {held}")
            paths.append(f"/record/{nzgd_id}")
        # The databases need not hold these two kinds of test.
        for kind in ("velocity_profile", "dilatometer"):
            nzgd_id = _nzgd_id_of_first_test(others, kind, merged)
            if nzgd_id is not None and f"/record/{nzgd_id}" not in paths:
                paths.append(f"/record/{nzgd_id}")
        client = app.test_client()
        with _quiet(app.logger):
            for path in paths:
                status = client.get(path).status_code
                if status != 200:
                    raise data.DataError(f"the page {path} answered {status}")
    shown = ["/"] + paths[2:]
    return (
        f"ok: build {build.build_id}, {len(tests)} soundings and boreholes on the map, "
        f"pages: {', '.join(shown)}"
    )


def main(argv: list[str] | None = None) -> int:
    """Run the check; print the result and give the exit status (0 or 1)."""
    parser = argparse.ArgumentParser(
        description="Check that a folder of databases can be served."
    )
    parser.add_argument("folder", type=Path, help="the folder with the databases")
    parser.add_argument(
        "--render", action="store_true", help="also make the app and ask for pages"
    )
    arguments = parser.parse_args(argv)
    try:
        build = data.check_data_dir(arguments.folder)
        if arguments.render:
            line = _render(arguments.folder, build)
        else:
            line = f"ok: build {build.build_id}"
    except data.DataError as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1
    except (sqlite3.Error, pd.errors.DatabaseError) as unreadable:
        words = " ".join(str(unreadable).split())
        print(f"refused: the databases could not be read: {words}", file=sys.stderr)
        return 1
    except OSError as failed:
        print(f"refused: {' '.join(str(failed).split())}", file=sys.stderr)
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
