"""Private working inputs remain separate from versioned books and physical CAD."""
from test_planning import ROOT, workspace
from routes import projects_api as api


def test_draft_is_private_retriable_and_independent_of_fem(workspace, monkeypatch):
    client, state = workspace
    def opened():
        return client.post(ROOT+"open", json={}).get_json()
    initial = opened()
    data = dict(model=state.revision, version=0, draftVersion=0, token="alpha-1",
                changes={"W": {"bearing": 1, "thickness": 175}}, transfer=True,
                positions={"E": {"version": 0, "fields": {"height": 210}}})
    for _ in range(2):
        assert client.post(ROOT+"bookdraft", json=data).get_json()["version"] == 1
    assert opened()["inputs"] == []
    book = opened()["book"]
    assert book["version"] == 0 and not book["changes"]
    assert book["draft"]["transfer"] and book["draft"]["changes"] == data["changes"]
    assert client.post(ROOT+"bookdraft", json=dict(data, token="lost")).status_code == 409
    assert client.post(ROOT+"bookdraft", json=dict(data, draftVersion=1, version=3)).status_code == 409
    assert client.post(ROOT+"bookdraft", json=dict(data, draftVersion=1, changes={}, token="new")).status_code == 200
    assert opened()["book"]["draftVersion"] == 2
    state.revision = "3|other"
    assert client.post(ROOT+"bookdraft", json=dict(data, draftVersion=2)).status_code == 409
    state.role = "viewer"
    assert "draft" not in opened()["book"]
    assert client.post(ROOT+"bookdraft", json=data).status_code == 403
    state.role = "owner"
    monkeypatch.setattr(api, "_current_user_id_optional", lambda: 999)
    assert "draft" not in opened()["book"]
    assert initial["draftKey"] != opened()["draftKey"]
