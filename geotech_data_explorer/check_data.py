"""Check a folder of databases the way the app reads it.

Run ``python -m geotech_data_explorer.check_data <folder> [--render]``.

Without ``--render`` it checks that the three databases are the ones this app
reads and belong to one build. With ``--render`` it also makes the app on the
folder and asks for the map, the health page and two record pages, so that a
page that cannot be made is found before the folder is served.

It writes nothing into the folder. A problem it knows is printed as one line
beginning ``refused: `` on standard error, with exit status 1.
"""

import argparse
import secrets
import sys
import tempfile
from pathlib import Path

import pandas as pd

from geotech_data_explorer import constants, create_app, data, queries


def _first_test_id(tests: pd.DataFrame, kind: str) -> int | None:
    """Give the ``nzgd_id`` of the test of ``kind`` with the smallest ``test_id``."""
    of_kind = tests[tests["test_kind"] == kind]
    if of_kind.empty:
        return None
    return int(of_kind.sort_values("test_id").iloc[0]["nzgd_id"])


def _render(folder: Path, build: data.BuildInfo) -> str:
    """Ask the app for its pages and give the line to print when all answer 200.

    Raises
    ------
    data.DataError
        If the app cannot be made, or a page does not answer 200.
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
        # A failing page is reported in the one line, not as a logged traceback.
        app.logger.disabled = True
        with data.open_data(folder) as conn:
            tests = queries.map_tests(
                conn,
                constants.default_cpt_to_vs_correlation,
                constants.default_spt_to_vs_correlation,
                constants.default_vs_to_vs30_correlation,
            )
        paths = ["/", "/health"]
        for kind in ("cpt", "borehole"):
            nzgd_id = _first_test_id(tests, kind)
            if nzgd_id is not None:
                paths.append(f"/record/{nzgd_id}")
        client = app.test_client()
        for path in paths:
            status = client.get(path).status_code
            if status != 200:
                raise data.DataError(f"the page {path} answered {status}")
    shown = ["/"] + paths[2:]
    return (
        f"ok: build {build.build_id}, {len(tests)} tests on the map, "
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
        line = (
            _render(arguments.folder, build)
            if arguments.render
            else f"ok: build {build.build_id}"
        )
    except data.DataError as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
