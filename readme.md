## Introduction

This repository contains the source code for the `geotech_data_explorer` package. This is a web application
that enables access to analysis-ready data products derived from data hosted on the [New Zealand Geotechnical 
Database (NZGD)](https://nzgd.org.nz/). This repository also contains files for building a Docker image that can be used to run the
`geotech_data_explorer` package in a containerized environment.

## Local development

Use Python 3.12 or later. The app reads three SQLite databases made by
`geotech_extract`; [docs/data.md](docs/data.md) describes them, the Vs30 rule,
what is shown from the source files and the addresses of the app. From the
repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
export GEOTECH_DATA_DIR=/path/to/folder/with/the/three/databases
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m geotech_data_explorer.check_data "$GEOTECH_DATA_DIR" --render
flask --app geotech_data_explorer:create_app run --host 127.0.0.1
```

The `check_data` line is optional: it says whether the folder can be served.
Open <http://127.0.0.1:5000>. The app opens the databases in read-only mode; the
folder can remain outside the checkout. Keep the same secret between runs if you
want to retain browser sessions.

`NZGD_GEONET_STATIONS_PATH` is optional. Without it or the corresponding
instance file, the app allows you to upload a station overlay. Station files
contain longitude, latitude, and station name, separated by whitespace or
commas. Application configuration can also be supplied in `instance/config.py`.

Run the checks with:

```bash
python -m pytest --cov=geotech_data_explorer --cov-report=term-missing --cov-fail-under=95 tests
ruff check .
ruff format --check .
```

The tests make small made-up databases; they do not need the real ones. To check
the app once against real databases, set `GEOTECH_REAL_DATA_DIR` to their folder
before running `tests/test_real_data.py`; it prints counts and timings only.

## Container image

The [Dockerfile](docker/Dockerfile) builds the code in this checkout, from the
**repository root**, into an image that runs nginx and uWSGI with one Python
runtime. `SECRET_KEY` must be supplied when the container starts; it is never
part of the image. The [local container preview](docker/readme.md) builds a
candidate image, checks it against a copy of the production proxy route, and
exports the exact tested image for deployment.

| File | Purpose |
| --- | --- |
| [`docker/Dockerfile`](docker/Dockerfile) | Builds the image from this checkout |
| [`docker/nzgd.ini`](docker/nzgd.ini) | uWSGI configuration |
| [`docker/nginx.conf`](docker/nginx.conf) | nginx configuration inside the container |
| [`docker/start.sh`](docker/start.sh) | Starts nginx and uWSGI and stops the container if either exits |
| [`docker/local-preview.sh`](docker/local-preview.sh) | Builds and checks a candidate image on a workstation |
| [`docker/export-tested-image.sh`](docker/export-tested-image.sh) | Exports a tested image for transfer to the server |

## Deployment

The public site runs on Mantle, a QuakeCoRE server, as a rootless Docker
container started by systemd under the `nzgd_map` account. Each release installs
an exact tested image that has been copied to the server, rather than pulling
one from a registry, and the previous release can be restored with one command.
The installer, rollback script, service helper, production settings and release
files are in [`docker/mantle`](docker/mantle/README.md), which also describes the
release procedure. Changes to the servers need the maintainers' approval.
