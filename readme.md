# geotech_data_explorer

This is the web app of the NZGD map, <https://quakecoresoft.canterbury.ac.nz/nzgd>:
it shows on a map the geotechnical tests of the
[New Zealand Geotechnical Database (NZGD)](https://nzgd.org.nz/), from three
databases made by the package `geotech_extract`. They are cone penetration
soundings and boreholes with SPT tests, with their Vs30 estimates, and measured
velocity profiles and flat dilatometer tests.
It runs on the server Mantle as a Docker container, behind the public server 2p,
as [docker/mantle/README.md](docker/mantle/README.md) describes.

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
candidate image, checks it against a folder of databases behind a copy of the
public route, and exports the exact tested image for a release.

| File | Purpose |
| --- | --- |
| [`docker/Dockerfile`](docker/Dockerfile) | Builds the image from this checkout |
| [`docker/requirements.in`](docker/requirements.in), [`docker/requirements.txt`](docker/requirements.txt) | The image's Python packages, and their lock |
| [`docker/nzgd.ini`](docker/nzgd.ini) | uWSGI configuration |
| [`docker/nginx.conf`](docker/nginx.conf) | nginx configuration inside the container |
| [`docker/start.sh`](docker/start.sh) | Starts nginx and uWSGI and stops the container if either exits |
| [`docker/config.py.example`](docker/config.py.example) | An example of the settings a server gives the app |
| [`docker/local-preview.sh`](docker/local-preview.sh) | Builds and checks a candidate image on a workstation |
| [`docker/preview-proxy.conf`](docker/preview-proxy.conf) | The proxy of the preview, like the public route |
| [`docker/check_preview.py`](docker/check_preview.py) | The preview's checks, worked out from its databases |
| [`docker/export-tested-image.sh`](docker/export-tested-image.sh) | Exports a tested image for a release |
| [`docker/mantle/`](docker/mantle/README.md) | The scripts that install, update and roll back the site on Mantle |
| [`network_config/2p_nginx_config.conf`](network_config/2p_nginx_config.conf) | The route on 2p that passes `/nzgd` to Mantle |

## Deployment

The public site runs on Mantle. How to update its data, release new code, go
back, move the app and find what is wrong when it is down is in
[docker/mantle/README.md](docker/mantle/README.md).

The data on the public site is updated by itself: when the data bot has a new
finished version, the site takes it within about an hour, and the team's Slack
channel is told. A person is needed only when Slack says so; see
[section 9 of that guide](docker/mantle/README.md#9-automatic-updates).
