# The data behind the app

The app shows geotechnical tests on a map: cone penetration soundings,
boreholes with standard penetration tests (SPT), measured velocity profiles and
flat dilatometer tests. It reads three SQLite databases made by the
`geotech_extract` package. It never writes to them and never imports that
package.

## The three files

Put the three files in one folder and name the folder in `GEOTECH_DATA_DIR`:

| File | What it holds |
| --- | --- |
| `curated.db` | The records; soundings, velocity profiles and dilatometer tests, with their readings; boreholes, with their SPT tests and soil layers |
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

It checks the files, then asks the app for the map and for the record page of
the first sounding, the first borehole with an SPT test, the first velocity
profile and the first dilatometer test, each on a record that NZGD did not merge
into another (the page of a merged record leads to another page). Data without
a velocity profile or a dilatometer test is accepted. It prints one line with the build id, the number
of soundings and boreholes on the map and the pages it asked for, and exits
with 0. Without `--render` it checks the files only.

## What the map shows

One row for each sounding and one for each borehole that has at least one SPT
test, taken from records of NZGD.

The map also shows each velocity profile and each dilatometer test of a record
of NZGD, in two layers of their own: velocity profiles in green, dilatometer
tests in dark blue, in white rings that set them apart from the soundings and
boreholes. Where a record holds both kinds, a green dot lies in a blue ring in a
white ring. They have no Vs30 estimate. The page counts them on a line
of their own, and the histogram leaves them out. Filters apply to them too: for
example, `type_prefix == "DMT"` shows the dilatometer tests alone. Under "Tests
to include", the choice "With a Vs30 estimate for the selected correlations"
leaves them out.

## Velocity profiles and dilatometer tests

A velocity profile gives the speed of shear waves (S) or compression waves (P)
at each depth, as the file of the investigation gives it. Its section on the
record page shows its file, its number of readings, whether each reading covers
a depth interval or one depth, and its least and greatest depth. Its plot draws
velocity against depth. A reading over an interval is drawn as a step, and the
line breaks where one interval does not end where the next begins. Where the
file gives a lower and an upper bound for a reading, a horizontal bar shows
them.

A flat dilatometer test gives pressures read at each depth as a blade is pushed
into the ground. Its section shows its file, its number of readings, its least
and greatest depth, the membrane calibrations A and B, the groundwater depths,
the pre-drill depth and the collapse depth, where the file gives them. Its plot
has two panels: the corrected pressures p0, p1 and p2, and the readings A, B
and C. A panel without any value says "Not given".

Each section has a download of the test's readings.

### Which investigation a test belongs to

One file can hold the tests of several investigations. The column
`sounding_match` says how a velocity profile or a dilatometer test was given to
its record:

- `matched`: its name in the file agrees with the name of the investigation;
- `only`: its name does not say, but no other sheet of its file has such a
  test (one sheet can hold several, such as an S and a P column);
- `unmatched`: its file holds other tests too, and does not say which one is this
  investigation's.

The page shows these in words, under "Matched to this record". Above the table
of an `unmatched` test it shows a caution: the test may belong to another
investigation. Use such a test with care. The hover text of its marker on the
map and the column `caution` of its download say it too; the download also has
the column `sounding_match` (see below), so the caution goes with the numbers.

### Improved ground

Some velocity profiles and dilatometer tests may not be of natural ground. A
velocity profile on a record that NZGD does not list as a sounding (its type is
not `CPT`, `SCP` or `DMT`) is most likely a crosshole test, and about half of
these were measured in or beside improved ground, in trials of ground
improvement. The comment in the file says which, and the app never shows it.
The file's comment on a few other tests, of either kind, speaks of ground
improvement too; the app asks the database only whether it does ("unimproved"
does not count), and the comment never leaves the database. This rule is in
one place, `queries._improvement_sql`.

Above the table of such a test the record page says so, and that the file on
NZGD says more; two cautions of one test are two paragraphs. The hover text of
its marker on the map ends with a line "Caution: ...". The download of a
velocity profile or a dilatometer test has the column `caution` after
`sounding_match`: empty, "may be of improved ground", "may belong to another
investigation" (an `unmatched` test), or both joined by "; ".

