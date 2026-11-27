from fastapi.testclient import TestClient

from backend.main import app
from engine import db


def test_markdown_report_preserves_table_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "report.db")
    db.init_db()
    conn = db.get_conn()
    try:
        db.add_property(conn, "Cedar | East", units=40)
        property_id = db.list_properties(conn)[0]["id"]
        db.insert_finding(
            conn,
            property_id,
            "Water",
            r"Compare meter A\B | C",
            "First reading\r\nSecond reading",
            250.0,
            "Inspect fixtures",
        )
    finally:
        conn.close()

    response = TestClient(app).get("/api/settings/report", params={"fmt": "md"})

    assert response.status_code == 200
    assert response.headers["content-disposition"] == "attachment; filename=monthly_action_report.md"
    assert response.text.splitlines()[4:] == [
        "| Cedar &#124; East | Compare meter A&#92;B &#124; C | First reading Second reading | "
        "$250 | Inspect fixtures | Medium | New |"
    ]
