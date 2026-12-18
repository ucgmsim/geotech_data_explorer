# Looking after the NZGD map on Mantle

This page is for the person who looks after the public NZGD map. It says how
to update its data (about once a month), how to release new code, how to move
the app, and what to do when the site is down.

- Every command is given in a terminal on Mantle, unless it says "on a
  workstation".
- In a command, FOLDER, VERSION, RELEASE, PREVIOUS, IMAGE_ID and
  PREVIOUS_IMAGE_ID stand for what you put in by hand. The text next to the
  command says what each is.
- Each script ends with one line that says what happened. `done:` means it did
  what was asked. `refused:` means it did not do it: the site is as it was.
  `failed:` means it changed something and put it back where it could; the line
  says whether the site is up.
- Below each command is a table of every other last line, and what to do about
  it. Search this page for the words of the line you see.

Three words are used in one sense only:

- **release**: a version of the app's code: a Docker image and a few files. Its
  id is eight digits, the date it was made, such as `20270115`.
- **version**: one set of the three databases, `curated.db`, `site_context.db`
  and `vs30_estimates.db`. It is named as the bot of `geotech_extract` named it,
  such as `2027-01-09_gex-1.0.0`, or, for a build made by hand, `build-` and the
  build id without its colons, such as `build-2026-12-11T105811Z-cc80f21`.
- **base folder**: `/mnt/new_data/web_apps/nzgd_map`, where the app keeps
  everything on Mantle.

Contents:

