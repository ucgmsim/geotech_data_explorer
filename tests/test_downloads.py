import sqlite3
from pathlib import Path

import pytest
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
