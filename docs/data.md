# The data behind the app

The app shows geotechnical tests (cone penetration soundings and boreholes with
standard penetration tests) on a map. It reads three SQLite databases made by
the `geotech_extract` package. It never writes to them and never imports that
package.

## The three files

Put the three files in one folder and name the folder in `GEOTECH_DATA_DIR`:

| File | What it holds |
| --- | --- |
| `curated.db` | The records, soundings and their readings, boreholes, SPT tests and soil layers |
| `site_context.db` | Place names, and the values of the regional models at each record |
| `vs30_estimates.db` | The Vs30 methods, what each test gave them, and the estimates |

Before it starts, the app checks the folder and refuses to start if anything is
wrong. Each file must be there and readable by the account that runs the app,
must say which of the three it is and which
version of its schema it has (`curated.db` version 3, `site_context.db`
version 3, `vs30_estimates.db` version 2), and all three must come from one
build. The Vs30 file must also have been made from the latest curation of
`curated.db`. The refusal says which of these failed.

To make the same check without starting the app, run

```bash
python -m geotech_data_explorer.check_data /path/to/folder --render
```

It prints one line with the build id and the number of tests on the map, and
exits with 0. Without `--render` it checks the files only.

## What the map shows

One row for each sounding and one for each borehole that has at least one SPT
test, taken from records of NZGD.

## The Vs30 rule

Vs30 is the average shear-wave velocity over the top 30 m. It is estimated, not
measured. For each test the map shows one value:

1. If the test's Vs profile reaches 30 m, the estimate called `direct`, which is
   the plain average of the profile, is used.
2. Otherwise the estimate of the Boore method chosen on the map
   (`boore_2004` or `boore_2011`) is used, if the test has one.
3. If neither exists, the test has no Vs30 and `vs30_available` is false.

The Vs profile of a test comes from the correlation chosen for its kind (one
for soundings, one for boreholes). Each test's own page lists every estimate and
what it assumed, and the help page describes each method.

## Field names

Most fields of the filters and the map have the name of a column of the
databases. Some are the app's own: `nzgd_id` (the number of the record in the
NZGD), `record_name`, `type_prefix`, `gwl_residual`, `vs30`, `vs30_available`,
`vs30_log_residual` and `vs30_ln_stddev`. `test_kind` and `test_id` name a
sounding or a borehole as `vs30_estimates.db` does, and for a borehole
`min_depth_m`, `max_depth_m` and `reading_count` are worked out from its SPT
tests. The help page (`/query_help`) lists each field with its kind, its unit
and what it is. The old names of earlier versions are not accepted: this is a
clean break.

The downloads use the names of the columns of the databases, with `nzgd_id` in
front; the soil layers' `soil_types` and `thickness_m` are the app's own.

## Text from the source files

Shown: the names of investigations and the names of source files.

Shown only in the SPT download: the three columns that keep what the source
wrote (`main_as_written`, `nval_as_written`, `reported_as_written`).

Never shown, on a page or in a download: `source_sheet`, `source_location`,
`source_column`, `termination_as_written`, `test_comment`, the findings of the
checks, and the marks of the readers.

## Addresses

Old addresses are not kept and nothing redirects to the new ones. The addresses
are:

- `/` the map, `/query_help` the help page, `/health` a check that it is running
- `/record/<nzgd id>` the page of a record, for example `/record/1001`
- `/record/<nzgd id>/cpt/<cpt id>/readings.csv` the readings of a sounding
- `/record/<nzgd id>/borehole/<borehole id>/spt_tests.csv` the SPT tests of a borehole
- `/record/<nzgd id>/borehole/<borehole id>/soil_layers.csv` the soil layers of a borehole

## Downloads

A CSV file uses the names given under "Field names", and an empty cell means the
value is not given. A text cell that begins with `=`, `+`, `-` or `@` is written
with a single quote before it (`=>50` becomes `'=>50`), because a spreadsheet
would otherwise read it as a formula.

## The stylesheet

The pages use almond.css (GPL-3.0-or-later). It is linked from unpkg at a fixed
version with an integrity hash, so the browser refuses a file that differs from
the one that was checked. It is not copied into this repository because of its
licence.

## The databases of the tests

The tests do not use real data. `tests/builders.py` makes three small databases
in a temporary folder with the same tables as the real ones: seven records
(numbers 1001 to 1007), three soundings, three boreholes and their Vs30
estimates, and a velocity profile and a dilatometer test, which the app does not
show yet. Every test starts from the same made-up rows, and the tests state the
values they expect. Each column whose text is never shown holds a made-up marker
word, and one test asks for every page and every download and checks that no
marker is in any of them. One more module, `tests/test_real_data.py`, checks the app
against a folder of real databases when the environment variable
`GEOTECH_REAL_DATA_DIR` names it; otherwise it is skipped. It prints counts and
timings only.
