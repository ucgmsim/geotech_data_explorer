-- The tables of site_context.db as geotech_extract v1.0.0 makes them (version 3).
-- Made by the command in README.md beside this file. Do not edit.

-- The names of the place of a record, as the boundary files that the build was given write them (those of Land Information New Zealand for the records of New Zealand).
CREATE TABLE record_place_name (
    record_id INTEGER NOT NULL CHECK (typeof(record_id) = 'integer'),
    region TEXT CHECK (region IS NULL OR (typeof(region) = 'text' AND length(region) > 0)),
    district TEXT CHECK (district IS NULL OR (typeof(district) = 'text' AND length(district) > 0)),
    city TEXT CHECK (city IS NULL OR (typeof(city) = 'text' AND length(city) > 0)),
    suburb TEXT CHECK (suburb IS NULL OR (typeof(suburb) = 'text' AND length(suburb) > 0)),
    PRIMARY KEY (record_id)
);

-- A model of which this database holds the value at each record.
CREATE TABLE model (
    model TEXT NOT NULL CHECK (typeof(model) = 'text' AND length(model) > 0),
    quantity TEXT NOT NULL CHECK (typeof(quantity) = 'text' AND length(quantity) > 0 AND quantity IN ('groundwater depth', 'standard deviation of the groundwater depth', 'Vs30', 'standard deviation of ln Vs30')),
    unit TEXT CHECK (unit IS NULL OR (typeof(unit) = 'text' AND length(unit) > 0)),
    citation TEXT CHECK (citation IS NULL OR (typeof(citation) = 'text' AND length(citation) > 0)),
    raster_file TEXT NOT NULL CHECK (typeof(raster_file) = 'text' AND length(raster_file) > 0),
    raster_sha256 TEXT NOT NULL CHECK (typeof(raster_sha256) = 'text' AND length(raster_sha256) > 0),
    PRIMARY KEY (model)
);

-- The value of a model at the place of a record.
CREATE TABLE record_model_value (
    record_id INTEGER NOT NULL CHECK (typeof(record_id) = 'integer'),
    model TEXT NOT NULL CHECK (typeof(model) = 'text' AND length(model) > 0),
    value REAL NOT NULL CHECK (typeof(value) = 'real'),
    PRIMARY KEY (record_id, model),
    FOREIGN KEY (model) REFERENCES model (model)
) WITHOUT ROWID;

-- What this database is and how it was built: one row.
CREATE TABLE build_info (
    build_id TEXT NOT NULL CHECK (typeof(build_id) = 'text' AND length(build_id) > 0),
    role TEXT NOT NULL CHECK (typeof(role) = 'text' AND length(role) > 0 AND role IN ('as extracted', 'curated', 'site context', 'combined')),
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

-- The value of every model at each record, one column for each model.
CREATE VIEW record_model_values AS
SELECT
    record_id,
    max(CASE WHEN model = 'westerhoff_2018_gwl' THEN value END) AS westerhoff_2018_gwl,
    max(CASE WHEN model = 'nlm_2025_gwl' THEN value END) AS nlm_2025_gwl,
    max(CASE WHEN model = 'nlm_2025_gwl_stddev' THEN value END) AS nlm_2025_gwl_stddev,
    max(CASE WHEN model = 'foster_2019_vs30' THEN value END) AS foster_2019_vs30,
    max(CASE WHEN model = 'foster_2019_vs30_stddev' THEN value END) AS foster_2019_vs30_stddev
FROM record_model_value
GROUP BY record_id;
