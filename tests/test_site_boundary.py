"""Verify the CAD sketch round trip against the same state read by Map and CAD."""
from copy import deepcopy

import pytest
from flask import Flask

from extensions import db
from models import Conversation, ConversationState
from models.projects import Project
from models.users import AppUser
from routes import viewer_selection as route


URL = "/v1/projects/prj_test/site-boundary"
STATE = "/v1/chats/test-chat/viewer/selection"


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(route.bp)
    with app.app_context():
        db.create_all()
        owner = AppUser(username="test", display_name="Test")
        db.session.add(owner)
        db.session.flush()
        uid = owner.id
        project = Project(name="Test", public_id="prj_test", owner_user_id=uid, conversation_id="test-chat")
        db.session.add(project)
        db.session.flush()
        db.session.add(Conversation(id="test-chat", project_id=str(project.id), owner_user_id=uid))
        db.session.commit()
        monkeypatch.setattr(route, "get_current_user_id_optional", lambda: uid)
        monkeypatch.setattr(route, "get_current_user_context", lambda **kw: {
            "user_id": uid, "authenticated": True, "persistent": True, "demo_mode": False})
        yield app.test_client()


def sketch():
    ring = [[7, 50], [7.0005, 50], [7.0006, 50.0003], [7, 50.0003], [7, 50]]
    parcel = {"parcelId": "site:boundary", "datasetId": "vectoplan-sketch",
              "geometry": {"type": "Polygon", "coordinates": [ring]},
              "properties": {"source": "sketch", "sketch": ring[:-1]}}
    return {"revision": 0, "selection": {"revision": 1, "projectPublicId": "prj_test",
                                        "parcels": [parcel], "parcelGridState": None}}


def test_boundary_survives_reload_and_workspace_writes(client):
    assert client.put(STATE, json={"mode": "2d", "last_2d_selection": [42]}).status_code == 200
    data = sketch()
    assert client.post(URL, json=data).json == {"ok": True, "persisted": True, "revision": 1}
    assert client.post(URL, json=data).status_code == 200
    assert client.put(STATE, json={"mode": "map"}).status_code == 200
    db.session.remove()
    state = client.get(STATE).json["selection"]
    assert state["last_map_selection"] == data["selection"]
    assert state["last_2d_selection"] == [42]
    changed = deepcopy(data)
    changed["selection"]["gridRotationDegrees"] = 20
    assert client.post(URL, json=changed).status_code == 409
    assert client.get(STATE).json["selection"]["last_map_selection"] == data["selection"]
    changed["revision"] = 1
    changed["selection"]["revision"] = 2
    assert client.post(URL, json=changed).status_code == 200
    assert client.get(STATE).json["selection"]["last_map_selection"] == changed["selection"]


def test_cannot_overwrite_cadastral_parcels(client):
    official = {"revision": 0, "parcels": [{"datasetId": "flurstuecke"}]}
    ConversationState.merge_patch("test-chat", {"last_map_selection": official})
    assert client.post(URL, json=sketch()).status_code == 409
    assert client.get(STATE).json["selection"]["last_map_selection"] == official


def test_boundary_requires_matching_project_closed_ring_and_write_access(client, monkeypatch):
    wrong = sketch()
    wrong["selection"]["projectPublicId"] = "prj_other"
    assert client.post(URL, json=wrong).status_code == 400
    invalid = sketch()
    invalid["selection"]["parcels"][0]["geometry"]["coordinates"][0].pop()
    assert client.post(URL, json=invalid).status_code == 400
    monkeypatch.setattr(route, "get_current_user_id_optional", lambda: 999)
    assert client.post(URL, json=sketch()).status_code == 403
    assert not ConversationState.query.count()
