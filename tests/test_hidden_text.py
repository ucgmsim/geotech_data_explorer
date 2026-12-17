"""No text that is never shown reaches a page or a download.

The made-up data holds a marker of ``builders.NEVER_SHOWN`` in every column
whose text the app must never show (see test_builders.py). This test asks for
every page and every download of the made-up data and looks for each marker.
"""

from builders import (
    BOREHOLES,
    CPTS,
    DILATOMETERS,
    NEVER_SHOWN,
    RECORDS,
    VELOCITY_PROFILES,
)
from flask.testing import FlaskClient
from plotly_escapes import undo_plotly_escapes

# What the file of the SPT tests writes, which is shown in their download
# alone. The third such text, main_as_written "12", cannot be told from a number.
AS_WRITTEN = ("50/75mm", "5/6//7/7/8/8")
SPT_DOWNLOAD = "/record/1002/borehole/30000001/spt_tests.csv"


def _addresses() -> list[str]:
    """Give the map, the help page, every record page and every download.

    The downloads are those of the soundings, the boreholes, the velocity
    profiles and the dilatometer tests.
    """
    nzgd_id_of = {record_id: nzgd_id for record_id, nzgd_id, *_ in RECORDS}
    addresses = ["/", "/query_help"]
    addresses += [f"/record/{nzgd_id}" for nzgd_id in nzgd_id_of.values()]
    for cpt in CPTS:
        record = f"/record/{nzgd_id_of[cpt['record_id']]}"
        addresses.append(f"{record}/cpt/{cpt['cpt_id']}/readings.csv")
    for borehole in BOREHOLES:
        record = f"/record/{nzgd_id_of[borehole['record_id']]}"
        for download in ("spt_tests.csv", "soil_layers.csv"):
            addresses.append(f"{record}/borehole/{borehole['borehole_id']}/{download}")
    for profile in VELOCITY_PROFILES:
        record = f"/record/{nzgd_id_of[profile['record_id']]}"
        addresses.append(
            f"{record}/velocity_profile/{profile['velocity_profile_id']}/readings.csv"
        )
    for test in DILATOMETERS:
        record = f"/record/{nzgd_id_of[test['record_id']]}"
        addresses.append(f"{record}/dilatometer/{test['dilatometer_id']}/readings.csv")
    return addresses


def test_no_hidden_text_is_shown_and_what_the_file_writes_is_only_downloaded(
    client: FlaskClient,
):
    addresses = _addresses()
    assert SPT_DOWNLOAD in addresses
    for address in addresses:
        response = client.get(address)
        # A merged record leads to the record that holds its tests.
        assert response.status_code in (200, 301), address
        # The figures write some characters as JSON escapes; read them back.
        text = undo_plotly_escapes(response.get_data(as_text=True))
        for marker in NEVER_SHOWN:
            assert marker not in text, (address, marker)
        for written in AS_WRITTEN:
            assert (written in text) == (address == SPT_DOWNLOAD), (address, written)
