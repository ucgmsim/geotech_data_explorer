# Preview a change, and export its image

Do this on a workstation with Docker, before a release.
[mantle/README.md](mantle/README.md) (section 3) says where it fits. The two
scripts refuse to run on Mantle or 2p.

## Preview

In the repository's folder, give the command below. FOLDER is a version of the
databases: a folder that holds `curated.db`, `site_context.db` and
`vs30_estimates.db`, best the version that the site serves.

```bash
bash docker/local-preview.sh FOLDER --keep
```

It:

1. builds the image from this checkout as `nzgd-map:preview`, and prints its id
   in a line `Image: sha256:...; size: ... bytes`;
2. starts the app on FOLDER (read-only, with a session key made for the
   preview), then a proxy that does what the public route does;
3. checks the preview against what FOLDER holds, with one line `PASS ...` for
   each check, and ends them with `All preview checks passed for build BUILD.`;
4. with `--keep`, prints `Private preview: http://127.0.0.1:PORT/nzgd`. Open it
   in a browser: the map, a record page, a download. Then press Enter;
5. removes its containers and its network, and says
   `Removing the preview containers. The local image is retained; nothing was published or deployed.`

The checks: the health address answers with FOLDER's build id; the map counts
the soundings and boreholes, the records, the velocity profiles and the
dilatometer tests that FOLDER holds, for each choice; the pages of a sounding, a
borehole, a velocity profile and a dilatometer test open at that test, with its
plot (the last two where FOLDER holds one); the first test that may belong to
another investigation has its caution; the map has a layer of velocity profiles
and one of dilatometer tests, with a link to the first test of each, where
FOLDER holds them; the downloads have their headers and every row;
the help page lists the Vs30 methods, and a bad filter is named; the
scripts and the stylesheet are served; GeoNet stations can be uploaded, shown
and reset; the session cookie is kept to `/nzgd`; the map is compressed and has
its security policy; `/nzgd` without a slash shows the map; and a request with
several KB of headers is answered.

**If something is wrong**, it says so and ends with a status other than 0:

- `Cannot read curated.db, site_context.db and vs30_estimates.db in the data folder.`:
  FOLDER is not a version's folder.
- `FAIL` and what the check found, then the last lines of the containers' logs:
  mend the code and give the command again. The containers are removed in any
  case.

**Options.** Without `--keep`, the preview is removed right after the checks.
`--image IMAGE_ID` checks an image that is built already (IMAGE_ID is
`sha256:` and 64 characters), without a build.

The preview is reachable from this workstation only: on 127.0.0.1, at a port
that Docker picks, so that an older preview can stay up. The script uses this
workstation's Docker through `/var/run/docker.sock`, and asks for sudo in the
terminal where your account cannot use Docker. It does not reproduce the
public server's TLS.

## Export the image

After the preview has passed, export that very image, without a new build:

```bash
bash docker/export-tested-image.sh IMAGE_ID /absolute/path/image.tar.gz
```

It checks that the image has that id, writes the archive, tests it, and prints
its SHA-256 and size. It ends with
`Export complete. No image was built, published, or transferred.` It refuses a
path that is there already. [mantle/README.md](mantle/README.md) (section 3)
gives the path to use for a release.

## Notes on the image

The image runs the app with nginx and uWSGI, on one Python 3.12. It is built
from this checkout, with the runtime dependencies pinned in `requirements.txt`.

- `Dockerfile` builds from the repository's folder
  (`docker build -f docker/Dockerfile .`). A first stage compiles uWSGI for the
  image's Python; the compilers are not in the final image.
- `.dockerignore`, in the repository's folder, lets only the files of the
  build into it: no databases, settings, keys or git history.
- `nzgd.ini` runs five uWSGI workers, handles the path `/nzgd`, and takes
  requests with many headers.
- `nginx.conf` compresses the map's answers and merges repeated slashes.
- `start.sh` stops the container if nginx or uWSGI ends, so that nginx does not
  go on without the app.
- The image's health check asks `/nzgd/health`.
- `preview-proxy.conf` is the proxy of the preview, and `check_preview.py` its
  checks.
- `config.py.example` is an example of the settings that a server gives the
  app: the session cookie named `nzgd_session`, kept to `/nzgd`, sent only over
  HTTPS. Mantle's own is `mantle/config.py`. The preview gives the app the same
  cookie settings, without the HTTPS rule.
- `SECRET_KEY`, the session key, is given when the container starts. It is
  never in the image.

The base image and its system packages can change between builds; the Python
packages cannot. So a release installs the very image that was tested, by its
id, and is never built again on the server.

To make the lock of the runtime dependencies anew, then test the app and the
image again:

```bash
uv pip compile pyproject.toml docker/requirements.in \
  --python-version 3.12 --python-platform x86_64-unknown-linux-gnu \
  --generate-hashes --output-file docker/requirements.txt
```
