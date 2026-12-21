from types import SimpleNamespace
import pytest
from flask import Flask, Response
from routes import projects_api as api
from services import mail_client

URL = "/ui/project/prj_test/mail"


@pytest.fixture
def gateway(monkeypatch):
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(api.bp)
    project = SimpleNamespace(archived_at=None,is_demo=False,auth_account_id="office",public_id="prj_test")
    access = dict(can_view=True, can_edit=True, role="editor")
    actor = dict(account_id="office", can_manage_account=True)
    calls = []

    def proxy(project, operation, **claims):
        calls.append((operation,claims))
        return Response("ok")

    monkeypatch.setattr(mail_client,"call",proxy)
    monkeypatch.setattr(api,"_require_persistent_context",lambda: None)
    monkeypatch.setattr(api,"resolve_project",lambda _:project)
    monkeypatch.setattr(api,"_current_user_id_optional",lambda:1)
    monkeypatch.setattr(api,"_current_auth_user_id",lambda:"user")
    monkeypatch.setattr(api,"_current_user_context_dict",lambda **kw:actor)
    monkeypatch.setattr(api,"serialize_project_permissions",lambda *a,**kw:access)
    monkeypatch.setattr(api,"_require_project_permission_checked",lambda *a,**kw:True)
    monkeypatch.setattr(api,"_workspace_filecloud_grant",lambda *a:"temporary")
    return app.test_client(),project,actor,access,calls


def test_project_and_organization_permissions_are_independent(gateway):
    client, project, actor, access, calls = gateway
    assert client.get(URL).status_code == 200
    assert calls[-1][1]["manage"] and calls[-1][1]["grant"] is None
    actor.update(account_id="another")
    assert client.post(URL,json={"action":"list","manage":True}).status_code == 200
    assert calls[-1][1]["grant"]=="temporary" and not calls[-1][1]["manage"]
    actor.update(account_id="office",can_manage_account=False)
    access.update(role="owner")
    assert client.get(URL).status_code == 200
    assert not calls[-1][1]["manage"]
    access.update(role="viewer",can_edit=False)
    assert client.post(URL,json={"action":"list"}).status_code==200
    assert not calls[-1][1]["edit"] and calls[-1][1]["grant"] is None


def test_no_public_demo_or_cross_site_access(gateway):
    client, project, actor, access, calls = gateway
    assert client.post(URL,json={},headers={"Sec-Fetch-Site":"cross-site"}).status_code==400
    assert client.post(URL,data="form").status_code==400
    access.update(role="public")
    assert client.get(URL).status_code == 403
    project.is_demo=True
    assert client.get(URL).status_code == 404
    assert not calls
