from urllib.parse import urlsplit, parse_qs
from hashlib import sha256
import hmac

from services.workspace_embed_service import WORKSPACE_CAD2D, build_workspace_embed_result


def test_model_ticket_is_project_bound_and_not_in_query(monkeypatch):
    monkeypatch.setenv("VECTOPLAN_APP_CORE_SERVICE_API_KEY", "test-model")
    result = build_workspace_embed_result(
        WORKSPACE_CAD2D,
        project_payload={"public_id": "prj-cad-1", "chunk_status": "ready", "chunk_ready": True, "service_refs": {
            "chunk": {"status": "ready", "chunk_project_id": "chunk-1", "chunk_world_id": "world-1"},
            "core": {"status": "ready", "core_project_id": "core-1"}},
            "access": {"role": "owner", "can_view": True, "can_edit": True}},
        current_user={"authenticated": True, "persistent": True},
    )
    assert result.ok
    url = urlsplit(result.url)
    assert "cad_access" not in url.query and "test-model" not in result.url
    grants = parse_qs(url.fragment)
    assert "recipe_access" not in url.query
    mode, expires, signature = grants["cad_access"][0].split(".")
    scope, project, scope_mode, expiry, proof = grants["recipe_access"][0].split(".")
    assert (project, scope_mode, expiry) == ("core-1", mode, expires)
    assert proof == hmac.digest(b"test-model", f"cad-recipes-v1:{scope}.{project}.{mode}.{expires}".encode(), "sha256").hex()
    assert scope == sha256(b"vectoplan-recipes-v1:project:core-1").hexdigest()
    assert mode == "rw"
    assert signature == hmac.digest(b"test-model", f"cad-model-v1:core-1:rw:{expires}".encode(), "sha256").hex()

import pytest


@pytest.mark.parametrize("role,allowed,expected", [("owner", True, "rw"), ("owner", False, "ro"), ("viewer", False, "ro")])
def test_editor_grant_matches_signed_project_permissions(monkeypatch, role, allowed, expected):
    from services.workspace_embed_service import WORKSPACE_EDITOR3D
    from urllib.parse import parse_qs
    import base64
    import json
    monkeypatch.setenv("VECTOPLAN_APP_CORE_SERVICE_API_KEY", "test-model")
    monkeypatch.setenv("VECTOPLAN_EDITOR_ACCESS_TICKET_SECRET", "test-editor-secret" * 3)
    result = build_workspace_embed_result(
        WORKSPACE_EDITOR3D,
        project_payload={"public_id": "prj-1", "chunk_status": "ready", "chunk_ready": True,
            "chunk_access_sync_status": "ready", "service_refs": {
                "chunk": {"status": "ready", "chunk_project_id": "chunk-1", "chunk_world_id": "world-1",
                          "chunk_access_sync_status": "ready"},
                "core": {"status": "ready", "core_project_id": "core-1"}},
            "access": {"role": role, "can_view": True, "can_edit": role=="owner", "can_command": allowed}},
        current_user={"authenticated": True, "persistent": True, "auth_user_id": "usr_test"},
        include_chunk_hints=True,
    )
    assert result.ok
    url = urlsplit(result.url)
    ticket = parse_qs(url.query)["vp_access_ticket"][0].split(".")[0]
    assert json.loads(base64.urlsafe_b64decode(ticket+"=="))["core_project_id"] == "core-1"
    assert "cad_access" not in url.query
    grants = parse_qs(url.fragment)
    assert "recipe_access" not in url.query
    mode, expires, signature = grants["cad_access"][0].split(".")
    scope, project, scope_mode, expiry, proof = grants["recipe_access"][0].split(".")
    assert (project, scope_mode, expiry) == ("core-1", mode, expires)
    assert proof == hmac.digest(b"test-model", f"cad-recipes-v1:{scope}.{project}.{mode}.{expires}".encode(), "sha256").hex()
    assert scope == sha256(b"vectoplan-recipes-v1:user:usr_test").hexdigest()
    assert mode == expected
    assert signature == hmac.digest(b"test-model", f"cad-model-v1:core-1:{expected}:{expires}".encode(), "sha256").hex()
