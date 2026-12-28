"""Exercise demo publication with the real model and isolated database."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from extensions import db
from models.projects import Project
from models.users import AppUser
from services import demo_publication as demo, project_service
from routes.ui import projects


def actor(first=True, **changes):
    values = dict(authenticated=True, can_persist=True, is_admin=True, user_id="owner",
                  user=SimpleNamespace(raw={"first_user_admin": first}))
    return SimpleNamespace(**{**values, **changes})


@pytest.fixture
def studio(monkeypatch):
    app = Flask(__name__, template_folder="../templates")
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
                      VECTOPLAN_CORE_INTERNAL_URL="http://core.test", VECTOPLAN_APP_CORE_SERVICE_API_KEY="fixture")
    db.init_app(app)
    app.register_blueprint(projects.bp)
    with app.app_context():
        db.create_all()
        user = AppUser(username="first", display_name="First")
        db.session.add(user)
        db.session.flush()
        project = Project(name="Werkstatt", public_id="prj_private_owner", owner_user_id=user.id,
                          auth_owner_user_id="owner", description="private", visibility="private",
                          service_refs={"core":{"core_project_id":"model-1"}})
        db.session.add(project)
        db.session.commit()
        monkeypatch.setattr(projects, "_current_user_payload", lambda **kw: {"demo_mode":True})
        monkeypatch.setattr(projects, "_is_demo_context", lambda *_: True)
        monkeypatch.setattr(projects, "_is_access_blocked_context", lambda *_: False)
        yield app, project


def test_owner_only(studio, monkeypatch):
    app, project = studio
    for context in (actor(False), actor("true"), actor(user_id="other"), actor(authenticated=False),
                    actor(is_admin=False), actor(can_persist=False)):
        monkeypatch.setattr(project_service, "get_platform_auth_context", lambda: context)
        with pytest.raises(project_service.PermissionDenied):
            project_service._authorize_demo_publication({"publish_demo":True}, "owner", project.owner_user_id, project)
    monkeypatch.setattr(project_service, "get_platform_auth_context", actor)
    assert project_service._authorize_demo_publication({"publish_demo":True}, "owner", project.owner_user_id, project)
    assert project_service._authorize_demo_publication({"publish_demo":True}, "owner", project.owner_user_id)
    with pytest.raises(project_service.PermissionDenied):
        project_service._authorize_demo_publication({"publish_demo":"false"}, "owner", project.owner_user_id, project)
    project.metadata_json = {"publish_demo":True}
    assert demo.published_projects() == []


def test_guest_gets_only_the_design(studio, monkeypatch):
    app, project = studio
    demo.set_publication(project, True)
    db.session.commit()
    assert demo.is_published(project)
    assert project.visibility == "private" and not project.is_demo
    slug = demo.published_projects()[0][1]
    with app.test_request_context("/"):
        html = projects._demo_workspace(SimpleNamespace(public_id="demo_visitor"), "2d").get_data(as_text=True)
        assert "Werkstatt" in html and slug in html and "prj_private_owner" not in html
        assert "projectPublishDemo" not in html and "notice-stream" not in html
        assert 'data-vp-project-sidebar' in html and f'href="/project={slug}?' in html
        assert 'id="reset"' not in html and 'id="message"' not in html
        assert 'class="vp-project-sidebar__actions"' not in html
    model = {"format":"vectoplan-cad-model/1","bodies":[]}
    fake = Mock()
    fake.return_value.json.return_value = {"ok":True,"model":model,"owner":"secret"}
    monkeypatch.setattr(demo.requests,"get",fake)
    url = f"/ui/demo/{slug}/model"
    client = app.test_client()
    response = client.get(url)
    assert response.json == {"model":model} and response.cache_control.no_store
    assert client.put(url,json={}).status_code == 405
    assert client.get("/ui/demo/prj_private_owner/model").status_code == 404
    assert fake.call_count == 1
    assert fake.call_args.args[0].endswith("/projects/model-1/cad-model")
    project.auth_owner_user_id = "another"
    db.session.commit()
    assert client.get(url).status_code == 404
    project.auth_owner_user_id = "owner"
    demo.set_publication(project, False)
    db.session.commit()
    assert client.get(url).status_code == 404
    assert not demo.is_published(project)


def test_guest_mail_has_only_a_page_and_no_delivery_route(studio, monkeypatch):
    from services import mail_client
    app, project = studio
    gateway = Mock(return_value="demo")
    monkeypatch.setattr(mail_client, "call", gateway)
    client = app.test_client()
    url = "/ui/demo/demo_pavillon/mail"
    assert client.get(url).status_code == 200
    assert client.post(url, json={"action": "send"}).status_code == 405
    assert client.get("/ui/demo/prj_private_owner/mail").status_code == 404
    monkeypatch.setattr(projects, "_is_demo_context", lambda *_: False)
    assert client.get(url).status_code == 403
    gateway.assert_called_once_with(None, "demo-page", name="Pavillon")


def test_publish_checkbox_for_the_first_owner_only(studio):
    app, project = studio
    project_data = {"project_role":"owner","access":{"role":"owner","can_edit":True,
                    "identity_consistent":True,"local_link_state":"linked","persistent":True}}
    with app.test_request_context("/"):
        from flask import render_template
        def render(ctx):
            return render_template("viewer/partials/project_visibility.html",project=project_data,
                 current_user={"authenticated":True},persistent=True,can_edit=True,can_mutate=True,
                 can_publish_demo=demo.may_publish(ctx,project),demo_published=True)
        assert 'id="projectPublishDemo"' in render(actor())
        assert 'id="projectPublishDemo"' not in render(actor(False))
        assert 'id="projectPublishDemo"' not in render(actor(user_id="other"))
