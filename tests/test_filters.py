"""Filter semantics and rejection of executable expressions."""

import ast
import html
import re
from pathlib import Path

import pandas as pd
import pytest
from flask.testing import FlaskClient

from geotech_data_explorer import data, fields, filters, queries


@pytest.fixture
def map_frame(data_dir: Path) -> pd.DataFrame:
    with data.open_data(data_dir) as conn:
        return queries.map_tests(
            conn, "andrus_2007_pleistocene", "brandenberg_2010", "boore_2004"
        )


@pytest.mark.parametrize(
    "expression, count",
    [
        ("vs30 > 250", 1),
        ("vs30 >= 200 & vs30 <= 300", 2),
        ('(vs30 > 200) & (region == "Canterbury")', 1),
        ('type_prefix == "CPT" and vs30_available', 2),
        ("~vs30_available", 3),
        ("vs30_available == False", 3),
        ('region in ["Canterbury", "Wellington"]', 4),
        ('region.isin(["Canterbury"])', 3),
        ('region.str.contains("CAN", case=False)', 3),
        ('region.str.contains("Can.*")', 0),
        ('source_file.str.endswith(".pdf")', 1),
        ('region.str.startswith("Can")', 3),
        ("vs30.between(200, 300)", 2),
        ("vs30_log_residual.abs() > 0.2", 1),
        ("100 < vs30 < 300", 1),
        ("measured_gwl_m.isna()", 3),
        ("measured_gwl_m.notna()", 2),
        ("casing_diameter_mm.abs() > 0", 0),
        ("  vs30 > 250  ", 1),
        ('region == "Canterbury|Wellington"', 0),
        ('region not in ["Wellington"]', 4),
        ('region != ["Canterbury"]', 2),
        ('region == ["Canterbury"]', 3),
        ("-vs30 < -250", 1),
        ("+vs30 / 100 + 1 >= 4", 1),
        ("(vs30 * 2 - 100) % 300 == 0", 1),
        ("vs30 >= 300 or vs30 < 250", 2),
        ("True", 5),
        # A missing id counts as not equal, as a missing value of any number does.
        ("cpt_id != 20000001", 4),
        ("cpt_id not in [20000001]", 4),
        ("borehole_id != 30000001", 4),
        ("measured_gwl_m != 1.7", 4),
    ],
)
def test_supported_filters(map_frame: pd.DataFrame, expression: str, count: int):
    assert len(filters.filter_tests(map_frame, expression)) == count
    filters.filter_tests(filters.empty_query_frame(), expression)


def _help_page_examples(client: FlaskClient) -> list[str]:
    """Collect complete filters shown on the help page, skipping placeholders."""
    examples = []
    for code in re.findall(r"<code>(.*?)</code>", client.get("/query_help").text):
        expression = html.unescape(code)
        try:
            body = ast.parse(expression, mode="eval").body
        except SyntaxError:
            continue  # Operators and location names, not complete filters.
        names = {node.id for node in ast.walk(body) if isinstance(node, ast.Name)}
        if not isinstance(body, ast.Name) and names <= set(fields.QUERY_FIELDS):
            examples.append(expression)
    return examples


def test_filters_match_pandas_query(client: FlaskClient, map_frame: pd.DataFrame):
    expressions = [
        '(vs30 < 250) & (region=="Canterbury")',
        '~(type_prefix=="BH")',
        "max_depth_m > 10",
        "(vs30 > 200) & (vs30 < 400)",
        '(region=="Canterbury") | (region=="Wellington")',
        'region in ["Canterbury", "Wellington"]',
        "measured_gwl_m.notna()",
        "measured_gwl_m > 2",
    ]
    # The examples of the help page are held to the same rule.
    for expression in expressions + _help_page_examples(client):
        # Safe here: the expressions are the app's own.
        expected = map_frame.query(expression, engine="python")
        actual = filters.filter_tests(map_frame, expression)
        assert actual.index.tolist() == expected.index.tolist(), expression


@pytest.mark.parametrize(
    "expression",
    [
        "vs30 >",
        'record_created_on > "2024-01-01"',
        "vs30",
        'region.str.contains("x", regex=True)',
        "vs30.__class__",
        '__import__("os").getcwd()',
        "@os.getcwd()",
        "[x for x in region]",
        'region.str.contains("x").__class__()',
        "2 ** 100000000",
        "vs30 > 1e999",
        "nzgd_id in [nzgd_id]",
        "vs30 > [100]",
        "region in 'Canterbury'",
        "vs30 is None",
        'vs30.str.contains("1")',
        'region.str.contains("x", case=True, case=False)',
        "vs30.abs(**None)",
        '__import__("os").system("id")',
        "@pd",
        '@pd.io.common.os.system("id")',
        "vs30[0] > 1",
        'region["x"] == "y"',
        "vs30.values > 1",
        "region.str.__class__",
        "vs30.sum() > 1",
        'region.str.upper() == "X"',
        'region.str.contains("a").any()',
        "vs30.apply(print).any()",
        'getattr(vs30, "abs")() > 1',
        'open("/etc/passwd")',
        "(lambda: True)()",
        "lambda: vs30 > 1",
        "(x := vs30) > 1",
        "vs30 if vs30_available else vs30",
        'f"{vs30}" == "1"',
        "{1: vs30}",
        # Arithmetic on true/false values is not arithmetic on numbers.
        "vs30_available / vs30_available > 0",
        "vs30.isna() / vs30.notna() > 0",
    ],
)
def test_unsupported_filters(map_frame: pd.DataFrame, expression: str):
    with pytest.raises(filters.QueryError):
        filters.filter_tests(map_frame, expression)


def test_filter_cannot_write_files(map_frame: pd.DataFrame, tmp_path: Path):
    target = tmp_path / "must-not-exist.csv"
    for expression in [
        f'vs30.to_csv("{target}")',
        f'@__import__("pathlib").Path("{target}").touch()',
    ]:
        with pytest.raises(filters.QueryError):
            filters.filter_tests(map_frame, expression)
    assert not target.exists()


def test_blank_filter_and_size_limit(map_frame: pd.DataFrame):
    assert len(filters.filter_tests(map_frame, "  ")) == 5
    with pytest.raises(filters.QueryError, match="2,000"):
        filters.filter_tests(map_frame, "x" * 2001)
    with pytest.raises(filters.QueryError, match="too complex"):
        filters.filter_tests(map_frame, " or ".join(["vs30 > 0"] * 50))


@pytest.mark.parametrize(
    "expression, count",
    [
        ('type_prefix == "DMT"', 2),
        ('test_kind == "velocity_profile"', 3),
        ("max_depth_m > 2.5", 2),
        ("vs30 > 0", 0),
        ("vs30_available == False", 5),
        ('region == "Wellington"', 4),
        ("measured_gwl_m.notna()", 1),
    ],
)
def test_the_filters_count_the_velocity_profiles_and_dilatometer_tests(
    data_dir: Path, expression: str, count: int
):
    with data.open_data(data_dir) as conn:
        others = queries.other_tests(conn)
    assert len(filters.filter_tests(others, expression)) == count
