import sqlite3
from pathlib import Path

import pytest
from builders import give_cautions_of_improved_ground
from flask.testing import FlaskClient
from werkzeug.test import TestResponse


def lines(response: TestResponse) -> list[str]:
    return response.get_data(as_text=True).splitlines()


def test_the_readings_of_a_sounding(client: FlaskClient):
    response = client.get("/record/1001/cpt/20000001/readings.csv")
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert "filename=CPT_1001_cpt_20000001_readings.csv" in response.headers[
        "Content-Disposition"
    ].replace('"', "")
    assert (
        lines(response)[0] == "nzgd_id,cpt_id,source_file,depth_m,qc_mpa,fs_mpa,u2_mpa"
    )
    assert lines(response)[1] == "1001,20000001,CPT_1001_a.xlsx,0.02,1.0,0.01,0.001"
    assert len(lines(response)) == 4


def test_empty_cells_stay_empty(client: FlaskClient):
    rows = lines(client.get("/record/1001/cpt/20000002/readings.csv"))
    assert rows[1] == "1001,20000002,CPT_1001_b.xlsx,0.02,1.0,0.01,"
    text = "\n".join(rows + lines(client.get("/record/1003/cpt/20000003/readings.csv")))
    assert "nan" not in text.lower() and "none" not in text.lower()


def test_the_spt_tests_of_a_borehole(client: FlaskClient):
    rows = lines(client.get("/record/1002/borehole/30000001/spt_tests.csv"))
    assert rows[0] == (
        "nzgd_id,borehole_id,spt_source_file,depth_m,n_value,refusal,main_drive_blows,"
        "main_drive_penetration_mm,main_as_written,nval_as_written,reported_as_written,hammer_efficiency_percent"
    )
    assert rows[1] == "1002,30000001,BH_1002.ags,1.5,12,,,,12,,,"
    assert (
        rows[2] == "1002,30000001,BH_1002.ags,3.0,,in the main drive,50,75.0,50/75mm,,,"
    )
    assert rows[3].endswith(",5/6//7/7/8/8,")


def test_the_soil_layers_of_a_borehole(client: FlaskClient):
    rows = lines(client.get("/record/1002/borehole/30000001/soil_layers.csv"))
    assert (
        rows[0]
        == "nzgd_id,borehole_id,soil_source_file,layer_number,top_depth_m,bottom_depth_m,soil_types,thickness_m"
    )
    assert rows[1:] == [
        "1002,30000001,BH_1002.ags,1,0.0,2.0,sand + silt,2.0",
        "1002,30000001,BH_1002.ags,2,2.0,,gravel,",
    ]


def test_a_borehole_without_tests_gives_the_header_alone(client: FlaskClient):
    assert len(lines(client.get("/record/1004/borehole/30000002/spt_tests.csv"))) == 1


@pytest.mark.parametrize(
    "path",
    [
        "/record/1002/cpt/20000001/readings.csv",  # a sounding of another record
        "/record/1001/borehole/30000001/spt_tests.csv",  # a borehole of another record
        "/record/1005/cpt/20000001/readings.csv",  # a merged record
        "/record/1001/cpt/20009999/readings.csv",
        "/record/9999/cpt/20000001/readings.csv",
        "/record/1001/cpt/99999999999999999999999/readings.csv",
        "/record/1001/cpt/020000001/readings.csv",  # a leading zero
        "/record/1001/borehole/30000001/soil_layers.csv",
        "/record/1002/borehole/30000002/soil_layers.csv",
        # a velocity profile and a dilatometer test of another record
        "/record/1001/velocity_profile/40000002/readings.csv",
        "/record/1001/dilatometer/50000001/readings.csv",
        "/record/1007/velocity_profile/40009999/readings.csv",
        "/record/1007/dilatometer/50009999/readings.csv",
        "/record/9999/velocity_profile/40000001/readings.csv",
        "/record/9999/dilatometer/50000001/readings.csv",
        # a merged record
        "/record/1005/velocity_profile/40000001/readings.csv",
        "/record/1005/dilatometer/50000001/readings.csv",
    ],
)
def test_a_test_of_another_record_is_not_found(client: FlaskClient, path: str):
    assert client.get(path).status_code == 404


def test_no_download_holds_text_that_is_never_shown(client: FlaskClient):
    text = client.get("/record/1001/cpt/20000001/readings.csv").get_data(as_text=True)
    assert "Example Street" not in text


def test_the_page_links_to_its_downloads(client: FlaskClient):
    assert "/record/1001/cpt/20000001/readings.csv" in client.get(
        "/record/1001"
    ).get_data(as_text=True)
    text = client.get("/record/1004").get_data(as_text=True)
    assert "soil_layers.csv" in text and "spt_tests.csv" not in text


def test_text_that_a_spreadsheet_would_run_is_quoted(
    client: FlaskClient, data_dir: Path
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "UPDATE spt_test SET main_as_written = '=1+1' WHERE borehole_id = 30000001"
            " AND test_number = 1"
        )
    rows = lines(client.get("/record/1002/borehole/30000001/spt_tests.csv"))
    assert rows[1] == "1002,30000001,BH_1002.ags,1.5,12,,,,'=1+1,,,"


