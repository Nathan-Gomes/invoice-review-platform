import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine import db


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test_backend.db")
    db.init_db()

    from fastapi.testclient import TestClient

    from backend.main import app

    return TestClient(app, raise_server_exceptions=False)


def test_updating_unknown_action_returns_not_found(client):
    response = client.patch(
        "/api/actions/999",
        json={"status": "Resolved", "notes": "No matching action"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Action not found"


def test_creating_action_for_unknown_finding_returns_not_found(client):
    response = client.post(
        "/api/findings/999/actions",
        json={"action_taken": "Schedule inspection"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Finding not found"


def test_creating_action_uses_finding_id_from_path(client):
    conn = db.get_conn()
    db.add_property(conn, "Cedar Place", units=40)
    property_id = db.list_properties(conn)[0]["id"]
    finding_id = db.insert_finding(
        conn,
        property_id,
        "Water",
        "Usage exceeded the baseline",
        "Three sustained months",
        250.0,
        "Inspect fixtures",
    )
    conn.close()

    response = client.post(
        f"/api/findings/{finding_id}/actions",
        json={"action_taken": "Schedule inspection", "owner": "Nathan"},
    )

    assert response.status_code == 200
    assert response.json()["finding_id"] == finding_id
    assert response.json()["owner"] == "Nathan"


def test_updating_existing_action_still_returns_updated_record(client):
    conn = db.get_conn()
    db.add_property(conn, "Cedar Place", units=40)
    property_id = db.list_properties(conn)[0]["id"]
    finding_id = db.insert_finding(
        conn,
        property_id,
        "Water",
        "Usage exceeded the baseline",
        "Three sustained months",
        250.0,
        "Inspect fixtures",
    )
    action_id = db.insert_action(conn, finding_id, "Schedule inspection")
    conn.close()

    response = client.patch(
        f"/api/actions/{action_id}",
        json={
            "status": "Resolved",
            "notes": "Inspection completed",
            "owner": "Nathan",
            "due_date": "2026-11-30",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "Resolved"
    assert body["notes"] == "Inspection completed"
    assert body["owner"] == "Nathan"
    assert body["due_date"] == "2026-11-30"
