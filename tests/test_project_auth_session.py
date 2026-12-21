from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

from routes.ui import projects
from services.auth_context import get_current_auth_context
from services.auth_context_client import AuthHttpResult, VectoplanAuthClient


def test_long_shared_cookie_header_keeps_the_session_and_separates_cache_entries():
    app = Flask(__name__)
    prefix = "first=" + "a" * 2800 + "; second=" + "b" * 1500
    cookie = prefix + "; jany_auth_session=test-only"
    client = VectoplanAuthClient(context_cache_seconds=0)

    def central_auth(method, url, headers, body):
        signed_in = headers["Cookie"] == cookie
        return AuthHttpResult(ok=True, status_code=200, payload={
            "ok": True, "authenticated": signed_in, "session_valid": signed_in,
            "auth_user_id": "test-subject" if signed_in else None,
            "user": {"id": "test-subject"} if signed_in else None,
            "can_demo": not signed_in,
        })

    with app.test_request_context("/", headers={"Cookie": cookie}), patch.object(
        client, "_request_with_requests", side_effect=central_auth,
    ) as upstream:
        assert client.context()["authenticated"]
        assert upstream.call_args.args[2]["Cookie"] == cookie
        guest = get_current_auth_context(client=client, incoming_headers={"Cookie": prefix})
        member = get_current_auth_context(client=client, incoming_headers={"Cookie": cookie})
        assert not guest.authenticated and member.authenticated
        assert upstream.call_count == 2

    # Exercise the same session through the actual project entry point, with
    # only the central service, the local user lookup and rendering replaced.
    linked_user = SimpleNamespace(id=42, auth_user_id="test-subject", is_active=True)
    with app.test_request_context("/?allow_embed=1", headers={"Cookie": cookie}), \
            patch.object(client, "_request_with_requests", side_effect=central_auth), \
            patch("services.auth_context.get_auth_context_client", return_value=client), \
            patch("services.current_user._load_existing_app_user_link", return_value=linked_user), \
            patch.object(projects, "_render_demo_shell_or_new") as demo, \
            patch.object(projects, "_render_project_shell") as shell:
        projects.project_root()
        demo.assert_not_called()
        shell.assert_called_once()
        assert projects._is_authenticated_context()
        assert projects._is_persistent_context()
        assert not projects._is_demo_context()


def test_guest_login_prompt_only_for_an_embedded_private_project():
    app = Flask(__name__)

    @app.get("/project=<project_id>")
    def page(project_id):
        return projects._auth_problem_html_response(
            title="Zugriff verweigert", message="Privat", status_code=403,
            reason="project_permission_denied" if project_id == "prj_blocked_12345" else "demo_mode_not_allowed",
        )

    with app.test_client() as client:
        url = "/project=prj_12345678"
        prompt = client.get(url + "?allow_embed=1&mode=lv")
        assert prompt.status_code == 403
        assert "vectoplan:project:login-required" in prompt.text
        assert "demo_mode_not_allowed" not in prompt.text
        assert "vectoplan:project:login-required" not in client.get(url).text
        assert "vectoplan:project:login-required" not in client.get("/project=demo_12345678?allow_embed=1").text
        denied = client.get("/project=prj_blocked_12345?allow_embed=1")
        assert denied.status_code == 403
        assert "project_permission_denied" in denied.text
        assert "vectoplan:project:login-required" not in denied.text
