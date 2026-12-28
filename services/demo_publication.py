"""Publish only the authored design. Never issue an owner or Core capability to guests."""
import secrets
from urllib.parse import quote

import requests
from flask import current_app
from sqlalchemy import select

from extensions import db
from models.projects import Project, demo_publications as releases


def may_publish(context, project=None, actor=None):
    if not context or not context.authenticated or not context.can_persist or not context.is_admin:
        return False
    identity = context.user_id
    if not identity or context.user.raw.get("first_user_admin") is not True:
        return False
    if actor is not None and actor != identity:
        return False
    return project is None or (
        not project.is_demo and project.auth_owner_user_id == identity
        and not project.is_archived and project.deleted_at is None
    )


def is_published(project):
    return bool(db.session.scalar(select(releases.c.slug).where(
        releases.c.project_id == project.id, releases.c.publisher == project.auth_owner_user_id
    )))


def set_publication(project, enabled):
    """Called within the same transaction as the authorized project mutation."""
    if enabled and is_published(project):
        return
    db.session.execute(releases.delete().where(releases.c.project_id == project.id))
    if enabled:
        db.session.execute(releases.insert().values(
            project_id=project.id, publisher=project.auth_owner_user_id,
            slug="demo_" + secrets.token_hex(14),
        ))


def published_projects():
    rows = db.session.execute(select(Project, releases.c.slug).join(
        releases, releases.c.project_id == Project.id
    ).where(
        Project.auth_owner_user_id == releases.c.publisher,
        Project.is_demo.is_(False), Project.deleted_at.is_(None), Project.archived_at.is_(None),
    ).order_by(Project.id))
    return [(project, slug) for project, slug in rows if project.is_active]


def public_design(project):
    # Only use the App's server-managed Core binding. Metadata is user-editable.
    core = (project.service_refs or {}).get("core") or {}
    ref = core.get("core_project_id")
    if not ref:
        return None
    base = current_app.config["VECTOPLAN_CORE_INTERNAL_URL"].rstrip("/")
    response = requests.get(f"{base}/api/v1/projects/{quote(ref, safe='')}/cad-model",
                            headers={"X-Service-API-Key": current_app.config["VECTOPLAN_APP_CORE_SERVICE_API_KEY"]},
                            timeout=(3, 10), allow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok") or "model" not in payload:
        raise ValueError("Invalid CAD response")
    return payload["model"]
