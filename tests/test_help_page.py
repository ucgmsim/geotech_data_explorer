import markupsafe
import pytest
from flask.testing import FlaskClient
from visible_text import printed_missing_words

from geotech_data_explorer import fields

EXAMPLES = [
    '(vs30 < 200) & (region == "Canterbury")',
    'type_prefix == "BH"',
    'test_kind == "velocity_profile"',
    'type_prefix == "VS"',
    'type_prefix == "DMT"',
    "max_depth_m > 20",
    'investigation_date > "2020-01-01"',
    "measured_gwl_m.notna()",
    'vs30_method == "direct"',
    'termination_class in ["target depth", "refusal"]',
    'suburb.str.contains("Aro", case=False)',
]


def test_the_help_page_lists_every_field(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    for field in fields.FIELDS:
        assert f"<code>{field.name}</code>" in text, field.name
        assert str(markupsafe.escape(field.description)) in text, field.name


def test_every_example_of_the_help_page_is_a_valid_filter(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    for example in EXAMPLES:
        assert (
            example.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&#34;")
            in text
        ), example
        assert (
            client.get("/validate", query_string={"query": example}).get_data(
                as_text=True
            )
            == ""
        ), example


def test_the_help_page_gives_the_words_and_the_methods(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    for shown in (
        "The sounding reached the depth it was meant to.",
        'id="vs30-methods"',
        "andrus_2007_pleistocene citation",
        "kwak_2015 range",
        "boore_2011 note",
        "North Auckland",
        "Te Aro",
    ):
        assert shown in text, shown


def test_the_help_page_explains_the_downloads(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    assert "Downloads" in text
    assert "an empty cell means the value is not given" in text.lower()
    assert "<code>'=&gt;50</code>" in text


def test_the_dates_and_times_say_their_form():
    described = {field.name: field.description for field in fields.FIELDS}
    assert "YYYY-MM-DD" in described["investigation_date"]
    for name in ("source_created_at", "source_modified_at"):
        assert "UTC" in described[name], name
        assert "YYYY-MM-DDTHH:MM:SSZ" in described[name], name


def test_the_map_says_what_the_estimates_are(client: FlaskClient):
    text = client.get("/").get_data(as_text=True)
    assert (
        "Vs30 values are estimates from published correlations, not measurements."
        in text
    )
    assert "query_help#vs30-methods" in text


def test_the_help_page_says_which_tests_have_no_estimate(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    assert "Velocity profiles and dilatometer tests have no Vs30 estimate." in text


IMPROVED_GROUND = (
    "<p>Some velocity profiles and dilatometer tests may not be of natural "
    "ground. A velocity profile on a record that NZGD does not list as a "
    "sounding is most likely a crosshole test, and about half of these were "
    "measured in or beside improved ground, in trials of ground improvement; the "
    "file's comment on a few other tests speaks of ground improvement. The page "
    "of such a test says so above its table, and the hover text of its marker "
    "on the map ends with a caution. In the download of a velocity profile or a "
    "dilatometer test, <code>sounding_match</code> says how the test was given "
    "to its record (<code>matched</code>: its name agrees with the "
    "investigation's name; <code>only</code>: its name does not say, but no "
    "other sheet of its file has such a test; <code>unmatched</code>: its file "
    "holds other tests too, and does not say which is this investigation's), "
    'and <code>caution</code> is empty, "may be of improved ground", "may belong '
    'to another investigation" (an <code>unmatched</code> test), or both.</p>'
)


def test_the_help_page_says_which_tests_may_be_of_improved_ground(
    client: FlaskClient,
):
    text = " ".join(client.get("/query_help").get_data(as_text=True).split())
    # Beside the sentence on the estimates of these tests.
    no_estimate = "Velocity profiles and dilatometer tests have no Vs30 estimate.</p>"
    assert f"{no_estimate} {IMPROVED_GROUND}" in text


def test_the_help_page_shows_how_to_see_one_kind_of_test_alone(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    examples = text.index("<h2>Examples</h2>")
    for shown in (
        (
            "<code>test_kind == &#34;velocity_profile&#34;</code> - velocity "
            "profiles only, of S and P waves"
        ),
        "<code>type_prefix == &#34;VS&#34;</code> - velocity profiles of S waves only",
        "<code>type_prefix == &#34;DMT&#34;</code> - dilatometer tests only",
    ):
        assert shown in text[examples:], shown
    # Under the list of examples.
    sentence = (
        "The examples with <code>test_kind</code> and <code>type_prefix</code> show "
        "one kind of test alone, which helps where the map is crowded."
    )
    assert text.index("</ul>", examples) < text.index(sentence)
    assert text.index(sentence) < text.index("<h2>Syntax</h2>")


@pytest.mark.parametrize(
    ("example", "shown"),
    [
        (
            'test_kind == "velocity_profile"',
            "3 velocity profiles and 0 dilatometer tests.",
        ),
        ('type_prefix == "VS"', "2 velocity profiles and 0 dilatometer tests."),
        ('type_prefix == "DMT"', "0 velocity profiles and 2 dilatometer tests."),
    ],
)
def test_an_example_of_one_kind_shows_that_kind_alone_on_the_map(
    client: FlaskClient, example: str, shown: str
):
    text = client.get("/", query_string={"query": example}).get_data(as_text=True)
    assert "Showing 0 soundings and boreholes from 0 NZGD records" in text
    assert "Also shown, without a Vs30 estimate: " + shown in text


def test_the_help_page_gives_the_rule_of_a_missing_value(client: FlaskClient):
    text = client.get("/query_help").get_data(as_text=True)
    assert (
        "A comparison with a missing value is false, except <code>!=</code> and "
        "<code>not in</code>, which are true."
    ) in text


def test_the_help_page_prints_no_word_of_a_missing_value(client: FlaskClient):
    assert printed_missing_words(client.get("/query_help").get_data(as_text=True)) == []