def test_a_negative_number_is_not_quoted(client: FlaskClient, data_dir: Path):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute("UPDATE cpt_reading SET fs_mpa = -1.5 WHERE cpt_id = 20000001")
    rows = lines(client.get("/record/1001/cpt/20000001/readings.csv"))
    assert ",-1.5," in rows[1] and "'" not in rows[1]


def test_the_readings_of_a_velocity_profile(client: FlaskClient):
    response = client.get("/record/1001/velocity_profile/40000001/readings.csv")
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert "filename=CPT_1001_velocity_profile_40000001_readings.csv" in (
        response.headers["Content-Disposition"].replace('"', "")
    )
    assert lines(response) == [
        (
            "nzgd_id,velocity_profile_id,source_file,wave_type,sounding_match,"
            "caution,top_depth_m,bottom_depth_m,depth_m,velocity_m_per_s,"
            "lower_bound_m_per_s,upper_bound_m_per_s"
        ),
        "1001,40000001,CPT_1001_a.xlsx,S,matched,,0.0,5.0,,150.0,,",
        "1001,40000001,CPT_1001_a.xlsx,S,matched,,5.0,10.0,,200.0,,",
        "1001,40000001,CPT_1001_a.xlsx,S,matched,,12.0,15.0,,260.0,,",
    ]
    rows = lines(client.get("/record/1007/velocity_profile/40000002/readings.csv"))
    assert rows[1] == "1007,40000002,DMT_1007.xlsx,S,only,,,,1.0,120.0,110.0,135.0"
    rows = lines(client.get("/record/1007/velocity_profile/40000003/readings.csv"))
    assert rows[1].startswith(
        "1007,40000003,DMT_1007 <b>.xlsx,P,unmatched,"
        "may belong to another investigation,,,1.0,"
    )


def test_the_readings_of_a_dilatometer_test(client: FlaskClient):
    response = client.get("/record/1007/dilatometer/50000001/readings.csv")
    assert response.status_code == 200 and response.mimetype == "text/csv"
    assert "filename=DMT_1007_dilatometer_50000001_readings.csv" in (
        response.headers["Content-Disposition"].replace('"', "")
    )
    assert lines(response) == [
        (
            "nzgd_id,dilatometer_id,source_file,sounding_match,caution,depth_m,"
            "a_kpa,b_kpa,c_kpa,p0_kpa,p1_kpa,p2_kpa"
        ),
        "1007,50000001,DMT_1007.xlsx,only,,1.0,100.0,200.0,,105.0,190.0,",
        "1007,50000001,DMT_1007.xlsx,only,,2.0,120.0,240.0,,126.0,,",
    ]
    rows = lines(client.get("/record/1007/dilatometer/50000002/readings.csv"))
    assert rows[1] == (
        "1007,50000002,DMT_1007_b.xlsx,unmatched,"
        "may belong to another investigation,1.5,,,,80.0,150.0,"
    )


def test_a_test_without_readings_gives_the_header_alone(
    client: FlaskClient, data_dir: Path
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "DELETE FROM velocity_reading WHERE velocity_profile_id = 40000003"
        )
        conn.execute("DELETE FROM dilatometer_reading WHERE dilatometer_id = 50000002")
    for path in (
        "/record/1007/velocity_profile/40000003/readings.csv",
        "/record/1007/dilatometer/50000002/readings.csv",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert len(lines(response)) == 1, path
        assert lines(response)[0].startswith("nzgd_id,"), path


def test_the_file_name_of_a_velocity_profile_is_quoted_against_formulas(
    client: FlaskClient, data_dir: Path
):
    with sqlite3.connect(data_dir / "curated.db") as conn:
        conn.execute(
            "UPDATE velocity_profile SET source_file = '=1+1.xlsx' "
            "WHERE velocity_profile_id = 40000002"
        )
        conn.execute(
            "UPDATE dilatometer SET source_file = '@x.xlsx' "
            "WHERE dilatometer_id = 50000001"
        )
    rows = lines(client.get("/record/1007/velocity_profile/40000002/readings.csv"))
    assert rows[1].startswith("1007,40000002,'=1+1.xlsx,")
    rows = lines(client.get("/record/1007/dilatometer/50000001/readings.csv"))
    assert rows[1].startswith("1007,50000001,'@x.xlsx,")


@pytest.mark.parametrize(
    ("path", "caution"),
    [
        (
            "/record/1002/velocity_profile/40000001/readings.csv",
            "matched,may be of improved ground,",
        ),
        (
            "/record/1007/velocity_profile/40000002/readings.csv",
            "only,may be of improved ground,",
        ),
        (
            "/record/1006/velocity_profile/40000003/readings.csv",
            "unmatched,may be of improved ground; may belong to another investigation,",
        ),
        (
            "/record/1007/dilatometer/50000001/readings.csv",
            "only,may be of improved ground,",
        ),
        (
            "/record/1007/dilatometer/50000002/readings.csv",
            "unmatched,may belong to another investigation,",
        ),
    ],
)
def test_the_caution_of_a_test_travels_with_its_readings(
    client: FlaskClient, data_dir: Path, path: str, caution: str
):
    give_cautions_of_improved_ground(data_dir)
    header, *rows = lines(client.get(path))
    assert ",sounding_match,caution," in header
    assert rows and all(caution in row for row in rows), rows
    assert all("HIDDENVSCOMMENT" not in row for row in rows)
