"""Refresh committed acoustic results even with the planning frame closed."""
import logging
import os
import time
from flask import Flask
from extensions import db
from models.projects import Project
from models.planning import AcousticResult
from services import acoustic_book, planning

log = logging.getLogger("acoustic_refresh")


def refresh(project):
    if project.is_demo or project.deleted_at or project.archived_at:
        return
    model = planning.current_revision(project)
    current = db.session.get(AcousticResult, (project.id, 0))
    book = acoustic_book.latest(project)
    version = book.version if book else 0
    if current and current.model == model and current.version == version and current.engine == acoustic_book.engine_id(project):
        return
    data = dict(model=model, version=version, changes=book.changes if book else {})
    response = acoustic_book.handle(project, 0, False, "acoustics", data, None)
    if isinstance(response, tuple):
        log.warning("Schall | Projekt %s | erneuter Versuch nach HTTP %s", project.id, response[1])
    else:
        log.info("Schall | Projekt %s | CAD %s | Heft %s aktualisiert", project.id, model.split("|")[0], version)


def cycle():
    ids = db.session.query(Project.id).filter_by(is_demo=False, deleted_at=None, archived_at=None).all()
    db.session.remove()
    for pid, in ids:
        try:
            project = db.session.get(Project, pid)
            if project:
                refresh(project)
        except Exception as exc:
            log.warning("Schall | Projekt %s | Stand bleibt erhalten (%s)", pid, type(exc).__name__)
        finally:
            db.session.remove()


def main():
    logging.basicConfig(level=logging.INFO)
    app = Flask(__name__)
    for key in ("SQLALCHEMY_DATABASE_URI", "VECTOPLAN_CORE_INTERNAL_URL", "VECTOPLAN_APP_CORE_SERVICE_API_KEY"):
        app.config[key] = os.environ.get(key)
    app.config["SQLALCHEMY_DATABASE_URI"] = app.config["SQLALCHEMY_DATABASE_URI"] or os.environ["DATABASE_URL"]
    db.init_app(app)
    while True:
        try:
            with app.app_context():
                cycle()
        except Exception as exc:
            log.warning("Schall | Aktualisierung ausstehend (%s)", type(exc).__name__)
        time.sleep(20)


if __name__ == "__main__":
    main()
