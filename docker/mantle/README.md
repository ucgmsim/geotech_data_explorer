# Looking after the NZGD map on Mantle

This page is for the person who looks after the public NZGD map. It says how
to update its data (about once a month, which it also does by itself:
[section 9](#9-automatic-updates)), how to release new code, how to move the
app, and what to do when the site is down.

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
9. [Automatic updates](#9-automatic-updates)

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
    ├── auto-update               the command of automatic updates: a link to the
    │                             auto-update.sh of the release that runs
    ├── auto-update-state/        what automatic updates did: root's, 755, files 644
    ├── data/                     root's, 755
    │   ├── VERSION/              a version: the three databases (644), never changed
    │   ├── current -> VERSION    the version that the site serves
    │   ├── previous -> VERSION   the version that it served before
    │   └── geoNet_stats+2023-06-28.ll   the GeoNet station file
    ├── releases/RELEASE/         the files of a release, its image's archive
    │                             (image.tar.gz), and the unit that it replaced
    ├── runtime/container.env     the session key: root:nzgd_map, mode 640
    └── secret/                   for automatic updates: root's, 700
        ├── slack_webhook         the Slack address: root's, 600
        └── slack_mention         the people whom the messages name: root's, 600
```

Automatic updates ([section 9](#9-automatic-updates)) also have two systemd
units, `nzgd_map-auto-update.service` and `nzgd_map-auto-update.timer`, in
`/etc/systemd/system/`. The timer starts the service each hour.

**Never by hand:** edit `/etc/systemd/system/nzgd_map.service` or add a
drop-in file to it (every install and rollback then refuses), or change a file
in a release's folder or in a version's folder. The files of `auto-update-state/`
and `secret/` are changed only by the command `auto-update`
([section 9](#9-automatic-updates)).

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

**1. Find the version's folder.** Ask for the bot's last finished version and
its folder:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update status
```

Its line `The bot's last version: VERSION` names the version. The next line,
`The folder of that version: FOLDER`, names its folder,
`WORKSPACE/upload/VERSION`, with a `SHA256SUMS.txt` beside the databases.
`status` checks that folder as the hourly run checks it
([section 9](#9-automatic-updates)). If the line says
`The folder of that version: cannot be used`, do not take the version: tell the
people who look after the bot.

A person who is in the bot's group may also ask the bot directly, without
`sudo`. The bot's own guide,
[docs/the-bot.md](https://github.com/ucgmsim/geotech_extract/blob/main/docs/the-bot.md),
says where the bot's folder and its program `gex` are.

```bash
gex bot status "<bot folder>/bot.toml"
```

Its line `Last version that is up: VERSION, since TIME, built in WORKSPACE.`
gives both names: the folder is `WORKSPACE/upload/VERSION`. Never give the
bot's `gex` with `sudo`: root would then run a program that the bot's account
can change.

Take no other folder, not even a newer one: a version's folder is there before
the bot has finished with it. Never change a file there: it is the build's own
file under a second name. For a build made by hand, give its `databases/`
folder; the other files in it are left alone.

**2. Give the command**, with that folder in place of FOLDER. Give it inside
`tmux` (or `screen`), so that a lost connection does not stop it; `tmux attach`
shows it again. For a version of the bot:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/update-data --read-group GROUP FOLDER
```

GROUP is the value of `NZGD_MAP_BOT_GROUP` in the `deployment.env` of the
release that runs (`geotech` in `release-template/deployment.env`). This
command shows it, with RELEASE the release that runs
([section 1](#1-what-runs-where) says how to see it):

```bash
grep NZGD_MAP_BOT_GROUP= /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/deployment.env
```

With `--read-group`, every file of FOLDER is read with the rights of the group
GROUP only (as the user `nobody`). Root then opens no file of the bot's folder,
so that a link put there cannot make root read another file. FOLDER must then
be the version's own folder, named as the bot names it, and hold
`SHA256SUMS.txt`.

For a build made by hand, give the command without `--read-group`:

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

Above that line it may list older versions that are no longer used (see
[section 7](#7-what-may-be-removed-by-hand)).

To see that the way back works, give `update-data --rehearse-failure FOLDER`.
It does everything as above up to the check that the site serves the new
version, then puts the site back on the old one. It ends
`failed: a rehearsal: the site was taken to VERSION and put back; it serves BEFORE again`.

Exit status 75 means "not now": nothing was changed, and nothing is wrong with
the version. It is given where another command holds the data, where the
release is not the one that runs, and where the site serves the version
already. Automatic updates take it as no cause to stop.

Each new version of the bot is also put on the site by itself, with this same
command and the two options above: [section 9](#9-automatic-updates). By hand
and by itself are the same `update-data`.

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

**After going back, where automatic updates are on**
([section 9](#9-automatic-updates)), give:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update status
```

Where its line `Dealt with: VERSION` names the same version as its line
`The bot's last version: VERSION`, the hourly run leaves the site alone until
the bot's next version. Where it does not, the next hourly run puts the bot's
last version on the site again. To keep the site as it is, switch automatic
updates off at once:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update off
```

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
[section 7](#7-what-may-be-removed-by-hand)). It also says whether automatic
updates are on (`Automatic updates are on.`) or off. Only where they are off,
it gives the command that switches them on. It never switches them on or off
itself
([section 9](#9-automatic-updates)).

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

Where PREVIOUS has no automatic updates (it was made before them, or it is in
another base folder), the rollback switches them off. It removes their two
units and the link `auto-update`, and says
`Automatic updates are off now, and their units are removed: release PREVIOUS has none.`
No message goes to Slack about it: tell the team yourself. Where the rollback,
given again, finds PREVIOUS up and only switches automatic updates off, it says
`Release PREVIOUS serves already; only automatic updates were switched off.`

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
session key, `runtime/container.env`. For automatic updates
([section 9](#9-automatic-updates)), also the Slack address,
`secret/slack_webhook`, the people whom its messages name,
`secret/slack_mention` (where there is one), and the folder
`auto-update-state/`. Nothing else.

Keep their owners and modes. The folder `secret/` is root's, mode 700, and
`secret/slack_webhook` and `secret/slack_mention` are root's, mode 600. The
folder `auto-update-state/` is root's, mode 755, and its files are root's,
mode 644. In place of copying the Slack address, you may give it again once
the release is installed:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-address
```

In the same way, in place of copying the people, you may give `slack-mention`
again, with their ids ([switching on](#switching-on-for-the-first-time), step 3).

Without the Slack address, no message of the hourly run reaches the team: each
one waits, and nobody hears of a stop. Without `auto-update-state/`, the hourly
run begins anew. After the move, look:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update status
```

It must say `Slack address: set`, `Named in Slack:` with the ids of the people
(or `nobody`, where nobody was named before), and, after the next hourly run,
`Messages waiting for Slack: 0`.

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

**If Slack says that the site may be down, or that an update was stopped**,
or that automatic updates could not do their work: [section 9](#9-automatic-updates)
says what each message means.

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
lists never name them. Never remove `auto-update-state/` or `secret/`: the
first holds what automatic updates did, and the second the Slack address and
the people whom its messages name (see [section 9](#9-automatic-updates)). Automatic updates
themselves remove no folder of old data.

## 8. The files of this folder

| File | What it is |
| --- | --- |
| `update-data.sh` | Puts a version on the site, or goes back ([section 2](#2-update-the-data)). Each release has a copy; the base folder's `update-data` names that of the release that runs. |
| `install-public.sh` | Installs a release ([sections 3 to 5](#3-release-new-code)). |
| `rollback-public.sh` | Goes back to the release before. Each release has a copy. |
| `data-lib.sh` | The steps that those three share: place, check and switch a version. |
| `auto-update.sh` | Automatic updates: looks for a new version of the bot, puts it on the site, tells Slack, and stops for a person when anything is not as expected ([section 9](#9-automatic-updates)). Each release has a copy; the base folder's `auto-update` names that of the release that runs. |
| `slack_post.py` | Posts one message to Slack for `auto-update.sh`; it runs as the user `nobody`. |
| `nzgd_map-auto-update.service`, `nzgd_map-auto-update.timer` | The systemd units that run `auto-update run` each hour. The installer puts them in `/etc/systemd/system/`. |
| `container-service.sh` | What the unit calls to prepare, run, check, stop and remove the container. |
| `make-release-files.sh` | Writes a release's `deployment.env` and `nzgd_map.service` from `release-template/`. |
| `config.py` | The app's settings on the server, given to the container read-only. |
| `release-template/deployment.env` | The settings of a release, among them the four of the bot (`NZGD_MAP_BOT_FOLDER`, `NZGD_MAP_BOT_GEX`, `NZGD_MAP_BOT_TOML`, `NZGD_MAP_BOT_GROUP`). |
| `releases/RELEASE/` | The two files of each release made so far: a record, never edited. |
| `web_apps-README.txt` | The text of `/mnt/new_data/web_apps/README.txt`. |

The tests run these scripts with stand-ins for the server's commands, without
Docker or sudo. `tests/test_pages.py` checks that this page gives every line
that the scripts end with or write to the journal.

## 9. Automatic updates

The bot of `geotech_extract` builds a new version about once a month. Automatic
updates put it on the site within about an hour, with nobody doing anything. A
person is needed only when Slack says so.

Each hour the timer starts one run (the hourly run). It does this:

1. It asks the bot for its last finished version. It reads the bot with the
   rights of the group `NZGD_MAP_BOT_GROUP` only.
2. Where that version is new, it gives its folder to `update-data` (the same
   command as [section 2](#2-update-the-data), with `--read-group`).
3. Where all went well, it tells the Slack channel in one line.
4. Where anything is not as expected, it stops, tells the channel, and waits.
   Until a person has looked and given `resume`, later runs do nothing. While
   it is stopped, it tells the channel again once a week.
5. Where there is nothing new, it does nothing and tells no one.

Automatic updates are off until a person switches them on, once
([switching on](#switching-on-for-the-first-time)). Most messages of Slack end
with a link to this section.

### When Slack says something

The messages are as Slack shows them. VERSION and BEFORE are names of versions,
as in [section 2](#2-update-the-data). The last words, `What to do`, are the
link to this section. After a stop, `resume` and `resume --skip` are
[below](#stopping-and-going-on).

Where people are named ([switching on](#switching-on-for-the-first-time),
step 3), each message that asks for a person (those that end with
`What to do`) has their names after it, in brackets:
`What to do (@NAME @NAME)`. Slack tells them. Where the file of the people,
`secret/slack_mention`, is there but cannot be used, such a message ends
instead with
`(The file slack_mention cannot be used, so this message names no one.)`.
The message is sent all the same; only the names are left out. `status` then
says `Named in Slack: not usable`. To mend it, give `slack-mention` again, with
the ids ([the commands](#the-commands)). Where `secret/slack_mention` is a
folder, remove it by hand first. A message that waits for Slack keeps the
names that it was made with.

| Message | What it means | What to do |
| --- | --- | --- |
| `Website: now shows the data of VERSION (before: BEFORE).` | The site took a new version. | Nothing. Look at the site if you wish ([section 2](#2-update-the-data), step 3). |
| `Website: could not take VERSION. Nothing was changed: it still shows BEFORE. Automatic updates are stopped until a person has looked. What to do` | `update-data` refused the version, most often because the app's own check of its data failed. The site is untouched. | Read the app's own words: `sudo journalctl -u nzgd_map-auto-update.service -n 200 --no-pager`. For a line about a schema version, see [section 4](#4-when-the-databases-change-shape): the site needs a release of the code, and the version waits. For any other line, tell the people who look after the bot. Then give `resume --skip` (the version is left out), or `resume` (it is tried again) once the cause is mended. |
| `Website: did not come up on VERSION and was put back on BEFORE. Automatic updates are stopped until a person has looked. What to do` | The site did not start on the new data, and `update-data` put it back. The site serves BEFORE. | Read the journal as above. Ask somebody who knows Docker if it does not make the cause plain. Then give `resume --skip` or `resume`. |
| `Website (a rehearsal): did not come up on VERSION and was put back on BEFORE. Automatic updates are stopped until a person has looked. What to do` | The same, made on purpose by the [rehearsal](#switching-on-for-the-first-time). | Go on with the rehearsal. |
| `Website: MAY BE DOWN. It did not come up on VERSION, and not on BEFORE either. A person is needed now. What to do` | **The site may be down.** | Look at the site at once: [section 6](#6-when-the-site-is-down-or-looks-wrong). Check that `data/current` names BEFORE ([section 1](#1-what-runs-where)). When the site is up, give `resume --skip` or `resume`. |
| `Website: an update to VERSION was cut short (a restart of the machine, or a kill). Automatic updates are stopped until a person has looked. What to do` | A run, or its `update-data`, was ended while it put VERSION on. What is on the site is not known. | See what the site serves and that it answers ([section 1](#1-what-runs-where)); mend it as [section 6](#6-when-the-site-is-down-or-looks-wrong) says. Then give `resume`: if the site serves VERSION, the next run notes it; if not, VERSION is tried again. |
| `Website: the bot names a version that cannot be used. Nothing was changed. Automatic updates are stopped until a person has looked. What to do` | The bot named a version whose name has not the form of a version's, or whose folder is not inside the bot's folder under that name. The site is untouched. | Tell the people who look after the bot. The lines in the journal say which. Give `resume` once they have mended it: where the bot still names the same version, the hourly run stops again. |
| `Website: automatic updates are still stopped, since DATE. What to do` | The weekly reminder of a stop. | Do what the first message of the stop says. |
| `Website: the updater could not do its work for 24 hours in a row (REASON). It keeps trying. What to do` | Nothing is stopped, but for a day no hourly run could do its work. It says again each week. | See [Nothing this hour](#nothing-this-hour). |
| `Website: test message. Automatic data updates are being switched on.` | Someone gave `on`. | Nothing. |
| `Website: automatic data updates were switched off by a person.` | Someone gave `off`. | Nothing. |
| `Website: test message. These people are named when automatic updates need a person: PEOPLE` | Someone gave `slack-mention`. PEOPLE are the people that it was given. | Nothing. Each of them should be told by Slack. |

Where a message is not sent (Slack did not take it, or no address is set), it
waits, and the next run sends it. At most 20 wait.
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update status` says how many wait.

### The commands

Each is given on Mantle, with `sudo`, through the base folder's link (which
names the release that runs).

| Command | What it does |
| --- | --- |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update status` | Says what is, in a few lines. It changes nothing. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update run` | Does one hourly run now. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update run --rehearse-failure` | A run that makes `update-data` fail on purpose ([rehearsal](#switching-on-for-the-first-time)). |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update on` | Sends a test message, and switches the timer on where Slack took it. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update off` | Switches the timer off, and tells the channel. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update resume` | Goes on after a stop. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update resume --skip` | Goes on after a stop, and leaves out the version that stopped it. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-address` | Sets the Slack address. It asks for it, and shows nothing. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-mention ID [ID ...]` | Sets the people whom the messages that need a person name: their Slack member ids, 10 at most ([switching on](#switching-on-for-the-first-time), step 3). It replaces the list as a whole and, where a Slack address is set, sends a test message that names them. |
| `sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-mention --none` | Names nobody in the messages from now on. |

`status` prints these lines, in this order. Its last line is its first line
again, after `done: `.

| Line of `status` | What it says |
| --- | --- |
| `Automatic updates: on`<br>`Automatic updates: off`<br>`Automatic updates: not installed` | Whether the timer is switched on, off, or not installed. |
| `Last run: TIME, ended HOW`<br>`Last run: none yet` | When the last run ended (TIME is in UTC), and whether its last line began with `done`, `refused` or `failed` (HOW). Every run is noted: one that the timer started, and one that a person gave (`run`, or a rehearsal). See [How to see that it is alive](#how-to-see-that-it-is-alive). |
| `Stopped: no`<br>`Stopped: since TIME, WHY, VERSION; to go on: COMMAND` | Whether automatic updates are stopped. If so: since when, why, for which version, and the command that goes on ([Stopping and going on](#stopping-and-going-on)). A rehearsal's stop says `(a rehearsal)` after the version. |
| `The site serves: VERSION` | The version that `data/current` names. |
| `The bot's last version: VERSION` | The bot's last finished version. In place of VERSION it may say `none yet`, or `could not be read` (see [When the bot's status cannot be read](#when-the-bots-status-cannot-be-read)). |
| `The folder of that version: FOLDER`<br>`The folder of that version: cannot be used` | Only where the bot names a version: its folder, checked as the hourly run checks it. FOLDER is what to give `update-data` by hand ([section 2](#2-update-the-data)). `cannot be used`: the hourly run stops on this version, unless it dealt with it before. Tell the people who look after the bot. |
| `Dealt with: VERSION` | The last version of the bot that the hourly run dealt with, or `none`. The hourly run does not act on that version again. |
| `Slack address: set` | In place of `set` it may say `not set`, or `not usable` (the file is not root's, of mode 600). |
| `Named in Slack: IDS`<br>`Named in Slack: nobody`<br>`Named in Slack: not usable` | The people whom the messages that need a person name: IDS are their Slack member ids, in order. `nobody`: no one is set. `not usable`: the file `secret/slack_mention` is there, but it is not root's, of mode 600, or it does not hold 1 to 10 member ids, one on each line. The messages then say so, and name no one. Give `slack-mention` again. |
| `Messages waiting for Slack: NUMBER` | The messages that Slack has not taken yet (at most 20). |
| `Hours in a row without work: NUMBER (REASON)` | Only where there are some: see [Nothing this hour](#nothing-this-hour). |

### How to see that it is alive

While the timer is on, it starts the hourly run once an hour. Two commands
show that it does:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update status
```

Its line `Last run: TIME, ended HOW` says when the last run ended. TIME is in
UTC. A run that you gave by hand is noted too. While the timer is on, TIME is
not much more than an hour ago.
If it is older, read the journal of the hourly run:
`sudo journalctl -u nzgd_map-auto-update.service -n 40 --no-pager`.

```bash
systemctl list-timers nzgd_map-auto-update.timer
```

It shows when the timer itself last started the hourly run, and when it starts
it next.

What to expect: after the bot's message in Slack that a new version is up, the
message `Website: now shows the data of VERSION (before: BEFORE).` follows
within about an hour, plus the minutes that the copy takes. If it has not come
by the next day, give `status`, and read its lines in the table above.

### Stopping and going on

A stop is a note, `auto-update-state/STOPPED`. While it is there, runs do
nothing. A stop means: a person must look at the site before more is done.
Look first (the journal, [below](#where-the-detail-is)), then give one of:

- **`resume`**: go on. The version that stopped it is tried again at the next
  look, unless the site serves it by then. Give it when the cause is mended,
  or when the stop was a rehearsal or a run that was cut short.
- **`resume --skip`**: go on, and leave that version out: it is not tried
  again, and the bot's next version is awaited. Give it when the version is
  bad. It refuses where the note names no version.

After either, the next run looks at the bot again. To see it at once, give
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update run`.

The hourly run acts on each version of the bot once: it does not act again on
the version that the line `Dealt with:` of `status` names. After you went back
by hand (`update-data --back`), or put other data on by hand, give
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update status`.
Where its line `Dealt with: VERSION` names the same version as its line
`The bot's last version: VERSION`, the hourly run leaves the site alone until
the bot's next version. Where it does not, the next hourly run puts the bot's
last version on the site again. To keep the site as it is, give
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update off` at once.

### Switching on for the first time

Do this once, in this order.

**1. Make the Slack address.** It is a second "incoming webhook" for the
same channel as the bot's. A person who may manage the Slack app that holds the
bot's webhook makes it: in that app's settings, Incoming Webhooks, the button
that adds a new webhook to the workspace, then choose the channel.

**2. Give it to the server.** The address is a secret: who has it can post in
the channel. Never put it in a file by hand, a command or a chat. The command
asks for it, and shows nothing:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-address
```

When all is well, it ends `done: the Slack address is set; its value is not printed`.
It is kept in `secret/slack_webhook`. To change it, give the command again.
Removing the webhook in Slack stops the address from working, but the file
stays. Then Slack takes no message: each hourly run that has one says
`A message waits for Slack: REASON`, `status` counts the messages that wait (at
most 20), and `on` refuses with `refused: Slack did not take the test message; automatic updates stay off`.
Give `slack-address` with a new address to mend it.

**3. Name the people.** The messages that need a person can name people in
Slack, so that Slack tells them. Up to 10 people can be named. For each, find
their member id: in Slack, open the person's profile, click the three dots,
and choose "Copy member ID". It begins with U or W. Slack tells a named person
only if they are a member of the channel already: add them to it first. Then
give their ids, in place of ID ID, with a space between them:

```bash
sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-mention ID ID
```

It sends a test message that names them, and ends
`done: the people to name are set (NUMBER); a test message that names them is in Slack`.
Each person named should be told by Slack. The list is replaced as a whole: to
add or take away a person, give all the ids again. To name nobody, give
`slack-mention --none`. The ids are kept in `secret/slack_mention`, one on each
line. The data bot keeps a list of its own, in its own folder: the same ids
serve both. Where nobody is to be named, leave this step out.

**4. Rehearse** the stop and the way back. Do it again after a change to
Docker, to systemd or to these scripts. The site restarts each time it is put
on other data: once for step 1, where it is needed, twice in step 2 (to the
new data, and back), and once in step 6 (in the later case below, in step 7).
Each restart is short when all is well, and the scripts wait up to four
minutes for the site to come up. A command that you give by hand prints to
your terminal, not to the journal.

1. The bot's last version must be on the server, and the site must not serve
   it. `status` shows both. If the site serves it, go back first, with
   `sudo /mnt/new_data/web_apps/nzgd_map/update-data --back`. Where automatic updates
   are on, then look at `status` as the end of
   [Stopping and going on](#stopping-and-going-on) says.
2. Give `sudo /mnt/new_data/web_apps/nzgd_map/auto-update run --rehearse-failure`.
   Give it inside `tmux` (or `screen`), so that a lost connection does not
   stop it; `tmux attach` shows it again. The site goes to the new data, and
   comes back. The hourly run stops. The last line is
   `failed: automatic updates are stopped: the site did not come up on the version and was put back`.
   Slack gets the message `Website (a rehearsal): did not come up on VERSION and was put back on BEFORE. Automatic updates are stopped until a person has looked. What to do`.
   Where people are named, it ends with the names of the people of step 3, and
   Slack tells them.
   Only this message carries the words "a rehearsal": any other message during
   a rehearsal is real.
3. Give `sudo /mnt/new_data/web_apps/nzgd_map/auto-update run`. It says that it is stopped (`done: stopped since TIME; nothing was done`), and does nothing.
4. Give `sudo /mnt/new_data/web_apps/nzgd_map/auto-update resume`. What it says depends on whether the
   hourly run has dealt with this version before (a rehearsal never marks a
   version as dealt with):
   - **The first rehearsal**: the version was not dealt with. The last line is
     `done: automatic updates go on; VERSION is tried again at the next look`.
   - **A later rehearsal**: the version was dealt with by an earlier real run,
     and step 1 took the site back from it. The last line is
     `done: automatic updates go on; VERSION was dealt with before, and the next version is awaited`.
5. Give `sudo /mnt/new_data/web_apps/nzgd_map/auto-update on`. The test message arrives in Slack, and the last line is `done: automatic updates are on; the next look is within the hour`.
6. Start one hourly run through its unit, as the timer does. The command
   returns when the run has ended:

   ```bash
   sudo systemctl start nzgd_map-auto-update.service
   ```

   Then read the run's lines, its last line among them, in the journal:

   ```bash
   sudo journalctl -u nzgd_map-auto-update.service -n 40 --no-pager
   ```

   A run that you give by hand has a terminal, and the unit has none. Only this
   step shows that the unit's own way works.
   - **The first rehearsal**: the site takes the version, and Slack says so
     (`Website: now shows the data of VERSION (before: BEFORE).`).
   - **A later rehearsal**: nothing is wrong. The last line is
     `done: nothing new; the bot's last version is VERSION`, Slack says
     nothing, and the site still serves the older data until the bot's next
     version. A version of the bot is acted on once.
7. (A later rehearsal only.) To put the version back on the site, give
   `update-data` by hand with the version's own folder under `data/`, which it
   uses as it is:
   `sudo /mnt/new_data/web_apps/nzgd_map/update-data /mnt/new_data/web_apps/nzgd_map/data/VERSION`.
   It ends `done: the site serves VERSION (build BUILD); before it served BEFORE`.

Where `on` refuses, the line says why: see the table of last lines below.

**If the installer says that the units could not be installed**
(`... could not be installed.`, `... auto-update could not be made a link ...`,
or `systemctl daemon-reload failed after the units of automatic updates were installed.`),
giving the installer again does not help: it refuses a release that is
installed already. Give these by hand, with RELEASE the release that runs:

```bash
sudo install -o root -g root -m 644 /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/nzgd_map-auto-update.service /etc/systemd/system/
```

```bash
sudo install -o root -g root -m 644 /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/nzgd_map-auto-update.timer /etc/systemd/system/
```

```bash
sudo systemctl daemon-reload
```

Where the installer said `/mnt/new_data/web_apps/nzgd_map/auto-update-state could not be made.`, give
`sudo install -d -o root -g root -m 755 /mnt/new_data/web_apps/nzgd_map/auto-update-state`.
Where it said `... auto-update could not be made a link ...`, it installed
no unit either. Make the link first, then give the three commands above:
`sudo ln -sfn releases/RELEASE/auto-update.sh /mnt/new_data/web_apps/nzgd_map/auto-update`.
Where it said `systemd-analyze refused the units of automatic updates`, the link
was in place: the units themselves are at fault. Make a new release
([section 3](#3-release-new-code)).

**A rollback to a release that has no automatic updates** switches the timer
off and removes the two units and the link `auto-update`. It then says
`Automatic updates are off now, and their units are removed: release PREVIOUS has none.`
Where one of these steps failed, it says which step, in place of that line. No
message goes to Slack about it: tell the team yourself. The state folder and
the Slack address stay. If it printed that the timer could not be switched
off, `systemctl is-enabled nzgd_map-auto-update.timer` may still say `enabled` after a later install. Look with
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update status`, and give
`sudo /mnt/new_data/web_apps/nzgd_map/auto-update off`.

### Every last line of `auto-update`

It ends with one line, as the other scripts do. `failed: automatic updates are
stopped: ...` means a stop: Slack was told, and a person is needed.

| Last line | What to do |
| --- | --- |
| `failed: automatic updates are stopped: the version was refused, and nothing was changed`<br>`failed: automatic updates are stopped: the site did not come up on the version and was put back`<br>`failed: automatic updates are stopped: the site did not come up on the version, and not on the data before either`<br>`failed: automatic updates are stopped: an update was cut short`<br>`failed: automatic updates are stopped: the bot names a version that cannot be used` | A stop. The same as the Slack message of that name, in [the table above](#when-slack-says-something). The third line means that the site may be down. |
| `failed: interrupted`<br>`failed: a step failed (see the lines above)` | The hourly run was killed, or a step failed, after it began to put a version on. Nothing is stopped by this line. The next hourly run stops as cut short, and Slack says so. Look at the site ([section 1](#1-what-runs-where)). |
| `failed: interrupted; look at the state with: sudo /mnt/new_data/web_apps/nzgd_map/auto-update status`<br>`failed: a step failed (see the lines above); look at the state with: sudo /mnt/new_data/web_apps/nzgd_map/auto-update status` | `on`, `off` or `resume` had begun to change something. Give `status`, and then the command again. |
| `refused: interrupted; nothing was changed`<br>`refused: a step failed (see the lines above); nothing was changed` | Give the command again. The lines above say which step failed. For the hourly run, it counts as an hour without work ([Nothing this hour](#nothing-this-hour)). |
| `refused: give run, status, on, off, resume, slack-address or slack-mention` | Give one command of [the table above](#the-commands). Only `run` takes `--rehearse-failure`, and only `resume` takes `--skip`. `slack-mention` takes one id or more, or `--none` alone. |
| `refused: run this with sudo on Mantle` | Give it with `sudo`, on Mantle. |
| `refused: this release has no settings for the bot` | The release's `deployment.env` lacks the four settings of the bot (it was made before automatic updates), or one is not in its form. Make a new release from `release-template/deployment.env` ([section 3](#3-release-new-code)). |
| `refused: the site serves VERSION already; go back first (update-data --back), then rehearse` | (With `run --rehearse-failure`.) See the rehearsal, step 1. |
| `refused: the timer is not installed; install a release that has it`<br>`refused: the timer is not installed; there is nothing to switch off` | The release that runs has no automatic updates, or its units are not installed. See "If the installer says that the units could not be installed". |
| `refused: set the Slack address first: sudo /mnt/new_data/web_apps/nzgd_map/auto-update slack-address` | (With `on`.) Give that command, then `on` again. |
| `refused: Slack did not take the test message; automatic updates stay off` | (With `on`.) The line `Slack said: REASON` is above it. The address may be wrong, or the webhook removed in Slack: give `slack-address` again. |
| `refused: that is not the address of a Slack incoming webhook; nothing was changed` | (With `slack-address`.) The address begins `https://hooks.slack.com/services/`. Copy it again from Slack. |
| `refused: a Slack member id begins with U or W, and has capital letters and digits only; nothing was changed` | (With `slack-mention`.) One of the ids is not a member id. Copy it again from Slack ([switching on](#switching-on-for-the-first-time), step 3). What you typed is not shown. |
| `refused: at most 10 people can be named; nothing was changed` | (With `slack-mention`.) Give 10 ids or fewer. |
| `refused: secret/slack_mention is a folder; remove it by hand; nothing was changed` | (With `slack-mention`.) Something made a folder in the place of the file of the people. Look at what it holds, remove it (`sudo rm -r /mnt/new_data/web_apps/nzgd_map/secret/slack_mention`), then give the command again. |
| `refused: Slack did not take the test message; nothing was changed` | (With `slack-mention`.) The line `Slack said: REASON` is above it. The people named before are still named. The address may be wrong, or the webhook removed in Slack: give `slack-address` again, then `slack-mention`. |
| `refused: automatic updates are not stopped`<br>`refused: the note names no version to skip` | (With `resume`.) The first: nothing to do. The second: give `resume` without `--skip`. |
| `refused: a run works now; give the command again when it has ended` | (With `resume`.) Wait some minutes, then give it again. |
| `done: the site serves VERSION; before it served BEFORE` | A run put the version on. Slack was told. |
| `done: the site serves VERSION already` | The site serves the bot's last version already (put on by hand). Nothing to do. |
| `done: VERSION is older than BEFORE; left alone` | The bot's last version is older, by the date in its name, than what the site serves. Nothing to do. |
| `done: nothing new; the bot's last version is VERSION` | Nothing to do. |
| `done: the bot has no version yet` | Nothing to do. |
| `done: stopped since TIME; nothing was done` | A stop waits for a person: see [Stopping and going on](#stopping-and-going-on). |
| `done:`, then the words `nothing this hour` and a reason | See [Nothing this hour](#nothing-this-hour). |
| `done: another run works` | Nothing to do. |
| `done: Automatic updates: on`<br>`done: Automatic updates: off`<br>`done: Automatic updates: not installed` | The last line of `status`: its first line again. |
| `done: automatic updates are on; the next look is within the hour`<br>`done: automatic updates are off` | `on` or `off` did what was asked. Where `off` could not tell Slack, the line `The team was not told: REASON` is above it. |
| `done: automatic updates go on; VERSION is left out, and the next version is awaited`<br>`done: automatic updates go on; VERSION was dealt with before, and the next version is awaited`<br>`done: automatic updates go on; VERSION is tried again at the next look`<br>`done: automatic updates go on; the bot's last version is looked at again at the next look` | `resume` took away the stop. The words say what happens to the version. |
| `done: the Slack address is set; its value is not printed` | `slack-address` did what was asked. |
| `done: the people to name are set (NUMBER); a test message that names them is in Slack`<br>`done: the people to name are set (NUMBER); no test message was sent, for there is no usable Slack address` | `slack-mention` did what was asked: from now on, the messages that need a person name these NUMBER people. After the second line, give `slack-address` ([switching on](#switching-on-for-the-first-time), step 2): until then no message reaches Slack. |
| `done: nobody is named in the messages now` | `slack-mention --none` did what was asked. |

The line `A message waits for Slack: REASON` may stand above any last line: Slack
did not take a message, and the next run sends it again.

### Nothing this hour

These are not stops. A run that cannot do its work ends `done: nothing this
hour: REASON`, and the next run tries again. From the first hour, `status` counts
the hours in a row. After 24, Slack says so, and then once each week.

| Last line | What it means, and what to do |
| --- | --- |
| `done: nothing this hour: this release is not the one that runs` | The release of the `auto-update` link is not the one in `nzgd_map.service`. `readlink /mnt/new_data/web_apps/nzgd_map/auto-update` names the release of the link, and [section 1](#1-what-runs-where) says which release runs. Point the link at the release that runs, RELEASE: `sudo ln -sfn releases/RELEASE/auto-update.sh /mnt/new_data/web_apps/nzgd_map/auto-update`. Where the installer said that the link could not be made, also give the three commands of "If the installer says that the units could not be installed", above. Where RELEASE has no `auto-update.sh`, ask somebody who knows these scripts. |
| `done: nothing this hour: another command held the data` | `update-data`, an install or a rollback is working, perhaps in a `tmux` that was forgotten. Or `update-data` said "not now" for another reason: this release is not the one that runs, or the site serves the version already (the journal shows its line). Wait. If it lasts for a day, look for it, and for the reason in the journal. |
| `done: nothing this hour: the site is not healthy` | The site does not answer on its health address, or `data/current` names no folder: [section 6](#6-when-the-site-is-down-or-looks-wrong). |
| `done: nothing this hour: the bot's status could not be read` | The bot did not answer, or the group may not read its folder. `status` says `The bot's last version: could not be read`. To see the reason, ask the bot by hand: [When the bot's status cannot be read](#when-the-bots-status-cannot-be-read). Tell the people who look after the bot. Check its settings in `releases/RELEASE/deployment.env` (below). |
| `done: nothing this hour: the bot's status has a form this release does not know` | The bot's status is newer than this release can read. It needs a release of the code ([section 3](#3-release-new-code)). |

One more reason has no last line of its own: `the run ended with an error`. A
run that ends with an error before it puts a version on counts an hour too: a
step failed, or a signal ended it (a kill, or the time limit of its unit). Its
last line is `refused: a step failed (see the lines above); nothing was changed`
or `refused: interrupted; nothing was changed`. The journal
([below](#where-the-detail-is)) says which step. If it lasts, ask somebody who knows these scripts.

### When the bot's status cannot be read

The hourly run and `status` drop what the bot's program writes on its error
output: the bot's account chooses those lines. To see them, ask the bot by
hand, as the hourly run does. These are the settings of the release that runs
(RELEASE):

```bash
grep NZGD_MAP_BOT_ /mnt/new_data/web_apps/nzgd_map/releases/RELEASE/deployment.env
```

In the command below, GROUP, GEX and TOML are the values of
`NZGD_MAP_BOT_GROUP`, `NZGD_MAP_BOT_GEX` and `NZGD_MAP_BOT_TOML`. Give it from
the folder `/`: the user `nobody` cannot enter your home folder.

```bash
cd /
```

```bash
sudo setpriv --reuid nobody --regid GROUP --clear-groups --reset-env -- timeout -k 10 120 GEX bot status TOML --json
```

It runs the bot's program as the user `nobody`, with the rights of the group
GROUP only, and shows its lines on your terminal. Never give the bot's `gex`
with plain `sudo`: root would then run a program that the bot's account can
change.

### What it reads, and what it never does

It reads the bot's status and its three databases as the user `nobody`, with
the group named in `NZGD_MAP_BOT_GROUP` only: never as root, and never as the
bot's own account. So nothing in the bot's folder can make root read or run
something else. The four settings of the bot are in each release's
`deployment.env`:

```text
NZGD_MAP_BOT_FOLDER=/mnt/new_data/geotech_bot
NZGD_MAP_BOT_GEX=/mnt/new_data/geotech_bot/code/geotech_extract/.venv/bin/gex
NZGD_MAP_BOT_TOML=/mnt/new_data/geotech_bot/bot.toml
NZGD_MAP_BOT_GROUP=geotech
```

The hourly run never:

- reads a new schema version: the app refuses it, the hourly run stops, and
  [section 4](#4-when-the-databases-change-shape) says what to do;
- removes an old data folder;
- writes anything in the bot's folder, or runs anything as root there;
- switches itself on. A person does that, once. An install never switches it on
  or off.

### Where the detail is

Slack and the note `STOPPED` hold fixed words, names of versions and times only (and, in Slack, the people named), on purpose. The detail is
in the journal: what the scripts printed, and the app's own words where it
refused a version. This holds for runs of the timer. A command that you give
by hand prints to your terminal instead.

```bash
sudo journalctl -u nzgd_map-auto-update.service -n 200 --no-pager
```

`status` says how things are now, and changes nothing. The files of
`auto-update-state/` are: `seen` (the last version of the bot that was dealt
with), `trying` (the version that a run is putting on), `STOPPED`,
`could-not-work`, `untold` (messages that wait, with the people that they name)
and `last-run` (when the last run ended, and how).