1. [What runs where](#1-what-runs-where)
2. [Update the data](#2-update-the-data)
3. [Release new code](#3-release-new-code)
4. [When the databases change shape](#4-when-the-databases-change-shape)
5. [Move the app to another machine or drive](#5-move-the-app-to-another-machine-or-drive)
6. [When the site is down, or looks wrong](#6-when-the-site-is-down-or-looks-wrong)
7. [What may be removed by hand](#7-what-may-be-removed-by-hand)
8. [The files of this folder](#8-the-files-of-this-folder)

## 1. What runs where

- The site is <https://quakecoresoft.canterbury.ac.nz/nzgd>. The server 2p
  receives it and passes it to Mantle, port 7777, path `/nzgd/`
  ([network_config/2p_nginx_config.conf](../../network_config/2p_nginx_config.conf)).
  Nothing on 2p changes when the app or its data change.
- On Mantle, the systemd unit `nzgd_map.service` runs the app in a Docker
  container of the same name, on port 7777. The container belongs to the
  account `nzgd_map` (uid 1010, gid 1011), which runs a Docker of its own,
  without root.
- The unit starts the container with the version that `data/current` names,
  read-only. If the container stops, or a start fails, systemd starts it again
  15 seconds later, without end.
- Everything else is in the base folder:

```text
/mnt/new_data/web_apps/
├── README.txt                    what this folder is for (web_apps-README.txt here)
└── nzgd_map/                     the base folder: root's, mode 755
    ├── update-data               the command that updates the data: a link to the
    │                             update-data.sh of the release that runs
    ├── data/                     root's, 755
    │   ├── VERSION/              a version: the three databases (644), never changed
    │   ├── current -> VERSION    the version that the site serves
    │   ├── previous -> VERSION   the version that it served before
    │   └── geoNet_stats+2023-06-28.ll   the GeoNet station file
    ├── releases/RELEASE/         the files of a release, its image's archive
    │                             (image.tar.gz), and the unit that it replaced
    └── runtime/container.env     the session key: root:nzgd_map, mode 640
```

**Never by hand:** edit `/etc/systemd/system/nzgd_map.service` or add a
drop-in file to it (every install and rollback then refuses), or change a file
in a release's folder or in a version's folder.

**Which release runs.** The unit names its folder:

```bash
grep ExecStart= /etc/systemd/system/nzgd_map.service
```

**Which version the site serves.** The top of the map says "Database built on
DATE with geotech_extract X.Y.Z". On Mantle, the health address answers with
the build id (`"build_id"`), and `readlink` with the version's name:

```bash
curl -s http://localhost:7777/nzgd/health
```

```bash
readlink /mnt/new_data/web_apps/nzgd_map/data/current
```

**The images** are in the home folder of the account `nzgd_map`, on another
disk; each release's folder keeps the archive of its image. If the images are
lost, the site cannot start: load the image of the release that runs again
from its archive, then restart the site. Load that of the release before it in
the same way, so that a rollback can start it.

```bash
sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock image load < /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/image.tar.gz
```

```bash
sudo systemctl restart nzgd_map.service
```

**The session key** keeps a visitor's session (the GeoNet stations they
uploaded) across restarts. To replace it, for example if someone saw it, write
a new one and restart; every visitor's session starts anew:

```bash
python3 -c 'import secrets; print("SECRET_KEY=" + secrets.token_hex(32))' | sudo tee /mnt/new_data/web_apps/nzgd_map/runtime/container.env > /dev/null
```

```bash
sudo systemctl restart nzgd_map.service
```

## 2. Update the data

About once a month the bot of the package `geotech_extract` (repository
[ucgmsim/geotech_extract](https://github.com/ucgmsim/geotech_extract)) makes a
new version. To put it on the site:

**1. Find the version's folder.** Ask the bot for the last version that is up.
The bot's own guide,
[docs/the-bot.md](https://github.com/ucgmsim/geotech_extract/blob/main/docs/the-bot.md),
says where the bot's folder and its program `gex` are.

```bash
gex bot status "<bot folder>/bot.toml"
```

Its line `Last version that is up: VERSION, since TIME, built in WORKSPACE.`
gives both names: the folder is `WORKSPACE/upload/VERSION`, with a
`SHA256SUMS.txt` beside the databases. Take no other folder, not even a newer
one: a version's folder is there before the bot has finished with it. If you
may not read the bot's folder, give the command with `sudo` and the full path
of `gex`. Never change a file there: it is the build's own file under a second
name. For a build made by hand, give its `databases/` folder; the other files in
it are left alone.

**2. Give the command**, with that folder in place of FOLDER. Give it inside
`tmux` (or `screen`), so that a lost connection does not stop it; `tmux attach`
shows it again.

```bash
sudo /mnt/new_data/web_apps/nzgd_map/update-data FOLDER
```

It copies the three databases to `data/VERSION/`, checks the copies against
`SHA256SUMS.txt` (or with SQLite, where there is none), and checks them with
the app's own code. The site serves on while it does. Only then does it
restart the site on the new version: the site is down for a minute or two. It
takes some minutes in all.

When all is well, it ends:

```text
done: the site serves VERSION (build BUILD); before it served BEFORE
```

To see that the way back works, give `update-data --rehearse-failure FOLDER`.
It does everything as above up to the check that the site serves the new
version, then puts the site back on the old one. It ends
`failed: a rehearsal: the site was taken to VERSION and put back; it serves BEFORE again`.

`update-data --read-group GROUP FOLDER` is for a folder that another account
owns, such as the bot's: every file of FOLDER is read with the rights of the
group GROUP only (as the user `nobody`), never as root, so that a link put in
that folder cannot make root read another file. FOLDER must then be the
version's own folder, named as the bot names it, and hold `SHA256SUMS.txt`.

Above that line it may list older versions that are no longer used (see
[section 7](#7-what-may-be-removed-by-hand)).

**If the connection was lost** without `tmux`: log in again. While the first
run still finishes, the same command answers
`refused: another update of the data is running`: wait. Then look at what the
site serves ([section 1](#1-what-runs-where)). If it is not what you asked
for, give the command again.

**3. Look at the site.** The top of the map gives the new build's date.

**To go back** to the version before:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/update-data --back
```

It checks that version with the app's code first. When all is well, it ends
`done: the site serves VERSION again (build BUILD)`. Given again, it goes
forward again: the two versions change places.

**Every other last line of `update-data`:**

| Last line | What to do |
| --- | --- |
| `failed: the site did not come up on VERSION, and not on BEFORE either: look at nzgd_map.service`<br>`failed: interrupted, and the site did not come up on BEFORE: look at nzgd_map.service` | **The site is down.** Check that `data/current` names BEFORE again ([section 1](#1-what-runs-where)); if not, point it there as [section 6](#6-when-the-site-is-down-or-looks-wrong) says. systemd tries to start the site again 15 seconds after each failed start. Read the journal that the script printed, and mend the cause ([section 6](#6-when-the-site-is-down-or-looks-wrong) says what usually helps). The site then comes up by itself; `curl -s http://localhost:7777/nzgd/health` answers once it is up. Then give the same command again: the copy of VERSION was kept, and is used as it is. |
| `failed: the site did not come up on VERSION; it serves BEFORE again` | The site is up, on the data it had. VERSION passed every check, but the site did not come up on it; the journal above the line says why. Give the command once more. If it ends the same, the site stays on BEFORE: ask somebody who knows Docker to read the journal. |
| `failed: a rehearsal: the site was taken to VERSION and put back; it serves BEFORE again` | As asked by `--rehearse-failure`: the site is on the data it had. |
| `failed: interrupted; the site serves BEFORE again`<br>`refused: interrupted; nothing was changed` | The site is as it was. Give the command again. |
| `refused: another update of the data is running` | Another `update-data`, install or rollback is running, perhaps in another terminal. Wait until it ends, then give the command again. |
| `refused: run this with sudo on Mantle` | Give it with `sudo`, on Mantle. |
| `refused: give the folder that holds the three databases, or --back` | Give one folder, or `--back`, and nothing else (`--read-group GROUP` and `--rehearse-failure` go before a folder; GROUP is the name of a group). |
| `refused: with --read-group the folder must be named as a version of the bot` | Give the version's own folder, `WORKSPACE/upload/VERSION`, as the bot's status names it. A build made by hand is given without `--read-group`. |
| `refused: FOLDER holds no SHA256SUMS.txt` | (With `--read-group`.) The bot writes `SHA256SUMS.txt` beside the databases of each version: this folder is not finished, or is not the bot's. Take the last version that is up (step 1). |
| `refused: FOLDER does not hold curated.db, site_context.db and vs30_estimates.db` | FOLDER is not there, or one of the three files is not in it. Give the folder that holds them: the bot's `upload/VERSION/`, or a build's `databases/`. |
| `refused: FOLDER is already inside the app's data folder` | Give the folder that the version came from, outside `data/`. (The folder of a version, `data/VERSION`, may be given: it is used as it is.) |
| `refused: the build id of FOLDER cannot be used as a folder name` | The build id in `curated.db` cannot be read (the line above says so), or holds characters other than letters, digits and `. _ + -`. These databases are damaged, or were not made as `geotech_extract` makes them: use a version that the bot made. |
| `refused: the site serves VERSION already` | Nothing to do. (This and the two other "not now" refusals, another update running and a release that does not run, end with status 75; every other refusal ends with status 1.) |
| `refused: a data folder named VERSION is already here, with other data in it` | Another version of the same name is in `data/`. If a script listed it as no longer used, remove it ([section 7](#7-what-may-be-removed-by-hand)) and give the command again. Otherwise ask somebody who knows these scripts. |
| `refused: FILE does not match SHA256SUMS.txt` | FILE in FOLDER is not the file that the bot wrote, or `SHA256SUMS.txt` has no line for it: the folder is damaged, or not finished. Take the version again from the group's storage, or wait until the bot has finished it. |
| `refused: the copy of FOLDER is not whole` | A file of FOLDER could not be read, the copy failed, or SQLite found a copy damaged; the lines above say which. If the drive is full (`df -h /mnt/new_data`), make room ([section 7](#7-what-may-be-removed-by-hand)). If SQLite found the files damaged, take the version again. If a file could not be read with `--read-group` (`Permission denied`), the group may not read it: tell the people who look after the bot. |
| `refused: /data/curated.db has schema version 4; this app reads version 3` | The databases changed shape, and this release cannot read them. The site keeps its data. See [section 4](#4-when-the-databases-change-shape). |
| any other line that begins `refused:` and is not on this page | The app's own check refused the data, and the line says why (`/data` is `data/VERSION`, as the check sees it). The site keeps its data. Tell the people who look after `geotech_extract`. |
| `refused: the app's check of VERSION could not be run` | Docker could not run the check; the lines above say why. See "The Docker of `nzgd_map` does not answer" in [section 6](#6-when-the-site-is-down-or-looks-wrong). |
| `refused: release RELEASE is not the one that runs; use the update-data of the release that does` | You gave the `update-data.sh` of a release that does not run. Give the command as above: `/mnt/new_data/web_apps/nzgd_map/update-data` names the release that runs. |
| `refused: data/current does not name a data folder, so there would be nothing to go back to` | Something outside the scripts changed `data/`, and the site cannot start either. See "`data/current` names no folder" in [section 6](#6-when-the-site-is-down-or-looks-wrong). |
| `refused: there is no earlier data to go back to` | (With `--back`.) `data/previous` names no version: there is none to go back to. |
| `refused: a step failed (see the lines above); nothing was changed` | The lines above say which step. Mend it, and give the command again. |

## 3. Release new code

Do this when a change of the app's code is to go on the site. The release is
made on a workstation that has Docker and this repository, and installed on
Mantle, in this order.

**1. Test** (on a workstation, in the repository's folder). Run the tests and
both ruff checks that [readme.md](../../readme.md#local-development) gives.
All must pass.

**2. Preview** (on the workstation). This builds the image and checks it
against a version, as [docker/readme.md](../readme.md) says. FOLDER is a
version's folder on the workstation, best the one that the site serves (from
the group's storage):

```bash
bash docker/local-preview.sh FOLDER --keep
```

It prints the image's id in a line `Image: sha256:...; size: ... bytes`. When
all is well, its checks end with `All preview checks passed for build BUILD.`,
and it prints the address of the preview.

**3. Look** at that address in a browser: the map, a record page, a download.
Then press Enter in the terminal.

**4. Export** the image (on the workstation). RELEASE is the new release's id:
today's date as eight digits, such as `20270115`. If `docker/mantle/releases/`
has a release of that id already (a second release on one day), use the next
day's date. IMAGE_ID is the image's id, `sha256:` and 64 characters, from
step 2.

```bash
bash docker/export-tested-image.sh IMAGE_ID "$HOME/nzgd_map-bundle-RELEASE/image.tar.gz"
```

It ends with `Export complete. No image was built, published, or transferred.`
The folder `~/nzgd_map-bundle-RELEASE`, which only you can read, is now the
release's bundle. If the export says `Output already exists`, the bundle is
there from an earlier try: remove it (`rm -r ~/nzgd_map-bundle-RELEASE`) and
export again.

**5. Write the release files** (on the workstation). PREVIOUS is the release
that runs on Mantle now, and PREVIOUS_IMAGE_ID its image: both are in
`docker/mantle/releases/PREVIOUS/deployment.env` (`NZGD_MAP_RELEASE_ID` and
`NZGD_MAP_IMAGE_ID`). [Section 1](#1-what-runs-where) says how to see which
release runs.

```bash
bash docker/mantle/make-release-files.sh RELEASE IMAGE_ID PREVIOUS PREVIOUS_IMAGE_ID
```

It ends with `done: wrote docker/mantle/releases/RELEASE; read both files, then commit them`.
If it refuses, it says why and writes nothing. A fifth argument, the previous
release's base folder, is needed only where that release is in another base
folder (see [section 5](#5-move-the-app-to-another-machine-or-drive)).

**6. Commit.** Read `docker/mantle/releases/RELEASE/deployment.env` and
`docker/mantle/releases/RELEASE/nzgd_map.service`. Then commit them, and push.
The change of the code itself must be committed too: `git status` shows what is
not.

```bash
git add docker/mantle/releases/RELEASE
git commit -m "Add release RELEASE"
git push
```

**7. Make the bundle** (on the workstation): copy the release's files into it,
then write their sums.

```bash
cp docker/mantle/install-public.sh docker/mantle/rollback-public.sh \
   docker/mantle/container-service.sh docker/mantle/update-data.sh \
   docker/mantle/data-lib.sh docker/mantle/config.py \
   docker/mantle/auto-update.sh docker/mantle/slack_post.py \
   docker/mantle/nzgd_map-auto-update.service docker/mantle/nzgd_map-auto-update.timer \
   docker/mantle/releases/RELEASE/deployment.env \
   docker/mantle/releases/RELEASE/nzgd_map.service \
   "$HOME/nzgd_map-bundle-RELEASE/"
```

```bash
cd "$HOME/nzgd_map-bundle-RELEASE" && sha256sum image.tar.gz install-public.sh \
   rollback-public.sh container-service.sh update-data.sh data-lib.sh config.py \
   auto-update.sh slack_post.py nzgd_map-auto-update.service nzgd_map-auto-update.timer \
   deployment.env nzgd_map.service > SHA256SUMS
```

The bundle now holds fourteen files. The installer refuses a bundle that lacks one.

**8. Copy the bundle to Mantle** (from the workstation), into a folder that
only you can read. `mantle` is the name that you give ssh for the server.

```bash
ssh mantle mkdir -m 700 nzgd_map-staging-RELEASE
```

If it says that the folder exists (an earlier try), go on: the copy writes over
its files.

```bash
scp "$HOME/nzgd_map-bundle-RELEASE"/* mantle:nzgd_map-staging-RELEASE/
```

Then, on Mantle, check it. Each of its thirteen lines ends with `OK`; a line that
ends with `FAILED` or `FAILED open or read` names a file that differs or is
missing: copy the bundle again.

```bash
cd ~/nzgd_map-staging-RELEASE && sha256sum --check SHA256SUMS
```

**9. Install** (on Mantle), inside `tmux` as in
[section 2](#2-update-the-data), which also says what to do if the connection
was lost:

```bash
sudo bash ~/nzgd_map-staging-RELEASE/install-public.sh --update
```

It checks everything while the release that runs keeps serving: the bundle,
the release's settings, its image, and the data with the new image. Only then
does it stop the release that runs and start the new one: the site is down for
a minute or two. If the new release does not come up, it starts the previous
one again. When all is well, it ends:

```text
done: release RELEASE serves VERSION (build BUILD)
```

Above that line it may list images and versions that are no longer used (see
[section 7](#7-what-may-be-removed-by-hand)).

**10. Look at the site**, <https://quakecoresoft.canterbury.ac.nz/nzgd>: the
map, a record page, a download. The staging folder may then be removed
(`rm -r ~/nzgd_map-staging-RELEASE`): the release's folder keeps its files.

**To go back** to the release before, give the rollback of the release that
runs (RELEASE). The data stay as they are.

```bash
sudo bash /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/rollback-public.sh
```

It stops RELEASE and starts the release before it. When all is well, it ends
with
`Images, data folders, and the session key have been retained.` and
`done: release PREVIOUS serves again`. Given again, it says
`Release PREVIOUS serves already; nothing was changed.` Where RELEASE was
installed together with a version of the data, add `--with-data`
([section 4](#4-when-the-databases-change-shape)). Where PREVIOUS is in another
base folder, the rollback removes this base folder's `update-data`: use that
of the other base folder, if it has one.

### If neither release came up

The installer ended with
`failed: release RELEASE did not come up, and not release PREVIOUS either: look at nzgd_map.service`
or `failed: interrupted, and release PREVIOUS did not come up: look at nzgd_map.service`.
The site is down. The unit of PREVIOUS should be installed again, and
`data/current` should name what it named before ([section 1](#1-what-runs-where)
shows both). systemd tries to start the site again 15 seconds after each
failed start.

1. Find the cause in the journal that the installer printed, and mend it.
   [Section 6](#6-when-the-site-is-down-or-looks-wrong) says what usually helps.
2. Start PREVIOUS, and check it, with the rollback of RELEASE. If PREVIOUS has
   come up by itself meanwhile, the rollback says so and changes nothing.

   ```bash
   sudo bash /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/rollback-public.sh
   ```

   If it refuses, and the line above its last says
   `If release RELEASE was installed together with its data, give --with-data.`,
   give it again with `--with-data`.
3. Give the install command again, as it was. A version that it brought was
   kept, and is used as it is: the installer named it in the line
   `/mnt/new_data/web_apps/nzgd_map/data/VERSION is kept: once release PREVIOUS serves again, the same command, given again, uses it.`

### Every other last line of the installer

In these lines RELEASE is the release that is being installed, and PREVIOUS
the release before it, as its `deployment.env` names it.

| Last line | What to do |
| --- | --- |
| `failed: release RELEASE did not come up, and not release PREVIOUS either: look at nzgd_map.service`<br>`failed: interrupted, and release PREVIOUS did not come up: look at nzgd_map.service` | **The site is down.** See [If neither release came up](#if-neither-release-came-up). |
| `failed: release RELEASE did not come up; release PREVIOUS serves again` | The site is up on PREVIOUS, as before. The journal above the line says why RELEASE did not start. Mend that, and give the command again; where the fault is in the code, make a new release. |
| `failed: interrupted; release PREVIOUS serves again`<br>`refused: interrupted; the site was not touched` | The site is as it was. Give the command again. |
| `failed: release RELEASE did not come up; the service is stopped, as it was`<br>`failed: interrupted; the service is stopped, as it was` | (Without `--update`, as in [section 5](#5-move-the-app-to-another-machine-or-drive).) Nothing serves, as before. Read the journal above the line, mend the cause, and give the command again. If the line above it says that a data folder is kept, the unit or the links of `data/` could not be put back: ask somebody who knows these scripts. |
| `refused: run this with sudo on Mantle` | Give it with `sudo`, on Mantle. |
| `refused: give --update to replace the running release, and --data FOLDER to bring data with it` | Give `--update`. Give `--data FOLDER` only to bring a version with the release ([section 4](#4-when-the-databases-change-shape)). |
| `refused: the release that runs is not PREVIOUS, or it is not healthy; look at deployment.env and at nzgd_map.service` | The line above it says which. `Release RELEASE is installed already.`: nothing to do. `The unit that is installed is not ...`: the release files name another PREVIOUS than the release that runs. RELEASE was never installed, so remove its folder (`git rm -r docker/mantle/releases/RELEASE`), and go again from step 5. `nzgd_map.service is not running.` or `Its container is: ...`: the site is down or unwell; see [section 6](#6-when-the-site-is-down-or-looks-wrong) first. Where PREVIOUS cannot be made healthy, and RELEASE is to take its place: stop the service (`sudo systemctl stop nzgd_map.service`), and install without `--update`, with `--data FOLDER` where the base folder has no data yet. The site is down until RELEASE is up, and there is no release to fall back on. `Drop-in files change nzgd_map.service.`: someone changed the unit by hand (`systemctl cat nzgd_map.service` shows the files); ask them. `The image of release PREVIOUS, ..., is not in the Docker of nzgd_map.`: load it from its archive ([section 1](#1-what-runs-where)). |
| `refused: the site is running; give --update` | Give `--update`. |
| `refused: there is no data on this base yet: give --data FOLDER` | A first install on a machine needs a version: give `--data FOLDER` ([section 5](#5-move-the-app-to-another-machine-or-drive)). |
| `refused: the station file geoNet_stats+2023-06-28.ll is missing: put it in /mnt/new_data/web_apps/nzgd_map/data/` | Copy the station file there, as [section 5](#5-move-the-app-to-another-machine-or-drive) says. |
| `refused: FOLDER does not hold curated.db, site_context.db and vs30_estimates.db`<br>`refused: FOLDER is already inside the app's data folder`<br>`refused: the build id of FOLDER cannot be used as a folder name`<br>`refused: a data folder named VERSION is already here, with other data in it`<br>`refused: FILE does not match SHA256SUMS.txt`<br>`refused: the copy of FOLDER is not whole`<br>`refused: another update of the data is running`<br>`refused: the app's check of VERSION could not be run` | As for `update-data`: see its table in [section 2](#2-update-the-data). |
| a line that begins `refused:` from the app's own check, such as `refused: /data/curated.db has schema version 4; this app reads version 3` | The new release cannot read the data. Without `--data`, the line above it says `Release RELEASE cannot read the data that data/current names: give it data that it reads with --data FOLDER.` See [section 4](#4-when-the-databases-change-shape). |
| `refused: a step failed (see the lines above); the site was not touched` | The line above it says which step. The usual ones are below. |

The usual lines above `refused: a step failed (see the lines above); the site was not touched`:

- `SHA256SUMS has no line for NAME.`, or a line of `sha256sum` that ends with
  `FAILED` or `FAILED open or read`: the bundle is not whole. Make it again (step 7), and copy it again.
- `deployment.env does not hold the settings of a release that make-release-files.sh writes.`,
  or `deployment.env gives NZGD_MAP_BASE=...`: the bundle's `deployment.env` is
  not the one that `make-release-files.sh` wrote for RELEASE. Make the bundle
  again (step 7) with that one.
- `curl is not on this machine.`: the scripts ask the site for its build with
  it. Ask whoever looks after the server to install it.
- `/mnt/new_data is not mounted.`, or
  `The Docker of the account nzgd_map does not answer.`: see
  [section 6](#6-when-the-site-is-down-or-looks-wrong).
- `That is less than 3 GiB: make room before the image is loaded.`: remove the
  images that an earlier install listed as no longer used
  ([section 7](#7-what-may-be-removed-by-hand)).
- `Port 7777 is in use, though nzgd_map.service is not running.`, or
  `A container named nzgd_map.service is there: look at it before installing.`:
  something else uses the app's port or name. Ask somebody who knows Docker.
- `... previous-nzgd_map.service is not the unit that is installed now.`: this
  release was installed before, over another release. Ask somebody who knows
  these scripts.
- The check of the settings, or `systemd-analyze verify`, fails: the release
  itself is at fault. Mend the code, and make a new release.

### Every other last line of the rollback

In these lines RELEASE is the release whose rollback you gave, and PREVIOUS the
release before it.

| Last line | What to do |
| --- | --- |
| `failed: release PREVIOUS did not come up: look at nzgd_map.service` | **The site is down.** The unit of PREVIOUS is installed, and systemd tries to start it again 15 seconds after each failed start. Read the journal that the rollback printed, and mend the cause ([section 6](#6-when-the-site-is-down-or-looks-wrong)). Then give the same rollback again: it starts PREVIOUS and checks it. |
| `refused: interrupted; the site was not touched` | Give the command again. |
| `refused: another update of the data is running` | Wait until the other command ends, then give it again. |
| `refused: run this with sudo on Mantle` | Give it with `sudo`, on Mantle. |
| `refused: give no option, or --with-data` | Give no option, or `--with-data`. |
| `refused: the release that runs is not RELEASE` | Give the rollback of the release that runs: `grep ExecStart= /etc/systemd/system/nzgd_map.service` names its folder. |
| `refused: release PREVIOUS does not read data/current; leave out --with-data` | PREVIOUS is in another base folder and does not read the versions here. Leave out `--with-data`. |
| `refused: there is no earlier data to go back to` | (With `--with-data`.) The version that served before RELEASE was installed is not here: none served then, or it has been removed (the line above says so). Give the rollback without `--with-data`; if that is refused too, ask somebody who knows these scripts. |
| a line that begins `refused:` from the app's own check, such as `refused: /data/curated.db has schema version 4; this app reads version 3` | PREVIOUS cannot read the data that the site serves. If the line above it says `If release RELEASE was installed together with its data, give --with-data.`, give the same command with `--with-data`. |
| `refused: the app's check of VERSION could not be run` | See "The Docker of `nzgd_map` does not answer" in [section 6](#6-when-the-site-is-down-or-looks-wrong). |
| `refused: a step failed (see the lines above); the site was not touched` | The line above it says which. `No unit was kept when release RELEASE was installed: there is no release to go back to.`: it was installed on a machine where nothing ran. `The image of release PREVIOUS, ..., is not in the Docker of nzgd_map.`: load it from `releases/PREVIOUS/image.tar.gz` ([section 1](#1-what-runs-where)), and give the command again. `Drop-in files change nzgd_map.service: look at them first.`: someone changed the unit by hand (`systemctl cat nzgd_map.service` shows the files); ask them. `curl is not on this machine.`: ask whoever looks after the server to install it. `data/current does not name a data folder.`: see [section 6](#6-when-the-site-is-down-or-looks-wrong). |

## 4. When the databases change shape

The app reads one shape of each database, its schema version. When a new
release of `geotech_extract` changes it, `update-data` refuses the new version
with a line such as
`refused: /data/curated.db has schema version 4; this app reads version 3`,
and the site keeps its data. The site then needs a release of the code that
reads the new shape, which is a developer's work. That release is installed
together with the new version, by `--data`; the installer checks the version
with the new release's image before it touches the site:

```bash
sudo bash ~/nzgd_map-staging-RELEASE/install-public.sh --update --data FOLDER
```

Going back is one command, which puts back the release before and the version
that it served:

```bash
sudo bash /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/rollback-public.sh --with-data
```

## 5. Move the app to another machine or drive

The drive of the base folder has no redundancy, so keep nothing only there.
The versions are also on the group's storage, the image can be built again
from this repository, and the session key can be made anew. The station file is
in this repository: `docker/mantle/geoNet_stats+2023-06-28.ll`, the positions of
the GeoNet stations as of 28 June 2023. It is a text file with one station a
line: its longitude, latitude and name, separated by spaces.

**What to copy:** a version (or take one from the group's storage); the
station file, from this repository; and, to keep visitors' sessions, the
session key, `runtime/container.env`. Nothing else.

**What to make anew:** the account `nzgd_map` with its own rootless Docker; the
unit (the installer installs it); and the route on the proxy, 2p, where the
machine's name changes.

**What in the scripts is tied to Mantle:** the host name `mantle` in the
scripts' first check; the account's uid 1010 and gid 1011, and the Docker
socket `/run/user/1010/docker.sock`, which holds the uid; the base folder
`/mnt/new_data/web_apps/nzgd_map`, and the mount `/mnt/new_data`; and port
7777. Find them on a workstation, in the repository's folder, and change them
with the tests that name them, in a new release made for the new place:

```bash
grep -rnE 'hostname|1010|1011|/mnt/new_data|7777' docker tests --exclude-dir=releases
```

**On another machine**, make the base folder's `data/` and `runtime/`, and put
the station file and the session key in them, from the folder you copied them
to. (The commands give Mantle's base folder; use the new one, if it changed.)

```bash
sudo install -d -o root -g root -m 755 /mnt/new_data/web_apps/nzgd_map /mnt/new_data/web_apps/nzgd_map/data
```

```bash
sudo install -o root -g root -m 644 geoNet_stats+2023-06-28.ll /mnt/new_data/web_apps/nzgd_map/data/
```

```bash
sudo install -d -o root -g nzgd_map -m 750 /mnt/new_data/web_apps/nzgd_map/runtime
```

```bash
sudo install -o root -g nzgd_map -m 640 container.env /mnt/new_data/web_apps/nzgd_map/runtime/
```

Without a session key, the installer makes a new one. Then stage the release
as in [section 3](#3-release-new-code), and install it without `--update`,
with a version:

```bash
sudo bash ~/nzgd_map-staging-RELEASE/install-public.sh --data FOLDER
```

**On another drive of the same machine**, change the base folder and the mount
in the scripts first, as above. Give the base folder that the site runs from
now as the fifth argument of `make-release-files.sh` (step 5). Install with
`--update --data FOLDER`, where FOLDER is the version that the site serves now:
`/mnt/new_data/web_apps/nzgd_map/data/VERSION`. The installer copies it, the
station file and the session key to the new drive. The release that runs
keeps serving until the new one is checked, and the new one's rollback goes
back to the old drive.

## 6. When the site is down, or looks wrong

**Look first:**

```bash
systemctl status nzgd_map.service
```

```bash
sudo journalctl -u nzgd_map.service -n 100 --no-pager
```

```bash
sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock ps --all
```

```bash
curl -s http://localhost:7777/nzgd/health
```

In turn they show whether the unit runs, and since when; the last lines that
the unit and the app wrote; the container and its state; and the app's own
answer, with the build that it serves.
The last answers only while the app is up. When the site starts well, the
journal says `NZGD application and database checks passed.` Otherwise:

| Line in the journal | What helps |
| --- | --- |
| `Rootless Docker is not ready.` | The Docker of `nzgd_map` does not answer: see below. |
| `The data folder that data/current names is missing.` | `data/current` names no folder: see below. |
| `NZGD container failed: STATE` | The app stopped, or failed its health check. Its own lines just above say why. Ask somebody who knows Docker if they do not make it plain. |
| `The app stopped while it was starting; its own lines above say why.` | The app, or Docker, could not start the container: the lines just above say why (Docker's begin `docker:`). Ask somebody who knows Docker if they do not make it plain. |
| `NZGD container did not become healthy within 120 seconds.` | The app was too slow to start. Look at its own lines above, and whether a disk is full (below) or memory is short (`free -h`). |
| `Container name nzgd_map.service is occupied by a container without this service's label.` | Something else made a container of that name. Ask somebody who knows Docker. |
| `NZGD_MAP_BASE is empty in /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/deployment.env.` | Someone changed the release's files. Ask somebody who knows these scripts. |

**What usually helps:**

- **The Docker of `nzgd_map` does not answer.** It runs as that account's own
  service, usually `docker.service`. See it with the command below, and ask
  somebody who knows Docker if `restart` in place of `status` does not help.

  ```bash
  sudo -u nzgd_map env XDG_RUNTIME_DIR=/run/user/1010 systemctl --user status docker.service
  ```

- **`/mnt/new_data` is not mounted** (`mountpoint /mnt/new_data` says so).
  Each start fails, because the unit's script is not found: the journal shows
  systemd's own line, with `status=203/EXEC`. systemd tries again 15 seconds
  after each failed start, until the drive is there. Ask whoever looks after
  the server's drives.
- **A disk is full.** `df -h /mnt/new_data /home` shows it. Remove what
  [section 7](#7-what-may-be-removed-by-hand) allows.
- **The image is missing** (the journal says `No such image`). Load it from its
  archive, as [section 1](#1-what-runs-where) says.
- **`data/current` names no folder.** `ls -l /mnt/new_data/web_apps/nzgd_map/data/`
  shows the versions. Point `data/current` at the one that served:

  ```bash
  sudo ln -sfn VERSION /mnt/new_data/web_apps/nzgd_map/data/current
  ```

Once the cause is mended, systemd starts the site by itself at its next try,
15 seconds after the last failed start, or at once with
`sudo systemctl restart nzgd_map.service`.

**If the site looks wrong:**

- **The map shows another build than you expect**: [section 1](#1-what-runs-where)
  says how to see which version the site serves, and which release runs.
- **Pages without colours and layout**: the visitor's browser could not load
  the stylesheet from unpkg.com. The site works without it, and nothing on
  Mantle is wrong. [docs/data.md](../../docs/data.md#the-stylesheet) says why
  it is linked.
- **The public address fails, but the health address answers on Mantle**: the
  fault is on the way, at 2p or in the network. Ask whoever looks after 2p.

## 7. What may be removed by hand

The scripts never remove a version, a release or an image that served. After a
success they list what is no longer used:

- After `These images are no longer used and may be removed by hand:`, each
  image may be removed:

  ```bash
  sudo -u nzgd_map /usr/bin/docker --host unix:///run/user/1010/docker.sock image rm IMAGE_ID
  ```

- After `These older folders are no longer used and may be removed by hand:`,
  each version's folder may be removed:

  ```bash
  sudo rm -r /mnt/new_data/web_apps/nzgd_map/data/VERSION
  ```

- A staging folder, once its release is installed.

Never remove the folder that `data/current` names, nor the release that runs
and the one before it: their folders in `releases/`, and their images. The
lists never name them.

## 8. The files of this folder

| File | What it is |
| --- | --- |
| `update-data.sh` | Puts a version on the site, or goes back ([section 2](#2-update-the-data)). Each release has a copy; the base folder's `update-data` names that of the release that runs. |
| `install-public.sh` | Installs a release ([sections 3 to 5](#3-release-new-code)). |
| `rollback-public.sh` | Goes back to the release before. Each release has a copy. |
| `data-lib.sh` | The steps that those three share: place, check and switch a version. |
| `container-service.sh` | What the unit calls to prepare, run, check, stop and remove the container. |
| `make-release-files.sh` | Writes a release's `deployment.env` and `nzgd_map.service` from `release-template/`. |
| `config.py` | The app's settings on the server, given to the container read-only. |
| `releases/RELEASE/` | The two files of each release made so far: a record, never edited. |
| `web_apps-README.txt` | The text of `/mnt/new_data/web_apps/README.txt`. |

The tests run these scripts with stand-ins for the server's commands, without
Docker or sudo. `tests/test_pages.py` checks that this page gives every line
that the scripts end with or write to the journal.