## The Vs30 rule

Vs30 is the average shear-wave velocity over the top 30 m. It is estimated, not
measured. For each sounding and borehole the map shows one value:

1. If the test's Vs profile reaches 30 m, the estimate called `direct`, which is
   the plain average of the profile, is used.
2. Otherwise the estimate of the Boore method chosen on the map
   (`boore_2004` or `boore_2011`) is used, if the test has one.
3. If neither exists, the test has no Vs30 and `vs30_available` is false.

The Vs profile of a test comes from the correlation chosen for its kind (one
for soundings, one for boreholes). Each test's own page lists every estimate and
what it assumed, and the help page describes each method.

No Vs30 is worked out from a measured velocity profile, and the Vs30 estimates
of a record do not use it. The page of an S-wave profile says so below its plot.

## Field names

Most fields of the filters and the map have the name of a column of the
databases. Some are the app's own: `nzgd_id` (the number of the record in the
NZGD), `record_name`, `type_prefix`, `gwl_residual`, `vs30`, `vs30_available`,
`vs30_log_residual` and `vs30_ln_stddev`. `test_kind` and `test_id` name a
test; `test_kind` is `cpt`, `borehole`, `velocity_profile` or `dilatometer`. For
a sounding or a borehole they are the names `vs30_estimates.db` uses. For a
borehole `min_depth_m`, `max_depth_m` and `reading_count` are worked out from
its SPT tests, and for a velocity profile or a dilatometer test from its
readings. The help page (`/query_help`) lists each field with its kind, its unit
and what it is. The old names of earlier versions are not accepted: this is a
clean break.

The downloads use the names of the columns of the databases, with `nzgd_id` in
front; the soil layers' `soil_types` and `thickness_m`, and the `caution` of a
velocity profile or a dilatometer test, are the app's own.

## Text from the source files

Shown: the names of investigations and the names of source files.

Shown only in the SPT download: the three columns that keep what the source
wrote (`main_as_written`, `nval_as_written`, `reported_as_written`).

Never shown, on a page or in a download: `source_sheet`, `source_location`,
`source_column`, `termination_as_written`, `test_comment`, the findings of the
checks, the marks of the readers, and the `test_name` and `push` of a
dilatometer test.

## Addresses

Old addresses are not kept and nothing redirects to the new ones. The addresses
are:

- `/` the map, `/query_help` the help page, `/health` a check that it is running
- `/record/<nzgd id>` the page of a record, for example `/record/1001`
- `/record/<nzgd id>/cpt/<cpt id>/readings.csv` the readings of a sounding
- `/record/<nzgd id>/borehole/<borehole id>/spt_tests.csv` the SPT tests of a borehole
- `/record/<nzgd id>/borehole/<borehole id>/soil_layers.csv` the soil layers of a borehole
- `/record/<nzgd id>/velocity_profile/<velocity profile id>/readings.csv` the readings of a velocity profile
- `/record/<nzgd id>/dilatometer/<dilatometer id>/readings.csv` the readings of a dilatometer test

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
estimates, three velocity profiles and two dilatometer tests. Record 1001 holds
an S-wave profile read in intervals, beside its soundings. Record 1007 holds an
S-wave profile and a P-wave profile read at single depths, and two dilatometer
tests: one that gives the membrane calibrations and a groundwater depth, and
one that gives neither. One profile and one dilatometer test of 1007 are
`unmatched`. `give_cautions_of_improved_ground` of `tests/builders.py` changes a
copy so that it holds each caution of improved ground. Every test starts from
the same made-up rows, and the tests state the values they expect. Each column whose text is never shown holds a made-up
marker word, and one test asks for every page and every download and checks
that no marker is in any of them. One more module, `tests/test_real_data.py`,
checks the app against a folder of real databases when the environment variable
`GEOTECH_REAL_DATA_DIR` names it; otherwise it is skipped. It prints counts and
timings only.
