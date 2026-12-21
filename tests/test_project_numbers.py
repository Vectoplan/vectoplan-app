from datetime import datetime

from flask import Flask
import pytest

from extensions import db
from models.projects import Project
from models.project_numbers import numbers, reference


@pytest.fixture
def session():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield db.session


def project(session, title, created="2026-03-01", company="A", **kw):
    p = Project(public_id=title, name=title, auth_account_id=company,
                created_at=datetime.fromisoformat(created), **kw)
    session.add(p)
    session.flush()
    return p


def test_number_survives_deletion_and_resets_by_company_and_berlin_year(session):
    assert reference(project(session, "demo", is_demo=True)) == ""
    a = project(session, "first")
    b = project(session, "second")
    assert reference(b) == "26AN-002"
    session.delete(b)
    session.commit()
    a.name = "Renamed"
    assert reference(a) == "26AN-001"
    assert reference(project(session, "third")) == "26AN-003"
    assert reference(project(session, "other", company="B")) == "26AN-001"
    assert reference(project(session, "midnight", "2026-12-31T23:00:00")) == "27AN-001"


def test_migration_orders_by_creation_including_soft_deletions(session):
    later = project(session, "later", "2026-07-01")
    earlier = project(session, "earlier", "2026-01-02", deleted_at=datetime(2026, 2, 1))
    session.commit()
    numbers.drop(db.engine)
    db.create_all()
    assert reference(later) == "26AN-002"
    assert reference(earlier) == "26AN-001"
    assert reference(project(session, "new")) == "26AN-003"
