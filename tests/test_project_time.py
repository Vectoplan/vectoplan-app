from datetime import datetime
from uuid import uuid4

import pytest
from flask import Flask

from extensions import db
from models.projects import Project
from models.users import AppUser
from routes import projects_api
from services import project_time, project_service


@pytest.fixture
def clock(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(projects_api.bp)
    with app.app_context():
        db.create_all()
        alice = AppUser(username="alice", display_name="Alice")
        bob = AppUser(username="bob", display_name="Bob")
        db.session.add_all([alice, bob])
        db.session.flush()
        projects = {name: Project(name=name, public_id=name, owner_user_id=alice.id,
                                  city="München", created_at=datetime(2026, 12, 1))
                    for name in ("Haus A", "Haus B")}
        db.session.add_all(projects.values())
        db.session.commit()
        user = {"uid": alice.id, "role": "owner"}
        monkeypatch.setattr(projects_api, "_require_persistent_context", lambda: None)
        monkeypatch.setattr(projects_api, "_current_user_id_optional", lambda: user["uid"])
        monkeypatch.setattr(projects_api, "_is_demo_mode", lambda: False)
        monkeypatch.setattr(projects_api, "resolve_project", projects.get)
        monkeypatch.setattr(projects_api, "_require_project_permission_checked", lambda *args: True)
        monkeypatch.setattr(projects_api, "serialize_project_permissions", lambda *a, **k: dict(
            role=user["role"], can_edit=user["role"] != "viewer",
            can_manage_settings=user["role"] == "owner", can_view_settings=user["role"] == "owner"))
        now = datetime(2026, 12, 13, 0, 0, 15, tzinfo=project_time.BERLIN)
        monkeypatch.setattr(project_time, "timestamp", now.timestamp)
        yield app.test_client(), user, bob.id, int(now.timestamp()), projects


URL = "/v1/projects/Haus%20A/times"


def test_midnight_and_overlapping_tabs(clock):
    client, user, bob, now, projects = clock
    pulse = dict(kind="activity", start=now-30, end=now-5, workspace="2d")
    assert client.post(URL, json=pulse).json["added"] == 25
    assert client.post(URL, json=pulse).json["added"] == 0
    assert client.post(URL.replace("20A", "20B"), json=pulse).json["added"] == 0
    pulse.update(end=now, workspace="3d")
    assert client.post(URL, json=pulse).json["added"] == 5
    rows = client.get(URL).json["entries"]
    assert {(r["date"], r["area"], r["seconds"]) for r in rows} == {
        ("2026-12-12", "Planung", 15), ("2026-12-13", "Planung", 15)}
    assert client.post(URL, json={**pulse, "end":now+300}).status_code == 422
    user.update(uid=bob, role="editor")
    assert client.get(URL).json["entries"] == []
    assert client.post(URL, json=pulse).json["added"] == 30
    assert client.get(URL).json["entries"][0]["person"] == "Bob"


def test_manual_export_and_permissions(clock):
    client, user, bob, now, projects = clock
    booking = dict(kind="manual", date="2025-03-20", minutes=90, workspace="office",
                   note=" =SUM(1;2)", requestId=str(uuid4()))
    assert client.post(URL, json=booking).status_code == 200
    assert client.post(URL, json=booking).status_code == 200
    entry, = client.get(URL).json["entries"]
    assert entry["seconds"] == 5400
    assert client.get(URL+"?from=2025-03-21").json["entries"] == []
    assert client.get(URL+"?from=2025-03-21&to=2025-03-20").status_code == 422
    csv = client.get(URL + ".csv").data.decode("utf-8-sig")
    assert "26AN-001-Haus A, München" in csv
    assert "'=SUM(1;2)" in csv and "01:30:00;1,5000" in csv
    assert client.post(URL, json={**booking, "minutes":-1}).status_code == 422
    target = URL + "/" + str(entry["removableId"])
    original_uid = user["uid"]
    user.update(uid=bob, role="editor")
    assert client.delete(target, json={}).status_code == 404
    assert "Alice" not in client.get(URL+".csv").text
    user.update(role="viewer")
    assert client.get(URL).status_code == 403
    assert client.post(URL, json=booking).status_code == 403
    user.update(uid=original_uid, role="owner")
    assert client.delete(target, json={}).status_code == 200
    assert client.get(URL).json["entries"] == []


def test_daily_title_stays_on_new_intervals_and_export(clock):
    client, user, bob, now, projects = clock
    pulse = dict(kind="activity", start=now-13, end=now-8, workspace="2d")
    client.post(URL, json=pulse)
    client.post(URL, json={**pulse, "workspace":"3d", "start":now-8, "end":now-5})
    row, = client.get(URL).json["entries"]
    assert row["seconds"] == 8 and row["area"] == "Planung"
    report = client.get(URL+".csv").text
    assert report.count(";Planung;") == 1
    assert all(text not in report for text in ("CAD", "3D", "Erfassung", "Automatisch", "Manuell", "Bereich"))
    title = dict(kind="title", entryId=row["editableId"], note="Entwurfsplanung")
    assert client.post(URL, json={**title, "note":"x"*301}).status_code == 422
    assert client.post(URL.replace("20A", "20B"), json=title).status_code == 404
    assert client.post(URL, json=title).status_code == 200
    client.post(URL, json={**pulse, "workspace":"map", "start":now-5, "end":now})
    updated, = client.get(URL).json["entries"]
    assert updated["seconds"] == 13 and updated["note"] == title["note"]
    assert ";Entwurfsplanung;00:00:13;" in client.get(URL+".csv").text
    assert client.post(URL, json={**title, "note":""}).status_code == 200
    assert ";Planung;" in client.get(URL+".csv").text
    user.update(uid=bob, role="editor")
    assert client.post(URL, json=title).status_code == 404


def test_manual_default_and_free_text(clock):
    client = clock[0]
    booking = dict(kind="manual", date="2025-03-20", minutes=50, requestId=str(uuid4()))
    assert client.post(URL, json=booking).status_code == 200
    row, = client.get(URL).json["entries"]
    assert row["area"] == "Planung" and row["editableId"] == row["removableId"]
    assert client.post(URL, json=dict(kind="title", entryId=row["editableId"], note="Ortsbegehung")).status_code == 200
    assert ";Ortsbegehung;00:50:00;" in client.get(URL+".csv").text


def test_numbered_cost_center_and_munich_default(clock, monkeypatch):
    project = clock[-1]["Haus A"]
    project.settings = {"cost_center":"KST-ALT"}
    assert project_service._ensure_project_cost_center(project) == "26AN-001-Haus A, München"
    assert project.settings["previous_cost_center"] == "KST-ALT"
    project.name, project.city = "Umbau", "Ulm"
    assert project_service._project_cost_center(project) == "26AN-001-Umbau, Ulm"
    monkeypatch.setattr(project_service, "_mapbox_geocoding_enabled", lambda: True)
    candidates = [dict(label=label, longitude=13, latitude=52) for label in ("A","B")]
    monkeypatch.setattr(project_service, "mapbox_geocode_address",
                        lambda **kw: dict(result=candidates[0], results=candidates))
    for address in ("", "nicht eindeutig"):
        data = project_service._normalize_project_payload({"name":"Bau", "address_text":address})
        result = project_service._enrich_project_payload_with_mapbox(data)
        assert result["setup_status"] == "configured"
        assert result["latitude"] == 48.137154 and result["longitude"] == 11.576124
        assert result["city"] == "München" and result["street"] == "Marienplatz"
    unchanged = {"__present":{"name"}, "name":"Test"}
    assert "latitude" not in project_service._enrich_project_payload_with_mapbox(unchanged, existing_project=project)
