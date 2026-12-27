from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from services.workspace_embed_service import WORKSPACE_CAD2D, WORKSPACE_EDITOR3D, build_workspace_embed_result


def _project(*, include_core: bool = True) -> dict:
    service_refs = {
        "chunk": {
            "status": "ready",
            "chunk_project_id": "chunk-1",
            "chunk_world_id": "world-1",
        }
    }
    if include_core:
        service_refs["core"] = {
            "status": "ready",
            "core_project_id": "core-1",
        }
    return {
        "public_id": "prj-cad-1",
        "chunk_project_id": "chunk-1",
        "chunk_world_id": "world-1",
        "chunk_status": "ready",
        "chunk_ready": True,
        "chunk_provisioning_status": "ready",
        "service_refs": service_refs,
        "access": {"role": "owner", "can_view": True},
    }


def test_cad_embed_forwards_core_reference_without_chunk_coordinates() -> None:
    result = build_workspace_embed_result(
        WORKSPACE_CAD2D,
        project_payload=_project(),
        current_user={"authenticated": True, "persistent": True},
        extra_params={"core_project_id": "untrusted", "token": "must-not-leak"},
    )

    assert result.ok is True
    query = parse_qs(urlsplit(result.url).query)
    assert query["core_project_id"] == ["core-1"]
    assert query["project_public_id"] == ["prj-cad-1"]
    assert query["workspace"] == ["cad2d"]
    assert "chunk_project_id" not in query
    assert "chunk_world_id" not in query
    assert "token" not in query


def test_cad_embed_forwards_the_project_position_without_parcels() -> None:
    result = build_workspace_embed_result(
        WORKSPACE_CAD2D,
        project_payload={**_project(), "latitude": 48.137154, "longitude": 11.576124},
        current_user={"authenticated": True, "persistent": True},
    )
    query = parse_qs(urlsplit(result.url).query)
    assert query["lon"] == ["11.576124"]
    assert query["lat"] == ["48.137154"]


def test_cad_embed_requires_a_ready_core_reference() -> None:
    result = build_workspace_embed_result(
        WORKSPACE_CAD2D,
        project_payload=_project(include_core=False),
        current_user={"authenticated": True, "persistent": True},
    )

    assert result.ok is False
    assert result.code == "core_project_not_ready"
    assert result.status_code == 409


def test_core_id_alone_does_not_make_a_new_project_ready_for_cad_projection() -> None:
    payload = {
        "public_id": "prj_new_12345678",
        "access": {"role": "owner", "can_view": True},
        "service_refs": {
            "core": {"status": "ready", "core_project_id": "core-new"},
            "chunk": {"status": "pending"},
        },
    }
    user = {"authenticated": True, "persistent": True}
    cad = build_workspace_embed_result(WORKSPACE_CAD2D, project_payload=payload, current_user=user)
    assert not cad.ok and cad.code == "chunk_not_ready"
    editor = build_workspace_embed_result(WORKSPACE_EDITOR3D, project_payload=payload, current_user=user)
    assert not editor.ok and editor.code == "chunk_not_ready"
    denied = build_workspace_embed_result(
        WORKSPACE_CAD2D, project_payload={**payload, "access": {"can_view": False}}, current_user=user,
    )
    assert not denied.ok
