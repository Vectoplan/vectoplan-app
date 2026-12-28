"""Regression checks for the intranet project creation and viewer paths."""
from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import DEFAULT, patch

from flask import Flask
from sqlalchemy import Boolean, Column, DateTime, Integer, String, create_engine
from sqlalchemy.orm import Session, declarative_base

from routes.viewer import _error_response
from services import project_service as service

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "src/scripts"), *sys.path]):
    from watch_chunk_projects import candidates


class IntranetWorkspaceTests(unittest.TestCase):
    def test_api_creation_provisions_only_after_commit(self):
        app = Flask(__name__)
        app.config["VECTOPLAN_APP_WAIT_FOR_WORKSPACE"] = True
        events = []
        with app.app_context(), patch.multiple(
            service, db=DEFAULT, get_actor_context=DEFAULT, require_persistent_actor=DEFAULT,
            require_actor_auth_user_id=DEFAULT, _enrich_project_payload_with_mapbox=DEFAULT,
            _create_conversation_for_project=DEFAULT, permissions_grant_project_role=DEFAULT,
            get_or_create_embed_policy=DEFAULT, publication_set_project_visibility=DEFAULT,
            serialize_project=DEFAULT, _record_project_event=DEFAULT, _db_flush_or_commit=DEFAULT,
            ensure_project_chunk_link=DEFAULT, _ensure_project_core_link_best_effort=DEFAULT,
        ) as mocks:
            mocks["require_persistent_actor"].return_value = 1
            mocks["require_actor_auth_user_id"].return_value = "test-user"
            mocks["get_actor_context"].return_value = {}
            mocks["_db_flush_or_commit"].side_effect = lambda commit: events.append(("commit", commit))
            mocks["ensure_project_chunk_link"].side_effect = lambda row, **kw: events.append(("chunk", kw["force"]))
            service.create_project({"name": "Test"}, user_id=1, provision_chunk=True, defer_external_provisioning=True)
            self.assertEqual(events, [("commit", True), ("chunk", False)])
            mocks["_ensure_project_core_link_best_effort"].assert_called_once()
            app.config["VECTOPLAN_APP_WAIT_FOR_WORKSPACE"] = False
            service.create_project({"name": "Test"}, user_id=1, provision_chunk=True, defer_external_provisioning=True)
            self.assertEqual(events[-1], ("commit", True))
            mocks["ensure_project_chunk_link"].assert_called_once()

            app.config["VECTOPLAN_APP_WAIT_FOR_WORKSPACE"] = True
            mocks["_ensure_project_core_link_best_effort"].reset_mock()
            with patch("services.mail_client.reserve") as reserve:
                service.create_project({"name": "Cloud"}, user_id=1, provision_chunk=True, storage_only=True)
                reserve.assert_not_called()
            self.assertEqual(events[-1], ("commit", True))
            mocks["ensure_project_chunk_link"].assert_called_once()
            mocks["_ensure_project_core_link_best_effort"].assert_not_called()

    def test_desktop_update_checks_permissions_and_skips_workspace_provisioning(self):
        app = Flask(__name__)
        row = service.Project(name="Test")
        with app.app_context(), patch.multiple(
            service, db=DEFAULT, require_persistent_actor=DEFAULT, require_actor_auth_user_id=DEFAULT,
            require_project_permission=DEFAULT, _enrich_project_payload_with_mapbox=DEFAULT,
            _ensure_project_cost_center=DEFAULT, get_or_create_project_conversation=DEFAULT,
            serialize_project=DEFAULT, _record_project_event=DEFAULT, _db_flush_or_commit=DEFAULT,
            _should_attempt_chunk_provision=DEFAULT, ensure_project_chunk_link=DEFAULT,
            _ensure_project_core_link_best_effort=DEFAULT,
        ) as mocks:
            mocks["require_persistent_actor"].return_value = 1
            mocks["require_actor_auth_user_id"].return_value = "test-user"
            mocks["_should_attempt_chunk_provision"].return_value = True
            service.update_project(row, {"description": "Cloud"}, user_id=1, storage_only=True)
            mocks["require_project_permission"].assert_called_once()
            mocks["_db_flush_or_commit"].assert_called_once_with(True)
            mocks["ensure_project_chunk_link"].assert_not_called()
            mocks["_ensure_project_core_link_best_effort"].assert_not_called()
            service.update_project(row, {"description": "Web"}, user_id=1)
            mocks["ensure_project_chunk_link"].assert_called_once()
            mocks["_ensure_project_core_link_best_effort"].assert_called_once()

    def test_retry_selection_excludes_finished_and_recent_projects(self):
        class Project(declarative_base()):
            __tablename__ = "projects"
            id = Column(Integer, primary_key=True)
            public_id = Column(String)
            status = Column(String, default="active")
            is_demo = Column(Boolean, default=False)
            deleted_at = Column(DateTime)
            archived_at = Column(DateTime)
            created_at = Column(DateTime)
            chunk_provisioning_status = Column(String, default="pending")
            chunk_access_sync_status = Column(String, default="ready")
            chunk_provisioning_started_at = Column(DateTime)
            chunk_access_sync_started_at = Column(DateTime)

        engine = create_engine("sqlite://")
        Project.metadata.create_all(engine)
        now = datetime(2026, 12, 12)
        old = now - timedelta(hours=1)
        with Session(engine) as session:
            Project.query = session.query(Project)
            for key, fields in {
                "pending": {}, "finished": dict(chunk_provisioning_status="fallback_ready"),
                "access": dict(chunk_provisioning_status="ready", chunk_access_sync_status="pending"),
                "manual": dict(chunk_provisioning_status="repair_required"),
                "busy": dict(chunk_provisioning_status="provisioning", chunk_provisioning_started_at=now),
                "stale": dict(chunk_provisioning_status="provisioning", chunk_provisioning_started_at=old),
                "demo": dict(is_demo=True), "deleted": dict(deleted_at=now),
                "archived": dict(archived_at=now), "new": dict(created_at=now),
            }.items():
                session.add(Project(public_id=key, **{"created_at": old, **fields}))
            self.assertEqual([row[0] for row in candidates(Project, now)], ["pending", "access", "stale"])

    def test_only_temporary_workspace_gets_retry(self):
        app = Flask(__name__)
        with app.test_request_context("/", headers={"Accept": "text/html"}):
            for code in ("chunk_not_ready", "chunk_access_sync_pending"):
                response = _error_response("waiting", 409, code=code)
                self.assertEqual(response.status_code, 409)
                self.assertIn("workspace_retry.js", response.get_data(as_text=True))
            for status, code in ((403, "workspace_forbidden"), (503, "chunk_provisioning_repair_required")):
                html = _error_response("blocked", status, code=code).get_data(as_text=True)
                self.assertNotIn("workspace_retry.js", html)
                self.assertNotIn("Auth-Service nicht erreichbar", html)
