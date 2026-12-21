"""Retry incomplete intranet workspaces after interrupted project creation."""
from datetime import datetime, timedelta, timezone
import logging
import time

from sqlalchemy import and_, or_

from reconcile_chunk_projects import (
    PROVISIONING_READY_STATUSES, ReconcileOptions, discover_flask_app,
    load_runtime_services, run_reconciliation,
)


def candidates(project, now):
    # Allow interactive provisioning to finish first. Never force a template
    # change, revive archived projects or override a manual repair decision.
    retry = ("pending", "failed", "error")
    provision = project.chunk_provisioning_status
    access = project.chunk_access_sync_status
    stale = now - timedelta(minutes=10)
    return project.query.with_entities(project.public_id).filter(
        project.status == "active", project.is_demo.is_(False),
        project.deleted_at.is_(None), project.archived_at.is_(None),
        project.created_at < now - timedelta(seconds=45),
        or_(provision.in_(retry),
            and_(provision == "provisioning", project.chunk_provisioning_started_at < stale),
            and_(provision.in_(PROVISIONING_READY_STATUSES),
                 or_(access.in_(retry),
                     and_(access == "syncing", project.chunk_access_sync_started_at < stale)))),
    ).order_by(project.id)


def main():
    logging.basicConfig(level=logging.INFO)
    app = discover_flask_app(None)
    delay = {}
    while True:
        try:
            with app.app_context():
                runtime = load_runtime_services(app)
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                pending = [row[0] for row in candidates(runtime.Project, now)]
                delay = {key: delay[key] for key in pending if key in delay}
                due = [key for key in pending if delay.get(key, (0, 0))[0] <= time.monotonic()]
                for key in due[:20]:
                    summary = run_reconciliation(runtime, ReconcileOptions(),
                                                 project_identifiers=[key], quiet=True)
                    if summary.failed:
                        seconds = min(1800, max(60, delay.get(key, (0, 0))[1] * 2))
                        delay[key] = (time.monotonic() + seconds, seconds)
                        logging.warning("Workspace %s will retry in %ds", key, seconds)
                    elif summary.succeeded:
                        logging.info("Workspace %s ready", key)
        except Exception:
            logging.exception("Workspace reconciliation temporarily unavailable")
        time.sleep(20)


if __name__ == "__main__":
    main()
