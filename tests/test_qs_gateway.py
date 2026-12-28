from pathlib import Path
from types import SimpleNamespace
import pytest
from flask import Flask, Response
from routes import projects_api as api
from services import qs_client


@pytest.fixture
def qs_project(monkeypatch):
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / "templates"))
    app.testing = True
    app.register_blueprint(api.bp)
    project = SimpleNamespace(archived_at=None,is_demo=False,public_id="p",name="Brücke")
    access = dict(can_view=True,can_edit=True,can_manage=False,role="editor")
    monkeypatch.setattr(api,"_require_persistent_context",lambda:None)
    monkeypatch.setattr(api,"resolve_project",lambda _:project)
    monkeypatch.setattr(api,"_current_user_id_optional",lambda:1)
    monkeypatch.setattr(api,"_current_auth_user_id",lambda:"user")
    monkeypatch.setattr(api,"_current_user_context_dict",lambda **kw:{})
    monkeypatch.setattr(api,"_require_project_permission_checked",lambda *a,**kw:True)
    monkeypatch.setattr(api,"serialize_project_permissions",lambda *a,**kw:access)
    monkeypatch.setattr(api,"_workspace_filecloud_grant",lambda *a:"temporary")
    monkeypatch.setattr(api,"_project_read_only",lambda *a:False)
    monkeypatch.setattr(api,"list_projects_result",lambda **kw:SimpleNamespace(ok=True,payload={"items":[project]}))
    return app.test_client(), project, access


def test_qs_gateway_only_real_project_members(monkeypatch, qs_project):
    client, project, access = qs_project
    calls = []
    def relay(project, **values):
        calls.append(values)
        return Response("ok")
    monkeypatch.setattr(qs_client,"call",relay)
    path = "/ui/project/p/qs"
    assert "/editor/project=p/qs?wiki=pcc" in client.get("/ui/qs?wiki=pcc").text
    assert client.get(path,headers={"Sec-Fetch-Dest":"document"}).location.endswith("/editor/project=p/qs")
    assert client.get(path).status_code==200 and calls[-1]["grant"] is None
    assert client.post(path,json={"manage":True}).status_code==200
    assert not calls[-1]["manage"] and calls[-1]["edit"] and calls[-1]["grant"]=="temporary"
    assert client.post(path,json={},headers={"Sec-Fetch-Site":"cross-site"}).status_code==400
    access.update(role="viewer",can_manage=True)
    assert client.post(path,json={}).status_code==200 and not calls[-1]["edit"] and not calls[-1]["manage"]
    access.update(role="guest")
    assert client.get(path).status_code==403
    project.is_demo=True
    assert client.get(path).status_code==404


@pytest.mark.parametrize("upstream", [False, True])
def test_qs_outage_shows_retry_in_frame_and_json_for_api(monkeypatch, qs_project, upstream):
    client, _, _ = qs_project
    monkeypatch.delenv("VECTOPLAN_QS_GATEWAY", raising=False)
    if upstream:
        monkeypatch.setattr(qs_client, "call", lambda *a, **kw: Response(
            '{"message":"internal"}', status=503, content_type="application/json"))
    path = "/ui/project/p/qs"
    frame = client.get(path, headers={"Sec-Fetch-Dest": "iframe"})
    assert frame.status_code == 503 and frame.mimetype == "text/html"
    assert "Qualitätssicherung" in frame.text and "Erneut laden" in frame.text
    assert "internal" not in frame.text and frame.cache_control.no_store
    assert client.get(path).is_json
    api_response = client.post(path, json={"action": "demand"})
    assert api_response.status_code == 503 and api_response.is_json
