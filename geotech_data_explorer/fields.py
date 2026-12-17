"""The fields a user can filter the map by, declared once.

Every other part of the app that needs to know what a field is called, what
kind of value it holds or what it means reads it from here.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    """One field of a test on the map.

    Attributes
    ----------
    name : str
        The name used in filters and in downloads.
    kind : str
        ``"text"``, ``"number"`` or ``"bool"``.
    unit : str
        The unit of a number, or an empty string.
    description : str
        One plain line saying what the field is.
    """

    name: str
    kind: str
    unit: str
    description: str


def _text(name: str, description: str) -> Field:
    return Field(name, "text", "", description)


def _number(name: str, unit: str, description: str) -> Field:
    return Field(name, "number", unit, description)


FIELDS: tuple[Field, ...] = (
    _number("nzgd_id", "", "The number of the record in the NZGD."),
    _text(
        "record_name",
        "The name of the record: its type, an underscore and its NZGD number.",
    ),
    _text(
        "type_prefix",
        "CPT for a cone penetration test, BH for a borehole, VS or VP for a velocity profile of S or P waves, DMT for a dilatometer test.",
    ),
    _text("source_type", "The type of the record as the NZGD lists it."),
    _text(
        "test_kind", "The kind of test: cpt, borehole, velocity_profile or dilatometer."
    ),
    _number("test_id", "", "The number the database gives the test."),
    _number(
        "cpt_id",
        "",
        "The number the database gives a cone penetration test; empty for any other test.",
    ),
    _number(
        "borehole_id",
        "",
        "The number the database gives a borehole; empty for any other test.",
    ),
    _text("investigation_name", "The name the investigation was given."),
    _text(
        "investigation_date",
        "The day the investigation ended, written YYYY-MM-DD; empty where the "
        "source gives none.",
    ),
    _text(
        "source_created_at",
        "When NZGD first made the record, a UTC time written "
        "YYYY-MM-DDTHH:MM:SSZ. It is not an investigation date.",
    ),
    _text(
        "source_modified_at",
        "When NZGD last changed the record, a UTC time written "
        "YYYY-MM-DDTHH:MM:SSZ. It is not an investigation date.",
    ),
    _number("latitude", "degrees", "The latitude of the record."),
    _number("longitude", "degrees", "The longitude of the record."),
    _text("region", "The region the record is in."),
    _text("district", "The district the record is in."),
    _text("city", "The city the record is in."),
    _text("suburb", "The suburb the record is in."),
    _number(
        "foster_2019_vs30", "m/s", "The Vs30 the Foster 2019 model gives at the record."
    ),
    _number(
        "foster_2019_vs30_stddev", "", "The standard deviation of the Foster 2019 Vs30."
    ),
    _number(
        "westerhoff_2018_gwl",
        "m",
        "The depth of the ground water level the Westerhoff 2018 model gives.",
    ),
    _number(
        "nlm_2025_gwl",
        "m",
        "The depth of the ground water level the 2025 national model gives.",
    ),
    _number(
        "nlm_2025_gwl_stddev",
        "m",
        "The standard deviation of the 2025 national model's ground water level.",
    ),
    _text("source_file", "The name of the file the test was read from."),
    _number("min_depth_m", "m", "The shallowest depth of the test."),
    _number("max_depth_m", "m", "The deepest depth of the test."),
    _number(
        "reading_count",
        "",
        "How many readings the test has (for a borehole, how many SPT tests).",
    ),
    _number(
        "measured_gwl_m",
        "m",
        "The depth of the ground water level the investigation measured.",
    ),
    _text("measured_gwl_kind", "How the measured ground water level was found."),
    _number(
        "assumed_gwl_m",
        "m",
        "The depth of the ground water level the investigation assumed.",
    ),
    _text("assumed_gwl_kind", "How the assumed ground water level was found."),
    _number(
        "gwl_residual",
        "m",
        "The measured ground water level minus the Westerhoff 2018 level.",
    ),
    _number("predrill_depth_m", "m", "The depth that was drilled before the test."),
    _number("collapse_depth_m", "m", "The depth at which the hole collapsed."),
    _number("cone_area_ratio", "", "The net area ratio of the cone, between 0 and 1."),
    _text("termination_class", "Why the sounding stopped."),
    _number("hammer_efficiency_percent", "%", "The efficiency of the SPT hammer."),
    _number("borehole_diameter_mm", "mm", "The diameter of the borehole."),
    _number("casing_diameter_mm", "mm", "The diameter of the casing of the borehole."),
    _number(
        "vs30",
        "m/s",
        "The Vs30 estimated for the test with the chosen methods; empty if none.",
    ),
    Field("vs30_available", "bool", "", "True where the test has a Vs30 estimate."),
    _number(
        "vs30_log_residual",
        "",
        "The natural log of the test's Vs30 minus that of the Foster 2019 Vs30.",
    ),
    _text(
        "vs30_method",
        "The method that gave the Vs30 of the test: direct or a Boore method.",
    ),
    _number(
        "vs30_ln_stddev",
        "",
        "The standard deviation of the natural log of the Vs30 estimate.",
    ),
)

TEXT_FIELDS: frozenset[str] = frozenset(f.name for f in FIELDS if f.kind == "text")
NUMBER_FIELDS: frozenset[str] = frozenset(f.name for f in FIELDS if f.kind == "number")
BOOL_FIELDS: frozenset[str] = frozenset(f.name for f in FIELDS if f.kind == "bool")
QUERY_FIELDS: list[str] = sorted(f.name for f in FIELDS)
