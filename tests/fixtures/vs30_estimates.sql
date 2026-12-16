-- The tables of vs30_estimates.db as geotech_extract v1.0.0 makes them (version 2).
-- Made by the command in README.md beside this file. Do not edit.

-- The run of the Vs30 step that made the estimates: one row.
CREATE TABLE vs30_run (
    run_id INTEGER NOT NULL CHECK (typeof(run_id) = 'integer'),
    made_at TEXT NOT NULL CHECK (typeof(made_at) = 'text' AND length(made_at) > 0 AND made_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'),
    package_version TEXT NOT NULL CHECK (typeof(package_version) = 'text' AND length(package_version) > 0),
    git_commit TEXT NOT NULL CHECK (typeof(git_commit) = 'text' AND length(git_commit) > 0),
    shape_version INTEGER NOT NULL CHECK (typeof(shape_version) = 'integer'),
    curated_build_id TEXT NOT NULL CHECK (typeof(curated_build_id) = 'text' AND length(curated_build_id) > 0),
    curation_started_at TEXT NOT NULL CHECK (typeof(curation_started_at) = 'text' AND length(curation_started_at) > 0 AND curation_started_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'),
    site_context_build_id TEXT CHECK (site_context_build_id IS NULL OR (typeof(site_context_build_id) = 'text' AND length(site_context_build_id) > 0)),
    settings TEXT NOT NULL CHECK (typeof(settings) = 'text' AND length(settings) > 0),
    max_profile_start_m REAL CHECK (max_profile_start_m IS NULL OR (typeof(max_profile_start_m) = 'real')),
    max_profile_gap_m REAL CHECK (max_profile_gap_m IS NULL OR (typeof(max_profile_gap_m) = 'real')),
    CHECK (run_id = 1),
    CHECK (site_context_build_id IS NULL OR site_context_build_id = curated_build_id),
    CHECK (max_profile_start_m IS NULL OR max_profile_start_m > 0),
    CHECK (max_profile_gap_m IS NULL OR max_profile_gap_m > 0),
    PRIMARY KEY (run_id)
);

-- A correlation that gives Vs, or a method that gives Vs30 of a profile of Vs.
CREATE TABLE vs30_method (
    method TEXT NOT NULL CHECK (typeof(method) = 'text' AND length(method) > 0),
    kind TEXT NOT NULL CHECK (typeof(kind) = 'text' AND length(kind) > 0 AND kind IN ('cpt to vs', 'spt to vs', 'vs to vs30')),
    citation TEXT NOT NULL CHECK (typeof(citation) = 'text' AND length(citation) > 0),
    checked_against TEXT NOT NULL CHECK (typeof(checked_against) = 'text' AND length(checked_against) > 0 AND checked_against IN ('the paper', 'the authors'' report', 'secondary sources', 'not checked')),
    valid_range TEXT NOT NULL CHECK (typeof(valid_range) = 'text' AND length(valid_range) > 0),
    note TEXT NOT NULL CHECK (typeof(note) = 'text' AND length(note) > 0),
    PRIMARY KEY (method)
);

-- What the estimates of one sounding or one borehole took: the value that stood for each input and where it came from, and the counts of the readings or tests used and left out. A column of the other kind of test is empty.
CREATE TABLE vs30_input (
    test_kind TEXT NOT NULL CHECK (typeof(test_kind) = 'text' AND length(test_kind) > 0 AND test_kind IN ('cpt', 'borehole')),
    test_id INTEGER NOT NULL CHECK (typeof(test_id) = 'integer'),
    record_id INTEGER NOT NULL CHECK (typeof(record_id) = 'integer'),
    water_depth_m REAL NOT NULL CHECK (typeof(water_depth_m) = 'real'),
    water_depth_origin TEXT NOT NULL CHECK (typeof(water_depth_origin) = 'text' AND length(water_depth_origin) > 0 AND water_depth_origin IN ('measured or stated', 'assumed by the author', 'not encountered', 'model', 'default')),
    net_area_ratio REAL CHECK (net_area_ratio IS NULL OR (typeof(net_area_ratio) = 'real')),
    net_area_ratio_origin TEXT CHECK (net_area_ratio_origin IS NULL OR (typeof(net_area_ratio_origin) = 'text' AND length(net_area_ratio_origin) > 0 AND net_area_ratio_origin IN ('the file', 'default'))),
    hammer_energy_ratio_percent REAL CHECK (hammer_energy_ratio_percent IS NULL OR (typeof(hammer_energy_ratio_percent) = 'real')),
    hammer_energy_ratio_origin TEXT CHECK (hammer_energy_ratio_origin IS NULL OR (typeof(hammer_energy_ratio_origin) = 'text' AND length(hammer_energy_ratio_origin) > 0 AND hammer_energy_ratio_origin IN ('the file', 'the tests', 'default'))),
    borehole_diameter_mm REAL CHECK (borehole_diameter_mm IS NULL OR (typeof(borehole_diameter_mm) = 'real')),
    borehole_diameter_origin TEXT CHECK (borehole_diameter_origin IS NULL OR (typeof(borehole_diameter_origin) = 'text' AND length(borehole_diameter_origin) > 0 AND borehole_diameter_origin IN ('the file', 'default'))),
    readings_used INTEGER NOT NULL CHECK (typeof(readings_used) = 'integer'),
    readings_left_out INTEGER NOT NULL CHECK (typeof(readings_left_out) = 'integer'),
    readings_above_predrill INTEGER CHECK (readings_above_predrill IS NULL OR (typeof(readings_above_predrill) = 'integer')),
    readings_with_default_unit_weight INTEGER CHECK (readings_with_default_unit_weight IS NULL OR (typeof(readings_with_default_unit_weight) = 'integer')),
    readings_without_pore_pressure INTEGER CHECK (readings_without_pore_pressure IS NULL OR (typeof(readings_without_pore_pressure) = 'integer')),
    deepest_reading_m REAL CHECK (deepest_reading_m IS NULL OR (typeof(deepest_reading_m) = 'real')),
    tests_refused INTEGER CHECK (tests_refused IS NULL OR (typeof(tests_refused) = 'integer')),
    tests_with_n_50_or_more INTEGER CHECK (tests_with_n_50_or_more IS NULL OR (typeof(tests_with_n_50_or_more) = 'integer')),
    tests_with_n_zero INTEGER CHECK (tests_with_n_zero IS NULL OR (typeof(tests_with_n_zero) = 'integer')),
    tests_with_n_zero_not_used INTEGER CHECK (tests_with_n_zero_not_used IS NULL OR (typeof(tests_with_n_zero_not_used) = 'integer')),
    tests_unusable INTEGER CHECK (tests_unusable IS NULL OR (typeof(tests_unusable) = 'integer')),
    tests_in_gravel INTEGER CHECK (tests_in_gravel IS NULL OR (typeof(tests_in_gravel) = 'integer')),
    tests_in_other_soil INTEGER CHECK (tests_in_other_soil IS NULL OR (typeof(tests_in_other_soil) = 'integer')),
    tests_in_layer_of_several_soils INTEGER CHECK (tests_in_layer_of_several_soils IS NULL OR (typeof(tests_in_layer_of_several_soils) = 'integer')),
    tests_in_a_gap_of_the_log INTEGER CHECK (tests_in_a_gap_of_the_log IS NULL OR (typeof(tests_in_a_gap_of_the_log) = 'integer')),
    tests_outside_the_log INTEGER CHECK (tests_outside_the_log IS NULL OR (typeof(tests_outside_the_log) = 'integer')),
    has_soil_log INTEGER CHECK (has_soil_log IS NULL OR (typeof(has_soil_log) = 'integer')),
    CHECK (test_kind != 'cpt' OR (net_area_ratio IS NOT NULL AND net_area_ratio_origin IS NOT NULL AND readings_above_predrill IS NOT NULL AND readings_with_default_unit_weight IS NOT NULL AND readings_without_pore_pressure IS NOT NULL AND hammer_energy_ratio_percent IS NULL AND hammer_energy_ratio_origin IS NULL AND borehole_diameter_mm IS NULL AND borehole_diameter_origin IS NULL AND tests_refused IS NULL AND tests_with_n_50_or_more IS NULL AND tests_with_n_zero IS NULL AND tests_with_n_zero_not_used IS NULL AND tests_unusable IS NULL AND tests_in_gravel IS NULL AND tests_in_other_soil IS NULL AND tests_in_layer_of_several_soils IS NULL AND tests_in_a_gap_of_the_log IS NULL AND tests_outside_the_log IS NULL AND has_soil_log IS NULL)),
    CHECK (test_kind != 'borehole' OR (hammer_energy_ratio_percent IS NOT NULL AND hammer_energy_ratio_origin IS NOT NULL AND borehole_diameter_mm IS NOT NULL AND borehole_diameter_origin IS NOT NULL AND tests_refused IS NOT NULL AND tests_with_n_50_or_more IS NOT NULL AND tests_with_n_zero IS NOT NULL AND tests_with_n_zero_not_used IS NOT NULL AND tests_unusable IS NOT NULL AND tests_in_gravel IS NOT NULL AND tests_in_other_soil IS NOT NULL AND tests_in_layer_of_several_soils IS NOT NULL AND tests_in_a_gap_of_the_log IS NOT NULL AND tests_outside_the_log IS NOT NULL AND has_soil_log IS NOT NULL AND net_area_ratio IS NULL AND net_area_ratio_origin IS NULL AND readings_above_predrill IS NULL AND readings_with_default_unit_weight IS NULL AND readings_without_pore_pressure IS NULL)),
    CHECK (has_soil_log IS NULL OR has_soil_log IN (0, 1)),
    PRIMARY KEY (test_kind, test_id)
) WITHOUT ROWID;

CREATE INDEX vs30_input_by_record_id ON vs30_input (record_id);

-- The Vs30 of a sounding or a borehole by one correlation and one Vs30 method, or why there is none: a row for every combination.
CREATE TABLE vs30_estimate (
    test_kind TEXT NOT NULL CHECK (typeof(test_kind) = 'text' AND length(test_kind) > 0 AND test_kind IN ('cpt', 'borehole')),
    test_id INTEGER NOT NULL CHECK (typeof(test_id) = 'integer'),
    vs_method TEXT NOT NULL CHECK (typeof(vs_method) = 'text' AND length(vs_method) > 0),
    vs30_method TEXT NOT NULL CHECK (typeof(vs30_method) = 'text' AND length(vs30_method) > 0),
    outcome TEXT NOT NULL CHECK (typeof(outcome) = 'text' AND length(outcome) > 0 AND outcome IN ('estimated', 'not eligible', 'failed')),
    reason TEXT CHECK (reason IS NULL OR (typeof(reason) = 'text' AND length(reason) > 0)),
    vs30_m_per_s REAL CHECK (vs30_m_per_s IS NULL OR (typeof(vs30_m_per_s) = 'real')),
    ln_stddev REAL CHECK (ln_stddev IS NULL OR (typeof(ln_stddev) = 'real')),
    profile_depth_m REAL CHECK (profile_depth_m IS NULL OR (typeof(profile_depth_m) = 'real')),
    profile_top_m REAL CHECK (profile_top_m IS NULL OR (typeof(profile_top_m) = 'real')),
    largest_gap_m REAL CHECK (largest_gap_m IS NULL OR (typeof(largest_gap_m) = 'real')),
    readings_used INTEGER NOT NULL CHECK (typeof(readings_used) = 'integer'),
    CHECK ((outcome = 'estimated' AND reason IS NULL AND vs30_m_per_s IS NOT NULL AND ln_stddev IS NOT NULL) OR (outcome != 'estimated' AND reason IS NOT NULL AND vs30_m_per_s IS NULL AND ln_stddev IS NULL)),
    CHECK ((test_kind = 'cpt' AND vs_method IN ('mcgann_2015', 'mcgann_2018', 'andrus_2007_holocene', 'andrus_2007_pleistocene', 'andrus_2007_tertiary_cooper_marl', 'robertson_2009', 'hegazy_mayne_2006')) OR (test_kind = 'borehole' AND vs_method IN ('brandenberg_2010', 'kwak_2015'))),
    CHECK (vs30_method IN ('direct', 'boore_2004', 'boore_2011')),
    PRIMARY KEY (test_kind, test_id, vs_method, vs30_method),
    FOREIGN KEY (test_kind, test_id) REFERENCES vs30_input (test_kind, test_id),
    FOREIGN KEY (vs_method) REFERENCES vs30_method (method),
    FOREIGN KEY (vs30_method) REFERENCES vs30_method (method)
) WITHOUT ROWID;

-- What this database is and how it was built: one row.
CREATE TABLE build_info (
    build_id TEXT NOT NULL CHECK (typeof(build_id) = 'text' AND length(build_id) > 0),
    role TEXT NOT NULL CHECK (typeof(role) = 'text' AND length(role) > 0 AND role IN ('vs30 estimates', 'combined with vs30 estimates')),
    schema_version INTEGER NOT NULL CHECK (typeof(schema_version) = 'integer'),
    package_version TEXT NOT NULL CHECK (typeof(package_version) = 'text' AND length(package_version) > 0),
    git_commit TEXT NOT NULL CHECK (typeof(git_commit) = 'text' AND length(git_commit) > 0),
    built_at TEXT NOT NULL CHECK (typeof(built_at) = 'text' AND length(built_at) > 0 AND built_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'),
    catalog TEXT NOT NULL CHECK (typeof(catalog) = 'text' AND length(catalog) > 0),
    settings TEXT NOT NULL CHECK (typeof(settings) = 'text' AND length(settings) > 0),
    PRIMARY KEY (build_id)
);

-- Every column of the database, with its unit and what it holds.
CREATE TABLE data_dictionary (
    table_name TEXT NOT NULL CHECK (typeof(table_name) = 'text' AND length(table_name) > 0),
    column_name TEXT NOT NULL CHECK (typeof(column_name) = 'text' AND length(column_name) > 0),
    declared_type TEXT NOT NULL CHECK (typeof(declared_type) = 'text' AND length(declared_type) > 0),
    unit TEXT CHECK (unit IS NULL OR (typeof(unit) = 'text' AND length(unit) > 0)),
    description TEXT NOT NULL CHECK (typeof(description) = 'text' AND length(description) > 0),
    PRIMARY KEY (table_name, column_name)
) WITHOUT ROWID;

-- Every word of every closed set of words, with its meaning.
CREATE TABLE vocabulary (
    table_name TEXT NOT NULL CHECK (typeof(table_name) = 'text' AND length(table_name) > 0),
    column_name TEXT NOT NULL CHECK (typeof(column_name) = 'text' AND length(column_name) > 0),
    word TEXT NOT NULL CHECK (typeof(word) = 'text' AND length(word) > 0),
    meaning TEXT NOT NULL CHECK (typeof(meaning) = 'text' AND length(meaning) > 0),
    PRIMARY KEY (table_name, column_name, word)
) WITHOUT ROWID;
