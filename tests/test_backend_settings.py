import csv
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.main import app
from engine import db


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_occupancy_import_skips_invalid_counts(tmp_path, monkeypatch, extension):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "occupancy.db")
    db.init_db()
    conn = db.get_conn()
    try:
        db.add_property(conn, "Cedar Place", units=40)
        property_id = db.list_properties(conn)[0]["id"]
        db.upsert_occupancy(conn, property_id, "2026-01", 32, 8)
    finally:
        conn.close()

    rows = [
        ("property", "month", "occupied_units", "vacant_units"),
        ("Cedar Place", "2026-01", None, 8),
        ("Cedar Place", "2026-02", 35, "unknown"),
        ("Cedar Place", "2026-03", 36.5, 3),
        ("Cedar Place", "2026-04", 36, -1),
        ("Cedar Place", "2026-05", 39, 2),
        ("Missing property", "2026-06", 30, 10),
        ("cedar place", "2026-07", 40.0, 0),
        ("Cedar Place", "2026-08", "36.00000000000000001", 4),
    ]
    if extension == "csv":
        csv_file = io.StringIO()
        csv.writer(csv_file).writerows(rows)
        content = csv_file.getvalue().encode()
    else:
        workbook = Workbook()
        for row in rows:
            workbook.active.append(row)
        excel_file = io.BytesIO()
        workbook.save(excel_file)
        content = excel_file.getvalue()

    client = TestClient(app)
    files = {"file": (f"occupancy.{extension}", content)}
    preview = client.post("/api/settings/occupancy/preview", files=files)
    assert preview.status_code == 200
    results = preview.json()
    assert [row["valid"] for row in results] == [False] * 6 + [True, False]
    assert [row["reason"] for row in results] == [
        "occupied_units must be a non-negative whole number",
        "vacant_units must be a non-negative whole number",
        "occupied_units must be a non-negative whole number",
        "vacant_units must be a non-negative whole number",
        "Occupied+vacant exceeds total units (40)",
        "Property name not found",
        None,
        "occupied_units must be a non-negative whole number",
    ]
    assert results[6]["occupied_units"] == 40
    assert results[6]["vacant_units"] == 0

    imported = client.post("/api/settings/occupancy/import", files=files)
    assert imported.status_code == 200
    assert imported.json() == {"imported": 1, "skipped": 7}
    occupancy = client.get(f"/api/properties/{property_id}/occupancy")
    assert occupancy.status_code == 200
    assert {(row["month"], row["occupied_units"], row["vacant_units"]) for row in occupancy.json()} == {
        ("2026-01", 32, 8),
        ("2026-07", 40, 0),
    }
