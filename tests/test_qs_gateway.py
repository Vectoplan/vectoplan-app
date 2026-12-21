from pathlib import Path
from types import SimpleNamespace
from flask import Flask, Response
from routes import projects_api as api
from services import qs_client


def test_qs_gateway_only_real_project_members(monkeypatch):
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
    calls = []
    def relay(project, **values):
        calls.append(values)
        return Response("ok")
    monkeypatch.setattr(qs_client,"call",relay)
    client = app.test_client()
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
